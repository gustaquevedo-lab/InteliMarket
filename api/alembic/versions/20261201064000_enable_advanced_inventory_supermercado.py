"""Enable advanced_inventory feature for supermercado tenants.

Revision ID: 20261201064000
Revises: 20261128093000
Create Date: 2026-12-01 06:40:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261201064000"
down_revision = "20261128093000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE tenants
        SET config = jsonb_set(
            COALESCE(config, '{}'::jsonb),
            '{enabled_features}',
            (
                COALESCE(config->'enabled_features', '[]'::jsonb)
                || '["advanced_inventory"]'::jsonb
            )
        )
        WHERE (config->>'vertical_slug' = 'supermercado' OR id = '00000000-0000-0000-0000-000000000001')
          AND config ? 'enabled_features'
          AND NOT (config->'enabled_features' @> '["advanced_inventory"]'::jsonb);
    """))


def downgrade() -> None:
    op.execute(sa.text("""
        UPDATE tenants
        SET config = jsonb_set(
            config,
            '{enabled_features}',
            COALESCE(
                (
                    SELECT jsonb_agg(elem)
                    FROM jsonb_array_elements(config->'enabled_features') AS elem
                    WHERE elem::text <> '"advanced_inventory"'
                ),
                '[]'::jsonb
            )
        )
        WHERE (config->>'vertical_slug' = 'supermercado' OR id = '00000000-0000-0000-0000-000000000001')
          AND config ? 'enabled_features';
    """))
