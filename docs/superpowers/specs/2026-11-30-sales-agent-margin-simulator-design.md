# Diseño: Gerente de Ventas IA — Simulador de Margen y Flujo de Decisión Comercial

**Fecha:** 2026-11-30  
**Vertical:** Extra Supermercado (Paraguay — `America/Asuncion`, moneda PYG)  
**Alcance:** Flujo unificado **Simulador de Margen + Propuestas de Precios & KVI**, con previsualización editable, precios psicológicos, ejecución real en catálogo y reportes **PDF / Excel** pre-aprobación y post-aprobación.

---

## 1. Diagnóstico del Estado Actual

1. **Desfase matemático en `simulate_margin_elasticity` (`api/src/sales_agent/service.py`):**
   - `get_executive_analysis` consulta `rentabilidad_por_departamento` con `LIMIT 15`, mientras `facturacion_mes` y `costo_ventas_mes` suman todas las categorías. Al simular `0%` en los 15 departamentos, la suma simulada es menor al total real.
   - `ganancia_adicional_gs = max(0.0, ...)` oculta pérdidas cuando se bajan precios o cuando la elasticidad contrae la ganancia bruta.
   - `ajustes_sku` no se integra limpiamente con los totales de categoría.
   - `_get_period_clause` usa `datetime.now(timezone.utc)` en lugar de `America/Asuncion`.
2. **Bugs y limitaciones en Frontend (`ui-web/src/pages/sales-agent/SalesAgentPage.tsx`):**
   - `simResult?.gap_restante_gs || gap24` falla cuando `gap_restante_gs === 0` (muestra `gap24` en lugar de `0`).
   - `handleSliderChange` dispara llamadas sin debounce en cada movimiento del slider, generando condiciones de carrera.
   - El simulador no permite ajustar la meta objetivo del escenario, elegir modo determinista vs. elasticidad, ni convertir la simulación en cambios reales de precios con preview.
   - No existen exportaciones PDF / Excel para auditar los cambios antes y después de aprobar.

---

## 2. Arquitectura y Flujo de Decisión

```
[Simulador de Margen (Categorías + SKUs)]
        │  (Tiempo real con debounce 300ms, toggle Elasticidad ON/OFF, Meta del Escenario editable)
        ▼
[Previsualizar Cambios Reales] ──► [Exportar Pre-Aprobación: PDF / Excel]
        │  (Modal canónico: excluye KVIs protegidos, aplica round_retail_price, permite destildar y editar precio con <CurrencyInput />)
        ▼
[Confirmar y Aplicar Precios]
        │  (Transacción atómica: products + sp_tiered_prices + price_audit_log + batch_id)
        ▼
[Comprobante "Así Quedó"] ──────► [Exportar Post-Aprobación: PDF / Excel]
```

---

## 3. Especificación Backend (`api/src/sales_agent/`)

### 3.1 Zona Horaria y Consistencia Base
- `_get_period_clause` usará `ZoneInfo("America/Asuncion")` para calcular límites de `hoy`, `mes_actual`, `mes_anterior` y `personalizado`.
- En `get_executive_analysis`, además del Top 15 visible, el backend dispondrá del agregado completo (o agrupará el remanente en `"Otras Categorías"`) para que la suma departamental sea exactamente igual a `facturacion_mes` y `costo_ventas_mes`.

### 3.2 `simulate_margin_elasticity` (Motor Dual)
Nuevos parámetros en `MarginSimulationRequest`:
- `usar_elasticidad: bool = False` (por defecto `False` = volumen constante 100% determinista sobre ventas reales del período).
- `target_margen_pct: Optional[float] = None` (si se omite, usa `margen_ideal_target_pct` de `sales_agent_settings`).
- `ajustes_sku`: lista de `{ product_id, nuevo_precio }`.

Cálculo exacto:
1. Para cada categoría (incluyendo remanente si existe):
   - Sin elasticidad (`usar_elasticidad=False`): `nuevo_q_factor = 1.0`.
   - Con elasticidad (`usar_elasticidad=True`): `delta_q_pct = elast * delta_p_pct`, `nuevo_q_factor = max(0.2, 1.0 + delta_q_pct)`.
   - `nueva_fact_cat = fact_cat * (1 + delta_p_pct) * nuevo_q_factor`
   - `nuevo_costo_cat = costo_cat * nuevo_q_factor`
2. Para cada SKU en `ajustes_sku` (reemplazando la variación genérica de su categoría sobre ese SKU para no contar doble):
   - Se calcula el delta de facturación y costo sobre sus unidades reales vendidas en el período.
3. Métricas resultantes (sin `max(0, ...)` en ganancia adicional):
   - `ganancia_base_gs = fact_base_total - costo_base_total`
   - `ganancia_simulada_gs = nueva_fact_total - nuevo_costo_total`
   - `ganancia_adicional_gs = ganancia_simulada_gs - ganancia_base_gs` (puede ser positiva, cero o negativa).
   - `margen_simulado_pct = (ganancia_simulada_gs / nueva_fact_total) * 100`
   - `meta_objetivo_pct = target_margen_pct or base.margen_ideal_target_pct`
   - `meta_ganancia_objetivo_gs = nueva_fact_total * (meta_objetivo_pct / 100.0)`
   - `gap_actual_gs = max(0.0, (fact_base_total * (meta_objetivo_pct / 100.0)) - ganancia_base_gs)`
   - `gap_restante_gs = max(0.0, meta_ganancia_objetivo_gs - ganancia_simulada_gs)`
   - `reduccion_gap_pct = ((gap_actual_gs - gap_restante_gs) / gap_actual_gs * 100.0)` si `gap_actual_gs > 0` else `100.0` (puede ser negativa si el gap empeora).

