# Plan: Experiencia Aislada `e-PIX` (Plug Pay QR Interno)

- **Fecha:** 2026-12-31
- **Rama:** `vertical/supermercado`
- **CPF Trigger Fijo:** `84729163591` (`847.291.635-91`, válido Módulo 11)
- **Usuario Exclusivo Validador PWA:** `dev@superextra.com.py`
- **Ruta PWA:** `/epix` (sin enlace en menú, sin entrada en `vite.config.ts`, sin archivos en `ui-web/public/`)
- **POS / Electron:** **0 líneas modificadas**

---

## Arquitectura

1. **Interceptor Backend Aislado (`api/src/plugpay/epix_experiment.py`):**
   - Intercepta `compliance`, `pix/create`, `pix/status`, `pix/qrcode` y `pix/last-pending` **únicamente** cuando el CPF normalizado es `84729163591` o la transacción tiene `raw_response._epix_internal == True`.
   - Obtiene el monto real en `BRL` mediante `quote_pix` (sin enviar CPF ni crear QR en PlugPay), con fallback a `companies.config` -> `exchange_rates` -> `1080.0`.
   - Genera `IdTransacao` correlativo al último numérico de `plugpay_transactions`, `referenciaInterna` (`uuid1().hex[:25]`), `qrCodeId` (`uuid4`), payload EMVCo BRCode con CRC16-CCITT y PNG QR en base64.
   - Guarda la transacción con `exitosa=False` y `_epix_status=0` hasta que `dev@superextra.com.py` la apruebe (`exitosa=True`, `_epix_status=1`) o rechace (`exitosa=False`, `_epix_status=6`).
   - Al aprobar, si pasaron más de 120s desde la creación del QR, refresca `created_at` para garantizar conciliación dentro de la ventana de 300s de `caja/service.py`.
   - Sirve manifest (`application/manifest+json`) e íconos PNG en memoria desde `/api/v1/plugpay/epix/*`, devolviendo HTTP `404` a cualquier usuario distinto de `dev@superextra.com.py`.

2. **Validador PWA Autónoma (`ui-web/src/pages/epix/EpixValidatorPage.tsx`):**
   - Si no hay sesión, muestra login minimalista propio.
   - Si el usuario logueado no es `dev@superextra.com.py`, redirige silenciosamente a `/` sin renderizar nada ni tocar `<link rel="manifest">`.
   - Cuando está autenticado como `dev@superextra.com.py`, inyecta dinámicamente el manifest privado `/api/v1/plugpay/epix/manifest.webmanifest?token=...`, soporta instalación PWA (`beforeinstallprompt`), lector de cámara QR (`useBarcodeScannerCamera`), pegado manual de código EMVCo/referencia y bandeja en vivo de cobros pendientes (`polling` cada 3s).

---

## Manual de Remoción en 1 Minuto

Cuando desees retirar completamente la experiencia `e-PIX` del repositorio:

### 1. Borrar archivos nuevos
```bash
rm api/src/plugpay/epix_experiment.py
rm api/tests/test_epix_experiment.py
rm ui-web/src/pages/epix/EpixValidatorPage.tsx
rm tests-pos/verificar-epix-e2e.spec.js
rm docs/superpowers/plans/2026-12-31-epix-plugpay-validator.md
```

### 2. Quitar los 3 bloques delimitados
Buscar `# === BEGIN E-PIX EXPERIMENT` y `// === BEGIN E-PIX EXPERIMENT` y borrar cada bloque hasta su `END E-PIX EXPERIMENT`:
1. `api/src/plugpay/router.py`
2. `ui-web/src/api/index.ts`
3. `ui-web/src/App.tsx`

### 3. Verificar limpieza y redesplegar
```bash
git grep -n "E-PIX EXPERIMENT\|epix_experiment\|EpixValidatorPage"
bash deploy-api.sh
bash deploy-ui.sh
```
