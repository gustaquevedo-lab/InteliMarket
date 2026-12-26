# Ensayo de punta a punta de Distribuidora

Corre pedido, crédito, carga, factura, entrega, caja, cobro, anulación, compra, pago, depósito y balance contra una
**copia** de la base en PostgreSQL (puerto 5455, solo 127.0.0.1). Las pruebas con simulaciones no detectan errores de SQL
ni de respuesta; este ensayo sí. El script corta toda conexión que no sea a la copia y borra teléfonos, correos e integraciones.

- `ensayo.py`: se corre desde la raíz del código a probar. Nunca apuntarlo a la base real.
- `validar_sql.py`: prepara (sin ejecutar) cada consulta escrita a mano contra la base `base_ensayo2` de la copia.

## Repetir un día real contra el legacy

1. `levantar.sh` (en el servidor) crea la copia desde el último respaldo; `nueva` la reinicia, `borrar` la elimina.
2. `extraer_dia.py 2026-12-23 6583 salida.json` (en el servidor) saca el día de la copia del legacy. Tiene datos de clientes: no sale del servidor.
3. `preparar_copia.sh MIGRACION.py` aplica una migración nueva a la copia y recarga los productos.
4. `dia_real.sh` repite el día con el código de esta carpeta (cargas y cajas en paralelo, un minuto) y actualiza el panel.
   `reglas_dia_real.py` dice qué control prueba cada proceso y qué diferencias ya están estudiadas; una nueva baja el proceso.
