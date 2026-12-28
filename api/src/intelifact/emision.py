"""Emisión de facturas electrónicas por el servicio Intelifact (POST /v1/documents).

Contrato del servicio: InteliFact-Library/service/INTEGRACION.md. El servicio numera,
firma, arma el QR y habla con SIFEN; acá solo se arma el documento desde la venta y se
guarda el resultado en la venta (cdc, factura_numero, link_qr, sifen_estado).

Estados que quedan en sales.sifen_estado:
  aprobado     SIFEN aprobó.
  rechazado    SIFEN rechazó (motivo en sifen_xml_response). Hay que corregir y emitir de nuevo.
  pendiente    SIFEN no respondió; el XML firmado quedó en Intelifact. Se reintenta solo.
  error_envio  No llegamos a Intelifact (red, caída). Se reintenta solo con la misma clave.
  error_datos  Intelifact rechazó los datos (400/422...). No se reintenta solo.
"""

import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = logging.getLogger("intelimarket.intelifact.emision")

TZ = ZoneInfo("America/Asuncion")
TIMEOUT = 45.0
RUC_GENERICO = "44444401"  # "consumidor final" del legacy: no es un receptor real
PLAZO_DEFAULT = 15
REINTENTABLES = ("pendiente", "error_envio")

_ESTADOS = {"APPROVED": "aprobado", "REJECTED": "rechazado", "PENDING": "pendiente"}
_INNOMINADO = {"name": "Sin Nombre", "document": "0", "idType": 5}


def _num(v):
    """Decimal de la base → int si es entero, si no float (cantidades en kg)."""
    if isinstance(v, Decimal):
        v = int(v) if v == v.to_integral_value() else float(v)
    return v


def _digitos(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


# ── Armado del documento (sin base ni red) ─────────────────────────────────

def receptor(cliente: dict | None) -> dict:
    if not cliente:
        return dict(_INNOMINADO)
    nombre = (cliente.get("razon_social") or cliente.get("nombre") or "").strip()
    base = _digitos((cliente.get("ruc") or "").split("-")[0])
    if base and base != RUC_GENERICO and int(base) > 0:
        tipo = 2 if len(base) == 8 and base.startswith("80") else 1  # 80xxxxxx = persona jurídica
        return {"ruc": base, "name": nombre, "taxpayerType": tipo}
    ci = _digitos(cliente.get("ci"))
    if ci and int(ci) > 0:
        return {"name": nombre or "Sin Nombre", "document": ci, "idType": 1}
    return dict(_INNOMINADO)


def punto_de_sucursal(puntos: dict | None, branch_id, est_default: str, pto_default: str) -> tuple[str, str]:
    valor = (puntos or {}).get(str(branch_id)) if branch_id else None
    if not valor:
        return est_default, pto_default
    m = re.fullmatch(r"(\d{3})-(\d{3})", str(valor).strip())
    if not m:
        raise ValueError(f"Punto de expedición mal cargado para la sucursal {branch_id}: {valor!r} (se espera 001-002)")
    return m.group(1), m.group(2)


def _entero_o_float(x):
    return int(x) if float(x).is_integer() else x


def _item(i: dict) -> dict:
    """El total de la línea es lo cobrado y manda: en ventas migradas precio_unitario es el
    de lista y el descuento no siempre quedó en descuento_monto (venta 3004400: lista 5418,
    cobrado 4168, descuento_monto 0). La diferencia sale como descuento por unidad."""
    cantidad = _num(i["cantidad"])
    precio = _num(i["precio_unitario"])
    total = _num(i["total"])
    tasa = int(_num(i["iva_tasa"]) or 0)
    out = {"code": i.get("codigo") or None, "description": i.get("descripcion") or "Item",
           "quantity": cantidad, "unitPrice": precio, "taxPercent": tasa}
    if out["code"] is None:
        out.pop("code")
    if tasa == 0:
        out["ivaType"] = 3  # exento
    bruto = precio * cantidad
    if total > bruto:
        out["unitPrice"] = _entero_o_float(total / cantidad)
    elif total < bruto:
        out["discountAmount"] = _entero_o_float((bruto - total) / cantidad)
    return out


def total_documento(doc: dict) -> int:
    return sum(round(i["quantity"] * (i["unitPrice"] - i.get("discountAmount", 0))) for i in doc["items"])


def armar_documento(venta: dict, items: list[dict], cliente: dict | None, punto: tuple[str, str], plazo_dias: int | None) -> dict:
    fecha = venta.get("fecha") or datetime.now(timezone.utc)
    doc = {
        "establishment": punto[0],
        "emissionPoint": punto[1],
        "documentDate": fecha.astimezone(TZ).isoformat(timespec="seconds"),
        "recipient": receptor(cliente),
        "items": [_item(i) for i in items],
    }
    if (venta.get("condicion") or "contado").lower() == "credito":
        doc["operationCondition"] = 2
        fvto = venta.get("fecha_vencimiento")
        if fvto is not None:
            dias_fvto = (fvto - fecha.astimezone(TZ).date()).days if hasattr(fvto, "year") else None
            doc["creditTermDays"] = int(dias_fvto) if (dias_fvto and dias_fvto > 0) else int(plazo_dias or PLAZO_DEFAULT)
        else:
            doc["creditTermDays"] = int(plazo_dias or PLAZO_DEFAULT)
    else:
        doc["operationCondition"] = 1
        doc["paymentMethod"] = "01"
    if venta.get("total") is not None and total_documento(doc) != _num(venta["total"]):
        raise ValueError(f"El total de las líneas ({total_documento(doc)}) no coincide con el de la venta ({_num(venta['total'])})")
    return doc


# ── Llamadas al servicio ───────────────────────────────────────────────────

def _resultado(body: dict) -> dict:
    return {
        "sifen_estado": _ESTADOS.get(body.get("status"), "pendiente"),
        "cdc": body.get("cdc"),
        "factura_numero": body.get("documentNumber"),
        "link_qr": body.get("qrUrl"),
        "error": body.get("error"),
    }


def _fallo(estado: str, error: str) -> dict:
    return {"sifen_estado": estado, "cdc": None, "factura_numero": None, "link_qr": None, "error": error}


def _texto_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}: {resp.text[:300]}"
    partes = [str(body.get("error") or f"HTTP {resp.status_code}")]
    if body.get("details"):
        partes.append(json.dumps(body["details"], ensure_ascii=False))
    return " — ".join(partes)


