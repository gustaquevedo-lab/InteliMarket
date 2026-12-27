"""Permisos que el sistema exige y no existian en el catalogo: nadie que no fuera Administrador podia crear compras,
proveedores, listas de precio ni aprobar ajustes de inventario.

Completa solo los roles que todavia no tienen usuarios; Gerente Comercial, Supervisor y Vendedor los define el dueño.

Revision ID: 20261227110000
Revises: 20261227100000
Create Date: 2026-12-27
"""
from alembic import op

revision = "20261227110000"
down_revision = "20261227100000"
branch_labels = None
depends_on = None

_ES_DISTRIBUIDORA = "t.config ->> 'vertical_slug' = 'distribuidora'"
PERMISOS = [
    ("branches:create", "Crear sucursales"), ("branches:update", "Actualizar sucursales"),
    ("crm:campaigns", "Gestionar campañas"), ("crm:create", "Crear clientes en CRM"), ("crm:update", "Editar clientes en CRM"),
    ("customers:update", "Actualizar clientes"), ("fiscal:configure", "Configurar timbrados, secuencias y notas fiscales"),
    ("integrations:configure", "Configurar integraciones"),
    ("inventory:approve_gerencia", "Primera firma de ajustes y conteos de inventario"),
    ("inventory:approve_administracion", "Segunda firma de ajustes y conteos: mueve el stock y asienta"),
    ("label_printing:manage", "Imprimir y gestionar etiquetas"), ("mermas:approve", "Aprobar o rechazar mermas"),
    ("pack_barcodes:manage", "Gestionar códigos de barra de caja"), ("price_lists:manage", "Gestionar listas de precios"),
    ("products:edit_cost", "Editar el costo de un producto"), ("products:edit_price", "Editar el precio de un producto"),
    ("products:update", "Actualizar productos"), ("purchases:approve", "Aprobar compras"), ("purchases:create", "Crear compras"),
    ("reports:export", "Exportar reportes"), ("reports:fiscal", "Ver libros fiscales"), ("salon:manage", "Gestionar operaciones de salón"),
    ("suppliers:create", "Crear proveedores"), ("suppliers:update", "Actualizar proveedores"), ("suppliers:delete", "Eliminar proveedores"),
]
ROLES = {
    "Compras": ["purchases:create", "purchases:approve", "suppliers:create", "suppliers:update", "products:update", "products:edit_cost", "reports:export"],
    "Contabilidad": ["reports:export", "reports:fiscal"],
    "Créditos": ["customers:update"],
    "Depósito": ["pack_barcodes:manage", "label_printing:manage"],
    "Facturación": ["customers:update", "reports:export"],
}


def _q(s):
    return "'" + s.replace("'", "''") + "'"


def upgrade() -> None:
    vals = ", ".join(f"({_q(n)}, {_q(d)}, {_q(n.split(':')[0])})" for n, d in PERMISOS)
    op.execute(
        f"""INSERT INTO rbac_permissions (name, description, module)
            SELECT v.name, v.description, v.module FROM (VALUES {vals}) AS v(name, description, module)
            WHERE EXISTS (SELECT 1 FROM tenants t WHERE {_ES_DISTRIBUIDORA})
            ON CONFLICT (name) DO NOTHING""")
    pares = ", ".join(f"({_q(r)}, {_q(p)})" for r, ps in ROLES.items() for p in ps)
    op.execute(
        f"""INSERT INTO rbac_role_permissions (tenant_id, role_id, permission_id)
            SELECT t.id, r.id, p.id FROM tenants t
            CROSS JOIN (VALUES {pares}) AS v(rol, permiso)
            JOIN rbac_roles r ON r.name = v.rol
            JOIN rbac_permissions p ON p.name = v.permiso
            WHERE {_ES_DISTRIBUIDORA} AND NOT EXISTS (SELECT 1 FROM rbac_user_roles u WHERE u.role_id = r.id)
            ON CONFLICT DO NOTHING""")


def downgrade() -> None:
    op.execute("DELETE FROM rbac_role_permissions WHERE permission_id IN (SELECT id FROM rbac_permissions WHERE name IN (" + ", ".join(_q(n) for n, _ in PERMISOS) + "))")
    op.execute("DELETE FROM rbac_permissions WHERE name IN (" + ", ".join(_q(n) for n, _ in PERMISOS) + ")")
