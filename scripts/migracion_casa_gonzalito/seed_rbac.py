#!/usr/bin/env python3
"""Siembra roles, permisos y asignaciones RBAC idempotentes para Casa Gonzalito (reglas 11-09, 11-10, 02-12, 04-11).

Uso:
  /home/intellihouse/intelimarket/.venv/bin/python scripts/migracion_casa_gonzalito/seed_rbac.py
"""
import asyncio
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import select
from api.src.db import async_session_factory
from api.src.tenants import models as _tenants_models  # noqa: F401
from api.src.auth.models import User
from api.src.rbac.models import Permission, Role, RolePermission, UserRole

TENANT_ID = UUID("00000000-0000-0000-0000-000000000001")

PERMISSIONS = [
    ("customers:view", "Ver clientes", "customers"),
    ("customers:write", "Crear y editar clientes", "customers"),
    ("customers:delete", "Eliminar clientes", "customers"),
    ("customers:credit_limit", "Modificar límite y condición de crédito", "customers"),
    ("products:view", "Ver productos", "products"),
    ("products:write", "Crear y editar productos y categorías", "products"),
    ("products:delete", "Eliminar productos y variantes", "products"),
    ("price_lists:write", "Modificar listas de precio", "price_lists"),
    ("companies:write", "Modificar datos fiscales y timbrado de empresa", "companies"),
    ("ruta_caja:operate", "Abrir y cerrar sesiones de caja de ruta", "ruta_caja"),
    ("ruta_caja:authorize", "Autorizar, observar o rechazar liquidaciones de ruta", "ruta_caja"),
    ("ruta_caja:deposit", "Registrar depósitos bancarios de tesorería", "ruta_caja"),
    ("credit:approve", "Aprobar pedidos retenidos por crédito", "credit"),
    ("backups:view", "Listar y descargar respaldos", "backups"),
    ("backups:create", "Crear respaldos manuales", "backups"),
    ("backups:restore", "Administrar y borrar respaldos", "backups"),
    ("sueldok:view", "Consultar integración SueldOK", "sueldok"),
    ("reports:view", "Consultar reportes ejecutivos", "reports"),
    ("inventory:adjust", "Ajustar stock e inventario", "inventory"),
    ("inventory:transfer", "Transferir mercadería entre depósitos", "inventory"),
    ("inventory:cycle_count", "Realizar conteos cíclicos", "inventory"),
    ("purchases:receive", "Recibir compras de proveedores", "purchases"),
    ("sales:write", "Emitir facturas y notas de crédito", "sales"),
    ("orders:create", "Crear pedidos de venta en campo", "orders"),
    ("orders:manage", "Cambiar estado de pedidos y editar pedidos ajenos", "orders"),
    ("viajes:operate", "Armar, confirmar y facturar viajes", "viajes"),
    ("sales:cancel", "Anular ventas", "sales"),
    ("accounting:write", "Registrar asientos contables y cierres", "accounting"),
    ("users:manage", "Administrar usuarios y roles", "users"),
]

ALL_PERM_NAMES = [p[0] for p in PERMISSIONS]

