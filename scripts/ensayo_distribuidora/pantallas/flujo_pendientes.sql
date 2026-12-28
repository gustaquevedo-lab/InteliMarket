INSERT INTO accounting_pending(company_id, doc_tipo, doc_id, motivo)
SELECT '00000000-0000-0000-0000-000000000010', 'anulacion_venta', id, 'El período 11/2026 está cerrado' FROM sales WHERE fecha < '2026-12-01' ORDER BY fecha DESC LIMIT 1;
