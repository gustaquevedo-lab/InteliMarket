"""Motor de 3-Way Matching Matemático y Gestión de Solicitudes de Notas de Crédito.

Implementa la regla de oro de retail:
'Si la factura tiene discrepancias contra lo recibido en muelle o lo pactado en la OC,
JAMÁS se puede pagar. Se bloquea de inmediato para Tesorería y se genera la Solicitud
de Nota de Crédito. Sin entrega de la NC, no hay pago.'
"""

from __future__ import annotations

from datetime import datetime, date, timezone
from decimal import Decimal
from typing import Any, Optional
import uuid

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from api.src.financial.models import (
    SupplierInvoice,
    SupplierInvoiceItem,
    SupplierCreditNote,
    SupplierCreditNoteApplication,
)
from api.src.purchases.models import (
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseOrderHistory,
    PurchaseReceipt,
    PurchaseReceiptItem,
    SupplierNcRequest,
)
from api.src.products.models import Product

TOLERANCIA_PRECIO_GS = Decimal("10")  # Tolerancia máxima para diferencias de redondeo


def _safe_uuid(val: Optional[str | uuid.UUID]) -> Optional[uuid.UUID]:
    if not val:
        return None
    if isinstance(val, uuid.UUID):
        return val
    try:
        return uuid.UUID(str(val).strip())
    except (ValueError, TypeError):
        return None


async def _auto_close_po_if_sncs_resolved(
    db: AsyncSession,
    po_id: Optional[uuid.UUID],
    user_id: Optional[str | uuid.UUID] = None,
    snc_num: Optional[str] = None,
) -> None:
    """Si la OC está en 'parcial' y ya no quedan SNC abiertas sobre ella, la cierra a 'completado'."""
    if not po_id:
        return
    po = await db.get(PurchaseOrder, po_id)
    if not po or po.estado != "parcial":
        return
    await db.flush()
    open_snc = (await db.execute(
        select(SupplierNcRequest.id).where(
            SupplierNcRequest.purchase_order_id == po.id,
            SupplierNcRequest.estado.in_(("pendiente_entrega", "entregada_parcial")),
        ).limit(1)
    )).scalar_one_or_none()
    if open_snc:
        return
    po.estado = "completado"
    po.updated_at = datetime.now(timezone.utc)
    uid = _safe_uuid(user_id)
    nota = (
        f"Cierre automático por resolución de SNC {snc_num}"
        if snc_num
        else "Cierre automático: todas las SNC de la orden fueron resueltas"
    )
    db.add(PurchaseOrderHistory(
        purchase_order_id=po.id,
        estado_anterior="parcial",
        estado_nuevo="completado",
        cambiado_por=uid,
        observaciones=nota,
    ))


