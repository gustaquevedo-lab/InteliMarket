"""Un solo libro (reglas 09-01 a 09-12): las operaciones propias asientan en general_ledger_entries,
el mismo libro que leen balance, resultados y mayor, con las cuentas de accounting_role_mappings.

Se activa por empresa: solo si tiene roles cargados (Casa Gonzalito). El resto sigue igual que antes.

- origen_legacy = 'intelimarket' (la sincronizacion solo borra 'legacy:*' y 'assiento').
- Un asiento por documento (doc_tipo, doc_id); reintentar no duplica.
- Los documentos migrados del legacy (id uuid5) ya tienen su asiento migrado: no se asientan.
- Si falta una cuenta o el periodo esta cerrado, la operacion sigue y queda en accounting_pending.
"""

import json
import logging
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from api.src.common.money import gs, iva_incluido

logger = logging.getLogger("intelimarket.libro")

TZ = ZoneInfo("America/Asuncion")
ORIGEN = "intelimarket"
ESTADOS_VENTA = ("confirmado", "pagado", "completado", "parcial", "pendiente", "devuelto")

# cuentas fijas del cierre de sueldos (10-13) -> rol de relacionglobal
ROL_DE_CUENTA_SUELDOS = {
    "4222": "sueldos_y_jornales",
    "4227": "sueldo_de_personal_superior",
    "42227": "comisiones_por_ventas",
    "4224": "aporte_patronal_ips",
    "1131": "sobrante-faltante",
    "2141": "ips",
    "2142": "sueldos_y_jornales_a_pagar",
}


class CuentaFaltante(Exception):
    pass


class PeriodoCerrado(Exception):
    pass


def hoy() -> date:
    return datetime.now(TZ).date()


def _fecha(v) -> date:
    if v is None:
        return hoy()
    if isinstance(v, datetime):
        return v.astimezone(TZ).date() if v.tzinfo else v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v)[:10])


def es_migrado(doc_id) -> bool:
    """La sincronizacion del legacy crea sus ids con uuid5; los propios son uuid4."""
    return uuid.UUID(str(doc_id)).version == 5


async def _filas(db, sql: str, **p):
    return (await db.execute(text(sql), {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in p.items()})).fetchall()


async def _fila(db, sql: str, **p):
    r = await _filas(db, sql, **p)
    return r[0] if r else None


async def libro_activo(db, company_id) -> bool:
    if not isinstance(db, AsyncSession):  # sin sesion real no hay libro donde asentar
        return False
    try:
        async with db.begin_nested():
            return await _fila(db, "SELECT 1 FROM accounting_role_mappings WHERE company_id = :c LIMIT 1", c=company_id) is not None
    except (OperationalError, ProgrammingError):
        return False


async def contabilizar(db, company_id, doc_tipo: str, doc_id, construir) -> bool | None:
    """None: la empresa no usa el libro unico. True: asentado. False: ya estaba, o quedo pendiente."""
    if not await libro_activo(db, company_id):
        return None
    try:
        async with db.begin_nested():
            posted = await construir()
    except Exception as e:  # noqa: BLE001 — queda visible en accounting_pending
        logger.warning("Asiento pendiente %s %s: %s", doc_tipo, doc_id, e)
        await _filas_sin_retorno(
            db,
            """INSERT INTO accounting_pending (company_id, doc_tipo, doc_id, motivo)
               VALUES (:c, :t, :d, :m)
               ON CONFLICT (company_id, doc_tipo, doc_id) DO UPDATE SET motivo = excluded.motivo""",
            c=company_id, t=doc_tipo, d=doc_id, m=str(e)[:500],
        )
        return False
    await _filas_sin_retorno(
        db, "DELETE FROM accounting_pending WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d",
        c=company_id, t=doc_tipo, d=doc_id,
    )
    return posted


async def _filas_sin_retorno(db, sql: str, **p):
    await db.execute(text(sql), {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in p.items()})


async def _codigo(db, company_id, cuenta) -> str:
    """cuenta = codigo del plan del cliente (solo digitos) o rol(es) de accounting_role_mappings."""
    claves = (cuenta,) if isinstance(cuenta, str) else cuenta
    for k in claves:
        if k.isdigit():
            return k
        r = await _fila(db, "SELECT account_code FROM accounting_role_mappings WHERE company_id = :c AND role_key = :k", c=company_id, k=k)
        if r and r[0] and str(r[0]).strip() not in ("0", "None"):
            return str(r[0]).strip()
    raise CuentaFaltante(f"Falta asignar la cuenta del rol '{claves[0]}'")


async def asentar(db, company_id, doc_tipo: str, doc_id, fecha, concepto: str, lineas, numero=None) -> bool:
    """lineas: [(cuenta | rol, 'debe'|'haber', monto[, concepto])]. Devuelve False si el documento ya tiene asiento."""
    lineas = [(c, t, int(gs(m)), (r[0] if r else None) or concepto) for c, t, m, *r in lineas if m]
    if not lineas:
        return False
    if any(m < 0 for _, _, m, _ in lineas):
        lineas = [(c, t if m > 0 else ("haber" if t == "debe" else "debe"), abs(m), k) for c, t, m, k in lineas]
    debe = sum(m for _, t, m, _ in lineas if t == "debe")
    haber = sum(m for _, t, m, _ in lineas if t == "haber")
    if debe != haber:
        raise ValueError(f"Asiento desbalanceado ({doc_tipo}): debe={debe} haber={haber}")
    if await existe(db, company_id, doc_tipo, doc_id):
        return False
    fecha = _fecha(fecha)
    p = await _fila(db, "SELECT estado FROM accounting_periods WHERE company_id = :c AND anio = :a AND mes = :m",
                    c=company_id, a=fecha.year, m=fecha.month)
    if p and p[0] == "cerrado":
        raise PeriodoCerrado(f"El período {fecha.month:02d}/{fecha.year} está cerrado")

    filas = []
    for cuenta, tipo, monto, detalle in lineas:
        codigo = await _codigo(db, company_id, cuenta)
        acc = await _fila(db, "SELECT id FROM general_ledger_accounts WHERE company_id = :c AND codigo_legacy = :k",
                          c=company_id, k=codigo)
        if not acc:
            raise CuentaFaltante(f"La cuenta {codigo} no existe en el plan de cuentas")
        filas.append((acc[0], tipo, monto, detalle))

    for i, (account_id, tipo, monto, detalle) in enumerate(filas):
        await _filas_sin_retorno(
            db,
            """INSERT INTO general_ledger_entries (id, company_id, account_id, numero_documento, fecha, fecha_doc,
                   concepto, monto, tipo, origen_legacy, doc_tipo, doc_id, doc_linea)
               VALUES (:id, :c, :a, :n, :f, :f, :con, :m, :t, :o, :dt, :di, :l)""",
            id=uuid.uuid4(), c=company_id, a=account_id, n=(str(numero)[:20] if numero else None), f=fecha,
            con=detalle[:300], m=monto, t=tipo, o=ORIGEN, dt=doc_tipo, di=doc_id, l=i,
        )
    return True


async def existe(db, company_id, doc_tipo, doc_id) -> bool:
    return await _fila(db, "SELECT 1 FROM general_ledger_entries WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d LIMIT 1",
                       c=company_id, t=doc_tipo, d=doc_id) is not None


