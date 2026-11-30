# Especificación Arquitectónica: Intervención Integral en 5 Frentes

**Rama:** `vertical/supermercado` | **Entorno:** Extra Supermercado Mayorista (`100.83.91.76`)
**Restricción Inmutable:** Prohibido modificar archivos de `ui-web/src/pages/pos/` o `electron/`.

---

## Frente 1 — Gerente Financiero IA (`finance_agent` + UI)
1. **Auditoría de Déficit Crediticio:** Validar y transparentar la fórmula de `deficit_cobertura_inmediata_gs` (`pasivo inmediato exigible - liquidez disponible`) con desglose exacto de componentes.
2. **Nuevo KPI:** **Cheques Emitidos a Vencer** (cantidad + monto total exigible a futuro, excluyendo anulados/cobrados).
3. **Cards 100% Cliqueables con Modal/Drawer de Detalle en Vivo:**
   - **Déficit Crediticio:** Cheques exigibles + facturas vencidas vs. liquidez en bancos y bóveda.
   - **Cheques Emitidos a Vencer:** Listado completo (fecha de cobro, banco, nro. de cheque, proveedor/beneficiario, monto).
   - **Control Crediticio:** Límites, exposición actual y clientes/cuentas con saldo o mora.
   - **Piso de Margen Exigido:** Listado real de productos activos cuyo margen actual está por debajo del piso exigido.
   - **Objetivos de Liquidez:** Saldo por cuenta bancaria + bóveda vs. colchón mínimo objetivo.
4. **Verificación:** Pytest backend + Playwright UI sobre `/financial-agent` (verificando clic en cada card y apertura de modales).

---

## Frente 2 — Gerente de Marketing CMO (`marketing_agent` + `promotions`)
1. **Promociones Activas en Caja:** Conectar en vivo con `promotions` vigentes (`activo = true` y rango de fecha válido).
2. **Cupones de WhatsApp que Rigen en Caja:** Al generar un cupón personalizado para WhatsApp, persistirlo como promoción real con `requiere_cupon = true` y `codigo_cupon` único para que el motor de promociones del backend lo valide en caja automáticamente (sin tocar código de POS UI).
3. **Campañas y Plan de Rescate con Datos Reales:** Validar cálculo real (incluyendo el grupo de 756 clientes / RFM) y conectar todas las tarjetas de campaña a consultas reales en PostgreSQL.
4. **Productos Sugeridos por Promedio de Tickets:** Calcular recomendaciones reales según el ticket promedio y canasta del cliente.
5. **Liquidación Estratégica:** Selector explícito del tipo de acción a tomar por producto (% descuento, 2x1 / promo, envío por WhatsApp).
6. **Audiencia RFM Real (+8 días sin compra):** Permitir cargar % de descuento individual o acción personalizada por cliente y disparar cupón/mensaje.
7. **Copiloto de Marketing IA:** Mejorar `agent_orchestrator.py` para responder y ejecutar acciones reales sobre campañas, cupones y RFM.
8. **Verificación:** Pytest backend + Playwright UI sobre `/marketing-agent`.

---

## Frente 3 — Devoluciones NC / Legacy + Comisiones por Sector
1. **Devoluciones NC (`returns`):** Destrabar la autorización y resolución de RMAs pendientes (hoy hay 3 registros en estado `'pendiente'`), verificando permisos/transiciones de estado en backend y botones en frontend.
2. **Devoluciones Legacy:** Auditar las devoluciones importadas del legacy sin estado terminal y ejecutar regularización/confirmación controlada en BD.
3. **Pago de Comisiones por Sector:** Habilitar agrupación, filtro y liquidación de comisiones por sector/departamento.
4. **Verificación:** Pytest + script SQL de verificación + Playwright UI en Devoluciones y Comisiones.

---

## Frente 4 — Control de Mermas y Prevención de Pérdidas
1. **Funcionalidad Integral:** Conectar el registro y consulta de mermas (`supermer_waste_logs` / `stock_adjustments` / motivos de pérdida), asegurando trazabilidad de usuario, sector, producto, cantidad/monto e impacto en stock/auditoría.
2. **Verificación:** Pytest + Playwright UI en el módulo de Mermas.

---

## Frente 5 — Catálogo de Productos & Producto 360
1. **Catálogo de Productos (`ProductsPage.tsx`):**
   - Mostrar thumbnail pequeño de la foto del producto en la lista (con fallback limpio si no tiene imagen).
   - Permitir cambiar la categoría del producto directamente desde la lista con guardado inmediato vía API.
2. **Producto 360 (`Product360Modal.tsx`):**
   - Excluir compras en estado `'borrador'` del listado de historial de compras del producto.
3. **Verificación:** Build TypeScript/Vite + Playwright UI en `/products`.

---

## Estrategia de Ejecución
- Cada frente se ejecutará de forma independiente con su **subagente dedicado** (o en lotes paralelos de frentes sin conflicto de archivos), seguido de pruebas E2E de punta a punta y despliegue zero-downtime (`deploy-api.sh` / `deploy-ui.sh`).
