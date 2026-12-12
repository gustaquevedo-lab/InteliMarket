# Diseño: PWA Unificada y Responsividad Móvil Global (InteliMarket ERP)

**Fecha:** 2026-12-12  
**Rama:** `vertical/supermercado`  
**Alcance:** Aplicación web `ui-web/` (excluyendo estrictamente `ui-web/src/pages/pos/` y `electron/` según reglas del proyecto).

---

## 1. Problema Actual
1. **PWA limitada al Muelle:** En `ui-web/vite.config.ts`, el manifiesto global de `VitePWA` está hardcodeado a `name: "Extra Supermercado — Operaciones & Muelle"`, `short_name: "Extra Muelle"`, `start_url: "/deposito"` y `orientation: "portrait"`. Quien instala la app desde cualquier ruta recibe la PWA de Muelle en lugar del ERP completo. Además, `ui-web/index.html` mantiene meta tags heredados de `"Supervisor"` (`theme-color: #D97706`) desincronizados con el manifest (`#0F172A`).
2. **Responsividad rota en móvil (`< 768px`):**
   - `Layout.tsx` usa `h-screen` en lugar de `h-[100dvh]` y omite `min-w-0` en el contenedor principal y en `<main>`, permitiendo que tablas o grids anchos empujen el layout fuera del ancho del viewport.
   - No existe barra de navegación inferior ni buscador móvil en el Drawer; el selector de sucursal desaparece en `< sm`.
   - Tablas sin contención desbordan la pantalla; inputs con texto `< 16px` provocan auto-zoom en iOS Safari; algunos modales no respetan el estándar de altura máxima con pie fijo.

---

## 2. Arquitectura Propuesta (Enfoque 1: Mobile Shell + Primitivas Responsivas)

### 2.1. PWA Unificada y Ciclo de Vida
- **Manifiesto principal (`ui-web/vite.config.ts`):**
  - `id: "/"`
  - `scope: "/"`
  - `start_url: "/"`
  - `name: "InteliMarket — Extra Supermercado"`
  - `short_name: "InteliMarket"`
  - `description: "Sistema integral de gestión, operaciones, inventario, tesorería y supervisión — Extra Supermercado."`
  - `display: "standalone"`
  - `orientation: "any"`
  - `theme_color: "#0F172A"`
  - `background_color: "#020617"`
  - **Shortcuts:**
    1. `Dashboard` (`/`), `short_name: "Inicio"`
    2. `Recepción en Muelle` (`/deposito`), `short_name: "Muelle"`
    3. `Radar de Supervisor` (`/supervisor`), `short_name: "Supervisor"`
    4. `Facturación` (`/sales`), `short_name: "Ventas"`
  - **Workbox:** conservar `NetworkOnly` para `/purchase-orders` y `/purchase-receipts`, `NetworkFirst` (`networkTimeoutSeconds: 8`) para `/api/`, `CacheFirst` para assets estáticos, `skipWaiting: true` y `clientsClaim: true`.
- **Meta tags (`ui-web/index.html`):**
  - `viewport`: `width=device-width, initial-scale=1.0, viewport-fit=cover`
  - `theme-color`: `#0F172A`
  - `apple-mobile-web-app-title`: `InteliMarket`
  - `description`: alineada con el ERP completo.
- **Componentes de instalación y actualización:**
  - `ui-web/src/components/pwa/PwaInstallPrompt.tsx`:
    - Activo solo fuera de `/pos` y cuando la app **no** corre en modo `standalone` (`window.matchMedia('(display-mode: standalone)').matches` o `navigator.standalone`).
    - En Android/Chrome: intercepta `beforeinstallprompt` y ofrece botón de instalación en 1 toque.
    - En iOS Safari: detecta iOS sin `standalone` y muestra guía breve (*Compartir → Agregar a pantalla de inicio*).
    - Descartable por 7 días mediante `localStorage` (`pwa_install_dismissed_at`).
  - Integración con `ui-web/src/utils/pwaUpdate.ts`: banner compacto no intrusivo cuando hay actualización pendiente del Service Worker tras `deploy-ui.sh`, con botón *"Actualizar"*.

### 2.2. Shell Móvil (`ui-web/src/components/Layout.tsx`)
Funciona de forma idéntica tanto en navegador móvil sin instalar como en PWA instalada:
- **Contenedor raíz:**
  - Reemplazar `h-screen` por `h-[100dvh]` y añadir `min-w-0` al wrapper derecho y a `<main>`.
  - `<main>` con `min-w-0 overflow-x-hidden overflow-y-auto p-3 sm:p-4 lg:p-6 pb-24 md:pb-6` para dejar espacio libre sobre la barra inferior móvil.
