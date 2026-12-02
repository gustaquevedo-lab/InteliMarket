"""Add section commission configs/members and fixed product commission fields.

Revision ID: 20261202101500
Revises: 20261201100000
Create Date: 2026-12-02 10:15:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261202101500"
down_revision = "20261201100000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("commission_rules", sa.Column("monto_fijo", sa.Numeric(15, 0), nullable=True))

    op.add_column("sales_commissions", sa.Column("tipo_origen", sa.String(60), server_default="venta", nullable=True))
    op.add_column("sales_commissions", sa.Column("section_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("sales_commissions", sa.Column("product_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("sales_commissions", sa.Column("periodo", sa.String(20), nullable=True))
    op.add_column("sales_commissions", sa.Column("cantidad", sa.Numeric(12, 3), nullable=True))

    op.create_index("ix_sales_commissions_section_id", "sales_commissions", ["section_id"])
    op.create_index("ix_sales_commissions_product_id", "sales_commissions", ["product_id"])
    op.create_index("ix_sales_commissions_periodo", "sales_commissions", ["periodo"])

    op.create_table(
        "section_commission_configs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column(
            "section_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("product_sections.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("meta_venta", sa.Numeric(15, 0), nullable=False, server_default="0"),
        sa.Column("meta_rentabilidad_pct", sa.Numeric(5, 2), nullable=False, server_default="0"),
        sa.Column(
            "escalas",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text(
                '\'[{"min_cumplimiento_pct": 80, "porcentaje_comision": 0.5}, '
                '{"min_cumplimiento_pct": 100, "porcentaje_comision": 1.0}, '
                '{"min_cumplimiento_pct": 120, "porcentaje_comision": 1.5}]\'::jsonb'
            ),
        ),
        sa.Column("activo", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "section_id", name="uq_section_commission_config"),
    )

    op.create_table(
        "section_commission_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column(
            "config_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("section_commission_configs.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("rol_en_seccion", sa.String(60), nullable=False, server_default="Responsable"),
        sa.Column("porcentaje_reparto", sa.Numeric(5, 2), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("section_commission_members")
    op.drop_table("section_commission_configs")
    op.drop_index("ix_sales_commissions_periodo", table_name="sales_commissions")
    op.drop_index("ix_sales_commissions_product_id", table_name="sales_commissions")
    op.drop_index("ix_sales_commissions_section_id", table_name="sales_commissions")
    op.drop_column("sales_commissions", "cantidad")
    op.drop_column("sales_commissions", "periodo")
    op.drop_column("sales_commissions", "product_id")
    op.drop_column("sales_commissions", "section_id")
    op.drop_column("sales_commissions", "tipo_origen")
    op.drop_column("commission_rules", "monto_fijo")
