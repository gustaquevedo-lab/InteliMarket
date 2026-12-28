"""Servicio de Rendición de Actividades al Proveedor:
- Vista previa de liquidación
- Cierre formal con asiento contable de partida doble
- Exportación a Excel profesional (Resumen + Detalle)
"""

from calendar import monthrange
from datetime import date, datetime, timezone
from decimal import Decimal
import io
import uuid
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy import select, func, literal_column, text
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException

from api.src.common.money import gs
from api.src.actividades.models import Actividad, ActividadAplicacion, ActividadRendicion
from api.src.sales.models import Sale, SaleItem
from api.src.products.models import Product
from api.src.purchases.models import Supplier
from api.src.customers.models import Customer
from api.src.integrated_finance.models import AccountPlan, AccountingPeriod
from api.src.integrated_finance.schemas import AccountingEntryCreate
from api.src.integrated_finance import libro
from api.src.integrated_finance.service import post_accounting_entry, _resolve_period_for_manual


# Contracuenta «Desc. y Bonif.» de cada cuenta «Desc. a Recuperar» en el plan de Casa Gonzalito. 1151, 11512, 11517 y
# 11519 son las que contabilidad asienta todos los meses; las demás se emparejan por el nombre del proveedor.
CONTRACUENTA = {
    "1151": "3131", "1152": "3132", "1153": "3133", "1154": "3134", "1155": "3135", "1156": "3136", "1157": "3137",
    "1158": "3138", "1159": "3139", "11510": "31310", "11511": "31311", "11512": "31312", "11514": "31313",
    "11515": "31314", "11517": "31315", "11518": "31316", "11519": "31320", "11520": "31317", "11521": "31318",
    "11522": "31319", "11523": "31321",
}
CUENTAS_VENTA = ("31111", "4110", "4.1.01", "311")


def recupero_por_cuenta(acts, valores: dict) -> list[dict]:
    """Lo descontado y lo que paga el proveedor (PARTICIPACION de cada actividad), sumado por cuenta contable (08-18).

    Es una propuesta: en el legacy el importe del mes lo escribe contabilidad según lo que liquida el proveedor."""
    cuentas: dict[str, dict] = {}
    for a in acts:
        valor = Decimal(str(valores.get(a.id) or 0))
        if valor <= 0:
            continue
        c = cuentas.setdefault((a.cuenta_contable or "").strip(), {"descontado": Decimal(0), "sugerido": Decimal(0)})
        pct = Decimal(100) if a.participacion is None else Decimal(str(a.participacion))
        c["descontado"] += valor
        c["sugerido"] += gs(valor * pct / 100)
    return [{"cuenta": k, **v} for k, v in sorted(cuentas.items())]


async def _cuentas_contables(db: AsyncSession, company_id, codigos: list[str]) -> dict[str, tuple]:
    """Por cada cuenta a recuperar, (cuenta del debe, cuenta del haber); None la que no exista en el plan."""
    contras = {CONTRACUENTA.get(c) for c in codigos} - {None}
    res = await db.execute(select(AccountPlan).where(
        AccountPlan.company_id == company_id, AccountPlan.codigo.in_([*codigos, *contras, *CUENTAS_VENTA])))
    plan = {p.codigo: p for p in res.scalars().all()}
    venta = next((plan[c] for c in CUENTAS_VENTA if c in plan), None)
    return {c: (plan.get(c), plan.get(CONTRACUENTA.get(c)) or venta) for c in codigos}


