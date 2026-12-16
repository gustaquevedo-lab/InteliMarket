#!/usr/bin/env python3
"""Genera los Libros de Ventas RG 90 (Excel + ZIP Marangatú) para Agosto, Setiembre,
Octubre y Noviembre 2026 usando COALESCE(v.numero_factura, v.numero) desde PostgreSQL,
con exclusión BR/Andres Miranda (Consumidor Final) y fuera de rango (1..40000).
"""

import asyncio
import os
import sys
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from api.src.reports import export_service, service

COMPANY_ID = "00000000-0000-0000-0000-000000000010"
OUT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Datos", "RG90_2026_DEPURADO"))

MONTHS = [
    ("082026", "AGOSTO_2026", date(2026, 8, 1), date(2026, 8, 31)),
    ("092026", "SETIEMBRE_2026", date(2026, 9, 1), date(2026, 9, 30)),
    ("102026", "OCTUBRE_2026", date(2026, 10, 1), date(2026, 10, 31)),
    ("112026", "NOVIEMBRE_2026", date(2026, 11, 1), date(2026, 11, 30)),
]


async def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    db_url = os.getenv(
        "PG_TUNNEL_URL",
        "postgresql+asyncpg://intelimarket:password@127.0.0.1:15432/intelimarket",
    )
    engine = create_async_engine(db_url, echo=False)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as db:
        for mmaaaa, label, d_desde, d_hasta in MONTHS:
            data = await service.get_fiscal_rg90_ventas(
                db,
                COMPANY_ID,
                fecha_desde=d_desde,
                fecha_hasta=d_hasta,
                punto_emision=None,
                exclude_affected_br=True,
                exclude_out_of_range=True,
            )

            xlsx_bytes = export_service.export_fiscal_rg90_ventas_xlsx(data)
            xlsx_path = os.path.join(OUT_DIR, f"LIBRO_VENTAS_RG90_{label}_DEPURADO.xlsx")
            with open(xlsx_path, "wb") as f:
                f.write(xlsx_bytes)

            zip_bytes, _ = export_service.export_fiscal_rg90_ventas_zip(data)
            zip_path = os.path.join(OUT_DIR, f"80150377_REG_{mmaaaa}_MARANGATU_DEPURADO.zip")
            with open(zip_path, "wb") as f:
                f.write(zip_bytes)

            t = data["totales"]
            print(
                f"[{label}] regs={len(data['registros']):,} | "
                f"total={t['total_general']:,.0f} | "
                f"g10={t['total_gravada_10']:,.0f} | iva10={t['total_iva_10']:,.0f} | "
                f"g5={t['total_gravada_5']:,.0f} | iva5={t['total_iva_5']:,.0f} | "
                f"exenta={t['total_exenta']:,.0f}"
            )

    await engine.dispose()
    print(f"Archivos generados en: {OUT_DIR}")


if __name__ == "__main__":
    asyncio.run(main())