async def revertir(db, company_id, doc_tipo, doc_id) -> bool | None:
    """Anulacion: asiento inverso con fecha de hoy. No toca el original."""
    async def construir():
        rows = await _filas(
            db,
            """SELECT a.codigo_legacy, e.tipo, e.monto, e.concepto FROM general_ledger_entries e
               JOIN general_ledger_accounts a ON a.id = e.account_id
               WHERE e.company_id = :c AND e.doc_tipo = :t AND e.doc_id = :d ORDER BY e.doc_linea""",
            c=company_id, t=doc_tipo, d=doc_id,
        )
        if not rows:
            # nunca se asento: deja de estar pendiente
            await _filas_sin_retorno(db, "DELETE FROM accounting_pending WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d",
                                     c=company_id, t=doc_tipo, d=doc_id)
            return False
        return await asentar(db, company_id, f"anulacion_{doc_tipo}", doc_id, hoy(), f"Anulación: {rows[0][3]}",
                             [(r[0], "haber" if r[1] == "debe" else "debe", r[2]) for r in rows])

    return await contabilizar(db, company_id, f"anulacion_{doc_tipo}", doc_id, construir)


async def _banco(db, company_id, bank_account_id) -> str:
    r = bank_account_id and await _fila(db, "SELECT account_code FROM bank_accounts WHERE id = :i AND company_id = :c",
                                        i=bank_account_id, c=company_id)
    if not r or not r[0]:
        raise CuentaFaltante("La cuenta bancaria no tiene cuenta contable asignada")
    return str(r[0]).strip()


# ── Venta (09-03) ───────────────────────────────────────────────────────────

async def actualizar_saldos_bancos(db, company_id) -> None:
    """Regla 05-25: con libro único el saldo de cada banco es el de su cuenta contable, no una suma aparte que se desvía. No confirma."""
    if not await libro_activo(db, company_id):
        return
    await _filas_sin_retorno(db, """
        UPDATE bank_accounts b SET saldo_actual = s.saldo FROM (
            SELECT k.id, COALESCE(SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END), 0) AS saldo
            FROM bank_accounts k JOIN general_ledger_accounts a ON a.company_id = k.company_id AND a.codigo_legacy = k.account_code
            LEFT JOIN general_ledger_entries e ON e.account_id = a.id AND e.company_id = k.company_id
                 AND e.origen_legacy IS DISTINCT FROM 'assientohist' AND COALESCE(e.fecha_doc, e.fecha) <= :hoy
            WHERE k.company_id = :c GROUP BY k.id) s
        WHERE b.id = s.id AND b.saldo_actual IS DISTINCT FROM s.saldo""", c=company_id, hoy=hoy())


async def disponibilidades(db, company_id, desde: date, hasta: date) -> dict:
    """Informe mensual de cajas y bancos (Disponible.exe): lo que entró, lo que salió y el saldo al cierre de cada mes."""
    filas = await _filas(db, """
        SELECT a.codigo_legacy, a.nombre, CASE WHEN COALESCE(e.fecha_doc, e.fecha) < :d THEN '' ELSE to_char(COALESCE(e.fecha_doc, e.fecha), 'YYYY-MM') END AS mes,
               SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE 0 END) AS debe, SUM(CASE WHEN e.tipo = 'debe' THEN 0 ELSE e.monto END) AS haber
        FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :c AND a.sector ILIKE '%dispon%' AND e.origen_legacy IS DISTINCT FROM 'assientohist' AND COALESCE(e.fecha_doc, e.fecha) <= :h
        GROUP BY 1, 2, 3 ORDER BY 1, 3""", c=company_id, d=desde, h=hasta)
    meses, m = [], desde.replace(day=1)
    while m <= hasta:
        meses.append(f"{m:%Y-%m}"); m = (m + timedelta(days=32)).replace(day=1)
    cuentas: dict = {}
    for cod, nombre, mes, debe, haber in filas:
        x = cuentas.setdefault(cod, {"codigo": cod, "nombre": nombre, "saldo_anterior": 0, "meses": {}})
        if mes:
            x["meses"][mes] = {"debe": int(debe), "haber": int(haber)}
        else:
            x["saldo_anterior"] = int(debe - haber)
    for x in cuentas.values():
        saldo = x["saldo_anterior"]
        for k in meses:
            y = x["meses"].setdefault(k, {"debe": 0, "haber": 0}); saldo += y["debe"] - y["haber"]; y["saldo"] = saldo
        x["saldo"] = saldo
    return {"meses": meses, "cuentas": [x for x in cuentas.values() if x["saldo"] or x["saldo_anterior"] or any(y["debe"] or y["haber"] for y in x["meses"].values())]}


async def asentar_venta(db, sale_id):
    s = await _fila(db, """SELECT company_id, numero, fecha, condicion, moneda, total, iva_10, iva_5, base_exenta,
                                  route_session_id, trip_id, estado, tipo_comprobante FROM sales WHERE id = :i""", i=sale_id)
    if not s or es_migrado(sale_id) or s.estado not in ESTADOS_VENTA or s.tipo_comprobante == "notacredito":
        return False

    async def construir():
        if (s.moneda or "PYG") != "PYG":
            raise CuentaFaltante(f"Venta en {s.moneda}: falta el tratamiento contable de moneda extranjera")
        total = gs(s.total)
        iva = gs(s.iva_10) + gs(s.iva_5)
        exenta = gs(s.base_exenta)
        if s.route_session_id or s.trip_id:
            deudora = "mercaderias_en_transito_ventas"
        elif s.condicion == "credito":
            deudora = "factura_firmada"
        else:
            formas = await _filas(db, "SELECT forma_pago FROM sale_payments WHERE sale_id = :i", i=sale_id)
            otras = sorted({(f[0] or "").upper() for f in formas} - {"EFECTIVO", ""})
            if otras:
                raise CuentaFaltante(f"Venta de mostrador cobrada con {', '.join(otras)}: falta la cuenta del medio")
            deudora = "efectivo"
        costo_gravado = costo_exento = Decimal(0)
        for it in await _filas(db, "SELECT cantidad, costo_unitario, iva_tasa FROM sale_items WHERE sale_id = :i", i=sale_id):
            c = gs(Decimal(str(it.cantidad or 0)) * Decimal(str(it.costo_unitario or 0)))
            if Decimal(str(it.iva_tasa if it.iva_tasa is not None else 10)) == 0:
                costo_exento += c
            else:
                costo_gravado += c
        return await asentar(db, s.company_id, "venta", sale_id, s.fecha, f"Venta {s.numero}", [
            (deudora, "debe", total),
            ("ventas_mercaderias_gravadas", "haber", total - iva - exenta),
            ("ventas_mercaderias_exentas", "haber", exenta),
            ("iva", "haber", iva),
            ("costo_de_ventas_gravadas", "debe", costo_gravado),
            ("mercaderias_gravadas", "haber", costo_gravado),
            ("costo_de_ventas_exentas", "debe", costo_exento),
            ("mercaderias_exentas", "haber", costo_exento),
        ], numero=s.numero)

    return await contabilizar(db, s.company_id, "venta", sale_id, construir)


# ── Ajuste y conteo de inventario (06-07, 06-13) ────────────────────────────

async def asentar_ajuste_inventario(db, adjustment_id):
    """Neto de faltantes menos sobrantes al costo promedio, contra Mercaderias en general."""
    a = await _fila(db, "SELECT company_id, codigo FROM inventory_adjustments WHERE id = :i", i=adjustment_id)
    if not a:
        return False

    async def construir():
        neto = Decimal(0)
        for it in await _filas(db, "SELECT diferencia, costo_unitario FROM inventory_adjustment_items WHERE adjustment_id = :i", i=adjustment_id):
            neto += Decimal(str(it.diferencia or 0)) * Decimal(str(it.costo_unitario or 0))
        cuenta = ("ajuste_positivo_por_inventario", "3114") if neto > 0 else ("ajuste_negativo_por_inventario", "4235")
        lado, contra = ("haber", "debe") if neto > 0 else ("debe", "haber")
        monto = gs(abs(neto))
        return await asentar(db, a.company_id, "ajuste_inventario", adjustment_id, hoy(), f"Ajuste de inventario {a.codigo}", [
            (cuenta, lado, monto), (("mercaderias_en_general", "1212"), contra, monto)], numero=a.codigo)

    return await contabilizar(db, a.company_id, "ajuste_inventario", adjustment_id, construir)


