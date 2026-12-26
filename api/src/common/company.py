"""Datos de la empresa para todo lo que se imprime, exporta o envia a terceros.

Regla: si falta un dato queda "" y la linea se omite; nunca se usa el de otra empresa.
"""
from __future__ import annotations

import io
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import text

_REPO_DIR = str(Path(__file__).resolve().parents[3])  # main.py sirve /uploads desde la raiz del repo
_SRC_DIR = os.path.dirname(os.path.dirname(__file__))

_CAMPOS = ("razon_social", "nombre_fantasia", "ruc", "direccion", "ciudad", "departamento",
           "telefono", "email", "logo_url")


def _fecha(v) -> str:
    return v.strftime("%d/%m/%Y") if v else ""


async def datos_empresa(db, company_id=None, tenant_id=None) -> dict:
    """Lee la empresa (por company_id o, si no hay, por tenant_id) y su timbrado vigente."""
    row = None
    cid = company_id or tenant_id
    if cid:
        col = "id" if company_id else "tenant_id"
        row = (await db.execute(text(
            f"SELECT id, {', '.join(_CAMPOS)}, timbrado_numero, timbrado_vigencia_desde, "
            f"timbrado_vigencia_hasta, config FROM companies WHERE {col} = :cid LIMIT 1"
        ), {"cid": str(cid)})).first()
    datos = {k: str(getattr(row, k, None) or "").strip() for k in _CAMPOS}
    config = getattr(row, "config", None)
    config = config if isinstance(config, dict) else {}
    datos["eslogan"] = str(config.get("eslogan") or "")
    datos["web"] = str(config.get("web") or "")
    datos["nombre"] = datos["nombre_fantasia"] or datos["razon_social"]
    datos["timbrado"] = datos["timbrado_desde"] = datos["timbrado_hasta"] = ""
    if row:
        hoy = datetime.now(ZoneInfo("America/Asuncion")).date()
        t = (await db.execute(text(
            "SELECT numero, fecha_inicio, fecha_fin FROM sifen_timbrados "
            "WHERE company_id = :cid AND activo AND :hoy BETWEEN fecha_inicio AND fecha_fin "
            "ORDER BY (tipo_comprobante = 'factura') DESC NULLS LAST, fecha_fin DESC LIMIT 1"
        ), {"cid": str(row.id), "hoy": hoy})).first()
        numero, desde, hasta = (t.numero, t.fecha_inicio, t.fecha_fin) if t else (
            row.timbrado_numero, row.timbrado_vigencia_desde, row.timbrado_vigencia_hasta)
        datos["timbrado"] = str(numero or "")
        datos["timbrado_desde"], datos["timbrado_hasta"] = _fecha(desde), _fecha(hasta)
    return datos


def unir(*partes, sep: str = " · ") -> str:
    """Une solo las partes con contenido."""
    return sep.join(str(p) for p in partes if p)


def rotulo(etiqueta: str, valor) -> str:
    """'RUC: x', o "" si no hay x."""
    return f"{etiqueta}{valor}" if valor else ""


def con_empresa(obj, empresa: dict):
    """Reemplaza {empresa}, {razon_social_empresa}, {ruc_empresa} y {web_empresa} en textos, listas y dicts."""
    if isinstance(obj, str):
        for marca, clave in (("{empresa}", "nombre"), ("{razon_social_empresa}", "razon_social"),
                             ("{ruc_empresa}", "ruc"), ("{web_empresa}", "web")):
            obj = obj.replace(marca, empresa.get(clave) or "")
        return obj
    if isinstance(obj, list):
        return [con_empresa(x, empresa) for x in obj]
    if isinstance(obj, dict):
        return {k: con_empresa(v, empresa) for k, v in obj.items()}
    return obj


def ruta_logo(empresa: dict):
    """Logo propio de la empresa: archivo subido, o el de assets nombrado con su RUC. None si no tiene."""
    url = (empresa.get("logo_url") or "").split("?")[0]
    ruc = (empresa.get("ruc") or "").split("-")[0].strip()
    candidatos = []
    if url.startswith("/uploads/"):
        candidatos.append(os.path.join(_REPO_DIR, url.lstrip("/")))
    if ruc.isdigit():
        candidatos.append(os.path.join(_SRC_DIR, "assets", f"logo_{ruc}.png"))
    return next((p for p in candidatos if os.path.exists(p)), None)


def logo_origen(empresa: dict, timeout: float = 2):
    """Ruta o bytes del logo de la empresa, para reportlab / PIL. None si no hay."""
    ruta = ruta_logo(empresa)
    if ruta:
        return ruta
    url = empresa.get("logo_url") or ""
    if url.startswith("http"):
        import requests
        try:
            resp = requests.get(url, timeout=timeout)
            if resp.ok and resp.content:
                return io.BytesIO(resp.content)
        except Exception:
            pass
    return None


async def empresa_de(db, entity_id) -> dict:
    """Como datos_empresa, para los modulos (WhatsApp) que reciben tanto company_id como tenant_id."""
    datos = await datos_empresa(db, entity_id)
    return datos if datos["razon_social"] else await datos_empresa(db, tenant_id=entity_id)
