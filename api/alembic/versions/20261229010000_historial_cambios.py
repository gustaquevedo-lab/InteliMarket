"""11-14: antes y después de cada cambio en clientes, productos, precios, límites y permisos, con quién y cuándo.

Lo escribe un disparador, así alcanza a toda pantalla y carga masiva. Solo anota si la conexión lleva la persona
(`app.usuario`, la pone el servidor en empresas con control estricto): la sincronización no deja rastro.
De la clave de un usuario se anota que cambió, nunca el valor."""
from alembic import op

revision = "20261229010000"
down_revision = "20261229000000"
branch_labels = None
depends_on = None

# tabla: (columna que identifica la ficha, columna que aclara cuál renglón)
TABLAS = {
    "customers": ("id", ""), "products": ("id", ""), "suppliers": ("id", ""), "employees": ("id", ""), "users": ("id", ""),
    "price_list_items": ("product_id", "price_list_id"), "sp_tiered_prices": ("product_id", "price_list_id"), "customer_price_rules": ("customer_id", ""),
    "credit_accounts": ("customer_id", ""), "customer_credit_limits": ("customer_id", ""),
    "rbac_role_permissions": ("role_id", "permission_id"), "rbac_user_roles": ("user_id", "role_id"),
}


def upgrade() -> None:
    op.execute("""
        CREATE TABLE IF NOT EXISTS historial_cambios (
            id BIGSERIAL PRIMARY KEY, company_id UUID, tabla VARCHAR(40) NOT NULL, registro UUID, renglon UUID,
            accion VARCHAR(10) NOT NULL, cambios JSONB NOT NULL, usuario_id UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
    op.execute("CREATE INDEX IF NOT EXISTS ix_historial_fecha ON historial_cambios (company_id, created_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_historial_registro ON historial_cambios (registro, created_at DESC)")
    op.execute("""
        CREATE OR REPLACE FUNCTION anotar_cambio() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE
            ocultos text[] := ARRAY['password_hash', 'mfa_secret', 'pos_pin_hash'];
            sobran text[] := ARRAY['id', 'company_id', 'tenant_id', 'moneda', 'created_at', 'updated_at', 'saldo_disponible', 'saldo_utilizado', 'credito_usado', 'limite_disponible', 'scoring',
                                   'costo_promedio', 'ultimo_costo', 'costo_landed', 'ia_analisis', 'last_login', 'current_session_id', 'pos_pin_updated_at'];
            v jsonb := CASE WHEN TG_OP = 'INSERT' THEN '{}'::jsonb ELSE to_jsonb(OLD) END;
            n jsonb := CASE WHEN TG_OP = 'DELETE' THEN '{}'::jsonb ELSE to_jsonb(NEW) END;
            fila jsonb := v || n;
            c jsonb;
        BEGIN
            SELECT jsonb_object_agg(k, CASE WHEN k = ANY(ocultos) THEN '["***", "***"]'::jsonb ELSE jsonb_build_array(v -> k, n -> k) END) INTO c
            FROM jsonb_object_keys(fila) k
            WHERE NOT k = ANY(sobran) AND COALESCE(v -> k, 'null') IS DISTINCT FROM COALESCE(n -> k, 'null');
            IF c IS NOT NULL THEN
                INSERT INTO historial_cambios (company_id, tabla, registro, renglon, accion, cambios, usuario_id)
                VALUES (NULLIF(current_setting('app.empresa', true), '')::uuid, TG_TABLE_NAME, (fila ->> TG_ARGV[0])::uuid, (fila ->> NULLIF(TG_ARGV[1], ''))::uuid,
                        CASE TG_OP WHEN 'INSERT' THEN 'alta' WHEN 'DELETE' THEN 'baja' ELSE 'cambio' END, c, current_setting('app.usuario', true)::uuid);
            END IF;
            RETURN NULL;
        END $$""")
    for tabla, (registro, renglon) in TABLAS.items():
        op.execute(f"DROP TRIGGER IF EXISTS trg_historial ON {tabla}")
        op.execute(f"""CREATE TRIGGER trg_historial AFTER INSERT OR UPDATE OR DELETE ON {tabla} FOR EACH ROW
            WHEN (COALESCE(current_setting('app.usuario', true), '') <> '') EXECUTE FUNCTION anotar_cambio('{registro}', '{renglon}')""")


def downgrade() -> None:
    for tabla in TABLAS:
        op.execute(f"DROP TRIGGER IF EXISTS trg_historial ON {tabla}")
    op.execute("DROP FUNCTION IF EXISTS anotar_cambio()")
    op.execute("DROP TABLE IF EXISTS historial_cambios")