# ── Devolucion / nota de credito (09-06) ────────────────────────────────────

async def asentar_devolucion(db, return_id, en_transito: bool | None = None):
    """en_transito: al regenerar se conserva la contrapartida original; el cierre de la caja ya la tomó en cuenta."""
    r = await _fila(db, """SELECT r.company_id, r.numero, r.sale_id, r.total, r.iva_10, r.iva_5, r.es_descuento, r.estado,
                                  r.fecha_aprobacion, s.condicion, s.trip_id, r.aplicar_a_sale_id,
                                  COALESCE(r.route_session_id, s.route_session_id) AS route_session_id
                           FROM returns r LEFT JOIN sales s ON s.id = r.sale_id WHERE r.id = :i""", i=return_id)
    if not r or es_migrado(return_id) or r.estado != "aprobado":
        return False

    async def construir():
        total = gs(r.total)
        iva = gs(r.iva_10) + gs(r.iva_5)
        # La mercaderia vuelve al stock al costo promedio de hoy, como itemnotacredito.COSTOPROMEDIO
        items = await _filas(db, """SELECT ri.cantidad, ri.total, ri.iva_tasa,
                                           COALESCE(NULLIF((SELECT MAX(m.costo_unitario) FROM inventory_movements m WHERE m.referencia_id = ri.return_id
                                                      AND m.product_id = ri.product_id AND m.tipo = 'entrada_devolucion'), 0),
                                                    NULLIF(p.costo_promedio, 0), si.costo_unitario) AS costo_unitario
                                    FROM return_items ri LEFT JOIN sale_items si ON si.id = ri.sale_item_id
                                    LEFT JOIN products p ON p.id = ri.product_id WHERE ri.return_id = :i""", i=return_id)
        exenta = costo_g = costo_e = Decimal(0)
        for it in items:
            es_exento = Decimal(str(it.iva_tasa if it.iva_tasa is not None else 10)) == 0
            if es_exento:
                exenta += gs(it.total)
            if r.es_descuento:  # descuento: no vuelve mercaderia
                continue
            c = gs(Decimal(str(it.cantidad or 0)) * gs(it.costo_unitario or 0))
            if es_exento:
                costo_e += c
            else:
                costo_g += c
        if not items and not iva:
            exenta = total

        transito = en_transito if en_transito is not None else (r.route_session_id or r.trip_id) and not (r.route_session_id and await _fila(
            db, """SELECT 1 FROM general_ledger_entries e JOIN route_liquidations l ON l.id = e.doc_id
                   WHERE e.company_id = :c AND e.doc_tipo = 'cierre_caja' AND l.route_session_id = :s LIMIT 1""",
            c=r.company_id, s=r.route_session_id))
        if transito:
            acreedora = "mercaderias_en_transito_ventas"
        else:
            acreedora = "factura_firmada" if r.condicion == "credito" or r.aplicar_a_sale_id else "efectivo"
        return await asentar(db, r.company_id, "devolucion", return_id, r.fecha_aprobacion, f"Devolución {r.numero}", [
            ("ventas_mercaderias_gravadas", "debe", total - iva - exenta),
            ("ventas_mercaderias_exentas", "debe", exenta),
            ("iva", "debe", iva),
            (acreedora, "haber", total),
            ("mercaderias_gravadas", "debe", costo_g),
            ("costo_de_ventas_gravadas", "haber", costo_g),
            ("mercaderias_exentas", "debe", costo_e),
            ("costo_de_ventas_exentas", "haber", costo_e),
        ], numero=r.numero)

    return await contabilizar(db, r.company_id, "devolucion", return_id, construir)


# ── Cobro (09-10) ───────────────────────────────────────────────────────────

async def asentar_cobro(db, payment_id):
    p = await _fila(db, """SELECT company_id, numero_recibo, fecha, forma_pago, monto_total, monto_retencion, bank_account_id,
                                  cheque_id, anulado FROM receivable_payments WHERE id = :i""", i=payment_id)
    if not p or es_migrado(payment_id) or p.anulado:
        return False

    async def construir():
        total = gs(p.monto_total)
        retenido = gs(p.monto_retencion)  # lo que el cliente retuvo es IVA a favor: el legacy lo lleva a la misma cuenta
        forma = (p.forma_pago or "efectivo").lower()
        if forma == "efectivo":
            cuenta = "efectivo"
        elif forma == "cheque":
            ch = p.cheque_id and await _fila(db, "SELECT es_diferido FROM checks WHERE id = :i", i=p.cheque_id)
            cuenta = "cheques_a_plazo" if ch and ch[0] else "cheques_al_dia"
        elif forma == "pagare":
            cuenta = "pagares"
        elif forma in ("transferencia", "deposito_bancario", "deposito", "pix", "qr"):
            cuenta = await _banco(db, p.company_id, p.bank_account_id)
        else:
            raise CuentaFaltante(f"Falta la cuenta del medio de cobro '{forma}'")
        return await asentar(db, p.company_id, "cobro", payment_id, p.fecha, f"Cobro recibo {p.numero_recibo}",
                             [(cuenta, "debe", total - retenido), ("iva", "debe", retenido, f"Retención recibo {p.numero_recibo}"),
                              ("cobros_facturas", "haber", total)], numero=p.numero_recibo)

    return await contabilizar(db, p.company_id, "cobro", payment_id, construir)


# ── Pago a proveedor (09-10) ────────────────────────────────────────────────

async def asentar_pago_proveedor(db, payment_id):
    p = await _fila(db, """SELECT i.company_id, i.numero_factura, p.fecha_pago, p.payment_method, p.monto, p.moneda,
                                  p.bank_account_id, p.route_session_id, s.cuenta_contable
                           FROM supplier_invoice_payments p JOIN supplier_invoices i ON i.id = p.invoice_id
                           LEFT JOIN suppliers s ON s.id = i.supplier_id WHERE p.id = :i""", i=payment_id)
    if not p or es_migrado(payment_id) or p.route_session_id:  # el de la caja va dentro del asiento de cierre
        return False

    async def construir():
        if (p.moneda or "PYG") != "PYG":
            raise CuentaFaltante(f"Pago en {p.moneda}: falta el tratamiento contable de moneda extranjera")
        if not p.cuenta_contable:
            raise CuentaFaltante("El proveedor no tiene cuenta contable")
        if p.bank_account_id:
            haber = await _banco(db, p.company_id, p.bank_account_id)
        elif (p.payment_method or "").lower() == "efectivo":
            haber = "efectivo"
        else:
            raise CuentaFaltante(f"Falta la cuenta del medio de pago '{p.payment_method}'")
        return await asentar(db, p.company_id, "pago_proveedor", payment_id, p.fecha_pago, f"Pago factura {p.numero_factura}",
                             [(p.cuenta_contable, "debe", p.monto), (haber, "haber", p.monto)], numero=p.numero_factura)

    return await contabilizar(db, p.company_id, "pago_proveedor", payment_id, construir)


# ── Compra (09-07, 07-06) ───────────────────────────────────────────────────

def _no_contra_si_misma(proveedor, gastos) -> None:
    """Debe y haber en la misma cuenta se anulan: la factura quedaría sin deuda."""
    if str(proveedor).strip() in {str(c).strip() for c in gastos}:
        raise CuentaFaltante(f"El proveedor y el gasto tienen la misma cuenta ({proveedor}): corregir la del proveedor")


