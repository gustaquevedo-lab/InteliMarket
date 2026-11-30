"""Regulariza devoluciones (RMAs) pendientes o heredadas del sistema legacy.

Uso:
    ./.venv/bin/python scripts/regularizar_devoluciones_legacy.py            # dry-run (solo diagnóstico)
    ./.venv/bin/python scripts/regularizar_devoluciones_legacy.py --apply    # aplica regularización idempotente
"""

import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import func, select, text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api.src.auth.models import User
from api.src.db import async_session_factory
from api.src.inventory.models import Warehouse
from api.src.returns.models import Return, ReturnItem
from api.src.returns.schemas import ReturnApprove
from api.src.returns.service import NUMERO_FISCAL_RE, approve_return, reject_return
from api.src.sales.models import Sale


async def diagnose_and_regularize(apply: bool = False) -> None:
    async with async_session_factory() as db:
        res = await db.execute(
            select(Return)
            .where(func.lower(func.trim(Return.estado)) == "pendiente")
            .order_by(Return.created_at.asc())
        )
        pending = list(res.scalars().all())

        print(f"RMAs pendientes encontrados: {len(pending)}")
        if not pending:
            return

        # Usuario aprobador por defecto (admin/supervisor activo)
        u_res = await db.execute(
            select(User.id, User.nombre)
            .where(User.activo == True, User.rol.in_(["admin", "superadmin", "supervisor"]))
            .order_by(User.is_superadmin.desc(), User.created_at.asc())
            .limit(1)
        )
        approver_row = u_res.first()
        if not approver_row:
            u_res = await db.execute(select(User.id, User.nombre).where(User.activo == True).limit(1))
            approver_row = u_res.first()
        if not approver_row:
            raise RuntimeError("No se encontró ningún usuario activo para asignar como aprobador.")

        approver_id, approver_name = approver_row[0], approver_row[1]
        print(f"Aprobador fallback: {approver_name} ({approver_id})")

        approved_count = 0
        rejected_count = 0
        skipped_count = 0

        for ret in pending:
            reasons: list[str] = []
            if not ret.warehouse_id:
                reasons.append("warehouse_id=NULL")
            if not ret.aprobado_por:
                reasons.append("aprobado_por=NULL")
            if not ret.sale_id:
                reasons.append("sale_id=NULL")
            else:
                s_res = await db.execute(select(Sale.numero).where(Sale.id == ret.sale_id))
                sale_num = s_res.scalar_one_or_none()
                if not sale_num or not NUMERO_FISCAL_RE.match(sale_num):
                    reasons.append(f"venta sin nro fiscal ({sale_num or 'NULL'})")

            items_res = await db.execute(select(func.count(ReturnItem.id)).where(ReturnItem.return_id == ret.id))
            item_count = items_res.scalar() or 0
            if item_count == 0:
                reasons.append("sin_items")

            wh_id = ret.warehouse_id
            if not wh_id:
                wh_res = await db.execute(
                    select(Warehouse.id)
                    .where(Warehouse.company_id == ret.company_id, Warehouse.activo == True)
                    .order_by(Warehouse.es_principal.desc())
                    .limit(1)
                )
                wh_id = wh_res.scalar_one_or_none()

            diag = ", ".join(reasons) if reasons else "lista para aprobar (bloqueada antes por validación UUID/body)"
            print(f"  - {ret.numero} | total={ret.total} | items={item_count} | causas=[{diag}]")

            if not apply:
                continue

            if item_count == 0:
                await reject_return(db, str(ret.id), "Regularización legacy: RMA sin ítems registrados")
                rejected_count += 1
            elif not wh_id:
                print(f"    [OMITIDA] {ret.numero}: no existe depósito activo para company_id={ret.company_id}")
                skipped_count += 1
            else:
                payload = ReturnApprove(aprobado_por=str(approver_id), warehouse_id=wh_id)
                updated = await approve_return(db, str(ret.id), payload)
                if updated:
                    nc_info = getattr(updated, "nota_credito_numero", None) or getattr(updated, "nota_credito_error", None) or "sin NC"
                    print(f"    [APROBADA] {ret.numero} -> {nc_info}")
                    approved_count += 1
                else:
                    skipped_count += 1

        if apply:
            await db.commit()
            print(f"\nRegularización aplicada: {approved_count} aprobadas, {rejected_count} rechazadas (sin ítems), {skipped_count} omitidas.")
        else:
            await db.rollback()
            print("\nDry-run finalizado (sin cambios en BD). Ejecute con --apply para regularizar.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Regularizar devoluciones legacy/pendientes")
    parser.add_argument("--apply", action="store_true", help="Aplica los cambios en base de datos")
    args = parser.parse_args()
    asyncio.run(diagnose_and_regularize(apply=args.apply))


if __name__ == "__main__":
    main()