ROLES = {
    "Administrador": ("Acceso total al tenant", True, ALL_PERM_NAMES),
    "Gerente Comercial": (
        "Gestión comercial, clientes, crédito y reportes",
        True,
        [
            "customers:view", "customers:write", "customers:delete", "customers:credit_limit",
            "products:view", "price_lists:write", "credit:approve", "ruta_caja:authorize",
            "reports:view", "sueldok:view", "orders:create", "orders:manage", "viajes:operate", "sales:cancel",
        ],
    ),
    "Supervisor": (
        "Supervisión de rutas, cajas y crédito",
        True,
        [
            "customers:view", "products:view", "credit:approve",
            "ruta_caja:operate", "ruta_caja:authorize", "reports:view", "orders:create",
            "orders:manage", "viajes:operate", "sales:cancel",
        ],
    ),
    "Vendedor": (
        "Preventa en campo: solo lectura de clientes/productos y creación de pedidos",
        True,
        ["customers:view", "products:view", "orders:create"],
    ),
    "Facturación": (
        "Emisión de facturas y notas de crédito",
        False,
        ["customers:view", "products:view", "sales:write", "reports:view",
         "orders:manage", "viajes:operate", "sales:cancel"],
    ),
    "Caja y Tesorería": (
        "Rendición, cierre de caja y depósitos bancarios",
        False,
        ["customers:view", "ruta_caja:operate", "ruta_caja:authorize", "ruta_caja:deposit", "reports:view"],
    ),
    "Depósito": (
        "Recepción, traslados y conteos de mercadería",
        False,
        ["products:view", "purchases:receive", "inventory:transfer", "inventory:cycle_count",
         "orders:manage", "viajes:operate"],
    ),
    "Compras": (
        "Órdenes de compra, costos y precios",
        False,
        ["products:view", "products:write", "price_lists:write", "purchases:receive", "reports:view"],
    ),
    "Contabilidad": (
        "Asientos, libros fiscales y reportes contables",
        False,
        ["customers:view", "products:view", "accounting:write", "reports:view"],
    ),
    "Créditos": (
        "Evaluación y aprobación de límites y pedidos retenidos",
        False,
        ["customers:view", "customers:credit_limit", "credit:approve", "reports:view"],
    ),
}

USER_ROL_MAP = {
    "super_admin": "Administrador",
    "admin": "Administrador",
    "gerente_comercial": "Gerente Comercial",
    "supervisor": "Supervisor",
    "vendedor": "Vendedor",
}


async def main() -> None:
    async with async_session_factory() as db:
        # 1. Permisos
        existing_perms = {
            p.name: p for p in (await db.execute(select(Permission))).scalars().all()
        }
        for name, desc, module in PERMISSIONS:
            if name not in existing_perms:
                perm = Permission(name=name, description=desc, module=module)
                db.add(perm)
                existing_perms[name] = perm
        await db.flush()

        # 2. Roles
        existing_roles = {
            r.name: r for r in (await db.execute(select(Role))).scalars().all()
        }
        for rname, (desc, is_sys, _) in ROLES.items():
            if rname not in existing_roles:
                role = Role(name=rname, description=desc, is_system=is_sys, is_default=(rname == "Vendedor"))
                db.add(role)
                existing_roles[rname] = role
        await db.flush()

        # 3. Role -> Permissions
        existing_rp = {
            (rp.tenant_id, rp.role_id, rp.permission_id)
            for rp in (await db.execute(select(RolePermission).where(RolePermission.tenant_id == TENANT_ID))).scalars().all()
        }
        rp_added = 0
        for rname, (_, _, perm_names) in ROLES.items():
            role_id = existing_roles[rname].id
            for pname in perm_names:
                pid = existing_perms[pname].id
                key = (TENANT_ID, role_id, pid)
                if key not in existing_rp:
                    db.add(RolePermission(tenant_id=TENANT_ID, role_id=role_id, permission_id=pid))
                    existing_rp.add(key)
                    rp_added += 1
        await db.flush()

        # 4. User -> Role
        users = (await db.execute(select(User))).scalars().all()
        existing_ur = {
            (ur.user_id, ur.tenant_id, ur.role_id)
            for ur in (await db.execute(select(UserRole).where(UserRole.tenant_id == TENANT_ID))).scalars().all()
        }
        ur_added = 0
        for u in users:
            target_role = USER_ROL_MAP.get(u.rol)
            if not target_role:
                continue
            role_id = existing_roles[target_role].id
            key = (u.id, TENANT_ID, role_id)
            if key not in existing_ur:
                db.add(UserRole(user_id=u.id, tenant_id=TENANT_ID, role_id=role_id))
                existing_ur.add(key)
                ur_added += 1

        await db.commit()
        print(
            f"RBAC OK: perms={len(existing_perms)} roles={len(existing_roles)} "
            f"role_perms_added={rp_added} user_roles_added={ur_added}"
        )


if __name__ == "__main__":
    asyncio.run(main())
