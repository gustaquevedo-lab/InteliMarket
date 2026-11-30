const { test, expect } = require('@playwright/test');
const fs = require('fs');

const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0OWFmODEyMi0wODc1LTRkNGItYTkwZS05YjI1YmM1MmYzMTAiLCJpZCI6IjQ5YWY4MTIyLTA4NzUtNGQ0Yi1hOTBlLTliMjViYzUyZjMxMCIsImVtYWlsIjoiZGV2QHN1cGVyZXh0cmEuY29tLnB5Iiwicm9sIjoiYWRtaW4iLCJpc19zdXBlcmFkbWluIjp0cnVlLCJjb21wYW55X2lkIjoiMDAwMDAwMDAtMDAwMC0wMDAwLTAwMDAtMDAwMDAwMDAwMDEwIiwiZXhwIjoxODI0OTI1MDYzLCJ0eXBlIjoiYWNjZXNzIn0.T85px8J_7SWqbhim5qRS1CgB7Ro-etKFBq354EKcizw';

test('E2E: Gerente de Ventas - Simulador de Margen, Preview Editable y Reportes PDF/Excel', async ({ page, request }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.addInitScript((token) => {
    localStorage.setItem('access_token', token);
    localStorage.setItem('cached_user_profile', JSON.stringify({
      id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
      email: 'dev@superextra.com.py',
      nombre: 'DEV ADMIN',
      rol: 'admin',
      is_superadmin: true
    }));
  }, TOKEN);

  await page.goto('http://100.83.91.76:5173/sales-agent', { waitUntil: 'networkidle' });

  // Ir a la pestaña Simulador de Margen
  await page.getByRole('button', { name: 'Simulador de Margen' }).click();
  await expect(page.getByText('Simulador de Margen & Toma de Decisiones')).toBeVisible();

  // Verificar que los sliders de departamentos reales cargaron
  const firstSlider = page.locator('input[type="range"]').first();
  await expect(firstSlider).toBeVisible();

  // 1. Subir +10% en el primer departamento (modo Volumen Constante)
  const simRespUp = page.waitForResponse(r => r.url().includes('/sales-agent/simulate-margin') && r.status() === 200);
  await firstSlider.fill('10');
  await firstSlider.dispatchEvent('change');
  const upData = await (await simRespUp).json();
  expect(Number(upData.ganancia_adicional_gs)).toBeGreaterThan(0);
  expect(upData.usar_elasticidad).toBe(false);

  // 2. Probar toggle Con Elasticidad
  const simRespEl = page.waitForResponse(r => r.url().includes('/sales-agent/simulate-margin') && r.status() === 200);
  await page.getByRole('button', { name: 'Con Elasticidad' }).click();
  const elData = await (await simRespEl).json();
  expect(elData.usar_elasticidad).toBe(true);
  expect(Number(elData.ganancia_adicional_gs)).toBeLessThan(Number(upData.ganancia_adicional_gs));

  // Volver a Volumen Constante (esperar su respuesta) y luego probar ajuste negativo (-5%)
  const simRespDet = page.waitForResponse(r => r.url().includes('/sales-agent/simulate-margin') && r.status() === 200);
  await page.getByRole('button', { name: 'Volumen Constante' }).click();
  await simRespDet;

  const simRespDown = page.waitForResponse(r => r.url().includes('/sales-agent/simulate-margin') && r.status() === 200);
  await firstSlider.fill('-5');
  await firstSlider.dispatchEvent('change');
  const downData = await (await simRespDown).json();
  expect(Number(downData.ganancia_adicional_gs)).toBeLessThan(0);

  // Volver a +5% para abrir Preview
  const simRespPos = page.waitForResponse(r => r.url().includes('/sales-agent/simulate-margin') && r.status() === 200);
  await firstSlider.fill('5');
  await firstSlider.dispatchEvent('change');
  await simRespPos;
  await page.screenshot({ path: '/Users/gustaquevedo/.gemini/antigravity/brain/45a84ca7-23c8-4035-948b-036a602f1ed2/sales-agent-simulador-live.png', fullPage: false });

  // 3. Abrir Modal Canónico de Previsualización & Edición
  const prevRespPromise = page.waitForResponse(r => r.url().includes('/sales-agent/simulate/preview') && r.status() === 200);
  await page.getByRole('button', { name: 'Previsualizar y Aplicar' }).click();
  const prevData = await (await prevRespPromise).json();
  expect(Array.isArray(prevData.items)).toBe(true);
  expect(prevData.items.length).toBeGreaterThan(0);

  await expect(page.getByText('Previsualización de Cambios Reales')).toBeVisible();
  await page.screenshot({ path: '/Users/gustaquevedo/.gemini/antigravity/brain/45a84ca7-23c8-4035-948b-036a602f1ed2/sales-agent-preview-modal.png', fullPage: false });

  // 4. Descargar PDF Borrador y Excel Borrador (verificando descarga real del navegador y firmas de archivo)
  const pdfDownloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'PDF Borrador' }).click();
  const pdfDownload = await pdfDownloadPromise;
  expect(pdfDownload.suggestedFilename()).toContain('.pdf');
  const pdfBuf = fs.readFileSync(await pdfDownload.path());
  expect(pdfBuf.slice(0, 5).toString()).toBe('%PDF-');

  const xlsxDownloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Excel Borrador' }).click();
  const xlsxDownload = await xlsxDownloadPromise;
  expect(xlsxDownload.suggestedFilename()).toContain('.xlsx');
  const xlsxBuf = fs.readFileSync(await xlsxDownload.path());
  expect(xlsxBuf.slice(0, 2).toString()).toBe('PK');

  // 5. Verificar comprobante post-aprobación (PDF y Excel) contra el endpoint real (sin mutar precios de catálogo)
  const reportPdf = await request.post('http://100.83.91.76:5173/api/v1/sales-agent/reports/batch-applied', {
    headers: { Authorization: `Bearer ${TOKEN}` },
    data: {
      company_id: '00000000-0000-0000-0000-000000000010',
      format: 'pdf',
      batch_id: 'E2E0001',
      fecha_aplicacion: '30/11/2026 14:45',
      motivo_general: 'Prueba E2E',
      items: prevData.items.slice(0, 2).map(it => ({
        product_id: it.product_id,
        nombre: it.nombre,
        categoria: it.categoria,
        precio_anterior: it.precio_actual,
        precio_nuevo: it.precio_sugerido,
        costo_unitario: it.costo_unitario,
        margen_anterior_pct: it.margen_actual_pct,
        margen_nuevo_pct: it.margen_nuevo_pct
      }))
    }
  });
  expect(reportPdf.status()).toBe(200);
  expect((await reportPdf.body()).slice(0, 5).toString()).toBe('%PDF-');
});