async def asentar_compra(db, invoice_id):
    i = await _fila(db, """SELECT i.company_id, i.numero_factura, COALESCE(i.fecha_recepcion, i.fecha_emision) AS fecha, i.total, i.iva_10, i.iva_5, i.moneda,
                                  i.receipt_id, i.estado, i.asiento_lineas, s.cuenta_contable
                           FROM supplier_invoices i LEFT JOIN suppliers s ON s.id = i.supplier_id WHERE i.id = :i""", i=invoice_id)
    if not i or es_migrado(invoice_id) or i.estado == "cancelada":
        return False

    async def construir():
        if (i.moneda or "PYG") != "PYG":
            raise CuentaFaltante(f"Factura en {i.moneda}: falta el tratamiento contable de moneda extranjera")
        if not i.cuenta_contable:
            raise CuentaFaltante("El proveedor no tiene cuenta contable")
        if i.asiento_lineas:  # factura directa: la cuenta de cada linea la eligio quien la cargo
            directas = json.loads(i.asiento_lineas) if isinstance(i.asiento_lineas, str) else i.asiento_lineas
            _no_contra_si_misma(i.cuenta_contable, [x["cuenta"] for x in directas])
            return await asentar(db, i.company_id, "compra", invoice_id, i.fecha, f"Compra {i.numero_factura}", [
                *[(x["cuenta"], "debe", Decimal(str(x["monto"]))) for x in directas],
                ("iva", "debe", gs(i.iva_10) + gs(i.iva_5)),
                (i.cuenta_contable, "haber", gs(i.total)),
            ], numero=i.numero_factura)
        items = i.receipt_id and await _filas(
            db, """SELECT ri.cantidad_recibida, ri.costo_unitario, p.tipo, p.iva_tasa, p.cuenta_servicio
                   FROM purchase_receipt_items ri JOIN products p ON p.id = ri.product_id WHERE ri.receipt_id = :r""",
            r=i.receipt_id)
        if not items:
            raise CuentaFaltante("Factura sin recepción de mercadería: falta la cuenta de gasto")
        total = gs(i.total)
        iva = gs(i.iva_10) + gs(i.iva_5)
        servicios: dict[str, Decimal] = {}
        exentas = Decimal(0)
        hay_gravadas = False
        for it in items:
            bruto = gs(Decimal(str(it.cantidad_recibida or 0)) * Decimal(str(it.costo_unitario or 0)))
            tasa = Decimal(str(it.iva_tasa if it.iva_tasa is not None else 10))
            if it.tipo == "servicio":
                if not it.cuenta_servicio:
                    raise CuentaFaltante("Un servicio de la factura no tiene cuenta de gasto")
                cta = str(it.cuenta_servicio).strip()
                servicios[cta] = servicios.get(cta, 0) + bruto - (iva_incluido(bruto, tasa) if tasa else 0)
            elif tasa == 0:
                exentas += bruto
            else:
                hay_gravadas = True
        _no_contra_si_misma(i.cuenta_contable, servicios)
        resto = total - iva - exentas - sum(servicios.values())
        gravadas = resto if hay_gravadas else Decimal(0)
        if not hay_gravadas and resto:  # redondeo de la factura: va a la ultima linea existente
            if servicios:
                servicios[list(servicios)[-1]] += resto
            else:
                exentas += resto
        return await asentar(db, i.company_id, "compra", invoice_id, i.fecha, f"Compra {i.numero_factura}", [
            ("mercaderias_gravadas", "debe", gravadas),
            ("mercaderias_exentas", "debe", exentas),
            *[(cta, "debe", m) for cta, m in servicios.items()],
            ("iva", "debe", iva),
            (i.cuenta_contable, "haber", total),
        ], numero=i.numero_factura)

    return await contabilizar(db, i.company_id, "compra", invoice_id, construir)


# ── Deposito (09-09) ────────────────────────────────────────────────────────

async def asentar_deposito(db, deposit_id):
    d = await _fila(db, """SELECT company_id, fecha, referencia, bank_account_id, monto_efectivo, monto_menudo, monto_cheques
                           FROM bank_deposits WHERE id = :i""", i=deposit_id)
    if not d or es_migrado(deposit_id):
        return False

    async def construir():
        efectivo = gs(d.monto_efectivo) + gs(d.monto_menudo)
        cheques = gs(d.monto_cheques)
        return await asentar(db, d.company_id, "deposito", deposit_id, d.fecha, f"Depósito boleta {d.referencia}", [
            (await _banco(db, d.company_id, d.bank_account_id), "debe", efectivo + cheques),
            ("efectivo", "haber", efectivo),
            ("cheques_al_dia", "haber", cheques),
        ], numero=d.referencia)

    return await contabilizar(db, d.company_id, "deposito", deposit_id, construir)


# ── Cierre de caja (09-04, 09-08) ───────────────────────────────────────────

async def firmadas_de_contado(db, session_id) -> Decimal:
    """Facturas de contado de la carga que el cliente firmo (05-03): quedan por cobrar y no se le exigen al cobrador.
    Lo devuelto despues de firmar ya bajo esa deuda; lo devuelto antes ya no estaba en el monto firmado."""
    return sum((max(Decimal(0), gs(r[0]) - gs(r[1])) for r in await _filas(
        db, """SELECT a.monto_original, COALESCE((SELECT SUM(r.total) FROM returns r WHERE COALESCE(r.aplicar_a_sale_id, r.sale_id) = a.sale_id AND r.estado = 'aprobado'
                      AND r.fecha_aprobacion > a.created_at), 0)
               FROM accounts_receivable a JOIN sales s ON s.id = a.sale_id
               WHERE s.route_session_id = :s AND s.condicion <> 'credito' AND s.estado NOT IN ('anulado', 'cancelado')
                 AND a.tipo = 'factura_firmada' AND a.estado <> 'anulado'""", s=session_id)), Decimal(0))


