"""Padrón de RUC (09-23): dígito verificador y búsqueda del nombre legal al dar de alta clientes y proveedores."""
from __future__ import annotations

import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def digito_verificador(numero: str) -> int:
    """Módulo 11 de la DNIT; en los RUC viejos la letra vale por su código ASCII."""
    cifras = "".join(c if c.isdigit() else str(ord(c)) for c in numero.upper())
    suma = sum(int(c) * (2 + i % 10) for i, c in enumerate(reversed(cifras)))
    resto = suma % 11
    return 11 - resto if resto > 1 else 0


def candidatos(documento: str) -> list[str]:
    """El número sin dígito verificador. Escrito todo junto (800123456) puede traerlo pegado: se prueba después."""
    base, guion, _ = re.sub(r"[\s.]", "", documento or "").upper().partition("-")
    m = re.match(r"^\d+[A-Z]?$", base)
    if not m:
        return []
    if not guion and len(base) > 5 and base.isdigit() and str(digito_verificador(base[:-1])) == base[-1]:
        return [base, base[:-1]]
    return [base]


async def buscar(db: AsyncSession, documento: str) -> dict | None:
    """Primero clientes, después proveedores, después el padrón. None = documento mal escrito."""
    numeros = candidatos(documento)
    if not numeros:
        return None
    for n in numeros:
        p = {"n": n, "ruc": f"{n}-{digito_verificador(n)}", "prefijo": f"{n}-%"}
        for fuente, consulta in (
            ("Base Interna InteliMarket", """SELECT razon_social, nombre_fantasia, ruc, telefono, email FROM customers
                WHERE ruc = :ruc OR ruc = :n OR ci = :n OR ruc LIKE :prefijo LIMIT 1"""),
            ("Padrón Proveedores", """SELECT razon_social, NULL AS nombre_fantasia, ruc, telefono, email FROM suppliers
                WHERE ruc = :ruc OR ruc = :n OR ruc LIKE :prefijo LIMIT 1"""),
            ("Padrón RUC", """SELECT nombre AS razon_social, NULL AS nombre_fantasia, ruc || '-' || dv AS ruc, NULL AS telefono, NULL AS email
                FROM ruc_padron WHERE ruc = :n"""),
        ):
            usados = {k: v for k, v in p.items() if f":{k}" in consulta}
            f = (await db.execute(text(consulta), usados)).fetchone()
            if f:
                ruc = f.ruc or p["ruc"]
                return {"ruc": ruc, "ci": n, "dv": ruc.partition("-")[2] or str(digito_verificador(n)),
                        "nombre": f.nombre_fantasia or f.razon_social, "razon_social": f.razon_social or f.nombre_fantasia,
                        "telefono": f.telefono or "", "email": f.email or "", "encontrado_en_db": True, "fuente": fuente}
    n = numeros[-1]
    dv = digito_verificador(n)
    return {"ruc": f"{n}-{dv}", "ci": n, "dv": str(dv), "nombre": "", "razon_social": "", "encontrado_en_db": False, "fuente": "Cálculo Módulo 11 SET"}