async def notas_por_acuerdo(db: AsyncSession, company_id, supplier_id, ciclo: str, rendicion_id=None) -> list[dict]:
    """Notas de crédito del mes por acuerdos con clientes: el proveedor también las devuelve (08-18).

    Cuenta solo las líneas de productos de ese proveedor. `repetida`: ya hubo una por el mismo importe en los tres meses anteriores.
    Sin `rendicion_id` da las que todavía no se reclamaron; con él, las que entraron en esa rendición."""
    desde = date(int(ciclo[:4]), int(ciclo[4:6]), 1)
    hasta = date(desde.year + desde.month // 12, desde.month % 12 + 1, 1)
    rows = (await db.execute(text(f"""
        SELECT n.id::text AS id, n.numero, (n.fecha AT TIME ZONE 'America/Asuncion')::date AS fecha, c.razon_social AS cliente, d.valor,
               EXISTS (SELECT 1 FROM credit_notes o WHERE o.company_id = n.company_id AND o.monto = n.monto AND o.id <> n.id
                       AND o.concepto ILIKE 'acuerdo%' AND o.fecha < n.fecha AND o.fecha >= n.fecha - interval '3 months') AS repetida
        FROM credit_notes n
        JOIN sales s ON s.company_id = n.company_id AND s.numero = 'NC' || n.numero AND s.tipo_comprobante = 'notacredito'
        JOIN LATERAL (SELECT ABS(SUM(i.total)) AS valor FROM sale_items i JOIN products p ON p.id = i.product_id
                      WHERE i.sale_id = s.id AND p.supplier_id = :s) d ON d.valor > 0
        LEFT JOIN customers c ON c.id = n.customer_id
        WHERE n.company_id = :c AND n.concepto ILIKE 'acuerdo%' AND n.actividad_rendicion_id {'= :r' if rendicion_id else 'IS NULL'}
          AND n.fecha >= CAST(:d AS date)::timestamp AT TIME ZONE 'America/Asuncion' AND n.fecha < CAST(:h AS date)::timestamp AT TIME ZONE 'America/Asuncion'
        ORDER BY d.valor DESC"""), {"c": str(company_id), "s": str(supplier_id), "d": desde, "h": hasta, **({"r": str(rendicion_id)} if rendicion_id else {})})).fetchall()
    return [{**r._mapping, "valor": int(gs(r.valor)), "fecha": r.fecha.isoformat()} for r in rows]


async def incentivo_del_mes(db: AsyncSession, company_id, supplier_id, ciclo: str) -> dict | None:
    """Incentivo por objetivos del proveedor: % ganado por las compras sin IVA del mes. None si no tiene objetivos cargados ese mes.

    En el legacy contabilidad lo escribe en el mismo comprobante que el retorno («Incentivo Paresa-mes», 1151 contra 3131)."""
    if not await libro.libro_activo(db, company_id):
        return None
    from api.src.supplier_kpis import service as kpis
    mes = date(int(ciclo[:4]), int(ciclo[4:6]), 1)
    periodo = (await db.execute(text("""
        SELECT p.id FROM supplier_kpi_periods p JOIN suppliers s ON s.id = p.supplier_id
        WHERE p.company_id = :c AND p.periodo = :m AND s.ruc = (SELECT ruc FROM suppliers WHERE id = :s)
        ORDER BY (p.estado = 'borrador'), p.updated_at DESC LIMIT 1"""), {"c": str(company_id), "m": mes, "s": str(supplier_id)})).scalar()
    if not periodo:
        return None
    ganado = sum(kpis.rebate_por_tramos(await kpis.list_indicators(db, periodo)).values(), Decimal(0))
    compras = await kpis.get_compras_sin_iva(db, company_id, supplier_id, mes)
    return {"pct": float(ganado), "compras": int(gs(compras)), "monto": int(gs(compras * ganado / 100))}


async def saldos_de_cuentas(db: AsyncSession, company_id, cuentas: list[str]) -> dict[str, int]:
    """Lo que falta recuperar en cada cuenta según el libro vivo (el archivado es otro libro: no se suman)."""
    return {k: int(v) for k, v in (await db.execute(text("""
        SELECT a.codigo_legacy, SUM(CASE WHEN e.tipo = 'debe' THEN e.monto ELSE -e.monto END)
        FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :c AND a.codigo_legacy = ANY(:q) AND e.origen_legacy IS DISTINCT FROM 'assientohist'
        GROUP BY 1"""), {"c": str(company_id), "q": cuentas})).fetchall()}


def repartir_saldo(reclamos: list[tuple], saldos: dict[str, int]) -> dict:
    """reclamos: [(rendición, cuenta, monto)] de la más vieja a la más nueva. Lo que el proveedor devuelve salda primero lo más viejo:
    lo que queda en la cuenta es de las últimas. Devuelve lo pendiente de cada rendición."""
    resto, pendiente = {k: max(0, int(v)) for k, v in saldos.items()}, {}
    for rid, cuenta, monto in reversed(reclamos):
        falta = min(int(monto), resto.get(cuenta, 0))
        resto[cuenta] = resto.get(cuenta, 0) - falta
        pendiente[rid] = pendiente.get(rid, 0) + falta
    return pendiente


async def pendiente_por_rendicion(db: AsyncSession, company_id) -> dict | None:
    """Lo que falta cobrar de cada rendición. None si la empresa no lleva el libro único (ahí se anota a mano).

    El proveedor paga con la bonificación de sus facturas de compra, que acredita la cuenta a recuperar (07-14)."""
    if not await libro.libro_activo(db, company_id):
        return None
    reclamos = [(str(r[0]), r[1], int(r[2])) for r in (await db.execute(text("""
        SELECT e.doc_id, a.codigo_legacy, SUM(e.monto) FROM general_ledger_entries e JOIN general_ledger_accounts a ON a.id = e.account_id
        WHERE e.company_id = :c AND e.doc_tipo = 'actividad_rendicion' AND e.tipo = 'debe'
        GROUP BY 1, 2 ORDER BY MIN(e.fecha), 1"""), {"c": str(company_id)})).fetchall()]
    return repartir_saldo(reclamos, await saldos_de_cuentas(db, company_id, list({r[1] for r in reclamos}))) if reclamos else {}


async def obtener_previa_rendicion(
    db: AsyncSession,
    company_id: uuid.UUID | str,
    supplier_id: uuid.UUID | str,
    ciclo: str,
) -> dict:
    cid = uuid.UUID(str(company_id))
    sid = uuid.UUID(str(supplier_id))

    # Verificar si ya existe rendición cerrada o conciliada
    existing_stmt = select(ActividadRendicion).where(
        ActividadRendicion.company_id == cid,
        ActividadRendicion.supplier_id == sid,
        ActividadRendicion.ciclo == ciclo,
        ActividadRendicion.estado.in_(["cerrada", "conciliada"])
    )
    existing_res = await db.execute(existing_stmt)
    existing_rendicion = existing_res.scalar_one_or_none()

    # Obtener actividades del proveedor en el ciclo
    acts_stmt = select(Actividad).where(
        Actividad.company_id == cid,
        Actividad.supplier_id == sid,
        Actividad.ciclo == ciclo,
    ).order_by(Actividad.nombre)
    acts_res = await db.execute(acts_stmt)
    acts = acts_res.scalars().all()
    act_ids = [a.id for a in acts]

    total_descuentos = Decimal(0)
    total_bonificaciones = Decimal(0)
    cantidad_aplicaciones = 0
    act_summary = []
    valores: dict = {}

    if act_ids:
        # Aplicaciones pendientes de rendición (rendicion_id IS NULL)
        apps_stmt = select(
            ActividadAplicacion.actividad_id,
            func.count(ActividadAplicacion.id).label("cant"),
            func.sum(ActividadAplicacion.descuento_monto).label("descuentos"),
            func.sum(ActividadAplicacion.valor).label("total_valor"),
        ).where(
            ActividadAplicacion.company_id == cid,
            ActividadAplicacion.actividad_id.in_(act_ids),
            ActividadAplicacion.rendicion_id == None,
        ).group_by(ActividadAplicacion.actividad_id)

        apps_res = await db.execute(apps_stmt)
        app_data_by_act = {
            row.actividad_id: {
                "cant": row.cant,
                "descuentos": Decimal(str(row.descuentos or 0)),
                "total_valor": Decimal(str(row.total_valor or 0)),
            }
            for row in apps_res.all()
        }

        for act in acts:
            info = app_data_by_act.get(act.id, {"cant": 0, "descuentos": Decimal(0), "total_valor": Decimal(0)})
            desc = info["descuentos"]
            boni = max(Decimal(0), info["total_valor"] - desc) if act.tipo == "bonificacion" else Decimal(0)
            if act.tipo == "bonificacion":
                desc = Decimal(0)
                boni = info["total_valor"]

            total_descuentos += desc
            total_bonificaciones += boni
            cantidad_aplicaciones += info["cant"]
            valores[act.id] = desc + boni

            act_summary.append({
                "actividad_id": str(act.id),
                "nombre": act.nombre,
                "tipo": act.tipo,
                "presupuesto": float(act.presupuesto or 0),
                "consumido": float(act.consumido or 0),
                "aplicaciones_count": info["cant"],
                "total_descuentos": float(desc),
                "total_bonificaciones": float(boni),
                "total_rendicion": float(desc + boni),
            })

    total_rendicion = total_descuentos + total_bonificaciones

    cuentas = recupero_por_cuenta(acts, valores)
    if cuentas:
        plan = await _cuentas_contables(db, cid, [c["cuenta"] for c in cuentas])
        for c in cuentas:
            debe, haber = plan[c["cuenta"]]
            c.update(descontado=int(c["descontado"]), sugerido=int(c["sugerido"]), nombre=debe.nombre if debe else None,
                     contracuenta=haber.codigo if haber else None, contracuenta_nombre=haber.nombre if haber else None)

        if await libro.libro_activo(db, cid):
            saldos = await saldos_de_cuentas(db, cid, [c["cuenta"] for c in cuentas])
            for c in cuentas:
                c["saldo"] = saldos.get(c["cuenta"], 0)

    notas = await notas_por_acuerdo(db, cid, sid, ciclo) if cuentas and not existing_rendicion else []
    incentivo = await incentivo_del_mes(db, cid, sid, ciclo) if cuentas and not existing_rendicion else None

    # Obtener nombre proveedor
    sup_res = await db.execute(select(Supplier).where(Supplier.id == sid))
    sup = sup_res.scalar_one_or_none()

    return {
        "supplier_id": str(sid),
        "supplier_nombre": sup.razon_social if sup else "",
        "ciclo": ciclo,
        "puede_cerrar": existing_rendicion is None and cantidad_aplicaciones > 0,
        "ya_rendida": existing_rendicion is not None,
        "rendicion_existente": {
            "id": str(existing_rendicion.id),
            "estado": existing_rendicion.estado,
            "total_rendicion": float(existing_rendicion.total_rendicion or existing_rendicion.monto or 0),
        } if existing_rendicion else None,
        "total_descuentos": float(total_descuentos),
        "total_bonificaciones": float(total_bonificaciones),
        "total_rendicion": float(total_rendicion),
        "cantidad_aplicaciones": cantidad_aplicaciones,
        "actividades": act_summary,
        "cuentas": cuentas,
        "total_sugerido": sum(c["sugerido"] for c in cuentas),
        "notas": notas,
        "incentivo": incentivo,
        "cuenta_notas": max(cuentas, key=lambda c: c["descontado"])["cuenta"] if cuentas else None,
    }


async def cerrar_rendicion(
    db: AsyncSession,
    company_id: uuid.UUID | str,
    supplier_id: uuid.UUID | str,
    ciclo: str,
    user_id: uuid.UUID | str,
    montos: dict[str, Decimal] | None = None,
    notas: list[str] | None = None,
    incentivo: Decimal | None = None,
) -> dict:
    """`montos`: lo que se le reclama al proveedor en cada cuenta; la que no venga usa lo que da la participación.
    `notas`: notas de crédito por acuerdo que se le reclaman; su importe entra en la cuenta principal de la rendición.
    `incentivo`: el premio por objetivos del mes, en un renglón aparte de la misma cuenta principal."""
    cid = uuid.UUID(str(company_id))
    sid = uuid.UUID(str(supplier_id))
    uid = uuid.UUID(str(user_id)) if user_id else None

    # 1. Validar que no haya rendición cerrada previa para este ciclo y proveedor
    existing_stmt = select(ActividadRendicion).where(
        ActividadRendicion.company_id == cid,
        ActividadRendicion.supplier_id == sid,
        ActividadRendicion.ciclo == ciclo,
        ActividadRendicion.estado.in_(["cerrada", "conciliada"])
    )
    existing_res = await db.execute(existing_stmt)
    if existing_res.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"Ya existe una rendición cerrada para el proveedor y ciclo {ciclo}")

    # 2. Buscar actividades y aplicaciones huérfanas
    acts_stmt = select(Actividad).where(
        Actividad.company_id == cid,
        Actividad.supplier_id == sid,
        Actividad.ciclo == ciclo,
    )
    acts_res = await db.execute(acts_stmt)
    acts = acts_res.scalars().all()
    act_ids = [a.id for a in acts]
    if not act_ids:
        raise HTTPException(status_code=400, detail="No hay actividades para este proveedor en el ciclo especificado")

    apps_stmt = select(ActividadAplicacion).where(
        ActividadAplicacion.company_id == cid,
        ActividadAplicacion.actividad_id.in_(act_ids),
        ActividadAplicacion.rendicion_id == None,
    )
    apps_res = await db.execute(apps_stmt)
    apps = apps_res.scalars().all()
    if not apps:
        raise HTTPException(status_code=400, detail="No hay aplicaciones pendientes de rendición")

    act_map = {a.id: a for a in acts}
    total_descuentos = Decimal(0)
    total_bonificaciones = Decimal(0)

    valores: dict = {}
    for app in apps:
        act = act_map.get(app.actividad_id)
        if act and act.tipo == "bonificacion":
            valor = Decimal(str(app.valor or 0))
            total_bonificaciones += valor
        else:
            valor = Decimal(str(app.descuento_monto or 0))
            total_descuentos += valor
        valores[app.actividad_id] = valores.get(app.actividad_id, Decimal(0)) + valor

    total_rendicion = total_descuentos + total_bonificaciones

    # Todo lo que puede impedir el asiento se controla antes de cerrar nada
    propuesta = recupero_por_cuenta(acts, valores)
    sin_cuenta = [a.nombre for a in acts if valores.get(a.id) and not (a.cuenta_contable or "").strip()]
    if sin_cuenta:
        raise HTTPException(status_code=400, detail=f"Falta la cuenta contable en: {', '.join(sin_cuenta[:5])}")
    if notas:
        disponibles = {n["id"]: n["valor"] for n in await notas_por_acuerdo(db, cid, sid, ciclo)}
        if set(notas) - set(disponibles):
            raise HTTPException(status_code=409, detail="Una nota de crédito ya fue reclamada o no es de este proveedor y mes: actualizá la vista previa")
        if propuesta:
            max(propuesta, key=lambda c: c["descontado"])["sugerido"] += sum(disponibles[n] for n in set(notas))
    montos = montos or {}
    ajenas = set(montos) - {c["cuenta"] for c in propuesta}
    if ajenas or any(m < 0 for m in montos.values()):
        raise HTTPException(status_code=400, detail="Monto a recuperar no válido: revisá las cuentas de la rendición")
    a_recuperar = {c["cuenta"]: gs(montos.get(c["cuenta"], c["sugerido"])) for c in propuesta}
    a_recuperar = {c: m for c, m in a_recuperar.items() if m > 0}
    premio = gs(incentivo or 0)
    if premio < 0 or (premio and not (propuesta and await libro.libro_activo(db, cid))):
        raise HTTPException(status_code=400, detail="Incentivo no válido para esta rendición")
    cuenta_premio = max(propuesta, key=lambda c: c["descontado"])["cuenta"] if premio else None
    total_recuperar = sum(a_recuperar.values(), Decimal(0)) + premio
    cuentas = await _cuentas_contables(db, cid, list({*a_recuperar, *([cuenta_premio] if premio else [])})) if total_recuperar else {}
    faltan = [c for c, (debe, haber) in cuentas.items() if not debe or not haber]
    if faltan:
        raise HTTPException(status_code=400, detail=f"No está en el plan de cuentas: {', '.join(faltan)}")

    # 3. Crear ActividadRendicion
    rendicion_id = uuid.uuid4()
    rendicion = ActividadRendicion(
        id=rendicion_id,
        company_id=cid,
        supplier_id=sid,
        ciclo=ciclo,
        total_descuentos=total_descuentos,
        total_bonificaciones=total_bonificaciones,
        total_rendicion=total_rendicion,
        monto=total_recuperar,
        estado="cerrada",
        cerrada_por=uid,
        cerrada_at=datetime.now(timezone.utc),
        created_by=uid,
    )
    db.add(rendicion)
    await db.flush()

    # 4. Vincular aplicaciones con rendicion_id
    for app in apps:
        app.rendicion_id = rendicion.id
    if notas:
        await db.execute(text("UPDATE credit_notes SET actividad_rendicion_id = :r WHERE company_id = :c AND id = ANY(CAST(:n AS uuid[]))"),
                         {"r": str(rendicion_id), "c": str(cid), "n": list(set(notas))})

    # 5. Un asiento con cada cuenta a recuperar contra su «Desc. y Bonif.», fechado al fin del ciclo como el del legacy
    fin_ciclo = date(int(ciclo[:4]), int(ciclo[4:6]), monthrange(int(ciclo[:4]), int(ciclo[4:6]))[1])
    fecha = min(datetime.now(ZoneInfo("America/Asuncion")).date(), fin_ciclo)
    period = await _resolve_period_for_manual(db, str(cid), fecha)

    sup_res = await db.execute(select(Supplier).where(Supplier.id == sid))
    sup = sup_res.scalar_one_or_none()
    sup_nombre = sup.razon_social if sup else str(sid)

    asiento_num = f"REND-{ciclo}-{rendicion.id.hex[:6].upper()}"
    concepto = f"Rendición actividades {ciclo} - Proveedor {sup_nombre}"

    entry_debe_id = None
    un_libro = await libro.libro_activo(db, cid)
    if un_libro and total_recuperar:
        renglones = [(codigo, monto, concepto) for codigo, monto in a_recuperar.items()]
        if premio:
            renglones.append((cuenta_premio, premio, f"Incentivo por objetivos {ciclo} - Proveedor {sup_nombre}"))
        try:
            await libro.asentar(db, cid, "actividad_rendicion", rendicion.id, fecha, concepto,
                                [(cuenta.codigo, tipo, monto, detalle) for codigo, monto, detalle in renglones
                                 for tipo, cuenta in zip(("debe", "haber"), cuentas[codigo])], asiento_num)
        except (ValueError, libro.CuentaFaltante, libro.PeriodoCerrado) as e:
            raise HTTPException(status_code=409, detail=str(e))
    for codigo, monto in {} if un_libro else a_recuperar.items():
        for tipo, cuenta in zip(("debe", "haber"), cuentas[codigo]):
            res = await post_accounting_entry(
                db,
                AccountingEntryCreate(
                    company_id=str(cid),
                    period_id=str(period.id),
                    account_id=str(cuenta.id),
                    fecha=fecha,
                    tipo=tipo,
                    monto=float(monto),
                    concepto=concepto,
                    referencia_tipo="actividad_rendicion",
                    referencia_id=str(rendicion.id),
                    asiento_numero=asiento_num,
                ),
                user_id=str(uid) if uid else None,
            )
            if res.get("error"):
                raise HTTPException(status_code=409, detail=res["error"])
            entry_debe_id = entry_debe_id or res["entry"].id

    if entry_debe_id:
        rendicion.asiento_id = entry_debe_id

    await db.flush()
    await db.refresh(rendicion)

    return {
        "success": True,
        "rendicion_id": str(rendicion.id),
        "total_rendicion": float(total_rendicion),
        "total_recuperar": float(total_recuperar),
        "total_descuentos": float(total_descuentos),
        "total_bonificaciones": float(total_bonificaciones),
        "aplicaciones_vinculadas": len(apps),
        "asiento_numero": asiento_num,
        "estado": rendicion.estado,
    }


