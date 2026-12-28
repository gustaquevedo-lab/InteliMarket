"""Ruta del día (01-21): la lista que le llega a cada vendedor, cada día, contra la consulta con la que Palmadm arma CLIENTE.TXT.
En el servidor, contra la copia:  cd repo_ui && python scripts/ensayo_distribuidora/ruta_del_dia.py legacy.tsv
legacy.tsv: IDCLIENTE<tab>IDFUNCIONARIO<tab>DDIAS (clientes activos, sin agrupar)."""
import asyncio, collections, datetime, os, sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.inteliforce import service
from api.src.sales_targets.models import SalesRep

DIAS = ["DOM", "LUN", "MAR", "MIE", "JUE", "VIE", "SAB"]


async def main():
    legacy = collections.defaultdict(set)
    for l in open(sys.argv[1], encoding="latin-1").read().splitlines()[1:]:
        cli, func, dias = l.split("\t")
        for d in dias.upper().split("/"):
            legacy[func.strip(), d.strip()[:3]].add(cli.strip())
    eng = create_async_engine(os.environ["BASE"]); r = collections.Counter(); vistos = set()
    async with AsyncSession(eng) as db:
        for rep in (await db.execute(select(SalesRep).where(SalesRep.funcionario_codigo.isnot(None)))).scalars().all():
            for n, d in enumerate(DIAS):
                filas = await service._clientes_de_rutas(db, rep, datetime.date.today(), n)
                aca, alla = {f["codigo_interno"] for f in filas}, legacy.get((rep.funcionario_codigo, d), set())
                if not aca and not alla: continue
                vistos.add((rep.funcionario_codigo, d)); r["listas"] += 1; r["visitas"] += len(alla); r["listas iguales"] += aca == alla
                if aca != alla:
                    print("DIFER", rep.funcionario_codigo, rep.nombre, d, "legacy", len(alla), "aca", len(aca), "faltan", sorted(alla - aca)[:8], "sobran", sorted(aca - alla)[:8])
    for k in sorted(set(legacy) - vistos): print("sin vendedor aca:", k, len(legacy[k]))
    print(dict(r))

asyncio.run(main())
