"""02-20: cheques a plazo por cobrador y deuda con cada proveedor, contra las consultas de Deudas.exe.
En el servidor, desde repo_ui: PYTHONPATH=. BASE=... python deudas.py plazo.tsv proveedores.tsv control.tsv
plazo: IDCOBRADOR, cantidad, saldo | proveedores: CODIGO, saldo | control: cuenta, contable, documentos"""
import asyncio, collections, os, sys

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from api.src.accounts_receivable import cartera
from api.src.integrated_finance import conciliacion

C = "00000000-0000-0000-0000-000000000010"
leer = lambda f: [l.split("\t") for l in open(f, encoding="latin-1").read().splitlines()[1:]]


async def main():
    async with AsyncSession(create_async_engine(os.environ["BASE"])) as db:
        docs = [d for d in await cartera._documentos(db, C, "cobrador", True) if d["tipo"] == "plazo"]
        cod = {k: v["codigo"] for k, v in (await cartera._nombres(db, C, {d["grupo"] for d in docs if d["grupo"]}, "cobrador")).items()}
        aca = collections.defaultdict(lambda: [0, 0])
        for d in docs:
            g = aca[cod.get(d["grupo"]) or "0"]; g[0] += 1; g[1] += int(d["saldo"])
        alla = {c: [int(n), round(float(s))] for c, n, s in leer(sys.argv[1])}
        for k in sorted(set(aca) | set(alla)):
            if aca.get(k) != alla.get(k): print("DIFER cobrador", k, "columbia", alla.get(k), "aca", aca.get(k))
        print("cheques a plazo: cobradores", len(alla), "columbia", sum(v[0] for v in alla.values()), sum(v[1] for v in alla.values()), "aca", len(docs), sum(int(d["saldo"]) for d in docs))
        r = await conciliacion.conciliar(db, C, conciliacion.hoy())
        for f in r["items"]: print(f["cuenta"], f["descripcion"], f["saldo_contable"], f["saldo_auxiliar"])
        alla = {c: (round(float(a)), round(float(b))) for c, a, b in leer(sys.argv[2])}
        aca = {f["cuenta"]: (f["saldo_contable"], f["saldo_auxiliar"]) for f in r["proveedores"]}
        mal = [k for k in set(aca) | set(alla) if any(abs(x - y) > 1 for x, y in zip(aca.get(k, (0, 0)), alla.get(k, (0, 0))))]
        for k in sorted(mal): print("DIFER proveedor", k, "columbia", alla.get(k), "aca", aca.get(k))
        print("proveedores: cuentas", len(alla), "iguales", len(set(aca) | set(alla)) - len(mal))

asyncio.run(main())
