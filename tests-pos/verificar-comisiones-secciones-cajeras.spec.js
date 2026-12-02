const { test, expect } = require('@playwright/test');

const TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0OWFmODEyMi0wODc1LTRkNGItYTkwZS05YjI1YmM1MmYzMTAiLCJpZCI6IjQ5YWY4MTIyLTA4NzUtNGQ0Yi1hOTBlLTliMjViYzUyZjMxMCIsImVtYWlsIjoiZGV2QHN1cGVyZXh0cmEuY29tLnB5Iiwicm9sIjoiYWRtaW4iLCJpc19zdXBlcmFkbWluIjp0cnVlLCJjb21wYW55X2lkIjoiMDAwMDAwMDAtMDAwMC0wMDAwLTAwMDAtMDAwMDAwMDAwMDEwIiwiZXhwIjoxODI0OTI1MDYzLCJ0eXBlIjoiYWNjZXNzIn0.T85px8J_7SWqbhim5qRS1CgB7Ro-etKFBq354EKcizw';

test.describe('Módulo de Comisiones - Metas por Sección y Productos en Caja', () => {
  test('Verifica pestañas, seguimiento por sección y modal de producto fijo en caja', async ({ page }) => {
    test.setTimeout(60000);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.addInitScript((token) => {
      localStorage.setItem('access_token', token);
      localStorage.setItem('cached_user_profile', JSON.stringify({
        id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
        email: 'dev@superextra.com.py',
        nombre: 'Admin Dev',
        rol: 'admin',
        is_superadmin: true,
      }));
    }, TOKEN);

    await page.goto('/commissions', { waitUntil: 'domcontentloaded', timeout: 35000 });
    await expect(page.locator('h1:has-text("Comisiones por Ventas & Rendimiento")')).toBeVisible({ timeout: 15000 });

    // Verificar las 5 pestañas principales
    await expect(page.locator('button:has-text("Metas por Sección")')).toBeVisible();
    await expect(page.locator('button:has-text("Productos en Caja")')).toBeVisible();
    await expect(page.locator('button:has-text("Resumen por Vendedor / Cajero")')).toBeVisible();
    await expect(page.locator('button:has-text("Historial de Comisiones")')).toBeVisible();
    await expect(page.locator('button:has-text("Reglas de Comisión")')).toBeVisible();

    // Esperar carga de secciones y capturar pantalla
    await page.waitForTimeout(2000);
    await page.screenshot({ path: 'screenshots/comisiones-secciones.png', fullPage: false });

    // Si hay al menos una sección, abrir modal de configuración y verificar campos
    const configBtn = page.locator('button:has-text("Configurar")').first();
    if (await configBtn.isVisible().catch(() => false)) {
      await configBtn.click();
      await expect(page.locator('h3:has-text("Parámetros de Sección:")')).toBeVisible({ timeout: 5000 });
      await expect(page.locator('label:has-text("Meta de Venta Mensual")')).toBeVisible();
      await expect(page.locator('label:has-text("Rentabilidad Mínima (%)")')).toBeVisible();
      await page.screenshot({ path: 'screenshots/comisiones-modal-seccion.png', fullPage: false });
      await page.locator('button:has-text("Cancelar")').click();
    }

    // Ir a pestaña Productos en Caja (Telebingo, etc.)
    await page.locator('button:has-text("Productos en Caja")').click();
    await expect(page.locator('h2:has-text("Comisiones Fijas por Producto en Caja")')).toBeVisible({ timeout: 5000 });
    await page.screenshot({ path: 'screenshots/comisiones-productos-caja.png', fullPage: false });

    // Abrir modal de Nuevo Producto con Monto Fijo
    await page.locator('button:has-text("Nuevo Producto con Monto Fijo")').click();
    await expect(page.locator('h3:has-text("Nueva Regla de Comisión")')).toBeVisible({ timeout: 5000 });
    await expect(page.locator('label:has-text("Monto Fijo por Unidad")')).toBeVisible();
    await page.screenshot({ path: 'screenshots/comisiones-modal-telebingo.png', fullPage: false });
    await page.locator('button:has-text("Cancelar")').click();
  });
});
