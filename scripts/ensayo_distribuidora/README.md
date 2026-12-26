# Ensayo de punta a punta de Distribuidora

Corre pedido, crédito, carga, factura, entrega, caja, cobro, anulación, compra, pago, depósito y balance contra una
**copia** de la base en PostgreSQL (puerto 5455, solo 127.0.0.1). Las pruebas con simulaciones no detectan errores de SQL
ni de respuesta; este ensayo sí. El script corta toda conexión que no sea a la copia y borra teléfonos, correos e integraciones.

- `ensayo.py`: se corre desde la raíz del código a probar. Nunca apuntarlo a la base real.
- `validar_sql.py`: prepara (sin ejecutar) cada consulta escrita a mano contra la base `base_ensayo2` de la copia.
