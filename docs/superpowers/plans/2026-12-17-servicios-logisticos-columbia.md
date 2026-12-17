# Servicios Logísticos y Administrativos (Columbia + Intelimarket) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar y validar en el sandbox `minisforum-ia` (`192.168.1.247:3307`) el cargo automático variable `"SERVICIOS LOGISTICOS Y ADMINISTRATIVOS"` para facturas de Columbia (Preventa y Salón), controlado en tiempo real y 100% reversible desde un panel en Intelimarket.

**Architecture:** En MySQL `columbia` se crea el producto de servicio (`SERVICIO=1`, `IMPUESTO=10`) y 3 tablas aisladas (`im_cargo_config`, `im_cargo_reglas`, `im_cargo_log`) junto con un Stored Procedure idempotente que evalúa las reglas por prioridad e inyecta/recalcula la línea en `item_pedidos_clientes` (Preventa) o `tventasdet` (Salón) antes del cierre/facturación. Intelimarket (FastAPI + PostgreSQL + React) gestiona la configuración, reglas y kill-switch `ON/OFF`, sincronizando al instante hacia MySQL y leyendo el log de auditoría.

**Architecture Diagram:**

```mermaid
graph TD
    subgraph "Intelimarket (PostgreSQL + FastAPI + React)"
        UI["Panel Cargos Logísticos (ON/OFF + Reglas + Simulador + Log)"]
        API["FastAPI /api/v1/distribuidora/cargos-columbia"]
        PG[(PostgreSQL Config & Reglas)]
        UI --> API --> PG
    end

    subgraph "Columbia Sandbox (MySQL 5.5 @ 192.168.1.247:3307)"
        CFG["im_cargo_config / im_cargo_reglas"]
        SP["sp_im_aplicar_cargo_pedido / sp_im_aplicar_cargo_tventa"]
        PED["pedidos_clientes / item_pedidos_clientes"]
        TV["tventas / tventasdet"]
        FAC["fac_ventas / item_ventas / assiento / feenvios"]
        LOG["im_cargo_log"]

        API -- "Sync tiempo real" --> CFG
        CFG --> SP
        SP --> PED --> FAC
        SP --> TV --> FAC
        SP --> LOG
    end

    LOG -- "Lectura auditoría" --> API
```

**Tech Stack:** MySQL 5.5 (`latin1`, sandbox en `192.168.1.247:3307`), Python 3.12 (`pymysql`, `pytest`), FastAPI, SQLAlchemy 2.0 Async, PostgreSQL, React + TypeScript + Tailwind.

