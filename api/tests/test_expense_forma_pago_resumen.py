"""Verifica que los campos de texto libre en gastos/rendiciones sean TEXT y no trunquen."""

import sqlalchemy as sa
from api.src.petty_cash.models import Expense, ExpenseDisbursement, PettyCashRendicion
from api.src.petty_cash.service import _merge_forma_pago_resumen


def test_petty_cash_text_columns_are_unbounded_text():
    for col_name in ("forma_pago_resumen", "descripcion", "proveedor", "numero_factura", "categoria_activo", "employee_nombre"):
        assert isinstance(Expense.__table__.c[col_name].type, sa.Text), col_name
    assert isinstance(ExpenseDisbursement.__table__.c.numero_comprobante.type, sa.Text)
    assert isinstance(PettyCashRendicion.__table__.c.comprobante_pago_ref.type, sa.Text)


def test_merge_forma_pago_resumen_deduplicates_preserving_order():
    prev = "TRANSFERENCIA (BANCO INTERFISA-CTE), TRANSFERENCIA (BANCO INTERFISA-CTE)"
    merged = _merge_forma_pago_resumen(prev, ["TRANSFERENCIA (BANCO INTERFISA-CTE)"], keep_prev=True)
    assert merged == "TRANSFERENCIA (BANCO INTERFISA-CTE)"

    merged_multi = _merge_forma_pago_resumen(merged, ["EFECTIVO"], keep_prev=True)
    assert merged_multi == "TRANSFERENCIA (BANCO INTERFISA-CTE), EFECTIVO"

    merged_fresh = _merge_forma_pago_resumen(prev, ["FONDO FIJO"], keep_prev=False)
    assert merged_fresh == "FONDO FIJO"
