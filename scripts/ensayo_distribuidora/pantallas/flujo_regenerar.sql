-- una venta propia (copia de una real del 23/12) esperando su asiento
DO $$
DECLARE s sales; i sale_items; viejo uuid; nuevo uuid := gen_random_uuid();
BEGIN
  SELECT * INTO s FROM sales WHERE fecha >= '2026-12-23' AND condicion = 'contado' AND tipo_comprobante = 'factura' AND total > 100000 ORDER BY numero LIMIT 1;
  viejo := s.id; s.id := nuevo; s.numero := 'ENSAYO-0914'; s.factura_numero := 'ENSAYO-0914'; s.route_session_id := NULL; s.trip_id := NULL;
  INSERT INTO sales SELECT s.*;
  FOR i IN SELECT * FROM sale_items WHERE sale_id = viejo LOOP
    i.id := gen_random_uuid(); i.sale_id := nuevo; INSERT INTO sale_items SELECT i.*;
  END LOOP;
  INSERT INTO accounting_pending(company_id, doc_tipo, doc_id, motivo) VALUES ('00000000-0000-0000-0000-000000000010', 'venta', nuevo, 'ensayo');
END $$;