def _cliente(base_url: str, api_key: str, transport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url.rstrip("/"), headers={"x-api-key": api_key},
                             timeout=TIMEOUT, transport=transport)


async def enviar(base_url: str, api_key: str, documento: dict, clave: str, transport=None) -> dict:
    try:
        async with _cliente(base_url, api_key, transport) as http:
            resp = await http.post("/v1/documents", json=documento, headers={"idempotency-key": clave})
    except httpx.HTTPError as e:
        return _fallo("error_envio", f"No se pudo conectar con Intelifact: {e}")
    if resp.status_code >= 500:
        return _fallo("error_envio", _texto_error(resp))
    if resp.status_code >= 400:
        return _fallo("error_datos", _texto_error(resp))
    return _resultado(resp.json())


async def reintentar(base_url: str, api_key: str, cdc: str, transport=None) -> dict:
    """Para un PENDING: el servicio consulta a SIFEN antes de reenviar. Si ya no está
    pendiente (409), se lee el estado actual."""
    try:
        async with _cliente(base_url, api_key, transport) as http:
            resp = await http.post(f"/v1/documents/{cdc}/retry")
            if resp.status_code == 409:
                resp = await http.get(f"/v1/documents/{cdc}", params={"refresh": "true"})
    except httpx.HTTPError as e:
        return {**_fallo("pendiente", f"No se pudo conectar con Intelifact: {e}"), "cdc": cdc}
    if resp.status_code >= 400:
        return {**_fallo("pendiente", _texto_error(resp)), "cdc": cdc}
    return _resultado(resp.json())


def clave_envio(prefijo: str, doc) -> str:
    """Clave anti-duplicado. Un documento rechazado se emite de nuevo con otra clave: con la misma, Intelifact devuelve
    el rechazo anterior sin mirar los datos corregidos. Sale del CDC rechazado, así repetir el envío tampoco duplica."""
    base = f"{prefijo}-{doc['id']}"
    return f"{base}-{doc['cdc']}" if doc["sifen_estado"] == "rechazado" and doc["cdc"] else base


