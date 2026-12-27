"""Servicio de Rendición de Actividades al Proveedor:
- Vista previa de liquidación
- Cierre formal con asiento contable de partida doble
- Exportación a Excel profesional (Resumen + Detalle)
"""

from datetime import date, datetime, timezone
from decimal import Decimal
import io
import uuid
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy import select, func, literal_column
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
from api.src.integrated_finance.service import post_accounting_entry, _resolve_period_for_manual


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
    }


async def cerrar_rendicion(
    db: AsyncSession,
    company_id: uuid.UUID | str,
    supplier_id: uuid.UUID | str,
    ciclo: str,
    user_id: uuid.UUID | str,
) -> dict:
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

    for app in apps:
        act = act_map.get(app.actividad_id)
        if act and act.tipo == "bonificacion":
            total_bonificaciones += Decimal(str(app.valor or 0))
        else:
            total_descuentos += Decimal(str(app.descuento_monto or 0))

    total_rendicion = total_descuentos + total_bonificaciones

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
        monto=total_rendicion,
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

    # 5. Generar asiento contable de partida doble
    # Debe: Cuenta contable de la actividad o default "1152"
    # Haber: Cuenta de Ventas "4110" (o "31111" / "4.1.01")
    cuenta_debe_codigo = None
    for a in acts:
        if a.cuenta_contable:
            cuenta_debe_codigo = a.cuenta_contable.strip()
            break
    if not cuenta_debe_codigo:
        cuenta_debe_codigo = "1152"

    # Buscar cuentas contables en account_plans
    cuenta_debe = None
    for cod in [cuenta_debe_codigo, "1152", "11213", "1.1.02"]:
        res_acc = await db.execute(select(AccountPlan).where(AccountPlan.company_id == cid, AccountPlan.codigo == cod))
        cuenta_debe = res_acc.scalar_one_or_none()
        if cuenta_debe:
            break

    cuenta_haber = None
    for cod in ["4110", "31111", "4.1.01", "311"]:
        res_acc = await db.execute(select(AccountPlan).where(AccountPlan.company_id == cid, AccountPlan.codigo == cod))
        cuenta_haber = res_acc.scalar_one_or_none()
        if cuenta_haber:
            break

    hoy = date.today()
    period = await _resolve_period_for_manual(db, str(cid), hoy)

    sup_res = await db.execute(select(Supplier).where(Supplier.id == sid))
    sup = sup_res.scalar_one_or_none()
    sup_nombre = sup.razon_social if sup else str(sid)

    asiento_num = f"REND-{ciclo}-{rendicion.id.hex[:6].upper()}"
    concepto = f"Rendición actividades {ciclo} - Proveedor {sup_nombre}"

    entry_debe_id = None
    if cuenta_debe and cuenta_haber and total_rendicion > 0:
        res_debe = await post_accounting_entry(
            db,
            AccountingEntryCreate(
                company_id=str(cid),
                period_id=str(period.id),
                account_id=str(cuenta_debe.id),
                fecha=hoy,
                tipo="debe",
                monto=float(total_rendicion),
                concepto=concepto,
                referencia_tipo="actividad_rendicion",
                referencia_id=str(rendicion.id),
                asiento_numero=asiento_num,
            ),
            user_id=str(uid) if uid else None,
        )
        if res_debe.get("entry"):
            entry_debe_id = res_debe["entry"].id

        await post_accounting_entry(
            db,
            AccountingEntryCreate(
                company_id=str(cid),
                period_id=str(period.id),
                account_id=str(cuenta_haber.id),
                fecha=hoy,
                tipo="haber",
                monto=float(total_rendicion),
                concepto=concepto,
                referencia_tipo="actividad_rendicion",
                referencia_id=str(rendicion.id),
                asiento_numero=asiento_num,
            ),
            user_id=str(uid) if uid else None,
        )

    if entry_debe_id:
        rendicion.asiento_id = entry_debe_id

    await db.flush()
    await db.refresh(rendicion)

    return {
        "success": True,
        "rendicion_id": str(rendicion.id),
        "total_rendicion": float(total_rendicion),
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


async def _excel(db: AsyncSession, supplier_id, ciclo: str, estado: str, cerrada_at, filtro: list) -> bytes:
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

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