async def asentar_cierre_caja(db, liquidation_id):
    """Rinde lo que las facturas de la carga dejaron en transito (1127) contra lo entregado. Los cobros
    registrados en el sistema ya tienen su asiento; aca entra lo cargado en la liquidacion, con los pagos a proveedor.
    Va con la fecha en que se cerro la caja, como el legacy (FECCIERE), no con la de la salida."""
    liq = await _fila(db, """SELECT s.company_id, s.id AS session_id, COALESCE(s.closed_at, s.fecha) AS fecha, s.fecha AS salida, s.legacy_caja_id, l.cheques_declarado,
                                    l.efectivo_declarado, l.efectivo_esperado
                             FROM route_liquidations l JOIN route_sessions s ON s.id = l.route_session_id
                             WHERE l.id = :i""", i=liquidation_id)
    if not liq or liq.legacy_caja_id is not None or not await libro_activo(db, liq.company_id):
        return None if not liq else False
    cid, sid = liq.company_id, liq.session_id

    ventas = [v for v in await _filas(
        db, """SELECT id, total, condicion FROM sales WHERE route_session_id = :s AND estado NOT IN ('anulado','cancelado')
               AND tipo_comprobante <> 'notacredito'""", s=sid) if not es_migrado(v.id)]
    for v in ventas:
        await asentar_venta(db, v.id)
    cobros = await _filas(db, """SELECT id, forma_pago, monto_total FROM receivable_payments
                                 WHERE route_session_id = :s AND COALESCE(anulado, false) = false""", s=sid)
    for c in cobros:
        await asentar_cobro(db, c.id)

    async def construir():
        transito = await _codigo(db, cid, "mercaderias_en_transito_ventas")
        docs = await _filas(
            db, """SELECT e.doc_tipo, e.doc_id, e.tipo, e.monto, x.sale_id FROM general_ledger_entries e
                   JOIN general_ledger_accounts a ON a.id = e.account_id
                   JOIN (SELECT id, id AS sale_id FROM sales WHERE route_session_id = :s
                         UNION ALL SELECT id, COALESCE(aplicar_a_sale_id, sale_id) FROM returns WHERE route_session_id = :s
                         UNION ALL SELECT r.id, r.sale_id FROM sales v JOIN returns r ON r.sale_id = v.id
                                   WHERE v.route_session_id = :s AND r.route_session_id IS NULL) x ON x.id = e.doc_id
                   WHERE e.company_id = :c AND a.codigo_legacy = :k AND e.doc_tipo IN ('venta','devolucion')
                     AND NOT EXISTS (SELECT 1 FROM general_ledger_entries n WHERE n.company_id = e.company_id AND n.doc_id = e.doc_id
                                     AND n.doc_tipo = 'anulacion_' || e.doc_tipo)""",
            s=sid, c=cid, k=transito)
        asentadas = {str(d.doc_id) for d in docs if d.doc_tipo == "venta"}
        faltan = [v for v in ventas if str(v.id) not in asentadas and gs(v.total)]
        if faltan:
            raise CuentaFaltante(f"{len(faltan)} venta(s) de la carga sin asiento")
        rendir = sum((gs(d.monto) if d.tipo == "debe" else -gs(d.monto)) for d in docs)
        notas = sum(gs(d.monto) for d in docs if d.doc_tipo == "devolucion")

        items = await _filas(db, "SELECT tipo, monto, account_code, vencimiento FROM route_liquidation_items WHERE liquidation_id = :i",
                             i=liquidation_id)
        suma: dict[str, Decimal] = {}
        for it in items:
            suma[it.tipo] = suma.get(it.tipo, 0) + gs(it.monto)
        if suma.get("devolucion", 0) > notas:
            raise CuentaFaltante("Hay devoluciones en la liquidación sin nota de crédito asentada")

        debe: list = []
        haber: list = []
        if "credito" in suma:
            debe.append(("factura_firmada", suma["credito"]))
        else:
            creditos = {str(v.id) for v in ventas if v.condicion == "credito"}
            debe.append(("factura_firmada", sum(
                (gs(d.monto) if d.tipo == "debe" else -gs(d.monto)) for d in docs if str(d.sale_id) in creditos)
                + await firmadas_de_contado(db, sid)))

        # cuentas que elige quien carga la linea
        for it in items:
            if it.tipo not in ("deposito", "gasto", "otro_ingreso", "pago_proveedor"):
                continue
            if not it.account_code:
                raise CuentaFaltante(f"Línea de '{it.tipo}' sin cuenta contable")
            (haber if it.tipo == "otro_ingreso" else debe).append((str(it.account_code), gs(it.monto)))
        debe += [(("anticipos_personales", "sobrante-faltante"), suma.get("anticipo", 0)),
                 ("pagares", suma.get("pagare_entregado", 0)),
                 ("cheques_devueltos", suma.get("cheque_devuelto", 0))]

        extra = suma.get("cobro", 0) - sum(gs(c.monto_total) for c in cobros)
        if extra > 0:
            haber.append(("cobros_facturas", extra))
        haber += [("cobros_cheques_a_plazo", suma.get("cobro_cheque_plazo", 0)),
                  ("cobros_cheques_devueltos", suma.get("cobro_cheque_devuelto", 0)),
                  ("cobros_pagares", suma.get("cobro_pagare", 0))]

        cheques = max(Decimal(0), gs(liq.cheques_declarado) - sum(gs(c.monto_total) for c in cobros if c.forma_pago == "cheque"))
        # a plazo es el que vence despues del dia de la caja, aunque se cierre mas tarde: asi entra tambien a la cartera
        plazo = min(cheques, sum(gs(it.monto) for it in items
                                 if it.tipo == "cheque" and it.vencimiento and _fecha(it.vencimiento) > _fecha(liq.salida)))
        debe += [("cheques_a_plazo", plazo), ("cheques_al_dia", cheques - plazo)]

        dif = gs(liq.efectivo_declarado) + gs(liq.cheques_declarado) - gs(liq.efectivo_esperado)
        if dif < 0:
            debe.append(("sobrante-faltante", -dif))
        elif dif > 0:
            haber.append(("sobrante-faltante", dif))
        haber.append(("mercaderias_en_transito_ventas", rendir))
        efectivo = sum(m for _, m in haber) - sum(m for _, m in debe)
        debe.append(("efectivo", efectivo))  # negativo: asentar() lo pasa al haber

        return await asentar(db, cid, "cierre_caja", liquidation_id, liq.fecha, f"Cierre de caja {_fecha(liq.fecha)}",
                             [(c, "debe", m) for c, m in debe] + [(c, "haber", m) for c, m in haber])

    return await contabilizar(db, cid, "cierre_caja", liquidation_id, construir)


# ── Cheque ──────────────────────────────────────────────────────────────────

TRANSFERIDO = "Transferido de cheque a plazo a cheque al día"
EN_CAJA = "Rendición de caja"


async def asentar_cheque_al_dia(db, event_id):
    """05-08: el cheque a plazo que vence pasa a cheque al dia (en el legacy, la caja TRANSFERENCIA CHEQUE)."""
    e = await _fila(db, """SELECT c.company_id, c.numero, c.monto, e.created_at FROM check_events e JOIN checks c ON c.id = e.check_id
                           WHERE e.id = :i AND e.motivo LIKE :m""", i=event_id, m=TRANSFERIDO + "%")
    if not e or es_migrado(event_id):
        return False

    async def construir():
        return await asentar(db, e.company_id, "cheque_al_dia", event_id, e.created_at, f"Cheque a plazo {e.numero} pasa al día",
                             [("cheques_al_dia", "debe", e.monto), ("cobros_cheques_a_plazo", "haber", e.monto)], numero=e.numero)

    return await contabilizar(db, e.company_id, "cheque_al_dia", event_id, construir)


async def asentar_cheque_rechazado(db, event_id, bank_account_id=None):
    e = await _fila(db, """SELECT c.company_id, c.numero, c.monto, c.tipo, c.es_diferido, e.estado_anterior, e.created_at,
                                  d.bank_account_id, e.motivo
                           FROM check_events e JOIN checks c ON c.id = e.check_id
                           LEFT JOIN bank_deposits d ON d.id = c.bank_deposit_id
                           WHERE e.id = :i AND e.estado_nuevo = 'rechazado'""", i=event_id)
    if not e or es_migrado(event_id) or e.tipo != "cheque":
        return False
    if (e.motivo or "").startswith(EN_CAJA):  # ya está en el asiento del cierre de esa caja (05-24)
        return False

    async def construir():
        if e.estado_anterior in ("depositado", "acreditado"):
            haber = await _banco(db, e.company_id, e.bank_account_id or bank_account_id)
        else:
            haber = "cheques_a_plazo" if e.es_diferido else "cheques_al_dia"
        return await asentar(db, e.company_id, "cheque_rechazado", event_id, e.created_at, f"Cheque devuelto {e.numero}",
                             [("cheques_devueltos", "debe", e.monto), (haber, "haber", e.monto)], numero=e.numero)

    return await contabilizar(db, e.company_id, "cheque_rechazado", event_id, construir)


# ── Barrido: documentos propios sin asiento y anulaciones ───────────────────

