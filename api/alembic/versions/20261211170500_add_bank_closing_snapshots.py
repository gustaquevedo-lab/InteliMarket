"""Add bank_closing_snapshots table and seed Aug-Nov 2026 official bank extracts.

Revision ID: 20261211170500
Revises: 20261211164000
Create Date: 2026-12-11 17:05:00
"""

from alembic import op
import sqlalchemy as sa

revision = "20261211170500"
down_revision = "20261211164000"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        CREATE TABLE IF NOT EXISTS bank_closing_snapshots (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            company_id UUID NOT NULL,
            year INT NOT NULL,
            month INT NOT NULL,
            bank_account_id UUID NOT NULL REFERENCES bank_accounts(id) ON DELETE CASCADE,
            saldo_extracto NUMERIC(15, 0) NOT NULL,
            fuente VARCHAR(100) NOT NULL DEFAULT 'Extracto oficial Excel',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            CONSTRAINT uq_bank_closing_snapshot UNIQUE (company_id, year, month, bank_account_id)
        );
    """))

    # Seed official bank extract balances for Aug-Nov 2026 without altering bank_accounts.saldo_actual
    cid = "00000000-0000-0000-0000-000000000010"
    interfisa_cte = "a8835482-cdb6-40d2-9310-1ac67936425b"
    interfisa_aho = "3b7d6fb5-0b21-4b94-b793-4d0f88d7e51a"
    cont_cte = "5d3f3160-e963-4564-bdae-c864b217d79c"
    cont_din = "ad6991e3-281d-49b8-aee7-65a00d421214"
    cont_plug = "2fe1c1ec-d3c8-4446-ab85-5239a4418e1c"

    rows = [
        # Agosto 2026 (Total 169.432.947)
        (2026, 8, interfisa_cte, 40238158),
        (2026, 8, interfisa_aho, 31987133),
        (2026, 8, cont_cte, 79937530),
        (2026, 8, cont_din, 8497854),
        (2026, 8, cont_plug, 8772272),
        # Septiembre 2026 (Total 82.527.706)
        (2026, 9, interfisa_cte, 9140355),
        (2026, 9, interfisa_aho, 7506319),
        (2026, 9, cont_cte, 59470162),
        (2026, 9, cont_din, 1674199),
        (2026, 9, cont_plug, 4736671),
        # Octubre 2026 (Total 78.431.915)
        (2026, 10, interfisa_cte, 20472576),
        (2026, 10, interfisa_aho, 15710285),
        (2026, 10, cont_cte, 34568488),
        (2026, 10, cont_din, 996977),
        (2026, 10, cont_plug, 6683589),
        # Noviembre 2026 (Total 73.131.628)
        (2026, 11, interfisa_cte, 20472576),
        (2026, 11, interfisa_aho, 9071618),
        (2026, 11, cont_cte, 42103388),
        (2026, 11, cont_din, 319097),
        (2026, 11, cont_plug, 1164949),
    ]

    values_sql = ",\n            ".join(
        f"('{cid}'::uuid, {yr}, {mo}, '{ba_id}'::uuid, {amt}, 'Extracto bancario oficial Excel')"
        for yr, mo, ba_id, amt in rows
    )
    op.execute(sa.text(f"""
        INSERT INTO bank_closing_snapshots (company_id, year, month, bank_account_id, saldo_extracto, fuente)
        SELECT v.company_id, v.year, v.month, v.bank_account_id, v.saldo_extracto, v.fuente
        FROM (VALUES
            {values_sql}
        ) AS v(company_id, year, month, bank_account_id, saldo_extracto, fuente)
        WHERE EXISTS (SELECT 1 FROM bank_accounts ba WHERE ba.id = v.bank_account_id)
        ON CONFLICT (company_id, year, month, bank_account_id) DO NOTHING;
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TABLE IF EXISTS bank_closing_snapshots;"))