# ── Con la base ───────────────────────────────────────────────────────────

async def config_activa(db: AsyncSession, company_id) -> dict | None:
    from api.src.payment_integrations.crypto import decrypt_value

    row = (await db.execute(text(
        "SELECT service_base_url, api_key, codigo_establecimiento, codigo_punto_expedicion, puntos_por_sucursal, timbrado "
        "FROM intelifact_configs WHERE company_id = :c AND enabled"), {"c": str(company_id)})).mappings().first()
    if not row or not row["api_key"] or not row["service_base_url"]:
        return None
    cfg = dict(row)
    cfg["api_key"] = decrypt_value(cfg["api_key"])
    return cfg


async def _guardar(db: AsyncSession, sale_id, r: dict, timbrado) -> None:
    await db.execute(text(
        "UPDATE sales SET sifen_estado = :estado, cdc = COALESCE(:cdc, cdc), "
        "factura_numero = COALESCE(:num, factura_numero), link_qr = COALESCE(:qr, link_qr), "
        "timbrado = CASE WHEN :cdc IS NOT NULL THEN :timbrado ELSE timbrado END, "
        "sifen_fecha_respuesta = now(), sifen_xml_response = :err, updated_at = now() WHERE id = :id"),
        {"estado": r["sifen_estado"], "cdc": r["cdc"], "num": r["factura_numero"], "qr": r["link_qr"],
         "timbrado": timbrado, "err": r["error"], "id": str(sale_id)})
    await db.commit()


# Documentos firmados por el sistema anterior: nunca se reemiten desde acá.
ESTADOS_LEGACY = ("sin_respuesta", "rechazado_legacy", "cancelado_legacy")


async def emitir_venta(db: AsyncSession, sale_id, transport=None) -> dict:
    venta = (await db.execute(text(
        "SELECT id, company_id, branch_id, customer_id, fecha, fecha_vencimiento, condicion, total, sifen_estado, cdc "
        "FROM sales WHERE id = :id"), {"id": str(sale_id)})).mappings().first()
    if not venta:
        raise ValueError("Venta no encontrada")
    if venta["sifen_estado"] == "aprobado":
        return {"sifen_estado": "aprobado", "cdc": venta["cdc"], "error": None}
    if venta["sifen_estado"] in ESTADOS_LEGACY:
        raise ValueError("Esta factura ya la emitió el sistema anterior; no se vuelve a enviar")
    cfg = await config_activa(db, venta["company_id"])
    if not cfg:
        raise ValueError("Intelifact no está habilitado o le falta la URL o la clave para esta empresa")
    if venta["sifen_estado"] == "pendiente" and venta["cdc"]:
        r = await reintentar(cfg["service_base_url"], cfg["api_key"], venta["cdc"], transport)
        await _guardar(db, sale_id, r, cfg["timbrado"])
        return r

    items = [dict(r) for r in (await db.execute(text(
        "SELECT p.sku AS codigo, COALESCE(NULLIF(i.descripcion, ''), p.nombre) AS descripcion, i.cantidad, i.precio_unitario, i.descuento_monto, i.iva_tasa, i.total "
        "FROM sale_items i LEFT JOIN products p ON p.id = i.product_id WHERE i.sale_id = :id ORDER BY i.created_at"),
        {"id": str(sale_id)})).mappings().all()]
    cliente, plazo = None, None
    if venta["customer_id"]:
        c = (await db.execute(text(
            "SELECT c.razon_social, c.ruc, c.ci, a.dias_plazo FROM customers c "
            "LEFT JOIN credit_accounts a ON a.customer_id = c.id AND a.activo WHERE c.id = :id LIMIT 1"),
            {"id": str(venta["customer_id"])})).mappings().first()
        if c:
            cliente, plazo = dict(c), c["dias_plazo"]

    try:
        punto = punto_de_sucursal(cfg["puntos_por_sucursal"], venta["branch_id"],
                                  cfg["codigo_establecimiento"] or "001", cfg["codigo_punto_expedicion"] or "001")
        documento = armar_documento(dict(venta), items, cliente, punto, plazo)
    except ValueError as e:
        r = _fallo("error_datos", str(e))
    else:
        r = await enviar(cfg["service_base_url"], cfg["api_key"], documento, clave_envio("venta", venta), transport)
    if r["sifen_estado"] != "aprobado":
        log.warning("Factura electrónica de la venta %s quedó %s: %s", sale_id, r["sifen_estado"], r["error"])
    await _guardar(db, sale_id, r, cfg["timbrado"])
    return r