async def perform_3way_match(
    db: AsyncSession,
    invoice_id: str,
    user_id: Optional[str] = None
) -> dict[str, Any]:
    """Ejecuta la conciliación triple matemática (3-Way Match) para una factura dada."""
    inv_uuid = uuid.UUID(str(invoice_id))
    
    # 1. Cargar factura e ítems
    inv_q = select(SupplierInvoice).options(
        selectinload(SupplierInvoice.items)
    ).where(SupplierInvoice.id == inv_uuid)
    inv_res = await db.execute(inv_q)
    invoice = inv_res.scalar_one_or_none()
    
    if not invoice:
        raise ValueError("Factura de proveedor no encontrada.")

    # GUARD CLAUSE: Si la factura ya fue pagada, cancelada o no tiene saldo pendiente exigible,
    # JAMÁS correr matching ni generar nuevas SNCs o retenciones
    if invoice.estado in ("pagada", "cancelada") or (invoice.saldo_pendiente or Decimal("0")) <= Decimal("0"):
        # Auto-resolver limpiamente cualquier SNC previa huérfana de esta factura
        sncs_q = select(SupplierNcRequest).where(
            SupplierNcRequest.invoice_id == invoice.id,
            SupplierNcRequest.estado.in_(("pendiente_entrega", "entregada_parcial"))
        )
        orphan_sncs = (await db.execute(sncs_q)).scalars().all()
        for osnc in orphan_sncs:
            osnc.estado = "resuelta"
            osnc.resolved_at = datetime.now(timezone.utc)
            osnc.observaciones = f"{(osnc.observaciones or '').strip()} [Auto-resuelta: Factura origen ya pagada o cancelada]".strip()
        
        return {
            "invoice_id": str(invoice.id),
            "numero_factura": invoice.numero_factura,
            "comprobante_url": getattr(invoice, "comprobante_url", None),
            "xml_sifen_url": getattr(invoice, "xml_sifen_url", None),
            "estado_match": "factura_ya_saldada",
            "bloqueada_para_pago": False,
            "monto_retenido_nc": 0.0,
            "requiere_nc": False,
            "total_factura": float(invoice.total or 0),
            "total_recibido": float(invoice.total or 0),
            "discrepancia_neta": 0.0,
            "lineas": [],
            "snc_generada": None,
            "motivo_bloqueo": None,
        }

    # 2. Buscar Orden de Compra asociada
    po: Optional[PurchaseOrder] = None
    po_items_map: dict[str, PurchaseOrderItem] = {}
    if invoice.purchase_order_id:
        po_q = select(PurchaseOrder).options(
            selectinload(PurchaseOrder.items)
        ).where(PurchaseOrder.id == invoice.purchase_order_id)
        po_res = await db.execute(po_q)
        po = po_res.scalar_one_or_none()
        if po:
            for poi in po.items:
                po_items_map[str(poi.product_id)] = poi

    # 3. Buscar Recepción en Muelle asociada
    receipt: Optional[PurchaseReceipt] = None
    receipt_items_map: dict[str, PurchaseReceiptItem] = {}
    
    if invoice.receipt_id:
        rec_q = select(PurchaseReceipt).options(
            selectinload(PurchaseReceipt.items)
        ).where(PurchaseReceipt.id == invoice.receipt_id)
        rec_res = await db.execute(rec_q)
        receipt = rec_res.scalar_one_or_none()
    elif po:
        # Si no tiene receipt_id directo, buscar la recepción de esa OC
        rec_q = select(PurchaseReceipt).options(
            selectinload(PurchaseReceipt.items)
        ).where(
            PurchaseReceipt.purchase_order_id == po.id,
            PurchaseReceipt.estado != "cancelado"
        ).order_by(PurchaseReceipt.created_at.desc())
        rec_res = await db.execute(rec_q)
        receipt = rec_res.scalars().first()
        if receipt and not invoice.receipt_id:
            invoice.receipt_id = receipt.id

    if receipt:
        for ri in receipt.items:
            # Clave por product_id
            receipt_items_map[str(ri.product_id)] = ri

    # 4. Comparación línea a línea
    discrepancias_lines: list[dict[str, Any]] = []
    total_discrepancia_monto = Decimal("0")
    total_facturado = Decimal("0")
    total_recibido_val = Decimal("0")
    inv_product_keys = set()

    # 3.5 Auto-resolución de product_id para renglones de factura sin mapear (ej. importados por SIFEN XML o carga manual)
    unmapped_inv_items = [it for it in invoice.items if not it.product_id]
    if unmapped_inv_items:
        if len(invoice.items) == 1:
            target_prod_id = None
            if po and len(po.items) == 1:
                target_prod_id = po.items[0].product_id
            elif receipt and len(receipt.items) == 1:
                target_prod_id = receipt.items[0].product_id
            if target_prod_id:
                invoice.items[0].product_id = target_prod_id
        else:
            available_po_items = list(po.items) if po else []
            assigned_prod_ids = {str(it.product_id) for it in invoice.items if it.product_id}

            for inv_it in unmapped_inv_items:
                matched_poi = None
                if inv_it.codigo_proveedor:
                    code_clean = inv_it.codigo_proveedor.strip().upper()
                    for poi in available_po_items:
                        if str(poi.product_id) not in assigned_prod_ids:
                            if poi.descripcion and code_clean in poi.descripcion.upper():
                                matched_poi = poi
                                break
                if not matched_poi and inv_it.descripcion:
                    desc_words = [w for w in inv_it.descripcion.upper().split() if len(w) > 3]
                    for poi in available_po_items:
                        if str(poi.product_id) not in assigned_prod_ids and poi.descripcion:
                            poi_upper = poi.descripcion.upper()
                            if any(w in poi_upper for w in desc_words):
                                matched_poi = poi
                                break
                if matched_poi:
                    inv_it.product_id = matched_poi.product_id
                    assigned_prod_ids.add(str(matched_poi.product_id))

            rem_inv = [it for it in invoice.items if not it.product_id]
            rem_po = [poi for poi in available_po_items if str(poi.product_id) not in assigned_prod_ids]
            if len(rem_inv) == 1 and len(rem_po) == 1:
                rem_inv[0].product_id = rem_po[0].product_id

    # Recolectar todos los product_id para resolver sus nombres de forma masiva
    prod_ids_to_resolve = set()
    for it in invoice.items:
        if it.product_id:
            prod_ids_to_resolve.add(it.product_id)
    if receipt:
        for ri in receipt.items:
            if ri.product_id:
                prod_ids_to_resolve.add(ri.product_id)
    if po:
        for poi in po.items:
            if poi.product_id:
                prod_ids_to_resolve.add(poi.product_id)

    product_names: dict[str, str] = {}
    if prod_ids_to_resolve:
        prod_res = await db.execute(select(Product.id, Product.nombre).where(Product.id.in_(prod_ids_to_resolve)))
        product_names = {str(p.id): p.nombre for p in prod_res.all()}

    # CASO A: La factura tiene renglones detallados (ej. importados por XML SIFEN o cargados expresamente)
    if len(invoice.items) > 0:
        for inv_item in invoice.items:
            prod_key = str(inv_item.product_id) if inv_item.product_id else None
            if prod_key:
                inv_product_keys.add(prod_key)
            
            cant_facturada = Decimal(str(inv_item.cantidad))
            precio_facturado = Decimal(str(inv_item.precio_unitario))
            subtotal_item_facturado = Decimal(str(inv_item.total))
            total_facturado += subtotal_item_facturado

            rec_item = receipt_items_map.get(prod_key) if prod_key else None
            cant_recibida = Decimal(str(rec_item.cantidad_recibida)) if rec_item else Decimal("0")
            cant_rechazada = Decimal(str(rec_item.cantidad_rechazada or 0)) if rec_item else Decimal("0")
            motivo_rechazo = rec_item.motivo_rechazo if rec_item else None

            po_item = po_items_map.get(prod_key) if prod_key else None
            cant_ordenada = Decimal(str(po_item.cantidad)) if po_item else None
            precio_orden = Decimal(str(po_item.precio_unitario)) if po_item else None

            linea_estado = "conforme"
            motivos_linea = []
            diferencia_linea_monto = Decimal("0")

            if po and po_item is None:
                linea_estado = "item_no_pedido"
                diferencia_linea_monto = subtotal_item_facturado
                motivos_linea.append(f"Ítem no pactado en Pedido N° {po.numero} (No autorizado)")
                precio_orden = Decimal("0")
                cant_ordenada = Decimal("0")
                diff_cant = cant_facturada
                diff_precio = precio_facturado
            else:
                p_ord = precio_orden if precio_orden is not None else precio_facturado
                total_recibido_val += cant_recibida * p_ord
                diff_precio = precio_facturado - p_ord
                diff_cant = cant_facturada - (cant_recibida if receipt else (cant_ordenada or Decimal("0")))

                if receipt:
                    diff_cant_rec = cant_facturada - cant_recibida
                    # Salvaguarda: Si hubo rechazo/avería en muelle pero cant_recibida se registró igual a facturada,
                    # forzar que la discrepancia física compute las unidades rechazadas para exigir la SNC.
                    if cant_rechazada > Decimal("0.001") and diff_cant_rec <= Decimal("0.001"):
                        diff_cant_rec = cant_rechazada

                    if diff_cant_rec > Decimal("0.001"):
                        linea_estado = "discrepancia_cantidad"
                        monto_dif_cant = diff_cant_rec * precio_facturado
                        diferencia_linea_monto += monto_dif_cant
                        if cant_rechazada > 0:
                            motivos_linea.append(f"Rechazo en muelle: {cant_rechazada:g} u. ({motivo_rechazo or 'daño/vencimiento'})")
                        else:
                            motivos_linea.append(f"Faltante físico: facturadas {cant_facturada:g} u. vs recibidas {cant_recibida:g} u.")

                    if diff_precio > TOLERANCIA_PRECIO_GS:
                        linea_estado = "discrepancia_precio" if linea_estado == "conforme" else "discrepancia_mixta"
                        base_cant = cant_recibida if cant_recibida > 0 else cant_facturada
                        monto_dif_precio = diff_precio * base_cant
                        diferencia_linea_monto += monto_dif_precio
                        motivos_linea.append(f"Sobreprecio: Facturado {precio_facturado:,.0f} Gs vs {p_ord:,.0f} Gs en Pedido (+{diff_precio:,.0f} Gs/u)")
                elif po:
                    if diff_precio > TOLERANCIA_PRECIO_GS:
                        linea_estado = "discrepancia_precio"
                        monto_dif_precio = diff_precio * cant_facturada
                        diferencia_linea_monto += monto_dif_precio
                        motivos_linea.append(f"Sobreprecio: Facturado {precio_facturado:,.0f} Gs vs {p_ord:,.0f} Gs pactado en Pedido (+{diff_precio:,.0f} Gs/u)")

                    if cant_ordenada is not None and cant_facturada > cant_ordenada + Decimal("0.001"):
                        linea_estado = "discrepancia_cantidad" if linea_estado == "conforme" else "discrepancia_mixta"
                        exceso_cant = cant_facturada - cant_ordenada
                        monto_exceso = exceso_cant * p_ord
                        diferencia_linea_monto += monto_exceso
                        motivos_linea.append(f"Exceso sobre Pedido: Facturado {cant_facturada:g} u. vs {cant_ordenada:g} u. en Pedido (+{exceso_cant:g} u.)")
                else:
                    linea_estado = "sin_orden"
                    motivos_linea.append("Sin Pedido ni Recepción asociada")
                    diferencia_linea_monto = subtotal_item_facturado

            total_discrepancia_monto += diferencia_linea_monto
            desc = inv_item.descripcion or product_names.get(prod_key) or (po_item.descripcion if po_item else f"Producto {prod_key[:8]}")

            discrepancias_lines.append({
                "product_id": prod_key,
                "descripcion": desc,
                "codigo_proveedor": inv_item.codigo_proveedor,
                "cantidad_ordenada": float(cant_ordenada) if cant_ordenada is not None else None,
                "cantidad_recibida": float(cant_recibida),
                "cantidad_rechazada": float(cant_rechazada),
                "cantidad_facturada": float(cant_facturada),
                "precio_orden": float(precio_orden) if precio_orden is not None else None,
                "precio_facturado": float(precio_facturado),
                "diferencia_cantidad": float(diff_cant),
                "diferencia_precio": float(diff_precio),
                "diferencia_monto": float(diferencia_linea_monto),
                "tipo": linea_estado,
                "estado": linea_estado,
                "motivo": "; ".join(motivos_linea) if motivos_linea else "Conforme 100%",
                "motivos": "; ".join(motivos_linea) if motivos_linea else "Conforme 100%",
            })

        # Verificar ítems del Pedido no facturados
        items_faltantes_po: list[dict[str, Any]] = []
        if po:
            for poi in po.items:
                pkey = str(poi.product_id)
                if pkey not in inv_product_keys:
                    items_faltantes_po.append({
                        "product_id": pkey,
                        "descripcion": product_names.get(pkey) or poi.descripcion,
                        "cantidad_ordenada": float(poi.cantidad),
                        "precio_orden": float(poi.precio_unitario),
                        "total_orden": float(poi.total)
                    })

    # CASO B: Factura creada desde Muelle / Recepción física (cotéjase con los ítems del remito/recepción)
    elif receipt:
        for ri in receipt.items:
            prod_key = str(ri.product_id)
            inv_product_keys.add(prod_key)

            cant_recibida = Decimal(str(ri.cantidad_recibida or 0))
            cant_rechazada = Decimal(str(ri.cantidad_rechazada or 0))
            motivo_rechazo = ri.motivo_rechazo

            po_item = po_items_map.get(prod_key)
            cant_ordenada = Decimal(str(po_item.cantidad)) if po_item else (Decimal(str(ri.cantidad_ordenada)) if ri.cantidad_ordenada is not None else None)
            precio_orden = Decimal(str(po_item.precio_unitario)) if po_item else None
            precio_facturado = Decimal(str(ri.precio_unitario or ri.costo_unitario or (po_item.precio_unitario if po_item else 0)))

            cant_facturada = (cant_recibida + cant_rechazada) if (cant_recibida + cant_rechazada) > 0 else (cant_ordenada or Decimal("0"))
            subtotal_linea = cant_facturada * precio_facturado
            total_facturado += subtotal_linea

            linea_estado = "conforme"
            motivos_linea = []
            diferencia_linea_monto = Decimal("0")

            if cant_rechazada > Decimal("0.001"):
                linea_estado = "faltante_fisico"
                monto_dif = cant_rechazada * precio_facturado
                diferencia_linea_monto += monto_dif
                motivos_linea.append(f"Faltante en muelle: {cant_rechazada:g} u. ({motivo_rechazo or 'incompleto / dañado'})")

            if precio_orden is not None and (precio_facturado - precio_orden) > TOLERANCIA_PRECIO_GS:
                diff_p = precio_facturado - precio_orden
                diff_monto_p = diff_p * (cant_recibida if cant_recibida > 0 else cant_facturada)
                diferencia_linea_monto += diff_monto_p
                linea_estado = "discrepancia_precio" if linea_estado == "conforme" else "discrepancia_mixta"
                motivos_linea.append(f"Sobreprecio: Facturado {precio_facturado:,.0f} Gs vs {precio_orden:,.0f} Gs en Pedido (+{diff_p:,.0f} Gs/u)")

            p_base = precio_orden if precio_orden is not None else precio_facturado
            total_recibido_val += cant_recibida * p_base
            total_discrepancia_monto += diferencia_linea_monto

            desc = product_names.get(prod_key) or (po_item.descripcion if po_item else f"Producto {prod_key[:8]}")

            discrepancias_lines.append({
                "product_id": prod_key,
                "descripcion": desc,
                "codigo_proveedor": None,
                "cantidad_ordenada": float(cant_ordenada) if cant_ordenada is not None else None,
                "cantidad_recibida": float(cant_recibida),
                "cantidad_rechazada": float(cant_rechazada),
                "cantidad_facturada": float(cant_facturada),
                "precio_orden": float(precio_orden) if precio_orden is not None else None,
                "precio_facturado": float(precio_facturado),
                "diferencia_cantidad": float(cant_rechazada),
                "diferencia_precio": float(precio_facturado - (precio_orden or precio_facturado)),
                "diferencia_monto": float(diferencia_linea_monto),
                "tipo": linea_estado,
                "estado": linea_estado,
                "motivo": "; ".join(motivos_linea) if motivos_linea else "Conforme 100%",
                "motivos": "; ".join(motivos_linea) if motivos_linea else "Conforme 100%",
            })

        # Ítems pactados en OC que no vinieron en la entrega
        items_faltantes_po: list[dict[str, Any]] = []
        if po:
            for poi in po.items:
                pkey = str(poi.product_id)
                if pkey not in inv_product_keys:
                    cant_ord = Decimal(str(poi.cantidad))
                    p_ord = Decimal(str(poi.precio_unitario))
                    tot_linea = Decimal(str(poi.total or (cant_ord * p_ord)))
                    total_discrepancia_monto += tot_linea
                    desc = product_names.get(pkey) or poi.descripcion or f"Producto {pkey[:8]}"
                    discrepancias_lines.append({
                        "product_id": pkey,
                        "descripcion": desc,
                        "codigo_proveedor": None,
                        "cantidad_ordenada": float(cant_ord),
                        "cantidad_recibida": 0.0,
                        "cantidad_rechazada": float(cant_ord),
                        "cantidad_facturada": float(cant_ord),
                        "precio_orden": float(p_ord),
                        "precio_facturado": float(p_ord),
                        "diferencia_cantidad": float(cant_ord),
                        "diferencia_precio": 0.0,
                        "diferencia_monto": float(tot_linea),
                        "tipo": "item_no_entregado",
                        "estado": "item_no_entregado",
                        "motivo": f"Ítem pactado en Pedido N° {po.numero} no entregado en muelle",
                        "motivos": f"Ítem pactado en Pedido N° {po.numero} no entregado en muelle",
                    })

        if total_facturado == Decimal("0"):
            total_facturado = Decimal(str(invoice.total or 0))

    # CASO C: Factura con Orden de Compra pero pendiente de muelle
    elif po:
        items_faltantes_po = []
        for poi in po.items:
            pkey = str(poi.product_id)
            cant_ord = Decimal(str(poi.cantidad))
            p_ord = Decimal(str(poi.precio_unitario))
            tot_linea = Decimal(str(poi.total or (cant_ord * p_ord)))
            total_facturado += tot_linea
            desc = product_names.get(pkey) or poi.descripcion or f"Producto {pkey[:8]}"
            discrepancias_lines.append({
                "product_id": pkey,
                "descripcion": desc,
                "codigo_proveedor": None,
                "cantidad_ordenada": float(cant_ord),
                "cantidad_recibida": 0.0,
                "cantidad_rechazada": 0.0,
                "cantidad_facturada": float(cant_ord),
                "precio_orden": float(p_ord),
                "precio_facturado": float(p_ord),
                "diferencia_cantidad": float(cant_ord),
                "diferencia_precio": 0.0,
                "diferencia_monto": float(tot_linea),
                "tipo": "pendiente_recepcion",
                "estado": "pendiente_recepcion",
                "motivo": "Pendiente de ingreso físico en muelle",
                "motivos": "Pendiente de ingreso físico en muelle",
            })
        if total_facturado == Decimal("0"):
            total_facturado = Decimal(str(invoice.total or 0))

    # CASO D: Factura sin orden ni recepción
    else:
        items_faltantes_po = []
        total_facturado = Decimal(str(invoice.total or 0))

    # 4.5 Cotejo contra Notas de Crédito y SNCs ya resueltas (Regla Sistémica Anti-Rebloqueo)
    sncs_inv_q = select(SupplierNcRequest).where(SupplierNcRequest.invoice_id == invoice.id)
    sncs_inv_res = await db.execute(sncs_inv_q)
    all_inv_sncs = list(sncs_inv_res.scalars().all())

    monto_cubierto_snc = sum(
        Decimal(str(s.nc_recibida_monto or s.monto_reclamado or 0))
        for s in all_inv_sncs
        if s.estado == "resuelta"
    )

    apps_inv_q = select(func.coalesce(func.sum(SupplierCreditNoteApplication.monto_aplicado), 0)).where(
        SupplierCreditNoteApplication.invoice_id == invoice.id
    )
    apps_inv_res = await db.execute(apps_inv_q)
    total_apps_monto = Decimal(str(apps_inv_res.scalar() or 0))

    monto_total_compensado = max(monto_cubierto_snc, total_apps_monto)
    discrepancia_neta_pendiente = max(Decimal("0"), total_discrepancia_monto - monto_total_compensado)

    # 5. Determinar estado general del Matching
    nc_request_obj: Optional[SupplierNcRequest] = None
    actor_uid = _safe_uuid(user_id)

    if total_discrepancia_monto > TOLERANCIA_PRECIO_GS and discrepancia_neta_pendiente <= TOLERANCIA_PRECIO_GS:
        # Hubo discrepancia pero ya fue 100% satisfecha y compensada formalmente con Nota(s) de Crédito
        estado_match = "conciliado_con_nc"
        invoice.bloqueada_para_pago = False
        invoice.estado = "aprobada" if (invoice.saldo_pendiente or 0) > 0 else "pagada"
        if actor_uid:
            invoice.approved_by = actor_uid
        invoice.monto_retenido_nc = Decimal("0")
        invoice.requiere_nc = False
        nc_nums = [s.nc_recibida_numero for s in all_inv_sncs if s.estado == "resuelta" and s.nc_recibida_numero]
        nc_nums_str = f"N° {', '.join(nc_nums)}" if nc_nums else "aplicada"
        invoice.motivo_bloqueo = f"Liberada para pago: Discrepancia cubierta por Nota de Crédito {nc_nums_str}."
        for s in all_inv_sncs:
            if s.estado in ("pendiente_entrega", "entregada_parcial"):
                s.estado = "resuelta"
                nc_request_obj = s
        if not nc_request_obj and all_inv_sncs:
            nc_request_obj = all_inv_sncs[0]
        if po and po.estado == "parcial":
            await _auto_close_po_if_sncs_resolved(
                db, po.id, actor_uid, nc_request_obj.numero_solicitud if nc_request_obj else None
            )

    elif discrepancia_neta_pendiente > TOLERANCIA_PRECIO_GS:
        estado_match = "discrepancia_detectada"
        invoice.monto_retenido_nc = min(invoice.saldo_pendiente or invoice.total, discrepancia_neta_pendiente)
        invoice.requiere_nc = True

        neto_disponible = (invoice.saldo_pendiente or Decimal("0")) - invoice.monto_retenido_nc
        if neto_disponible > Decimal("0"):
            invoice.bloqueada_para_pago = False
            invoice.estado = "retenida_discrepancia"
            invoice.motivo_bloqueo = (
                f"Retención parcial de {invoice.monto_retenido_nc:,.0f} Gs. por discrepancia física/precio (3-Way Match). "
                f"Neto a pagar autorizado: {neto_disponible:,.0f} Gs."
            )
        else:
            invoice.bloqueada_para_pago = True
            invoice.estado = "retenida_discrepancia"
            invoice.motivo_bloqueo = (
                f"BLOQUEADA PARA PAGO: Discrepancia neta de {discrepancia_neta_pendiente:,.0f} Gs. con el Pedido/Muelle. "
                f"Sin entrega de la Nota de Crédito correspondiente, no se liberará el pago."
            )

        # Buscar si ya existe una solicitud de NC pendiente
        active_snc = next((s for s in all_inv_sncs if s.estado in ("pendiente_entrega", "entregada_parcial")), None)
        if not active_snc:
            existing_snc_db = (await db.execute(
                select(SupplierNcRequest).where(
                    SupplierNcRequest.invoice_id == invoice.id,
                    SupplierNcRequest.estado.in_(("pendiente_entrega", "entregada_parcial"))
                )
            )).scalar_one_or_none()
            if existing_snc_db:
                active_snc = existing_snc_db
        if not active_snc:
            # Obtener el número correlativo más alto existente para evitar colisiones por huecos o eliminaciones
            all_sncs_res = await db.execute(
                select(SupplierNcRequest.numero_solicitud)
                .where(SupplierNcRequest.company_id == invoice.company_id)
            )
            existing_codes = [r[0] for r in all_sncs_res.fetchall() if r[0]]
            highest_num = 0
            for code in existing_codes:
                if code.startswith("SNC-"):
                    try:
                        val = int(code.replace("SNC-", "").strip())
                        if val > highest_num:
                            highest_num = val
                    except ValueError:
                        pass

            seq = max(highest_num + 1, 1)
            num_snc = f"SNC-{seq:05d}"
            while True:
                exists_check = await db.execute(
                    select(SupplierNcRequest.id).where(
                        SupplierNcRequest.numero_solicitud == num_snc
                    )
                )
                if not exists_check.scalars().first():
                    break
                seq += 1
                num_snc = f"SNC-{seq:05d}"

            motivos_resumen = [line["motivo"] for line in discrepancias_lines if line["diferencia_monto"] > 0]
            detalle_motivos = " | ".join(motivos_resumen)[:1000]

            nc_request_obj = SupplierNcRequest(
                company_id=invoice.company_id,
                supplier_id=invoice.supplier_id,
                invoice_id=invoice.id,
                receipt_id=receipt.id if receipt else None,
                purchase_order_id=po.id if po else None,
                numero_solicitud=num_snc,
                tipo_motivo="diferencia_pedido_vs_factura" if not receipt else "diferencia_recepcion_vs_factura",
                monto_reclamado=discrepancia_neta_pendiente,
                estado="pendiente_entrega",
                observaciones=f"Generado automáticamente por Order Matching. Motivos: {detalle_motivos}",
                created_by=uuid.UUID(user_id) if user_id else None
            )
            db.add(nc_request_obj)
        else:
            active_snc.monto_reclamado = discrepancia_neta_pendiente
            motivos_resumen = [line["motivo"] for line in discrepancias_lines if line["diferencia_monto"] > 0]
            if motivos_resumen:
                detalle_motivos = " | ".join(motivos_resumen)[:1000]
                active_snc.observaciones = f"Generado automáticamente por Order Matching. Motivos: {detalle_motivos}"
            nc_request_obj = active_snc
    elif po and not receipt:
        # Match con el Pedido, pero pendiente de ingreso físico en muelle
        estado_match = "conforme_pendiente_recepcion"
        invoice.bloqueada_para_pago = True
        invoice.estado = "en_revision"
        invoice.monto_retenido_nc = Decimal("0")
        invoice.requiere_nc = False
        invoice.motivo_bloqueo = "Valores y precios conformes con el Pedido. Pendiente de recepción física en muelle para autorizar pago."
        # Cancelar cualquier solicitud de NC pendiente previa si la factura ahora está 100% conforme
        for s in all_inv_sncs:
            if s.estado in ("pendiente_entrega", "entregada_parcial"):
                s.estado = "cancelada"
                s.observaciones = f"Cancelada automáticamente: factura conforme con el Pedido N° {po.numero if po else ''} sin discrepancias."
    elif receipt:
        # Match 100% triple conciliado
        estado_match = "conciliado_100"
        invoice.bloqueada_para_pago = False
        invoice.estado = "aprobada"
        if actor_uid:
            invoice.approved_by = actor_uid
        invoice.monto_retenido_nc = Decimal("0")
        invoice.motivo_bloqueo = None
        invoice.requiere_nc = False
        for s in all_inv_sncs:
            if s.estado in ("pendiente_entrega", "entregada_parcial"):
                s.estado = "cancelada"
                s.observaciones = f"Cancelada automáticamente: factura conforme con el Pedido N° {po.numero if po else ''} y Recepción N° {receipt.numero if receipt else ''} sin discrepancias."
        if po and po.estado == "parcial":
            await _auto_close_po_if_sncs_resolved(db, po.id, actor_uid)
    else:
        # Sin orden ni recepción
        estado_match = "sin_orden_ni_recepcion"
        invoice.bloqueada_para_pago = True
        invoice.estado = "en_revision"
        invoice.monto_retenido_nc = Decimal("0")
        invoice.requiere_nc = False
        invoice.motivo_bloqueo = "Factura sin Orden de Compra ni Recepción física asociada en el sistema."

    await db.commit()

    solicitud_nc_dict = {
        "id": str(nc_request_obj.id),
        "numero_solicitud": nc_request_obj.numero_solicitud,
        "monto_reclamado": float(nc_request_obj.monto_reclamado),
        "estado": nc_request_obj.estado,
    } if nc_request_obj else None

    po_total_num = float(po.total) if (po and po.total is not None) else None
    diff_po_val = float(total_facturado - Decimal(str(po.total or 0))) if po else 0.0

    if estado_match == "conciliado_100":
        mensaje = "Conciliación 3-Way exitosa (Match 100%). Factura y mercadería conformes, habilitada para Tesorería."
    elif estado_match == "conforme_pendiente_recepcion":
        mensaje = "¡Match Exacto con el Pedido (100% Conforme)! Precios y montos coinciden exactamente. Pendiente de ingreso en muelle para liberar pago."
    elif estado_match == "discrepancia_detectada":
        mensaje = f"Discrepancia detectada de {total_discrepancia_monto:,.0f} Gs. respecto al Pedido. Factura retenida y Solicitud de NC emitida."
    else:
        mensaje = "Factura registrada. Pendiente de vincular a Pedido y Recepción en muelle."

    match_perfecto_flag = estado_match in ["conciliado_100", "conforme_pendiente_recepcion"]

    return {
        "invoice_id": str(invoice.id),
        "numero_factura": invoice.numero_factura,
        "timbrado": invoice.timbrado,
        "cdc": invoice.cdc,
        "comprobante_url": getattr(invoice, "comprobante_url", None),
        "xml_sifen_url": getattr(invoice, "xml_sifen_url", None),
        "purchase_order_id": str(po.id) if po else None,
        "purchase_order_numero": po.numero if po else None,
        "purchase_order_total": po_total_num,
        "diferencia_pedido_monto": diff_po_val,
        "receipt_id": str(receipt.id) if receipt else None,
        "receipt_numero": receipt.numero if receipt else None,
        "estado_match": estado_match,
        "estado_matching": "match_perfecto" if match_perfecto_flag else "discrepancia_detectada",
        "match_pedido_exacto": abs(Decimal(str(diff_po_val))) <= TOLERANCIA_PRECIO_GS if po else False,
        "mensaje": mensaje,
        "bloqueada_para_pago": invoice.bloqueada_para_pago,
        "motivo_bloqueo": invoice.motivo_bloqueo,
        "total_facturado": float(total_facturado),
        "total_factura": float(total_facturado),
        "total_recibido_val": float(total_recibido_val),
        "total_calculado_recepcion": float(total_recibido_val),
        "total_discrepancia_monto": float(total_discrepancia_monto),
        "diferencia_total": float(total_discrepancia_monto),
        "monto_neto_a_pagar": float(max(Decimal("0"), total_facturado - total_discrepancia_monto)),
        "solicitud_nc": solicitud_nc_dict,
        "nc_request_generada": solicitud_nc_dict,
        "items": discrepancias_lines,
        "discrepancias": discrepancias_lines,
        "items_faltantes_po": items_faltantes_po,
    }


