# Especificación de Diseño — Cargo Variable "SERVICIOS LOGISTICOS Y ADMINISTRATIVOS" (Columbia + Intelimarket)

**Fecha:** 2026-12-17  
**Estado:** Aprobado para entorno de pruebas en `minisforum-ia` (sin cambios en producción `192.168.1.103`)  
**Vertical:** Distribuidora (Casa Gonzalito)

---

## 1. Objetivo

Agregar automáticamente en cada factura emitida de Columbia (Preventa/Reparto y Salón/Mostrador) una línea de producto denominada **`SERVICIOS LOGISTICOS Y ADMINISTRATIVOS`** que cobre un porcentaje variable sobre el total bruto de la factura (IVA incluido) antes del recargo, con **IVA 10% incluido**, controlada de punta a punta desde un panel en **Intelimarket** y **100% reversible** mediante un interruptor maestro `ON/OFF`, sin romper ni interrumpir la operación diaria.

---

## 2. Hallazgos de Ingeniería Reversa en Vivo (`192.168.1.103`)

- **Motor de BD:** MySQL `5.1.63-community` (`charset latin1`), actualmente sin triggers, stored procedures ni functions en `columbia`.
- **Bases de datos:** `columbia` (~8.7 GB en backup diario `D:\BackupMySQL\columbia_20261217_0030.sql`) y `fe` (catálogos SIFEN).
- **Módulo SICFE:** `D:\Webnew\htdocs\Cajas\CONFIG.TXT` configura `FEEIP,192.168.1.172` (donde corre `Control de Facturas Electronica v1.0.290`), generando CSV v150 a partir de `FAC_VENTAS`, `ITEM_VENTAS`, `CLIENTES`, `PRODUCTOS` y `fe.*`, y registrando en `FEENVIOS`.
- **Estructura de líneas (`item_ventas`):** `SUBTOTAL = (PRECVENTA - DESCUENTO) * CANTIDAD`, `TSIVA = 10.0`, `IMPUESTO = ROUND(SUBTOTAL / 11, 2)`, `GRAV10 = SUBTOTAL - IMPUESTO` (neto sin IVA).
- **Contabilidad (`assiento`) y Cuentas a Cobrar (`ctas_a_cobrar`):**
  - En Preventa/Reparto, `Resumen.Exe` lee `PEDIDOS_CLIENTES` + `ITEM_PEDIDOS_CLIENTES` y al cerrar el `FAC_RESUMEN` inserta `FAC_VENTAS`, `ITEM_VENTAS` y el asiento contable agregado por `ID_CAJAS` en `ASSIENTO`. `CTAS_A_COBRAR` se crea luego en la rendición de caja (`Chcaja`).
  - Por este motivo, inyectar el ítem **antes** del cierre de `Resumen.Exe` (en `ITEM_PEDIDOS_CLIENTES`) garantiza consistencia automática entre impresión, `FAC_VENTAS.MONTO`, `ASSIENTO`, `CTAS_A_COBRAR` y `FEENVIOS`/SICFE sin modificar `.exe` compilados.
- **Soporte nativo de servicios:** `productos` ya posee `SERVICIO = 1` y `CODCTASERVICIO` (~185 registros existentes).

---

## 3. Arquitectura por Secciones

### 3.1. Producto y Tablas de Control en MySQL (`columbia`)

1. **Producto en `productos`:**
   - Nombre: `SERVICIOS LOGISTICOS Y ADMINISTRATIVOS`
   - `SERVICIO = 1`, `IMPUESTO = 10`, `IDIMPUESTO` correspondiente a IVA 10%, `INACTIVO = 0`, `CODCTASERVICIO` asignado a la cuenta de ingresos por servicios logísticos/administrativos.
2. **Tablas aisladas (`im_cargo_*`) sin alterar tablas existentes:**
   - `im_cargo_config`: `id`, `activo` (`TINYINT(1)`, kill-switch maestro `0/1`), `id_producto`, `porcentaje_default` (`DECIMAL(5,2)`), `updated_at`, `updated_by`.
   - `im_cargo_reglas`: reglas ordenadas por `prioridad` (`INT ASC`), evaluando:
     - `id_cliente` / `grupo_cliente` (incluye exclusiones con `porcentaje = 0.00`)
     - `id_tipo_venta` (Contado vs Crédito / plazo)
     - `id_deposito` (Sucursal / Depósito de salida)
     - `canal` (`ALL`, `PREVENTA`, `SALON`)
     - `monto_min` / `monto_max` (escalas por monto bruto)
     - `zona_ruta`
     - `porcentaje` (`DECIMAL(5,2)`), `activo` (`TINYINT(1)`)
   - `im_cargo_log`: auditoría por documento (`id`, `canal`, `id_pedido`, `id_venta`, `numfac`, `id_cliente`, `regla_id`, `porcentaje_aplicado`, `base_calculo`, `monto_cargo`, `estado`, `mensaje`, `created_at`).