def armar_nota_credito(
    nota: dict,
    items: list[dict],
    cliente: dict | None,
    factura_orig: dict,
    punto: tuple[str, str],
) -> dict:
    """Regla 03-13: arma payload de Nota de Crédito electrónica (documentType=5)
    asociada por CDC a la factura original, validando tope de monto (evita rechazo 2417)."""
    cdc_orig = (factura_orig.get("cdc") or "").strip()
    if not cdc_orig:
        raise ValueError("La factura original no tiene CDC para asociar la Nota de Crédito")

    total_nc = int(_num(nota.get("total") or 0))
    total_fac = int(_num(factura_orig.get("total") or 0))
    if total_nc <= 0:
        raise ValueError("El monto de la Nota de Crédito debe ser mayor a 0")
    if total_fac > 0 and total_nc > total_fac:
        raise ValueError(
            f"El monto de la NC ({total_nc}) supera el total de la factura original ({total_fac})"
        )

    if items:
        doc_items = [_item(i) for i in items]
    else:
        # NC por descuento sin mercadería (03-19): 1 línea con tasa derivada del desglose IVA
        if _num(nota.get("iva_10") or 0) > 0:
            tasa = 10
        elif _num(nota.get("iva_5") or 0) > 0:
            tasa = 5
        else:
            tasa = 0
        it_desc = {
            "description": (nota.get("motivo") or "Descuento comercial")[:200],
            "quantity": 1,
            "unitPrice": total_nc,
            "taxPercent": tasa,
        }
        if tasa == 0:
            it_desc["ivaType"] = 3
        doc_items = [it_desc]

    fecha = nota.get("created_at") or datetime.now(timezone.utc)
    if fecha.tzinfo is None:
        fecha = fecha.replace(tzinfo=timezone.utc)

    return {
        "documentType": 5,
        "establishment": punto[0],
        "emissionPoint": punto[1],
        "documentDate": fecha.astimezone(TZ).isoformat(timespec="seconds"),
        "associatedDocumentCdc": cdc_orig,
        "creditNoteReason": (nota.get("motivo") or "Devolución")[:200],
        "recipient": receptor(cliente),
        "items": doc_items,
    }


async def emitir_nota_credito(db: AsyncSession, nota_id: str, transport=None) -> dict:
    """Envía una NotaCreditoDebito a Intelifact con clave anti-duplicado `nc-{id}`."""
    nota = (await db.execute(text(
        "SELECT id, company_id, sale_id, numero, motivo, iva_10, iva_5, total, sifen_estado, cdc, created_at "
        "FROM notas_credito_debito WHERE id = :id"
    ), {"id": str(nota_id)})).mappings().first()
    if not nota:
        raise ValueError("Nota de crédito no encontrada")
    if nota["sifen_estado"] == "aprobado":
        return {"sifen_estado": "aprobado", "cdc": nota["cdc"], "error": None}

    cfg = await config_activa(db, nota["company_id"])
    if not cfg:
        raise ValueError("Intelifact no está habilitado para esta empresa")
    if nota["sifen_estado"] == "pendiente" and nota["cdc"]:
        r = await reintentar(cfg["service_base_url"], cfg["api_key"], nota["cdc"], transport)
        await _guardar_nota(db, nota_id, r)
        return r

    factura_orig = (await db.execute(text(
        "SELECT id, branch_id, customer_id, cdc, total FROM sales WHERE id = :id"
    ), {"id": str(nota["sale_id"])})).mappings().first()
    if not factura_orig:
        raise ValueError("Factura original no encontrada")

    items = [dict(r) for r in (await db.execute(text(
        "SELECT p.sku AS codigo, COALESCE(NULLIF(ri.descripcion, ''), p.nombre) AS descripcion, "
        "ri.cantidad, ri.precio_unitario, 0 AS descuento_monto, ri.iva_tasa, ri.total "
        "FROM returns r "
        "JOIN return_items ri ON ri.return_id = r.id "
        "LEFT JOIN products p ON p.id = ri.product_id "
        "WHERE r.nota_credito_id = :nid ORDER BY ri.created_at"
    ), {"nid": str(nota_id)})).mappings().all()]

    cliente = None
    if factura_orig["customer_id"]:
        c = (await db.execute(text(
            "SELECT razon_social, ruc, ci FROM customers WHERE id = :id LIMIT 1"
        ), {"id": str(factura_orig["customer_id"])})).mappings().first()
        if c:
            cliente = dict(c)

    try:
        punto = punto_de_sucursal(
            cfg["puntos_por_sucursal"], factura_orig["branch_id"],
            cfg["codigo_establecimiento"] or "001", cfg["codigo_punto_expedicion"] or "001",
        )
        documento = armar_nota_credito(dict(nota), items, cliente, dict(factura_orig), punto)
    except ValueError as e:
        r = _fallo("error_datos", str(e))
    else:
        r = await enviar(cfg["service_base_url"], cfg["api_key"], documento, clave_envio("nc", nota), transport)

    await _guardar_nota(db, nota_id, r)
    return r