async def resolve_supplier_nc(
    db: AsyncSession,
    request_id: str,
    nc_recibida_numero: Optional[str] = None,
    nc_recibida_timbrado: Optional[str] = None,
    nc_recibida_monto: Optional[Decimal] = None,
    nc_recibida_fecha: Optional[date] = None,
    nc_recibida_cdc: Optional[str] = None,
    notas_credito: Optional[list[Any]] = None,
    observaciones: Optional[str] = None,
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Registra la entrega física/fiscal de una o más Notas de Crédito por parte del proveedor.

    Descuenta el monto de la factura en cuentas por pagar y, si el reclamo queda
    satisfecho de forma total o acumulada, libera la factura para que Tesorería pueda proceder al pago neto.
    """
    req_uuid = uuid.UUID(request_id)
    req_q = select(SupplierNcRequest).where(SupplierNcRequest.id == req_uuid)
    req_res = await db.execute(req_q)
    nc_req = req_res.scalar_one_or_none()

    if not nc_req:
        raise ValueError("Solicitud de Nota de Crédito no encontrada.")

    # Cargar factura
    inv_q = select(SupplierInvoice).where(SupplierInvoice.id == nc_req.invoice_id)
    inv_res = await db.execute(inv_q)
    invoice = inv_res.scalar_one_or_none()

    if not invoice:
        raise ValueError("Factura asociada a la solicitud no encontrada.")

    # Construir lista de NCs a aplicar
    nc_list: list[dict[str, Any]] = []
    if notas_credito and len(notas_credito) > 0:
        for item in notas_credito:
            if hasattr(item, "model_dump"):
                d = item.model_dump()
            elif isinstance(item, dict):
                d = item
            else:
                d = {
                    "numero": getattr(item, "numero"),
                    "timbrado": getattr(item, "timbrado"),
                    "monto": getattr(item, "monto"),
                    "fecha": getattr(item, "fecha", None),
                    "cdc": getattr(item, "cdc", None),
                }
            if Decimal(str(d.get("monto") or 0)) > 0:
                nc_list.append(d)
    elif nc_recibida_numero and nc_recibida_monto and Decimal(str(nc_recibida_monto)) > 0:
        nc_list.append({
            "numero": nc_recibida_numero,
            "timbrado": nc_recibida_timbrado or "",
            "monto": nc_recibida_monto,
            "fecha": nc_recibida_fecha or date.today(),
            "cdc": nc_recibida_cdc,
        })
    else:
        raise ValueError("Debe ingresar al menos una Nota de Crédito con monto mayor a 0.")

    nuevos_numeros: list[str] = []
    total_monto_agregado = Decimal("0")

    for nc_data in nc_list:
        n_num = str(nc_data["numero"]).strip()
        n_timb = str(nc_data.get("timbrado") or "").strip()
        n_monto = Decimal(str(nc_data["monto"]))
        n_fecha = nc_data.get("fecha") or date.today()
        n_cdc = nc_data.get("cdc")

        # 1. Crear o reutilizar la entidad fiscal formal SupplierCreditNote
        existing_nc_q = select(SupplierCreditNote).where(
            SupplierCreditNote.company_id == nc_req.company_id,
            SupplierCreditNote.supplier_id == nc_req.supplier_id,
            SupplierCreditNote.numero == n_num,
            SupplierCreditNote.timbrado == n_timb,
            SupplierCreditNote.cancelado == False,
        )
        existing_nc_res = await db.execute(existing_nc_q)
        credit_note = existing_nc_res.scalar_one_or_none()

        if not credit_note:
            credit_note = SupplierCreditNote(
                company_id=nc_req.company_id,
                supplier_id=nc_req.supplier_id,
                numero=n_num,
                numero_factura_origen=invoice.numero_factura,
                timbrado=n_timb,
                fecha=n_fecha,
                fecha_recepcion=date.today(),
                motivo=f"SNC {nc_req.numero_solicitud} - {nc_req.tipo_motivo or 'Diferencia en recepción'}",
                motivo_categoria="faltante_recepcion",
                impacto_contable="recuperacion_merma",
                monto=n_monto,
                saldo_disponible=Decimal("0"),  # Aplicada directamente a esta factura
                moneda=invoice.moneda or "PYG",
                observaciones=f"Generada por resolución de {nc_req.numero_solicitud} sobre factura {invoice.numero_factura}",
                cancelado=False,
            )
            db.add(credit_note)
            await db.flush()
        else:
            if not credit_note.numero_factura_origen:
                credit_note.numero_factura_origen = invoice.numero_factura
            credit_note.saldo_disponible = max(Decimal("0"), (credit_note.saldo_disponible or Decimal("0")) - n_monto)

        # 2. Registrar la aplicación formal de la NC a la factura en supplier_credit_note_applications
        db.add(SupplierCreditNoteApplication(
            company_id=nc_req.company_id,
            credit_note_id=credit_note.id,
            invoice_id=invoice.id,
            monto_aplicado=n_monto,
            observaciones=f"Compensación automática por resolución de {nc_req.numero_solicitud}",
        ))

        # Descontar del saldo pendiente de la factura
        invoice.saldo_pendiente = max(Decimal("0"), (invoice.saldo_pendiente or invoice.total) - n_monto)
        nuevos_numeros.append(n_num)
        total_monto_agregado += n_monto

    # 3. Calcular acumulado histórico total de NCs para esta factura
    nc_apps_q = select(func.coalesce(func.sum(SupplierCreditNoteApplication.monto_aplicado), 0)).where(
        SupplierCreditNoteApplication.invoice_id == invoice.id
    )
    # SQLAlchemy autoflush ya sincronizó las aplicaciones recién agregadas en la sesión
    total_acumulado_ncs = Decimal(str((await db.execute(nc_apps_q)).scalar() or 0))

    # Concatenar números de NC en nc_req.nc_recibida_numero
    numeros_existentes = [x.strip() for x in (nc_req.nc_recibida_numero or "").split(",") if x.strip()]
    for num in nuevos_numeros:
        if num not in numeros_existentes:
            numeros_existentes.append(num)

    nc_req.nc_recibida_numero = ", ".join(numeros_existentes)
    nc_req.nc_recibida_monto = total_acumulado_ncs
    nc_req.nc_recibida_fecha = nc_list[-1].get("fecha") or date.today()
    if nc_list[-1].get("timbrado"):
        nc_req.nc_recibida_timbrado = nc_list[-1]["timbrado"]
    if nc_list[-1].get("cdc"):
        nc_req.nc_recibida_cdc = nc_list[-1]["cdc"]
    nc_req.observaciones = f"{nc_req.observaciones or ''} | Resuelto con NCs: {', '.join(nuevos_numeros)} ({observaciones or ''})".strip()
    nc_req.resolved_at = datetime.now(timezone.utc)

    # 4. Evaluar si cubre el total reclamado
    if total_acumulado_ncs >= nc_req.monto_reclamado:
        nc_req.estado = "resuelta"
        invoice.monto_retenido_nc = Decimal("0")
        invoice.bloqueada_para_pago = False
        invoice.requiere_nc = False
        invoice.estado = "aprobada" if invoice.saldo_pendiente > 0 else "pagada"
        if user_id and _safe_uuid(user_id):
            invoice.approved_by = _safe_uuid(user_id)
        invoice.motivo_bloqueo = f"Liberada para pago: Notas de Crédito ({nc_req.nc_recibida_numero}) aplicadas por total {total_acumulado_ncs:,.0f} Gs."
        await _auto_close_po_if_sncs_resolved(
            db,
            nc_req.purchase_order_id or invoice.purchase_order_id,
            user_id,
            nc_req.numero_solicitud,
        )
    else:
        nc_req.estado = "entregada_parcial"
        rem = nc_req.monto_reclamado - total_acumulado_ncs
        invoice.monto_retenido_nc = rem
        invoice.motivo_bloqueo = f"Retención parcial restante de {rem:,.0f} Gs pendiente de NC complementaria (Recibido acumulado: {total_acumulado_ncs:,.0f} Gs)."

    await db.commit()

    return {
        "success": True,
        "solicitud_id": str(nc_req.id),
        "solicitud_numero": nc_req.numero_solicitud,
        "estado": nc_req.estado,
        "factura_id": str(invoice.id),
        "factura_numero": invoice.numero_factura,
        "nuevo_saldo_pendiente": float(invoice.saldo_pendiente),
        "bloqueada_para_pago": invoice.bloqueada_para_pago,
        "mensaje": f"Notas de Crédito ({', '.join(nuevos_numeros)}) aplicadas con éxito por {total_monto_agregado:,.0f} Gs. Nuevo saldo a pagar: {invoice.saldo_pendiente:,.0f} Gs."
    }
