"""09-14: rehace el asiento de documentos propios reales de la copia y lo compara línea por línea. No confirma nada (rollback).

Uso, desde ensayo_pg/repo_ui:  python ../regenerar.py pantallas
"""
import asyncio
import collections
import datetime
import logging
import os
import sys

logging.disable(logging.INFO)
os.environ.update(JWT_SECRET_KEY="x" * 40, APP_SECRET_KEY="y" * 40, APP_ENV="development")
sys.path.insert(0, ".")
import api.src.main  # noqa: E402,F401
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine  # noqa: E402

from api.src.integrated_finance import conciliacion, libro  # noqa: E402

C = "00000000-0000-0000-0000-000000000010"


async def main(base):
    motor = create_async_engine(f"postgresql+asyncpg://intelimarket@127.0.0.1:5455/{base}", connect_args={"server_settings": {"timezone": "America/Asuncion"}})
    async with AsyncSession(motor) as db:
        propios = (await db.execute(text("SELECT DISTINCT doc_tipo, doc_id FROM general_ledger_entries WHERE company_id = :c AND doc_id IS NOT NULL"), {"c": C})).fetchall()
        res, ejemplos = collections.Counter(), []
        for tipo, doc in propios:
            if tipo not in libro.ASENTADORES:
                continue
            antes = [tuple(r) for r in await libro._lineas_de(db, C, tipo, doc)]
            # se borra de verdad y se vuelve a crear desde el documento
            async with db.begin_nested() as sp:
                await db.execute(text("DELETE FROM general_ledger_entries WHERE company_id = :c AND doc_tipo = :t AND doc_id = :d"), {"c": C, "t": tipo, "d": doc})
                extra = {"en_transito": any(a[0] == "1127" for a in antes)} if tipo == "devolucion" else {}
                await libro.ASENTADORES[tipo](db, doc, **extra)
                despues = [tuple(r) for r in await libro._lineas_de(db, C, tipo, doc)]
                await sp.rollback()
            igual = antes == despues
            res[tipo, "igual" if igual else "distinto"] += 1
            if not igual and len(ejemplos) < 6:
                ejemplos.append((tipo, str(doc), [x for x in antes if x not in despues], [x for x in despues if x not in antes]))
        print(dict(res))
        for e in ejemplos:  # noqa: B007
            print(*e, sep="\n   ")
        r = await libro.controles(db, C, datetime.date(2026, 12, 1), datetime.date(2026, 12, 31))
        print({k: len(v) if isinstance(v, list) else v for k, v in r.items()}, r["sin_asiento"][:3])
        # 09-20: lo propio no puede mover la diferencia contra los documentos (base_ensayo es el punto de partida)
        async with AsyncSession(create_async_engine("postgresql+asyncpg://intelimarket@127.0.0.1:5455/base_ensayo")) as b:
            for x, y in zip((await conciliacion.conciliar(db, C, conciliacion.hoy()))["items"], (await conciliacion.conciliar(b, C, conciliacion.hoy()))["items"]):
                print("conciliacion", x["cuenta"], "contable", x["saldo_contable"] - y["saldo_contable"], "documentos", x["saldo_auxiliar"] - y["saldo_auxiliar"],
                      "IGUAL" if x["diferencia"] == y["diferencia"] else f"DISTINTO {x['diferencia'] - y['diferencia']}")
        await db.rollback()

asyncio.run(main(sys.argv[1]))