def _fuentes(db) -> tuple:
    """(tipo, función que asienta, consulta de los documentos del rango) de cada operación que va al libro."""
    dia = "date({} AT TIME ZONE 'America/Asuncion')"
    if db.get_bind().dialect.name != "postgresql":
        dia = "date({})"
    return (
        ("venta", asentar_venta, f"""SELECT id FROM sales WHERE company_id = :c AND {dia.format('fecha')} BETWEEN :d AND :h
             AND estado IN {ESTADOS_VENTA} AND COALESCE(tipo_comprobante, '') <> 'notacredito'"""),
        ("devolucion", asentar_devolucion,
         f"SELECT id FROM returns WHERE company_id = :c AND estado = 'aprobado' AND {dia.format('fecha_aprobacion')} BETWEEN :d AND :h"),
        ("compra", asentar_compra, "SELECT id FROM supplier_invoices WHERE company_id = :c AND fecha_emision BETWEEN :d AND :h AND COALESCE(estado, '') <> 'cancelada'"),
        ("cobro", asentar_cobro, "SELECT id FROM receivable_payments WHERE company_id = :c AND fecha BETWEEN :d AND :h AND COALESCE(anulado, false) = false"),
        ("pago_proveedor", asentar_pago_proveedor,
         """SELECT p.id FROM supplier_invoice_payments p JOIN supplier_invoices i ON i.id = p.invoice_id
            WHERE i.company_id = :c AND p.fecha_pago BETWEEN :d AND :h AND p.route_session_id IS NULL"""),
        ("deposito", asentar_deposito, "SELECT id FROM bank_deposits WHERE company_id = :c AND fecha BETWEEN :d AND :h"),
        ("cheque_rechazado", asentar_cheque_rechazado,
         f"""SELECT e.id FROM check_events e JOIN checks k ON k.id = e.check_id
             WHERE k.company_id = :c AND e.estado_nuevo = 'rechazado' AND {dia.format('e.created_at')} BETWEEN :d AND :h"""),
        ("cheque_al_dia", asentar_cheque_al_dia,
         f"""SELECT e.id FROM check_events e JOIN checks k ON k.id = e.check_id
             WHERE k.company_id = :c AND e.motivo LIKE '{TRANSFERIDO}%' AND {dia.format('e.created_at')} BETWEEN :d AND :h"""),
        ("cierre_caja", asentar_cierre_caja,
         """SELECT l.id FROM route_liquidations l JOIN route_sessions s ON s.id = l.route_session_id
            WHERE s.company_id = :c AND l.estado = 'autorizada' AND s.fecha BETWEEN :d AND :h"""),
    )


async def contabilizar_pendientes(db, company_id, desde: date, hasta: date) -> dict:
    """Reintenta todo documento propio del rango sin asiento (tambien los de pantallas que no asientan al grabar)
    y revierte lo anulado."""
    rango = {"c": company_id, "d": desde, "h": hasta}
    res: dict = {}
    for tipo, fn, sql in _fuentes(db):
        hechos = 0
        for (doc_id,) in await _filas(db, sql, **rango):
            if not es_migrado(doc_id) and not await existe(db, company_id, tipo, doc_id):
                hechos += bool(await fn(db, doc_id))
        res[tipo] = hechos

    anulados = 0
    for tipo, sql in (
        ("venta", "SELECT id FROM sales WHERE company_id = :c AND estado IN ('cancelado','anulado')"),
        ("cobro", "SELECT id FROM receivable_payments WHERE company_id = :c AND anulado = true"),
        ("compra", "SELECT id FROM supplier_invoices WHERE company_id = :c AND estado = 'cancelada'"),
    ):
        for (doc_id,) in await _filas(
            db, f"""SELECT x.id FROM ({sql}) x WHERE EXISTS (SELECT 1 FROM general_ledger_entries e
                    WHERE e.company_id = :c AND e.doc_tipo = :t AND e.doc_id = x.id)""", c=company_id, t=tipo):
            anulados += bool(await revertir(db, company_id, tipo, doc_id))
    res["anulaciones"] = anulados
    res["pendientes"] = len(await listar_pendientes(db, company_id))
    return res


async def listar_pendientes(db, company_id) -> list[dict]:
    rows = await _filas(db, """
        SELECT p.doc_tipo, p.doc_id, p.motivo,
               COALESCE(s.numero, d.numero, c.numero_factura, r.numero_recibo) AS numero, COALESCE(s.fecha, d.fecha_aprobacion, c.fecha_emision, r.fecha) AS fecha
        FROM accounting_pending p
        LEFT JOIN sales s ON s.id = p.doc_id AND p.doc_tipo IN ('venta', 'anulacion_venta')
        LEFT JOIN returns d ON d.id = p.doc_id AND p.doc_tipo IN ('devolucion', 'anulacion_devolucion')
        LEFT JOIN supplier_invoices c ON c.id = p.doc_id AND p.doc_tipo IN ('compra', 'anulacion_compra')
        LEFT JOIN receivable_payments r ON r.id = p.doc_id AND p.doc_tipo IN ('cobro', 'anulacion_cobro')
        WHERE p.company_id = :c ORDER BY p.doc_tipo, 4""", c=company_id)
    return [{"doc_tipo": r.doc_tipo, "doc_id": str(r.doc_id), "motivo": r.motivo, "numero": r.numero, "fecha": r.fecha} for r in rows]


ASENTADORES = {
    "venta": asentar_venta, "devolucion": asentar_devolucion, "compra": asentar_compra, "cobro": asentar_cobro,
    "pago_proveedor": asentar_pago_proveedor, "deposito": asentar_deposito, "cierre_caja": asentar_cierre_caja,
    "ajuste_inventario": asentar_ajuste_inventario,
    "cheque_al_dia": asentar_cheque_al_dia, "cheque_rechazado": asentar_cheque_rechazado,
}


async def reintentar_pendientes(db, company_id) -> dict:
    """Vuelve a intentar cada operación que no pudo asentar, sin importar su fecha (03-10)."""
    antes = await listar_pendientes(db, company_id)
    for p in antes:
        tipo = p["doc_tipo"].removeprefix("anulacion_")
        if tipo != p["doc_tipo"]:
            await revertir(db, company_id, tipo, uuid.UUID(p["doc_id"]))
        elif tipo in ASENTADORES:
            await ASENTADORES[tipo](db, uuid.UUID(p["doc_id"]))
    quedan = await listar_pendientes(db, company_id)
    return {"asentados": len(antes) - len(quedan), "pendientes": quedan}


# ── Regenerar y listas de control (09-14) ───────────────────────────────────

async def _lineas_de(db, company_id, doc_tipo, doc_id) -> list:
    return await _filas(
        db, """SELECT a.codigo_legacy, e.tipo, e.monto, e.concepto, e.fecha, e.numero_documento FROM general_ledger_entries e
               JOIN general_ledger_accounts a ON a.id = e.account_id
               WHERE e.company_id = :c AND e.doc_tipo = :t AND e.doc_id = :d ORDER BY e.doc_linea""", c=company_id, t=doc_tipo, d=doc_id)