**Spec:** [2026-12-17-servicios-logisticos-columbia-design.md](file:///Users/gustaquevedo/Library/CloudStorage/OneDrive-Personal/Dev/Intelimarket-Distribuidora/docs/superpowers/specs/2026-12-17-servicios-logisticos-columbia-design.md)

## Global Constraints

- **Cero cambios en producción (`192.168.1.103`)** hasta completar y aprobar todas las pruebas en el sandbox `192.168.1.247:3307`.
- **Reversibilidad total (`ON/OFF`):** `im_cargo_config.activo = 0` debe detener toda inyección en <1 segundo sin reiniciar servicios ni modificar ejecutables.
- **Cálculo en Gs. enteros con IVA 10% incluido:** `monto_cargo = ROUND(base_calculo * porcentaje / 100, 0)`, `IMPUESTO = ROUND(monto_cargo / 11, 2)`, `GRAV10 = monto_cargo - IMPUESTO`.
- **Blindaje `GEMINI.md`:** No modificar `ui-web/src/pages/Dashboard.tsx` ni `ui-web/src/components/Layout.tsx` sin autorización explícita del usuario.

---

### Task 1: Schema MySQL, Producto y Stored Procedure en Sandbox (`192.168.1.247:3307`)

**Files:**
- Create: `scripts/columbia_cargos/01_schema_y_producto.sql`
- Create: `scripts/columbia_cargos/02_sp_cargos.sql`
- Test: `tests/test_columbia_cargos_mysql.py`

**Interfaces:**
- Produces en `columbia`:
  - Producto `SERVICIOS LOGISTICOS Y ADMINISTRATIVOS` en `productos` (`SERVICIO=1`, `IMPUESTO=10`, `INACTIVO=0`)
  - Tablas `im_cargo_config`, `im_cargo_reglas`, `im_cargo_log`
  - SP `sp_im_aplicar_cargo_pedido(IN p_id_pedido INT)` (idempotente, actualiza `item_pedidos_clientes` y `pedidos_clientes.MONTO`)
  - SP `sp_im_aplicar_cargo_tventa(IN p_id_facventas INT)` (idempotente, actualiza `tventasdet` y `tventas.MONTO`)

- [ ] **Step 1: Escribir test de integración contra sandbox MySQL (`tests/test_columbia_cargos_mysql.py`)**
  - Probar conexión a `192.168.1.247:3307` (`columbia`).
  - Verificar existencia del producto `SERVICIOS LOGISTICOS Y ADMINISTRATIVOS` (`SERVICIO=1`, `IMPUESTO=10`).
  - Crear pedido de prueba en transacción / rollback o registro temporal aislado, probar:
    1. Regla default (ej. 2.5%) → inserta 1 línea con IVA 10% incluido y actualiza `MONTO`.
    2. Idempotencia → llamar 2 veces al SP no duplica la línea.
    3. Prioridad de reglas (cliente exento `0%` gana sobre regla general; crédito gana sobre default; rango de monto; depósito; canal).
    4. Kill-switch `activo = 0` → no inserta línea y limpia si ya existía en pedido abierto.
- [ ] **Step 2: Ejecutar pytest y confirmar que falla antes de crear los objetos SQL**
- [ ] **Step 3: Escribir `scripts/columbia_cargos/01_schema_y_producto.sql` y `02_sp_cargos.sql` y aplicarlos únicamente en `192.168.1.247:3307`**
- [ ] **Step 4: Ejecutar `pytest tests/test_columbia_cargos_mysql.py` y verificar que pasan todos los escenarios**
- [ ] **Step 5: Commit de scripts SQL y tests**

---

### Task 2: Backend FastAPI + Sync en Tiempo Real hacia MySQL

**Files:**
- Create: `api/src/distribuidora/cargos_models.py`
- Create: `api/src/distribuidora/cargos_schemas.py`
- Create: `api/src/distribuidora/cargos_service.py`
- Create: `api/src/distribuidora/cargos_router.py`
- Modify: `api/src/main.py` (registrar `cargos_router`)
- Test: `tests/test_cargos_columbia_api.py`

**Interfaces:**
- Consumes: `im_cargo_config`, `im_cargo_reglas`, `im_cargo_log` en MySQL (vía env `COLUMBIA_CARGO_MYSQL_HOST=192.168.1.247`, `COLUMBIA_CARGO_MYSQL_PORT=3307`).
- Produces:
  - `GET /api/v1/distribuidora/cargos-columbia/config`
  - `PUT /api/v1/distribuidora/cargos-columbia/config` (incluye toggle `activo` ON/OFF y sync inmediato a MySQL)
  - `GET/POST/PUT/DELETE /api/v1/distribuidora/cargos-columbia/reglas` (sync inmediato a MySQL)
  - `POST /api/v1/distribuidora/cargos-columbia/simular`
  - `GET /api/v1/distribuidora/cargos-columbia/logs`

- [ ] **Step 1: Escribir tests de API (`tests/test_cargos_columbia_api.py`)**
- [ ] **Step 2: Ejecutar pytest y confirmar fallo**
- [ ] **Step 3: Implementar modelos, schemas, servicio de sync MySQL y router FastAPI**
- [ ] **Step 4: Ejecutar pytest y confirmar que todos los endpoints + sync al sandbox pasan**
- [ ] **Step 5: Commit**

---

### Task 3: Panel de Control en Intelimarket (`ui-web`)

**Files:**
- Create: `ui-web/src/pages/distribuidora/CargosColumbia.tsx`
- Modify: `ui-web/src/App.tsx` (agregar ruta `/distribuidora/cargos-columbia`)
- *(Opcional previa autorización explícita del usuario según `GEMINI.md`)*: `ui-web/src/components/Layout.tsx`

- [ ] **Step 1: Crear página `CargosColumbia.tsx`** con:
  - Interruptor maestro **ON / OFF** visible arriba con confirmación visual del estado sincronizado en MySQL.
  - Tabla de reglas por prioridad + modal/formulario de alta/edición (cliente, grupo, condición Contado/Crédito, depósito, canal, monto mín/máx, zona, porcentaje).
  - Simulador interactivo de cálculo (muestra regla ganadora, %, cargo en Gs. e IVA 10%).
  - Tabla de auditoría (`im_cargo_log`) con filtros.
- [ ] **Step 2: Registrar ruta en `ui-web/src/App.tsx`**
- [ ] **Step 3: Verificar build TypeScript/Vite (`npm run build`) sin errores**
- [ ] **Step 4: Commit**