### 3.2. Cálculo y Regla de Negocio

- **Base de cálculo:** Suma de `SUBTOTAL` de los ítems de la factura/pedido **excluyendo** el propio ítem `SERVICIOS LOGISTICOS Y ADMINISTRATIVOS` (total bruto con IVA incluido).
- **Monto del cargo:** `ROUND(base_calculo * (porcentaje / 100), 0)` en guaraníes enteros.
- **Desglose IVA 10% incluido:**
  - `CANTIDAD = 1`, `PRECVENTA = monto_cargo`, `DESCUENTO = 0`, `SUBTOTAL = monto_cargo`, `TSIVA = 10`
  - `IMPUESTO = ROUND(monto_cargo / 11, 2)`
  - `GRAV10 = monto_cargo - IMPUESTO`, `GRAV5 = 0`, `EXENTAS = 0`
- **Notas de Crédito / Devoluciones:** Al quedar registrada como una línea real en `ITEM_VENTAS`, el flujo nativo de Notas de Crédito de Columbia permite devolverla al 100%, proporcionalmente o excluirla según el caso operativo.

### 3.3. Mecánica por Canal y Reversibilidad

1. **Preventa / Reparto (antes de `Resumen.Exe`):**
   - Motor de evaluación en MySQL (Stored Procedure `sp_im_aplicar_cargo_pedido(id_pedido)` + worker ligero o hook previo a `Resumen.Exe`) que evalúa `im_cargo_config` e `im_cargo_reglas` e inserta/actualiza la línea en `ITEM_PEDIDOS_CLIENTES` y recalcula `PEDIDOS_CLIENTES.MONTO`.
   - Si `im_cargo_config.activo = 0`, no inserta nada (y si existía una línea previa en un pedido abierto no resumido, puede limpiarla).
2. **Salón / Mostrador (`Puntovta.exe` / `TVENTAS`):**
   - Se validará en el entorno clonado de `minisforum-ia` el punto exacto de cierre de `TVENTAS` -> `FAC_VENTAS` (hook de cierre o actualización atómica antes de `FEENVIOS`).
3. **Kill-switch y Reversibilidad:**
   - `im_cargo_config.activo = 0` detiene la aplicación en <1 segundo sin reiniciar servicios ni tocar ejecutables.

### 3.4. Entorno de Pruebas Aislado (`minisforum-ia`)

Antes de cualquier cambio en `192.168.1.103`:
1. Levantar un contenedor Docker **MySQL 5.1** (o `mysql:5.5`/`5.7` compatible con `latin1` si `5.1` no tiene imagen oficial ARM/x86, en `minisforum-ia` x86_64) en un puerto dedicado (ej. `3307`).
2. Restaurar un **subconjunto o dump completo** de `columbia` + `fe` en `minisforum-ia` (nunca apuntando a `192.168.1.103`).
3. Ejecutar pruebas automatizadas de:
   - Creación del producto `SERVICIOS LOGISTICOS Y ADMINISTRATIVOS`.
   - Evaluación de reglas por prioridad (cliente exento `0%`, contado vs crédito, depósito, rango de monto, canal, default).
   - Simulación de cierre de pedido -> `FAC_VENTAS` + `ITEM_VENTAS` + verificación de cuadre `MONTO = SUM(SUBTOTAL)` y desglose IVA 10%.
   - Prueba del kill-switch `ON/OFF` y reversión limpia.

### 3.5. Panel de Control en Intelimarket (FastAPI + React)

- **Backend (`api/`):** Endpoints para gestionar configuración (`ON/OFF`, `porcentaje_default`), CRUD de reglas por prioridad, simulador de cálculo, lectura de `im_cargo_log`, y sincronización inmediata hacia `columbia.im_cargo_*` en MySQL.
- **Frontend (`ui-web/`):** Nueva vista **"Cargos Logísticos (Columbia)"** en la vertical Distribuidora (solicitando autorización explícita antes de tocar `Layout.tsx` según `GEMINI.md`).
