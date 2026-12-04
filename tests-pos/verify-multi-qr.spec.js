const { test, expect } = require('@playwright/test');

const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0OWFmODEyMi0wODc1LTRkNGItYTkwZS05YjI1YmM1MmYzMTAiLCJpZCI6IjQ5YWY4MTIyLTA4NzUtNGQ0Yi1hOTBlLTliMjViYzUyZjMxMCIsImVtYWlsIjoiZGV2QHN1cGVyZXh0cmEuY29tLnB5Iiwicm9sIjoiYWRtaW4iLCJpc19zdXBlcmFkbWluIjp0cnVlLCJjb21wYW55X2lkIjoiMDAwMDAwMDAtMDAwMC0wMDAwLTAwMDAtMDAwMDAwMDAwMDEwIiwiZXhwIjoxODI0OTI1MDYzLCJ0eXBlIjoiYWNjZXNzIn0.T85px8J_7SWqbhim5qRS1CgB7Ro-etKFBq354EKcizw';

test('POS - Permite 2x QR Bancard y envía 2 líneas QR en el payload de venta', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  page.on('pageerror', (err) => console.log('PAGEERROR:', err.message));
  page.on('console', (msg) => { if (msg.type() === 'error') console.log('CONSOLE ERROR:', msg.text()); });

  await page.addInitScript((token) => {
    localStorage.setItem('access_token', token);
    localStorage.setItem('cached_user_profile', JSON.stringify({
      id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
      email: 'dev@superextra.com.py',
      nombre: 'DEV ADMIN',
      rol: 'admin',
      is_superadmin: true,
      company_id: '00000000-0000-0000-0000-000000000010',
    }));
    localStorage.setItem('pos_punto_emision', '001-002');
    localStorage.setItem('current_cash_session', JSON.stringify({
      id: '11111111-1111-1111-1111-111111111111',
      estado: 'abierta',
      punto_emision: '001-002',
      register_id: 'reg-1',
      monto_apertura_pyg: 500000,
      tasa_brl: 1480,
      tasa_usd: 7550,
    }));
  }, TOKEN);

  let capturedSalePayload = null;
  let qrCounter = 0;

  await page.route('**/api/v1/**', async (route) => {
    const url = route.request().url();
    const method = route.request().method();

    if (url.includes('/api/v1/auth/me')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
          email: 'dev@superextra.com.py',
          nombre: 'DEV ADMIN',
          rol: 'admin',
          is_superadmin: true,
          company_id: '00000000-0000-0000-0000-000000000010',
        }),
      });
    }

    if (url.includes('/cash-sessions/active') || url.includes('/caja/sessions/active')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: '11111111-1111-1111-1111-111111111111',
          estado: 'abierta',
          punto_emision: '001-002',
          register_id: 'reg-1',
          register_nombre: 'Caja 2',
          register_codigo: 'CAJA-02',
          user_id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
          cajero_nombre: 'DEV ADMIN',
          monto_apertura: 500000,
          monto_apertura_usd: 0,
          monto_apertura_brl: 300,
          tasa_brl: 1480,
          tasa_usd: 7550,
        }),
      });
    }

    if (url.includes('/cash-registers') || url.includes('/caja/registers')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          { id: 'reg-1', nombre: 'Caja 2', punto_emision: '001-002', activa: true },
        ]),
      });
    }

    if (url.includes('/products') && method === 'GET') {
      const prod = {
        id: '22222222-2222-2222-2222-222222222222',
        codigo_barra: '784000000001',
        sku: 'SKU-TEST-01',
        nombre: 'PRODUCTO PRUEBA QR',
        precio_venta: 100000,
        precio_costo: 70000,
        stock_actual: 50,
        iva: 10,
        tipo_venta: 'unidad',
        es_pesable: false,
        activo: true,
      };
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(url.includes('/barcode/') ? prod : [prod]),
      });
    }

    if (url.includes('/api/v1/bancard-qr/generate') && method === 'POST') {
      qrCounter += 1;
      const body = route.request().postDataJSON();
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          hook_alias: `hook-${qrCounter}`,
          qr_url: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
          qr_data: `QR-DATA-${qrCounter}`,
          amount: body.amount,
        }),
      });
    }

    if (url.includes('/api/v1/bancard-qr/status/')) {
      const hook = url.split('/').pop();
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          status: 'confirmed',
          ticket_number: hook === 'hook-1' ? 'BOL-QR-1' : 'BOL-QR-2',
          authorization_code: hook === 'hook-1' ? 'AUTH-1' : 'AUTH-2',
        }),
      });
    }

    if (url.includes('/api/v1/sales') && method === 'POST') {
      capturedSalePayload = route.request().postDataJSON();
      return route.fulfill({
        status: 201,
        contentType: 'application/json',
        body: JSON.stringify({
          id: capturedSalePayload?.id || '33333333-3333-3333-3333-333333333333',
          numero: '001-002-0000001',
          total: capturedSalePayload?.total || 100000,
        }),
      });
    }

    // Fallback seguro para endpoints auxiliares de inicio
    if (method === 'GET') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true }) });
  });

  await page.goto('http://127.0.0.1:4173/pos', { waitUntil: 'domcontentloaded', timeout: 20000 });
  await page.waitForTimeout(2000);

  // Buscar y agregar producto por input de búsqueda/escaneo
  const searchInput = page.locator('input[placeholder*="Escanear"], input[placeholder*="Buscar"], input[placeholder*="código"]').first();
  await expect(searchInput).toBeVisible({ timeout: 10000 });
  await searchInput.fill('784000000001');
  await searchInput.press('Enter');
  await page.waitForTimeout(800);

  // Abrir modal de cobro (F10 o botón Cobrar)
  const cobrarBtn = page.locator('button:has-text("Cobrar")').first();
  await expect(cobrarBtn).toBeVisible({ timeout: 5000 });
  await cobrarBtn.click();
  await page.waitForTimeout(600);

  // Seleccionar Bancard
  const bancardBtn = page.locator('button:has-text("Bancard")').first();
  await expect(bancardBtn).toBeVisible({ timeout: 5000 });
  await bancardBtn.click();
  await page.waitForTimeout(400);

  // Cambiar a QR Pantalla (API directa) para probar generación + polling + 2do QR
  const qrCloudBtn = page.locator('button:has-text("QR Pantalla")').first();
  await expect(qrCloudBtn).toBeVisible({ timeout: 5000 });
  await qrCloudBtn.click();
  await page.waitForTimeout(300);

  // Verificar que aparece el botón "+ Agregar otro QR Bancard (otra cuenta/cliente)"
  const addAnotherQrBtn = page.locator('button:has-text("+ Agregar otro QR Bancard")').first();
  await expect(addAnotherQrBtn).toBeVisible({ timeout: 5000 });
  await addAnotherQrBtn.click();
  await page.waitForTimeout(300);

  // Debe aparecer QR #2 y el input de monto principal (mixedCardPyg) con 50.000
  await expect(page.getByText('QR #2', { exact: true })).toBeVisible();

  // Clic en "Resto" del QR #2
  const qr2Input = page.locator('input[placeholder="Monto ₲"]').first();
  const restoBtn = qr2Input.locator('..').locator('button:has-text("Resto")');
  await expect(restoBtn).toBeVisible();
  await restoBtn.click();
  await page.waitForTimeout(200);

  // Generar QR #1 y QR #2
  await page.locator('button:has-text("Generar QR Bancard")').first().click();
  await page.locator('button:has-text("Generar QR #2")').first().click();

  // Esperar a que el polling confirme ambos QR (3s)
  await expect(page.locator('text=Pago QR Bancard confirmado')).toBeVisible({ timeout: 8000 });
  await expect(page.locator('text=Pago QR confirmado')).toBeVisible({ timeout: 8000 });

  // Confirmar venta
  const confirmBtn = page.locator('button:has-text("Confirmar"), button:has-text("Finalizar")').last();
  await confirmBtn.click();
  await page.waitForTimeout(1500);

  expect(capturedSalePayload).not.toBeNull();
  const qrPayments = (capturedSalePayload.payments || []).filter((p) => p.forma_pago === 'QR');
  expect(qrPayments.length).toBe(2);
  expect(qrPayments[0].monto_pyg).toBe(50000);
  expect(qrPayments[1].monto_pyg).toBe(50000);
  expect(qrPayments[0].proveedor).toBe('bancard');
  expect(qrPayments[1].proveedor).toBe('bancard');
  console.log('✓ Venta con 2x QR Bancard verificada. Payments:', JSON.stringify(qrPayments));
});
