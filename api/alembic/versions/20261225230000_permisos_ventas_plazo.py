"""Permisos de pedidos/viajes/anulación, plazo del pedido y controles por empresa.

Revision ID: 20261225230000
Revises: 20261225220000
Create Date: 2026-12-25
"""
from alembic import op

revision = "20261225230000"
down_revision = "20261225220000"
branch_labels = None
depends_on = None

# Solo toca instalaciones con un tenant distribuidora (Supermercado queda igual).
_ES_DISTRIBUIDORA = "t.config ->> 'vertical_slug' = 'distribuidora'"


def upgrade() -> None:
    op.execute("ALTER TABLE sales_orders ADD COLUMN IF NOT EXISTS plazo_dias SMALLINT")
    op.execute(
        f"""
        UPDATE companies c
        SET config = jsonb_build_object('ventas_control_estricto', true, 'ruc_repetido_permitido', true)
                     || COALESCE(c.config, '{{}}'::jsonb)
        WHERE EXISTS (SELECT 1 FROM tenants t WHERE {_ES_DISTRIBUIDORA}
                      AND (c.tenant_id = t.id OR c.tenant_id IS NULL))
        """
    )
    op.execute(
        f"""
        INSERT INTO rbac_permissions (name, description, module)
        SELECT v.name, v.description, v.module
        FROM (VALUES
            ('orders:manage', 'Cambiar estado de pedidos y editar pedidos ajenos', 'orders'),
            ('viajes:operate', 'Armar, confirmar y facturar viajes', 'viajes'),
            ('sales:cancel', 'Anular ventas', 'sales')
        ) AS v(name, description, module)
        WHERE EXISTS (SELECT 1 FROM tenants t WHERE {_ES_DISTRIBUIDORA})
        ON CONFLICT (name) DO NOTHING
        """
    )
    op.execute(
        f"""
        INSERT INTO rbac_role_permissions (tenant_id, role_id, permission_id)
        SELECT t.id, r.id, p.id
        FROM tenants t
        CROSS JOIN (VALUES
            ('Administrador', 'orders:manage'), ('Administrador', 'viajes:operate'), ('Administrador', 'sales:cancel'),
            ('Gerente Comercial', 'orders:manage'), ('Gerente Comercial', 'viajes:operate'), ('Gerente Comercial', 'sales:cancel'),
            ('Supervisor', 'orders:manage'), ('Supervisor', 'viajes:operate'), ('Supervisor', 'sales:cancel'),
            ('Facturación', 'orders:manage'), ('Facturación', 'viajes:operate'), ('Facturación', 'sales:cancel'),
            ('Depósito', 'orders:manage'), ('Depósito', 'viajes:operate')
        ) AS v(rol, permiso)
        JOIN rbac_roles r ON r.name = v.rol
        JOIN rbac_permissions p ON p.name = v.permiso
        WHERE {_ES_DISTRIBUIDORA}
        ON CONFLICT DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("UPDATE companies SET config = config - 'ventas_control_estricto' - 'ruc_repetido_permitido'")
    op.execute("ALTER TABLE sales_orders DROP COLUMN IF EXISTS plazo_dias")
