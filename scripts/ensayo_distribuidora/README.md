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

## Recorrer todas las pantallas

`pantallas/levantar.sh` sube el código y levanta el API sobre la copia `pantallas` (solo 127.0.0.1:8099, sin salir a la red; `apagar` lo detiene).
Con la interfaz servida en 5199, `node pantallas/recorrer.cjs ROL SALIDA [ruta,ruta]` abre cada pantalla del menú, anota errores y saca una foto.
Las fotos hay que mirarlas: una pantalla puede abrir bien y mostrar ceros o datos inventados. De a un rol por vez.
`pantallas/rutas_faltantes.py` lista las direcciones que la interfaz pide y no existen; `pantallas/tiempos.py`, las consultas lentas.

Una caja real completa por la pantalla: `ENSAYO_PREPARAR=274394 ENSAYO_NOTAS=notas.json ENSAYO_PLAN=plan.json ENSAYO_DB=pantallas dia_real.py cajas ...`
la deja facturada y repartida, sin rendir; `pantallas/flujo_caja.cjs` la carga con clics y compara con el legacy. `pantallas/flujo_cobro.cjs` prueba cobros en efectivo y cheque.

## App del vendedor sin teléfono (`celular/`)

Con la copia levantada (`pantallas/levantar.sh`), toma N pedidos sin señal con el código real de la app (cola, precios, actividades, IVA),
simula cortes y cierre de la app, reconecta y compara contra la base: cantidad, total e IVA de cada pedido, visita y reenvíos.

    npx tsx --tsconfig scripts/ensayo_distribuidora/celular/tsconfig.json scripts/ensayo_distribuidora/celular/sin_senal.ts 4977 20

`/api/ensayo/ruta-hoy?codigo=` hace que las rutas de un vendedor valgan hoy; `/api/ensayo/campo?codigo=` muestra lo último que llegó de su celular.

## Sueldos

`cierre_sueldos.sh 2026-10 2026-11` cierra esos meses y `pagos_sueldos.sh` paga sueldos, aguinaldo y liquidaciones; los dos simulan SueldOK en una base desechable
y comparan con el legacy. Los movimientos del personal se copiaron desde octubre: en septiembre solo vale la provisión de aguinaldo.

`notas_credito.sh` rehace por el servicio todas las notas de crédito de diciembre y las compara con el legacy; `credito_estados.sh` hace lo mismo con el estado de crédito de los clientes

`cheques.sh` repite con datos del legacy los cheques a plazo del 14 al 23 de diciembre, los 52 devueltos de 2026, las 3.672 autorizaciones de caja y las seis cajas con diferencia mayor a 100.000 (30 s). Las pantallas: `pantallas/flujo_cheques.cjs`.

`motivos_notas.sh` (50 s) compara las notas de crédito de 2026 por motivo y repite las 18 cajas de diciembre con descuentos (autorización, devoluciones y existencia).

`retenciones.sh` (30 s) repite las 178 cajas de octubre a diciembre que retuvieron IVA a proveedores y compara monto propuesto y asiento; `permisos_actividades.sh` (25 s) intenta con un vendedor cada acción de crédito y compara el cierre de actividades con los comprobantes de fin de mes.

`tesoreria.sh` (50 s) registra las 291 boletas de depósito desde octubre y compara el asiento de cada cierre, vuelve a cerrar las 586 cajas con faltante o sobrante,
e intenta con un vendedor cada ruta que escribe maestros, usuarios, empresa o tesorería (la regla está en `api/src/sales_orders/permisos.py`, tabla `ESCRITURA`).
`rechazos.sh` (60 s) repite las cajas del 23/12 con lo devuelto rechazado al momento de la entrega. `pantallas/flujo_nota_firmada.cjs` descuenta una nota de otra factura en la rendición.

`creditos.sh` (1 min) pasa por la regla de autorización los 879 cheques recibidos de octubre a diciembre, cobra con cheque sin y con autorización y anula el cobro, compara la ficha
de crédito de 37 clientes y el Excel del diario de cinco días. Por pantalla: `node pantallas/flujo_autorizacion.cjs SALIDA codigo_cliente`.

`pantallas/condiciones_pedido.py` (1 min, con `pantallas/levantar.sh` andando; se corre en el servidor desde `ensayo_pg`) compara plazo y forma de pago de los 21.061 pedidos de octubre a
diciembre con el vencimiento de sus facturas, recorre pedido retenido → habilitar → factura con su forma de pago, y prueba rechazo y reenvío a un SIFEN simulado. Por pantalla: `condiciones_pedido.py dejar`
y en ese minuto `node pantallas/flujo_condiciones.cjs SALIDA 1158`.

`pantallas/cartera_cobrador.py` (20 s, igual que el anterior) compara la cartera de cada cobrador y de cada vendedor con el legacy y pasa documentos a otro cobrador. Después,
por pantalla: `node pantallas/flujo_cartera.cjs SALIDA`.

`anulaciones.sh` (1 min) rehace, aprueba y anula las notas de diciembre y comprueba que todo queda como antes; qué facturas y notas no se pueden anular; y 24 notas a la vez.
Por pantalla: `node pantallas/flujo_anular.cjs SALIDA`.
`pantallas/usuarios_roles.py` da de alta un usuario por rol y prueba qué puede cada uno; `tesoreria.sh lecturas`, lo que el servidor le contesta a un vendedor. `recorrer.cjs "rbac:Compras" SALIDA` recorre las pantallas con ese rol.

`stock_a_fecha.py` (en `auditoria_dic`, 15 s, solo lee) compara las fotos de existencia con el legacy y la existencia reconstruida con esas fotos.
Por pantalla: `node pantallas/flujo_stock_fecha.cjs SALIDA`.
