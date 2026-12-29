"""Registro de auditoría que faltaba en esta base y tipos de InteliEntregas como los declara el modelo

Revision ID: 20261229085000
Revises: 20261229080000
"""
from alembic import op

revision = "20261229085000"
down_revision = "20261229080000"
branch_labels = None
depends_on = None

# tabla, columna, tipo. En esta base nacieron varchar: toda comparación fallaba ("varchar = deliverystatus")
TIPOS = (("intelientregas_drivers", "status", "driverstatus"), ("intelientregas_vehicles", "tipo", "vehicletype"),
         ("intelientregas_deliveries", "estado", "deliverystatus"), ("intelientregas_deliveries", "prioridad", "deliverypriority"),
         ("intelientregas_delivery_proofs", "tipo", "prooftype"), ("intelientregas_vehicle_maintenance", "tipo", "maintenancetype"),
         ("intelientregas_vehicle_maintenance", "status", "maintenancestatus"), ("intelientregas_vehicle_fuel", "tipo", "fueltype"),
         ("intelientregas_checklist_items", "categoria", "checklistcategory"),
         ("deliveries", "estado", "deliverystatus"))


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS audit_logs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(), company_id uuid NOT NULL, user_id uuid,
            accion varchar(50) NOT NULL, entidad varchar(50) NOT NULL, entidad_id uuid,
            datos_anteriores jsonb, datos_nuevos jsonb, ip_address inet, user_agent text,
            created_at timestamptz DEFAULT now())""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_audit_logs_company_id ON audit_logs (company_id, created_at)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_audit_logs_entidad_id ON audit_logs (entidad_id)")
    for v in ("assigned", "picked_up", "failed", "returned"):  # el tipo lo comparten logistics e InteliEntregas
        op.execute(f"ALTER TYPE deliverystatus ADD VALUE IF NOT EXISTS '{v}'")
    for tabla, col, tipo in TIPOS:
        op.execute(f"""
            DO $$ DECLARE d text; BEGIN
              SELECT substring(column_default from '''([a-z_]+)''') INTO d FROM information_schema.columns
               WHERE table_schema = 'public' AND table_name = '{tabla}' AND column_name = '{col}' AND udt_name = 'varchar';
              IF FOUND THEN
                ALTER TABLE {tabla} ALTER COLUMN {col} DROP DEFAULT;
                ALTER TABLE {tabla} ALTER COLUMN {col} TYPE {tipo} USING {col}::{tipo};
                IF d IS NOT NULL THEN EXECUTE format('ALTER TABLE {tabla} ALTER COLUMN {col} SET DEFAULT %L::{tipo}', d); END IF;
              END IF;
            END $$""")


def downgrade() -> None:
    pass  # la tabla puede tener registros y los tipos son los que el modelo siempre declaró