async def generar_excel_rendicion(db: AsyncSession, rendicion_id: uuid.UUID | str) -> bytes:
    rid = uuid.UUID(str(rendicion_id))
    rendicion = (await db.execute(select(ActividadRendicion).where(ActividadRendicion.id == rid))).scalar_one_or_none()
    if not rendicion:
        raise HTTPException(status_code=404, detail="Rendición no encontrada")
    return await _excel(
        db, rendicion.supplier_id, rendicion.ciclo, rendicion.estado, rendicion.cerrada_at,
        [ActividadAplicacion.rendicion_id == rid],
        await notas_por_acuerdo(db, rendicion.company_id, rendicion.supplier_id, rendicion.ciclo, rid),
    )


async def generar_excel_previa(db: AsyncSession, company_id, supplier_id, ciclo: str) -> bytes:
    """El mismo informe antes de cerrar, como ConAct en el legacy: se saca y se revisa sin tocar nada."""
    sid = uuid.UUID(str(supplier_id))
    return await _excel(db, sid, ciclo, "sin cerrar", None, [
        ActividadAplicacion.company_id == uuid.UUID(str(company_id)),
        ActividadAplicacion.rendicion_id.is_(None),
        Actividad.supplier_id == sid,
        Actividad.ciclo == ciclo,
    ])