- **Header compacto en `< md`:**
  - Botón hamburguesa (`min-h-[44px] min-w-[44px]`), selector de sucursal compacto visible también en `< sm` (truncado seguro `max-w-[120px] sm:max-w-[160px]`), botón lupa para abrir buscador rápido de módulos, badge de vencimientos críticos, `NotificationBell` y avatar de usuario.
  - Respeto de `pt-[env(safe-area-inset-top)]` cuando corresponda.
- **Bottom Navigation Bar (`md:hidden`):**
  - Barra fija inferior (`fixed bottom-0 inset-x-0 z-30`) con `pb-[env(safe-area-inset-bottom)]`, fondo translúcido con `backdrop-blur-md` y borde superior.
  - 4 accesos directos filtrados por permisos/features del usuario (prioridad: `Inicio /`, `Muelle /deposito`, `Supervisor /supervisor`, `Stock /inventory` o `Ventas /sales`) + 5.º botón **`Menú`** que abre el Drawer lateral completo.
- **Drawer móvil mejorado (`< lg`):**
  - Buscador integrado en la parte superior del Drawer para filtrar los módulos por nombre o `keywords` sin scroll largo.
  - Botones de navegación con altura táctil cómoda (`min-h-[42px]`).

### 2.3. Capa Global Anti-Rotura Móvil (`index.css` y Primitivas)
- **Estilos globales (`ui-web/src/index.css`):**
  - En `@media (max-width: 767px)` (aplicado al layout ERP, sin alterar `/pos`):
    - `html, body { overflow-x: clip; }`
    - `input, select, textarea { font-size: 16px; }` para evitar zoom automático de iOS Safari al enfocar campos.
    - `button, a, input, select { touch-action: manipulation; }` para eliminar el delay táctil de 300ms.
  - Utilidad `.table-responsive-wrap` (`overflow-x-auto max-w-full -mx-3 px-3 sm:mx-0 sm:px-0`) para contener tablas heredadas sin romper el viewport.
  - Soporte de utilidades `safe-area` (`pb-safe`, `pt-safe`).
- **Primitiva `ResponsiveTable<T>` (`ui-web/src/components/ui/ResponsiveTable.tsx`):**
  - En `>= md`: renderiza `<table>` estándar con encabezados y filas tipadas.
  - En `< md`: renderiza lista de tarjetas apiladas (`card` con pares `label / value` y zona de acciones táctiles), configurable con columnas prioritarias.
  - Se aplicará inicialmente en 2–3 vistas clave de alto uso móvil (por ejemplo `/sales`, `/inventory` o `/customers`) para validar el patrón y dejarlo listo para adopción progresiva en el resto del ERP.
- **Primitiva `ResponsiveModal` (`ui-web/src/components/ui/ResponsiveModal.tsx`):**
  - Implementa estrictamente la Regla #14 de `GEMINI.md`:
    - Contenedor: `w-full max-h-[90dvh] flex flex-col overflow-hidden rounded-2xl shadow-xl` (en `< sm` ocupa ancho casi completo `mx-2` con márgenes seguros).
    - Cabecera `shrink-0` con `border-b`.
    - Cuerpo `flex-1 overflow-y-auto`.
    - Pie de acciones `shrink-0` con `border-t`, fondo sólido y botones siempre visibles.

---

## 3. Restricciones y Criterios de Verificación
1. **No tocar POS ni Electron:** Ningún archivo bajo `ui-web/src/pages/pos/` ni `electron/` será modificado.
2. **Build y Typecheck:** `npm run build` y `tsc --noEmit` en `ui-web/` deben pasar sin errores.
3. **Verificación visual en viewport móvil (`390x844`) y desktop (`1280x800`):**
   - Sin scroll horizontal (`document.documentElement.scrollWidth <= window.innerWidth`) en Dashboard, Ventas, Productos, Inventario, Depósito y Supervisor.
   - Manifest `/manifest.webmanifest` generado con `start_url: "/"`, `short_name: "InteliMarket"` y `orientation: "any"`.
   - Bottom Nav visible solo en `< 768px`, Drawer con buscador funcional en móvil, y escritorio sin regresiones visuales.
