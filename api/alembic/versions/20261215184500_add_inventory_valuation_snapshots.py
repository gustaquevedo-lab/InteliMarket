"""Add inventory_valuation_snapshots with official legacy month-end closings (Jan-Jul 2026).

Revision ID: 20261215184500
Revises: 20261215122000
Create Date: 2026-12-15 18:45:00
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261215184500"
down_revision = "20261215122000"
branch_labels = None
depends_on = None

_COMPANY_ID = "00000000-0000-0000-0000-000000000010"
_LEGACY_CLOSINGS = [
    ("2026-01-31", 2380885012),
    ("2026-02-28", 2267793164),
    ("2026-03-31", 2253566741),
    ("2026-04-30", 2255252569),
    ("2026-05-31", 2096838027),
    ("2026-06-30", 1998009991),
    ("2026-07-31", 1697829372),
]


def upgrade() -> None:
    op.create_table(
        "inventory_valuation_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("fecha_corte", sa.Date(), nullable=False),
        sa.Column("total_valor", sa.Numeric(18, 2), nullable=False),
        sa.Column("origen", sa.String(40), nullable=False, server_default="legacy_oficial"),
        sa.Column("nota", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.UniqueConstraint("company_id", "fecha_corte", name="uq_inv_val_snap_company_date"),
    )
    op.create_index("ix_inv_val_snap_company_date", "inventory_valuation_snapshots", ["company_id", "fecha_corte"])

    for fecha, total in _LEGACY_CLOSINGS:
        op.execute(
            sa.text(
                "INSERT INTO inventory_valuation_snapshots (company_id, fecha_corte, total_valor, origen, nota) "
                "VALUES (CAST(:cid AS uuid), CAST(:fc AS date), :tot, 'legacy_oficial', 'Cierre oficial sistema legacy')"
            ).bindparams(cid=_COMPANY_ID, fc=fecha, tot=total)
        )


def downgrade() -> None:
    op.drop_index("ix_inv_val_snap_company_date", table_name="inventory_valuation_snapshots")
    op.drop_table("inventory_valuation_snapshots")