COLUMNAS_DETALLE = [
    "Factura Nro", "Ciclo", "Cliente", "RUC", "Fecha", "Referencia Vendida", "Código Producto", "Descripción", "Cantidad",
    "Precio Lista Distribuidor", "Precio Venta", "Total Vendido", "Descuento", "Descuento %", "Unidades Bonificadas",
    "Total Bonificado", "Código de la Actividad", "Actividad",
]


async def _excel(db: AsyncSession, supplier_id, ciclo: str, estado: str, cerrada_at, filtro: list, notas: list[dict] | None = None) -> bytes:
    """Resumen por actividad y detalle por línea vendida, con las columnas de ConAct (V_actividades de Actividades.mdb):
    precio lista distribuidor = costo del producto; referencia = código SAP del proveedor."""
    sup = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()

    wb = openpyxl.Workbook()
    encabezado = {"fill": PatternFill("solid", start_color="0F1F3D", end_color="0F1F3D"), "font": Font(bold=True, color="FFFFFF"),
                  "alignment": Alignment(horizontal="center", vertical="center")}

    def cabecera(ws, fila: int, titulos: list[str]):
        for i, t in enumerate(titulos, 1):
            celda = ws.cell(row=fila, column=i, value=t)
            for k, v in encabezado.items():
                setattr(celda, k, v)

    def cerrar_hoja(ws, montos: set[int], total_fila: bool = True):
        for i, col in enumerate(ws.columns, 1):
            largo = max(len(str(c.value or "")) for c in col[4:] or col)
            ws.column_dimensions[get_column_letter(i)].width = min(max(largo + 3, 13), 48)
            if i in montos:
                for c in col:
                    c.number_format = "#,##0"
        if total_fila:
            for c in ws[ws.max_row]:
                c.font = Font(bold=True)
                c.fill = PatternFill("solid", start_color="F1F5F9", end_color="F1F5F9")

    resumen = (await db.execute(
        select(
            Actividad.nombre, Actividad.referencia_proveedor, Actividad.tipo, Actividad.presupuesto, Actividad.consumido,
            func.count(ActividadAplicacion.id).label("lineas"),
            func.sum(ActividadAplicacion.descuento_monto).label("descuentos"),
            func.sum(ActividadAplicacion.valor).label("total_valor"),
        ).join(ActividadAplicacion, ActividadAplicacion.actividad_id == Actividad.id)
        .where(*filtro)
        .group_by(Actividad.id, Actividad.nombre, Actividad.referencia_proveedor, Actividad.tipo, Actividad.presupuesto, Actividad.consumido)
        .order_by(Actividad.nombre)
    )).all()

    ws = wb.active
    ws.title = "Resumen"
    ws["A1"] = "RENDICIÓN DE ACTIVIDADES DE PROVEEDOR"
    ws["A1"].font = Font(size=14, bold=True, color="0F1F3D")
    ws["A2"] = f"Proveedor: {sup.razon_social if sup else 'Proveedor'} | Ciclo: {ciclo} | Estado: {estado.upper()}"
    cierre = cerrada_at.astimezone(ZoneInfo("America/Asuncion")).strftime("%d/%m/%Y %H:%M") if cerrada_at else "Pendiente"
    ws["A3"] = f"Fecha de cierre: {cierre}"
    cabecera(ws, 5, ["Actividad", "Código", "Tipo", "Líneas", "Presupuesto", "Consumido", "Descuentos", "Bonificaciones", "Total Rendición"])
    totales = [0] * 6
    for r in resumen:
        total = int(r.total_valor or 0)
        boni = total if r.tipo == "bonificacion" else 0
        nums = [int(r.lineas or 0), int(r.presupuesto or 0), int(r.consumido or 0), total - boni, boni, total]
        totales = [t + n for t, n in zip(totales, nums)]
        ws.append([r.nombre, r.referencia_proveedor, r.tipo.capitalize(), *nums])
    ws.append(["TOTAL GENERAL", None, None, *totales])
    cerrar_hoja(ws, {4, 5, 6, 7, 8, 9})

    detalle = (await db.execute(
        select(
            func.timezone("America/Asuncion", Sale.fecha).label("fecha"),
            func.coalesce(Sale.factura_numero, Sale.numero).label("numero_factura"),
            Customer.ruc.label("cliente_ruc"),
            Customer.razon_social.label("cliente_nombre"),
            Actividad.nombre.label("actividad_nombre"),
            Actividad.tipo.label("actividad_tipo"),
            Actividad.referencia_proveedor.label("actividad_codigo"),
            literal_column("products.codisap").label("referencia"),
            Product.sku.label("producto_sku"),
            Product.nombre.label("producto_nombre"),
            Product.costo_promedio.label("costo_producto"),
            SaleItem.costo_unitario.label("costo_venta"),
            SaleItem.cantidad.label("item_cantidad"),
            SaleItem.precio_unitario.label("item_precio"),
            ActividadAplicacion.descuento_monto,
            ActividadAplicacion.unidades_bonificadas,
            ActividadAplicacion.valor,
        ).select_from(ActividadAplicacion)
        .join(Actividad, Actividad.id == ActividadAplicacion.actividad_id)
        .join(Sale, Sale.id == ActividadAplicacion.sale_id)
        .outerjoin(Customer, Customer.id == Sale.customer_id)
        .outerjoin(SaleItem, SaleItem.id == ActividadAplicacion.sale_item_id)
        .outerjoin(Product, Product.id == SaleItem.product_id)
        .where(*filtro)
        .order_by(Actividad.nombre, Sale.fecha, Sale.numero)
    )).all()

    ws = wb.create_sheet("Detalle")
    cabecera(ws, 1, COLUMNAS_DETALLE)
    suma = [Decimal(0)] * 4
    for d in detalle:
        cant, precio = Decimal(str(d.item_cantidad or 0)), Decimal(str(d.item_precio or 0))
        vendido, desc = gs(precio * cant), int(d.descuento_monto or 0)
        boni = int(d.valor or 0) if d.actividad_tipo == "bonificacion" else 0
        costo = gs(Decimal(str(d.costo_venta or 0)) or Decimal(str(d.costo_producto or 0)))
        suma = [suma[0] + cant, suma[1] + vendido, suma[2] + desc, suma[3] + boni]
        ws.append([
            d.numero_factura, d.fecha.strftime("%Y%m") if d.fecha else ciclo, d.cliente_nombre or "Cliente Final", d.cliente_ruc,
            d.fecha.strftime("%d/%m/%Y") if d.fecha else None, d.referencia, d.producto_sku, d.producto_nombre, float(cant),
            int(costo), int(precio), int(vendido), desc, round(desc / float(vendido) * 100, 2) if vendido else 0,
            float(d.unidades_bonificadas or 0), boni, d.actividad_codigo, d.actividad_nombre,
        ])
    ws.append(["TOTAL", *[None] * 7, float(suma[0]), None, None, int(suma[1]), int(suma[2]), None, None, int(suma[3])])
    cerrar_hoja(ws, {10, 11, 12, 13, 16})
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNAS_DETALLE))}{max(ws.max_row - 1, 1)}"

    if notas:
        ws = wb.create_sheet("Notas de crédito")
        cabecera(ws, 1, ["Nota de crédito", "Fecha", "Cliente", "Importe"])
        for n in notas:
            ws.append([n["numero"], "/".join(reversed(n["fecha"].split("-"))), n["cliente"], n["valor"]])
        ws.append(["TOTAL", None, None, sum(n["valor"] for n in notas)])
        cerrar_hoja(ws, {4})

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
