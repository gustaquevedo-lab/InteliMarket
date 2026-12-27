"""Columnas de texto mas cortas en la base que en el modelo: guardar un ajuste de inventario, cerrar un conteo o retener una
factura de compra con diferencia daba siempre error. Ampliar un varchar no reescribe la tabla.

Revision ID: 20261227120000
Revises: 20261227110000
Create Date: 2026-12-27
"""
from alembic import op

revision = "20261227120000"
down_revision = "20261227110000"
branch_labels = None
depends_on = None

COLUMNAS = [  # tabla, columna, largo del modelo (0 = texto libre)
    ("supermer_rotiseria_recipes", "area", 30),
    ("supermer_rotiseria_recipes", "holding_method", 20),
    ("supermer_rotiseria_plans", "estado", 20),
    ("supermer_rotiseria_temp_logs", "tipo", 20),
    ("supermer_haccp_critical_points", "tipo", 30),
    ("supermer_haccp_critical_points", "riesgo", 20),
    ("supermer_dsd_schedules", "tipo_carga", 20),
    ("supermer_dsd_schedules", "estado", 20),
    ("supermer_dsd_receivings", "temp_check_method", 20),
    ("supermer_dsd_receivings", "estado", 20),
    ("supermer_count_sessions", "codigo", 50),
    ("supermer_count_sessions", "area", 100),
    ("supermer_count_sessions", "estado", 20),
    ("supermer_supplier_returns", "estado", 20),
    ("supermer_supplier_return_items", "motivo", 30),
    ("supermer_price_zones", "tipo", 20),
    ("supermer_audit_templates", "area", 20),
    ("supermer_audit_templates", "schedule", 20),
    ("supermer_audit_template_items", "tipo_respuesta", 20),
    ("supermer_equipment", "categoria", 30),
    ("supermer_equipment_schedules", "tipo", 20),
    ("supermer_equipment_schedules", "prioridad", 20),
    ("supermer_equipment_work_orders", "tipo", 20),
    ("supermer_equipment_work_orders", "prioridad", 20),
    ("supermer_equipment_work_orders", "estado", 20),
    ("sales_orders", "origen", 50),
    ("scale_configs", "marca", 20),
    ("scale_configs", "protocolo", 20),
    ("scale_configs", "conexion", 20),
    ("supplier_invoices", "estado", 50),
    ("supplier_invoices", "concepto", 0),
    ("supplier_invoice_payments", "referencia", 0),
    ("supplier_invoice_payments", "comprobante_url", 0),
    ("warehouses", "codigo", 20),
    ("warehouses", "tipo", 30),
    ("inventory_adjustments", "codigo", 30),
    ("inventory_adjustments", "motivo", 120),
    ("inventory_adjustments", "estado", 30),
    ("whatsapp_conversations", "status", 20),
    ("whatsapp_messages", "direction", 20),
    ("whatsapp_messages", "status", 20),
    ("whatsapp_campaigns", "status", 20),
    ("whatsapp_campaign_recipients", "status", 20),
    ("whatsapp_automation_rules", "trigger_event", 50),
    ("customers", "ruc", 20),
    ("customers", "condicion_iva", 50),
    ("sales", "vendedor_codigo", 20),
    ("sales", "vendedor_nombre", 150),
    ("promotions", "tipo", 30),
    ("finance_recommendations", "monto_relacionado", 120),
    ("products", "segmento_paresa", 100),
    ("accounts_receivable", "estado", 30),
]


def upgrade() -> None:
    op.execute("ALTER TABLE IF EXISTS public.scale_configs ADD COLUMN IF NOT EXISTS categorias_ids JSONB NOT NULL DEFAULT '[]'")
    for tabla, col, n in COLUMNAS:
        tipo = f"varchar({n})" if n else "text"
        op.execute(
            f"""DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '{tabla}'
                           AND column_name = '{col}' AND data_type = 'character varying'
                           AND ({n} = 0 OR character_maximum_length < {n})) THEN
                    ALTER TABLE public.{tabla} ALTER COLUMN {col} TYPE {tipo};
                END IF;
            END $$""")


def downgrade() -> None:
    pass  # achicar podria cortar datos