async def _guardar_nota(db: AsyncSession, nota_id, r: dict) -> None:
    await db.execute(text(
        "UPDATE notas_credito_debito SET sifen_estado = :estado, cdc = COALESCE(:cdc, cdc), "
        "numero = COALESCE(:num, numero), link_qr = COALESCE(:qr, link_qr), "
        "sifen_xml_response = :err, updated_at = now() WHERE id = :id"
    ), {
        "estado": r["sifen_estado"], "cdc": r["cdc"], "num": r["factura_numero"],
        "qr": r["link_qr"], "err": r["error"], "id": str(nota_id),
    })
    # el reflejo de la nota en ventas (libro de IVA, informes) lleva el mismo número y CDC; el estado de envío queda solo en la nota
    await db.execute(text(
        "UPDATE sales s SET cdc = COALESCE(n.cdc, s.cdc), factura_numero = COALESCE(n.numero, s.factura_numero), "
        "link_qr = COALESCE(n.link_qr, s.link_qr), numero = 'NC' || n.numero "
        "FROM returns r JOIN notas_credito_debito n ON n.id = r.nota_credito_id "
        "WHERE n.id = :id AND s.id = r.id AND s.tipo_comprobante = 'notacredito'"), {"id": str(nota_id)})
    await db.commit()


async def reintentar_pendientes(db: AsyncSession, transport=None, horas: int = 72) -> dict:
    """Tarea periódica: reintenta lo que quedó pendiente o sin enviar (SIFEN solo acepta
    hasta 72 h después de la firma)."""
    filas = (await db.execute(text(
        "SELECT * FROM (SELECT s.id, s.fecha, false AS nota FROM sales s "
        "JOIN intelifact_configs c ON c.company_id = s.company_id AND c.enabled "
        "WHERE s.sifen_estado IN ('pendiente', 'error_envio') AND s.fecha > :desde "
        "UNION ALL SELECT n.id, n.created_at, true FROM notas_credito_debito n "
        "JOIN intelifact_configs c ON c.company_id = n.company_id AND c.enabled "
        "WHERE n.sifen_estado IN ('pendiente', 'error_envio') AND n.created_at > :desde) d ORDER BY fecha LIMIT 200"),
        {"desde": datetime.now(timezone.utc) - timedelta(hours=horas)})).mappings().all()
    resumen = {"revisadas": len(filas), "aprobadas": 0, "siguen": 0}
    for f in filas:
        try:
            r = await (emitir_nota_credito if f["nota"] else emitir_venta)(db, f["id"], transport)
        except Exception:
            log.exception("Reintento de documento electrónico falló para %s", f["id"])
            await db.rollback()
            resumen["siguen"] += 1
            continue
        resumen["aprobadas" if r["sifen_estado"] == "aprobado" else "siguen"] += 1
    return resumen