### 3.3 Preview de Cambios Reales (`POST /v1/sales-agent/simulate/preview`)
- Recibe `company_id`, `periodo_tipo`, `ajustes_categoria`, `ajustes_sku`.
- Consulta los SKUs activos de las categorías con variación `!= 0` más los SKUs explícitos de `ajustes_sku`.
- Excluye automáticamente los SKUs marcados como `es_gancho = true` en `company_kvi_products`, devolviendo un conteo `kvis_protegidos_count` y la lista de nombres omitidos para transparencia.
- Para cada SKU afectable:
  - Calcula `precio_sugerido_raw = precio_actual * (1 + variacion_pct/100)` (o el de `ajustes_sku`).
  - Aplica `round_retail_price(precio_sugerido_raw)` (redondeo psicológico PYG a 50 / 100 / 500).
  - Calcula `margen_actual_pct`, `margen_nuevo_pct`, `unidades_periodo`, `impacto_ganancia_gs`.

### 3.4 Aplicación por Lote (`POST /v1/sales-agent/prices/apply-batch`)
- Recibe lista de ítems confirmados `{ product_id, nuevo_precio, motivo? }` (incluyendo ediciones manuales hechas por el usuario en el modal).
- Genera un `batch_id` (UUID) de lote de remarcación.
- Dentro de la transacción, actualiza `products.precio_venta`, recalcula/sincroniza `sp_tiered_prices` (respetando escalas), e inserta en `price_audit_log` (con `batch_id` o `motivo` trazable).
- Devuelve el resumen exacto de lo aplicado (`batch_id`, fecha en `America/Asuncion`, lista de ítems con `precio_anterior`, `precio_nuevo`, `margen_anterior_pct`, `margen_nuevo_pct`, `impacto_estimado_gs`).

### 3.5 Reportes PDF y Excel (Pre-Aprobación y Post-Aprobación)
- **Pre-Aprobación (`POST /v1/sales-agent/reports/simulation-preview` con `format: "pdf" | "xlsx"`):**
  - Generado con `reportlab` (PDF) y `openpyxl` (Excel) usando los ítems actualmente seleccionados/editados en el modal de preview + KPIs de la simulación (Margen Actual vs. Simulado, Ganancia Adicional, Gap Restante, KVIs protegidos).
- **Post-Aprobación (`POST /v1/sales-agent/reports/batch-applied` con `format: "pdf" | "xlsx"`):**
  - Comprobante formal de remarcación ejecutada ("Cómo quedó"): fecha/hora en `America/Asuncion`, responsable, `batch_id`, tabla comparativa Antes vs. Después por SKU, resumen de impacto total en ganancia y nuevo margen promedio.
- **Reglas canónicas de formato (`GEMINI.md`):**
  - En reportes y PDFs en Guaraníes (PYG), **NO** anteponer `Gs.` en valores numéricos ni en encabezados de columna; usar separador de miles por punto (`.`) sin decimales.

---

## 4. Especificación Frontend (`ui-web/src/pages/sales-agent/SalesAgentPage.tsx`)

1. **Pestaña Simulador de Margen rediseñada:**
   - **Barra superior de control:** Toggle `Volumen Constante (Real)` / `Con Elasticidad`, input numérico `Meta Escenario (%)`, y botón `Resetear`.
   - **4 Tarjetas KPI claras (usando `??` en lugar de `||`):**
     1. *Ganancia Bruta Simulada* vs. Actual (badge verde `+...` o rojo `-...`).
     2. *Margen Simulado (%)* vs. Actual y Meta del Escenario.
     3. *Gap Restante* (muestra `0` cuando se cierra el 100%, con barra de progreso).
     4. *Acción Directa:* Botón primario **"Previsualizar y Aplicar Ajustes"** (habilitado cuando hay al menos un ajuste distinto de 0 o SKU seleccionado).
   - **Sliders por Departamento** con debounce de 300ms, mostrando por cada fila: margen actual → simulado, ganancia adicional de la categoría y variación de volumen (si elasticidad está activa).
   - **Integración con Propuestas de Precios & KVI:** Los SKUs modificados o seleccionados en "Propuestas de Precios" pueden enviarse/sumarse al Simulador para ver su impacto combinado antes de aplicar.
2. **Modal Canónico de Preview & Edición (`max-h-[90vh] flex flex-col`):**
   - Cabecera fija (`shrink-0`): Totales del lote + aviso de KVIs protegidos omitidos + botones **Descargar PDF (Borrador)** y **Descargar Excel (Borrador)**.
   - Cuerpo scrolleable (`flex-1 overflow-y-auto`): Tabla editable donde cada SKU tiene checkbox, costo, precio actual, **`<CurrencyInput />` para editar manualmente el precio nuevo** (inicializado con el precio psicológico sugerido), margen nuevo % en vivo, e impacto en ganancia.
   - Pie fijo (`shrink-0`): Cancelar + **Confirmar y Aplicar Precios**.
3. **Vista/Modal Post-Aprobación ("Así Quedó"):**
   - Al completar `apply-batch`, muestra confirmación con el detalle aplicado y botones directos para descargar **PDF (Comprobante Aplicado)** y **Excel (Comprobante Aplicado)** antes de cerrar y refrescar la Torre de Control.