async def regenerar(db, company_id, doc_tipo: str, doc_id, motivo: str) -> dict:
    """Vuelve a armar el asiento desde su documento. Si sale igual no toca nada; si cambió, el anterior queda en el
    libro con su reverso en la misma fecha, y entra el nuevo."""
    if doc_tipo not in ASENTADORES:
        raise ValueError("Ese asiento no sale de un documento: se corrige reversándolo")
    if es_migrado(doc_id):
        raise ValueError("Ese documento viene de Columbia: su asiento no se regenera")
    numero = await numero_a_mano(db, company_id, "R", hoy())  # toma el candado antes de leer
    viejas = await _lineas_de(db, company_id, doc_tipo, doc_id)
    if not viejas:
        raise ValueError("Ese documento no tiene asiento")
    if await existe(db, company_id, f"anulacion_{doc_tipo}", doc_id):
        raise ValueError("El documento está anulado y su asiento ya fue revertido")
    guardado = await db.begin_nested()
    try:
        reemplazo = uuid.uuid4()
        await _filas_sin_retorno(
            db, "UPDATE general_ledger_entries SET doc_tipo = :n, doc_id = :r WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d",
            n=f"reemplazado_{doc_tipo}", r=reemplazo, c=company_id, t=doc_tipo, d=doc_id)
        if doc_tipo == "devolucion":
            transito = await _codigo(db, company_id, "mercaderias_en_transito_ventas")
            await asentar_devolucion(db, doc_id, en_transito=any(r.codigo_legacy == transito for r in viejas))
        else:
            await ASENTADORES[doc_tipo](db, doc_id)
        nuevas = await _lineas_de(db, company_id, doc_tipo, doc_id)
        if not nuevas:
            p = await _fila(db, "SELECT motivo FROM accounting_pending WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d",
                            c=company_id, t=doc_tipo, d=doc_id)
            raise ValueError(p[0] if p else "El documento ya no genera asiento")
        def firma(ls):
            return sorted((r.codigo_legacy, r.tipo, int(r.monto), str(_fecha(r.fecha))) for r in ls)
        if firma(viejas) == firma(nuevas):
            await guardado.rollback()
            return {"cambio": False, "lineas": len(viejas)}
        await asentar(db, company_id, "reversal", reemplazo, viejas[0].fecha, f"Reemplazado: {motivo}",
                      [(r.codigo_legacy, "haber" if r.tipo == "debe" else "debe", r.monto) for r in viejas], numero)
        # la caja que ya rindió este documento se rehace con él
        cierre = await _fila(
            db, f"""SELECT l.id FROM route_liquidations l WHERE l.route_session_id = ({
                        'SELECT route_session_id FROM sales WHERE id = :d' if doc_tipo == 'venta' else
                        'SELECT COALESCE(r.route_session_id, s.route_session_id) FROM returns r LEFT JOIN sales s ON s.id = r.sale_id WHERE r.id = :d'})
                    AND EXISTS (SELECT 1 FROM general_ledger_entries e WHERE e.company_id = :c AND e.doc_tipo = 'cierre_caja' AND e.doc_id = l.id)""",
            c=company_id, d=doc_id) if doc_tipo in ("venta", "devolucion") else None
        if cierre:
            await regenerar(db, company_id, "cierre_caja", cierre[0], motivo)
        await guardado.commit()
    except Exception:
        if guardado.is_active:
            await guardado.rollback()
        raise
    return {"cambio": True, "lineas": len(nuevas), "reverso": numero}


async def _sigue_repetido(db, company_id, lineas) -> bool:
    """El contraasiento de un repetido suele tener otra fecha: si en todo el libro el documento quedó una sola vez, no es repetido."""
    for r in lineas:
        if not r.numero_documento or r.numero_documento == "0" or not r.codigo_legacy:
            continue
        neto = await _fila(
            db, """SELECT SUM(CASE WHEN LOWER(e.tipo) = LOWER(:t) THEN e.monto ELSE -e.monto END) FROM general_ledger_entries e
                   JOIN general_ledger_accounts a ON a.id = e.account_id WHERE e.company_id = :c AND e.numero_documento = :n AND a.codigo_legacy = :k""",
            c=company_id, t=r.tipo, n=r.numero_documento, k=r.codigo_legacy)
        if float(neto[0] or 0) / float(r.monto) > 1.5:
            return True
    return False


async def controles(db, company_id, desde: date, hasta: date) -> dict:
    """Lo que hay que mirar antes de cerrar un mes: comprobantes descuadrados, líneas sin cuenta, probables duplicados
    y documentos propios sin asiento."""
    p = {"c": company_id, "d": desde, "h": hasta}
    rows = await _filas(
        db, """SELECT e.id, e.grupo_comprobante, e.doc_tipo, e.doc_id, e.numero_documento, COALESCE(e.fecha_doc, e.fecha) AS fecha, e.concepto,
                      e.tipo, e.monto, a.codigo_legacy FROM general_ledger_entries e
               LEFT JOIN general_ledger_accounts a ON a.id = e.account_id
               WHERE e.company_id = :c AND e.monto <> 0 AND (
                 (e.grupo_comprobante IS NULL AND COALESCE(e.fecha_doc, e.fecha) BETWEEN :d AND :h) OR e.grupo_comprobante IN (
                    SELECT x.grupo_comprobante FROM general_ledger_entries x WHERE x.company_id = :c AND COALESCE(x.fecha_doc, x.fecha) BETWEEN :d AND :h))""", **p)
    grupos: dict = {}
    for r in rows:
        clave = str(r.grupo_comprobante) if r.grupo_comprobante is not None else f"{r.doc_tipo}:{r.doc_id}" if r.doc_id else str(r.id)
        grupos.setdefault(clave, []).append(r)

    def ficha(clave, ls, **extra):
        return {"clave": clave, "numero": str(ls[0].grupo_comprobante or ls[0].numero_documento or ""), "fecha": str(max(_fecha(r.fecha) for r in ls)),
                "concepto": ls[0].concepto, **extra}

    descuadrados, sin_cuenta, firmas = [], [], {}
    for clave, ls in grupos.items():
        dif = sum(int(r.monto) if "debe" in r.tipo.lower() else -int(r.monto) for r in ls)
        # lo copiado trae centavos redondeados: hasta 1 Gs por línea no es descuadre
        if abs(dif) > (len(ls) if ls[0].grupo_comprobante is not None else 0):
            descuadrados.append(ficha(clave, ls, diferencia=dif))
        sueltas = [r for r in ls if r.codigo_legacy is None]
        if sueltas:
            sin_cuenta.append(ficha(clave, sueltas, monto=sum(int(r.monto) for r in sueltas)))
        firmas.setdefault(tuple(sorted((r.codigo_legacy or "", r.tipo, int(r.monto), r.numero_documento or "", str(_fecha(r.fecha))) for r in ls)), []).append(clave)
    duplicados = []
    for k in firmas.values():
        if len(k) > 1 and await _sigue_repetido(db, company_id, grupos[k[0]]):
            duplicados.append(ficha(k[0], grupos[k[0]], repetido_en=k[1:], monto=sum(int(r.monto) for r in grupos[k[0]] if "debe" in r.tipo.lower())))
    sin_asiento = []
    for tipo, _fn, sql in _fuentes(db):
        for (doc_id,) in await _filas(db, sql, **p):
            if not es_migrado(doc_id) and not await existe(db, company_id, tipo, doc_id):
                if tipo == "cierre_caja" and await _fila(db, """SELECT 1 FROM route_liquidations l WHERE l.id = :i AND COALESCE(l.efectivo_declarado, 0) = 0
                        AND COALESCE(l.cheques_declarado, 0) = 0 AND COALESCE(l.efectivo_esperado, 0) = 0
                        AND NOT EXISTS (SELECT 1 FROM route_liquidation_items i WHERE i.liquidation_id = l.id)
                        AND NOT EXISTS (SELECT 1 FROM accounting_pending p WHERE p.doc_id = l.id)""", i=doc_id):
                    continue  # todo devuelto: no hubo nada que rendir
                sin_asiento.append({"doc_tipo": tipo, "doc_id": str(doc_id)})
    return {"comprobantes": len(grupos), "descuadrados": descuadrados, "sin_cuenta": sin_cuenta, "duplicados": duplicados, "sin_asiento": sin_asiento}


# ── Diario a Excel (09-17) ──────────────────────────────────────────────────

# ── Asientos a mano y libro diario en pantalla (09-01, 09-05) ────────────────
A_MANO = ("manual", "actividad_rendicion")  # los demas se corrigen anulando su documento


async def numero_a_mano(db, company_id, prefijo: str, fecha: date) -> str:
    """Correlativo del dia: M26122700001. El candado evita que dos personas saquen el mismo."""
    if db.bind.dialect.name == "postgresql":
        await _filas_sin_retorno(db, "SELECT pg_advisory_xact_lock(hashtext(:k))", k=f"asiento:{company_id}")
    base = f"{prefijo}{fecha:%y%m%d}"
    n = await _fila(db, "SELECT COUNT(DISTINCT doc_id) FROM general_ledger_entries WHERE company_id = :c AND origen_legacy = :o AND numero_documento LIKE :b",
                    c=company_id, o=ORIGEN, b=base + "%")
    return f"{base}{(n[0] or 0) + 1:05d}"


