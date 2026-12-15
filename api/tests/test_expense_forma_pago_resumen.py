"""Verifica que forma_pago_resumen en Expense no trunque ni duplique medios en pagos parciales."""

import sqlalchemy as sa
from api.src.petty_cash.models import Expense
from api.src.petty_cash.service import _merge_forma_pago_resumen


def test_expense_forma_pago_resumen_is_text():
    col = Expense.__table__.c.forma_pago_resumen
    assert isinstance(col.type, sa.Text)


def test_merge_forma_pago_resumen_deduplicates_preserving_order():
    prev = "TRANSFERENCIA (BANCO INTERFISA-CTE), TRANSFERENCIA (BANCO INTERFISA-CTE)"
    merged = _merge_forma_pago_resumen(prev, ["TRANSFERENCIA (BANCO INTERFISA-CTE)"], keep_prev=True)
    assert merged == "TRANSFERENCIA (BANCO INTERFISA-CTE)"

    merged_multi = _merge_forma_pago_resumen(merged, ["EFECTIVO"], keep_prev=True)
    assert merged_multi == "TRANSFERENCIA (BANCO INTERFISA-CTE), EFECTIVO"

    merged_fresh = _merge_forma_pago_resumen(prev, ["FONDO FIJO"], keep_prev=False)
    assert merged_fresh == "FONDO FIJO"
