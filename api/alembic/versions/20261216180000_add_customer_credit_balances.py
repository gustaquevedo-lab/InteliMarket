"""add customer_credit_balances table

Revision ID: 20261216180000
Revises: 20261216090000
Create Date: 2026-12-16 18:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261216180000"
down_revision = "20261216090000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_credit_balances",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("company_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("payment_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("numero_recibo", sa.String(length=60), nullable=True),
        sa.Column("monto_original", sa.Numeric(precision=15, scale=0), nullable=False),
        sa.Column("monto_disponible", sa.Numeric(precision=15, scale=0), nullable=False),
        sa.Column("estado", sa.String(length=40), server_default="retenido_por_cheque", nullable=False),
        sa.Column("notas", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"]),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.ForeignKeyConstraint(["payment_id"], ["receivable_payments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_customer_credit_balances_company_id", "customer_credit_balances", ["company_id"])
    op.create_index("ix_customer_credit_balances_customer_id", "customer_credit_balances", ["customer_id"])
    op.create_index("ix_customer_credit_balances_payment_id", "customer_credit_balances", ["payment_id"])


def downgrade() -> None:
    op.drop_index("ix_customer_credit_balances_payment_id", table_name="customer_credit_balances")
    op.drop_index("ix_customer_credit_balances_customer_id", table_name="customer_credit_balances")
    op.drop_index("ix_customer_credit_balances_company_id", table_name="customer_credit_balances")
    op.drop_table("customer_credit_balances")