async def revertir_a_mano(db, company_id, numero: str, motivo: str) -> str:
    """Asiento inverso con fecha de hoy de uno cargado a mano. Devuelve su numero."""
    rows = await _filas(
        db, """SELECT a.codigo_legacy, e.tipo, e.monto, e.doc_tipo, e.doc_id FROM general_ledger_entries e
               JOIN general_ledger_accounts a ON a.id = e.account_id
               WHERE e.company_id = :c AND e.origen_legacy = :o AND e.numero_documento = :n ORDER BY e.doc_linea""",
        c=company_id, o=ORIGEN, n=numero)
    if not rows:
        raise ValueError(f"No se encontró el asiento '{numero}'")
    if rows[0].doc_tipo not in A_MANO:
        raise ValueError("Ese asiento lo generó un documento: se corrige anulando el documento, no el asiento")
    reverso = await numero_a_mano(db, company_id, "R", hoy())
    if not await asentar(db, company_id, "reversal", rows[0].doc_id, hoy(), f"Reverso de {numero}: {motivo}",
                         [(r.codigo_legacy, "haber" if r.tipo == "debe" else "debe", r.monto) for r in rows], reverso):
        raise ValueError(f"El asiento '{numero}' ya fue reversado")
    return reverso


_CLAVE = "COALESCE(CAST(e.grupo_comprobante AS VARCHAR), e.doc_tipo || ':' || CAST(e.doc_id AS VARCHAR), CAST(e.id AS VARCHAR))"


async def diario(db, company_id, desde: date, hasta: date, buscar: str = "", limite: int = 100, salto: int = 0) -> dict:
    """Un renglon por comprobante, del mas nuevo al mas viejo; `buscar` mira concepto, numero y cuenta."""
    filtro = "" if not buscar else f"""AND {_CLAVE} IN (SELECT {_CLAVE} FROM general_ledger_entries e
        LEFT JOIN general_ledger_accounts a ON a.id = e.account_id WHERE e.company_id = :c AND COALESCE(e.fecha_doc, e.fecha) BETWEEN :d AND :h
        AND (LOWER(e.concepto) LIKE :b OR e.numero_documento LIKE :b OR CAST(e.grupo_comprobante AS VARCHAR) LIKE :b OR a.codigo_legacy LIKE :b))"""
    p = {"c": company_id, "d": desde, "h": hasta, **({"b": f"%{buscar.strip().lower()}%"} if buscar else {})}
    base = f"""FROM general_ledger_entries e WHERE e.company_id = :c AND COALESCE(e.fecha_doc, e.fecha) BETWEEN :d AND :h {filtro}"""
    total = await _fila(db, f"SELECT COUNT(DISTINCT {_CLAVE}) {base}", **p)
    rows = await _filas(
        db, f"""SELECT {_CLAVE} AS clave, MAX(e.grupo_comprobante) AS grupo, MAX(e.numero_documento) AS numero, MAX(e.doc_tipo) AS doc_tipo,
                       MAX(COALESCE(e.fecha_doc, e.fecha)) AS fecha, MIN(e.concepto) AS concepto, COUNT(*) AS lineas,
                       SUM(CASE WHEN LOWER(e.tipo) LIKE '%debe%' THEN e.monto ELSE 0 END) AS debe,
                       SUM(CASE WHEN LOWER(e.tipo) LIKE '%debe%' THEN 0 ELSE e.monto END) AS haber
                {base} GROUP BY 1 ORDER BY fecha DESC, grupo DESC, numero DESC, clave LIMIT :l OFFSET :s""", **p, l=limite, s=salto)
    reversados = {str(r[0]) for r in await _filas(
        db, "SELECT DISTINCT doc_id FROM general_ledger_entries WHERE company_id = :c AND doc_tipo = 'reversal'", c=company_id)}
    return {"total": total[0], "items": [
        {"clave": r.clave, "numero": str(r.grupo or r.numero or ""), "documento": r.numero, "origen": r.doc_tipo or "columbia", "fecha": str(_fecha(r.fecha)),
         "concepto": r.concepto, "lineas": r.lineas, "total_debe": int(r.debe or 0), "total_haber": int(r.haber or 0),
         "se_puede_reversar": r.doc_tipo in A_MANO and r.clave.split(":")[-1] not in reversados,
         "reversado": r.doc_tipo in A_MANO and r.clave.split(":")[-1] in reversados} for r in rows]}


async def comprobante(db, company_id, clave: str) -> list[dict]:
    rows = await _filas(
        db, f"""SELECT a.codigo_legacy, COALESCE(p.nombre, NULLIF(a.subrubro, ''), a.sector) AS nombre, e.concepto, e.tipo, e.monto,
                       COALESCE(e.fecha_doc, e.fecha) AS fecha, e.numero_documento
                FROM general_ledger_entries e LEFT JOIN general_ledger_accounts a ON a.id = e.account_id
                LEFT JOIN account_plans p ON p.company_id = a.company_id AND p.codigo = a.codigo_legacy
                WHERE e.company_id = :c AND {'e.grupo_comprobante = :k' if clave.isdigit() else 'e.doc_tipo = :t AND e.doc_id = :k' if ':' in clave else 'e.id = :k'}
                ORDER BY e.doc_linea, e.created_at, e.tipo""",
        c=company_id, **({"k": int(clave)} if clave.isdigit() else {"t": clave.split(":")[0], "k": uuid.UUID(clave.split(":")[1])} if ":" in clave else {"k": uuid.UUID(clave)}))
    return [{"cuenta": r.codigo_legacy, "nombre": r.nombre, "concepto": r.concepto, "documento": r.numero_documento, "fecha": str(_fecha(r.fecha)),
             "debe": int(r.monto) if "debe" in r.tipo.lower() else 0, "haber": 0 if "debe" in r.tipo.lower() else int(r.monto)} for r in rows]


async def diario_xlsx(db, company_id, desde: date, hasta: date) -> bytes:
    from io import BytesIO

    from openpyxl import Workbook

    rows = await _filas(
        db, """SELECT COALESCE(e.fecha_doc, e.fecha) AS fecha, e.grupo_comprobante, e.numero_documento, a.codigo_legacy,
                      COALESCE(NULLIF(a.subrubro, ''), a.sector) AS cuenta, e.concepto, e.tipo, e.monto
               FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
               WHERE e.company_id = :c AND COALESCE(e.fecha_doc, e.fecha) BETWEEN :d AND :h
               ORDER BY 1, e.grupo_comprobante, e.created_at, e.doc_id, e.doc_linea, e.tipo""",
        c=company_id, d=desde, h=hasta)
    wb = Workbook()
    ws = wb.active
    ws.title = "Diario"
    ws.append(["Fecha", "Comprobante", "Documento", "Cuenta", "Nombre", "Concepto", "Debe", "Haber"])
    td = th = 0
    for r in rows:
        debe = int(gs(r.monto)) if "debe" in (r.tipo or "").lower() else 0
        haber = 0 if debe else int(gs(r.monto))
        td += debe
        th += haber
        textos = [str(v) if v is not None else "" for v in (r.numero_documento, r.codigo_legacy, r.cuenta, r.concepto)]
        # un concepto que empieza con "=" no debe abrirse como formula
        textos = ["'" + v if v.startswith(("=", "+", "-", "@")) else v for v in textos]
        ws.append([_fecha(r.fecha), r.grupo_comprobante, *textos, debe, haber])
    ws.append(["TOTAL", None, None, None, None, None, td, th])
    for col, ancho in zip("ABCDEFGH", (12, 13, 16, 10, 24, 60, 16, 16)):
        ws.column_dimensions[col].width = ancho
    for fila in ws.iter_rows(min_row=2):
        fila[0].number_format = "dd/mm/yyyy"
        fila[6].number_format = fila[7].number_format = "#,##0"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
