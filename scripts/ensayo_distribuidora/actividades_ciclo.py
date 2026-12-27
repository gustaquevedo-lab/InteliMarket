"""08-15: en una base desechable carga un ciclo por el alta y copia el anterior, y compara con lo que Gonzalito cargo en el legacy.   actividades_ciclo.sh 202612 202701"""
import asyncio, os, sys
import pymysql
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from api.src.actividades import abm
CID, ORI, DES = "00000000-0000-0000-0000-000000000010", *sys.argv[1:3]
CAMPOS = ("supplier_id", "nombre", "ciclo", "vigente_desde", "vigente_hasta", "tipo", "alcance", "alcance_ids", "presupuesto", "valoriza_bonificacion", "participacion", "attrib", "referencia_proveedor", "cuenta_contable", "activa")
mal = 0


def ver(que, ok, det=""):
    global mal
    mal += not ok; print("OK   " if ok else "DIFER", que, det)


async def main():
    async with async_sessionmaker(create_async_engine(os.environ["DATABASE_URL"]))() as db:
        q = lambda sql, **p: db.execute(text(sql), dict(c=CID, o=ORI, d=DES) | p)

        async def foto(ciclo):
            r = {x["id"]: dict(x) for x in (await q("SELECT * FROM actividades WHERE company_id=:c AND ciclo=:x", x=ciclo)).mappings()}
            for a in r.values(): a["tramos"], a["alcance_ids"] = [], sorted(a["alcance_ids"])
            for t in (await q("SELECT t.* FROM actividad_tramos t JOIN actividades a ON a.id=t.actividad_id WHERE a.company_id=:c AND a.ciclo=:x", x=ciclo)).mappings(): r[t["actividad_id"]]["tramos"].append(tuple(t[k] for k in abm.TramoIn.model_fields))
            for a in r.values(): a["tramos"].sort(key=repr)
            return {(a["supplier_id"], a["nombre"]): a for a in r.values()}
        async def borrar(): await q("DELETE FROM actividad_tramos WHERE actividad_id IN (SELECT id FROM actividades WHERE company_id=:c AND ciclo=:d)"); await q("DELETE FROM actividades WHERE company_id=:c AND ciclo=:d")
        # la plantilla puede ser anterior a estas columnas: se toman del legacy
        my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()
        c.execute("SELECT ID, REFUNILEVER, PARTICIPACION, ATTRIB FROM actividad WHERE CICLO IN (%s,%s)", (ORI, DES))
        for i, ref, par, att in c.fetchall(): await q("UPDATE actividades SET referencia_proveedor=:r, participacion=:p, attrib=:a WHERE company_id=:c AND legacy_id=:i", i=i, r=(ref or "").strip() or None, p=100 if par is None else par, a=att or 0)
        leg, ori = await foto(DES), await foto(ORI); iguales = lambda a, b, k: sum(a[x][k] == b[x][k] for x in set(a) & set(b)); await borrar()
        # 1. alta de todo el ciclo
        for a in leg.values():
            try: await abm.crear(db, CID, abm.ActividadIn(**{k: a[k] for k in CAMPOS}, tramos=[dict(zip(abm.TramoIn.model_fields, t)) for t in a["tramos"]]))
            except ValueError as e: ver(f"alta {a['nombre']}", False, str(e)[:300])
        nue = await foto(DES); ver("referencias cargadas para comparar", sum(bool(a["referencia_proveedor"]) for a in leg.values()) > len(leg) * .9); ver("alta del ciclo", set(nue) == set(leg), f"{len(nue)} de {len(leg)}")
        for k in (*CAMPOS, "tramos"): ver(f"  alta: {k}", iguales(nue, leg, k) == len(leg), f"{iguales(nue, leg, k)} de {len(leg)}")
        una = next(iter(nue.values()))
        await abm.editar(db, CID, una["id"], abm.ActividadEdit(presupuesto=12345, tramos=[dict(zip(abm.TramoIn.model_fields, t)) for t in una["tramos"]] * 2)); e = (await foto(DES))[una["supplier_id"], una["nombre"]]
        ver("edicion con tramos nuevos", e["presupuesto"] == 12345 and len(e["tramos"]) == 2 * len(una["tramos"]) and e["alcance_ids"] == una["alcance_ids"])
        vieja = (await q("SELECT id FROM actividades WHERE company_id=:c AND ciclo<:o LIMIT 1")).scalar()
        otra = next(a for a in nue.values() if a["referencia_proveedor"] and a["id"] != una["id"])
        for que, f in (("no edita un ciclo pasado", abm.editar(db, CID, vieja, abm.ActividadEdit(nombre="X"))), ("no repite la referencia", abm.editar(db, CID, una["id"], abm.ActividadEdit(referencia_proveedor=otra["referencia_proveedor"])))):
            try: await f; ver(que, False)
            except ValueError as x: ver(que, True, "| " + str(x))
        # 2. copia del ciclo anterior, dos veces
        await borrar(); orden = abm.CopiarCiclo(ciclo_origen=ORI, ciclo_destino=DES); r = await abm.copiar_ciclo(db, CID, orden); cop = await foto(DES); act = {k for k, a in ori.items() if a["activa"]}
        ver("copia de las activas", set(cop) == act, f"{r['copied']} de {len(act)}; sin referencia {r['sin_referencia']}; inactivos sin existencia {len(r['inactivos_sin_stock'])}")
        n = len(set(cop) & set(leg)); print(f"      en {DES} el legacy tiene {len(leg)}; {n} vienen de {ORI} y {len(set(leg) - set(ori))} son nuevas")
        for k in (*CAMPOS, "tramos"): print(f"      copia frente al legacy: {k} {iguales(cop, leg, k)} de {n}", [(x[1], str(cop[x][k])[:60], str(leg[x][k])[:60]) for x in set(cop) & set(leg) if cop[x][k] != leg[x][k]][:3] if k != "alcance_ids" else "")
        r = await abm.copiar_ciclo(db, CID, orden); ver("segunda copia no duplica", r["copied"] == 0 and len(await foto(DES)) == len(act) and (await q("SELECT count(*) FROM actividades WHERE company_id=:c AND ciclo=:d")).scalar() == len(act), f"{len(r['omitidas'])} ya estaban")
        await db.rollback()
    print("CON DIFERENCIAS" if mal else "COMPLETO")
asyncio.run(main())
