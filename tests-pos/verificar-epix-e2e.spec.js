/**
 * === BEGIN E-PIX EXPERIMENT (REMOVER ARCHIVO COMPLETO AL FINALIZAR) ===
 *
 * Prueba E2E dual real con Playwright contra Producción (http://100.83.91.76:5173):
 * - Intercepta en el POS únicamente `GET /api/v1/cash-sessions/active-user` y
 *   `POST /api/v1/sales` para no escribir sesión/factura ficticia en `public`.
 * - Todo lo demás (login, sigilo 404/redirect, catálogo real de hoy, cotización BRL,
 *   creación del QR interno con CPF 84729163591, decodificación óptica PNG con @zxing/library,
 *   PWA /epix, manifest dinámico + íconos, aprobación y polling automático del POS)
 *   corre 100% en vivo contra Producción.
 *
 * Uso:
 *   EPIX_DEV_TOKEN=... EPIX_OTHER_TOKEN=... node tests-pos/verificar-epix-e2e.spec.js
 */

const path = require('path')
const fs = require('fs')
const { chromium } = require('./node_modules/playwright')
const {
  BinaryBitmap,
  HybridBinarizer,
  RGBLuminanceSource,
  QRCodeReader,
} = require(path.resolve(__dirname, '../ui-web/node_modules/@zxing/library/cjs/index.js'))

const UI_BASE = process.env.EPIX_UI_BASE || 'http://100.83.91.76:5173'
const DEV_TOKEN = process.env.EPIX_DEV_TOKEN
const OTHER_TOKEN = process.env.EPIX_OTHER_TOKEN
const PRODUCT_BARCODE = process.env.EPIX_PRODUCT_BARCODE || '7891040117277'
const SESSION_ID = process.env.EPIX_SESSION_ID || '99999999-0000-4000-8000-00000000e2e1'
const SHOT_DIR = path.resolve(__dirname, 'screenshots')

if (!DEV_TOKEN || !OTHER_TOKEN) {
  console.error('Faltan EPIX_DEV_TOKEN / EPIX_OTHER_TOKEN')
  process.exit(1)
}

fs.mkdirSync(SHOT_DIR, { recursive: true })

function detectExecutablePath() {
  const candidates = [
    process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    '/Users/gustaquevedo/Library/Caches/ms-playwright/chromium_headless_shell-1260/chrome-headless-shell-mac-arm64/chrome-headless-shell',
    '/Users/gustaquevedo/Library/Caches/ms-playwright/chromium_headless_shell-1217/chrome-headless-shell-mac-arm64/chrome-headless-shell',
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  ].filter(Boolean)
  for (const p of candidates) {
    if (fs.existsSync(p)) return p
  }
  return undefined
}

async function decodeQrImageFromPage(page, imgLocator) {
  const rgbaInfo = await imgLocator.evaluate(async (img) => {
    if (!img.complete) {
      await new Promise((res, rej) => {
        img.onload = res
        img.onerror = rej
      })
    }
    const canvas = document.createElement('canvas')
    canvas.width = img.naturalWidth || 320
    canvas.height = img.naturalHeight || 320
    const ctx = canvas.getContext('2d')
    ctx.fillStyle = '#FFFFFF'
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
    const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height)
    return {
      width: canvas.width,
      height: canvas.height,
      data: Array.from(imageData.data),
    }
  })

  const len = rgbaInfo.width * rgbaInfo.height
  const luminances = new Uint8ClampedArray(len)
  for (let i = 0; i < len; i++) {
    const r = rgbaInfo.data[i * 4]
    const g = rgbaInfo.data[i * 4 + 1]
    const b = rgbaInfo.data[i * 4 + 2]
    luminances[i] = ((r * 306 + g * 601 + b * 117) >> 10) & 0xff
  }
  const source = new RGBLuminanceSource(luminances, rgbaInfo.width, rgbaInfo.height)
  const bitmap = new BinaryBitmap(new HybridBinarizer(source))
  const reader = new QRCodeReader()
  return reader.decode(bitmap).getText()
}

async function run() {
  const browser = await chromium.launch({ headless: true, executablePath: detectExecutablePath() })
  try {
    // ── 1. Stealth UI checks (unauthenticated + non-dev user) ───────────────
    console.log('[1/5] Verificando sigilo de /epix en Producción...')
    const ctxAnon = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const pAnon = await ctxAnon.newPage()
    await pAnon.goto(`${UI_BASE}/epix`, { waitUntil: 'networkidle' })
    const anonText = await pAnon.locator('body').innerText()
    if (/e-pix/i.test(anonText)) {
      throw new Error('FUGA DE SIGILO: la pantalla de login anónima en /epix menciona e-PIX')
    }
    const anonManifest = await pAnon.evaluate(() => document.querySelector('link[rel="manifest"]')?.getAttribute('href') || '')
    if (/epix/i.test(anonManifest)) {
      throw new Error(`FUGA DE SIGILO: manifest anónimo apunta a ${anonManifest}`)
    }
    console.log('✓ Login anónimo en /epix no revela e-PIX ni su manifest')
    await ctxAnon.close()

    const ctxOther = await browser.newContext({ viewport: { width: 1280, height: 800 } })
    const pOther = await ctxOther.newPage()
    await pOther.goto(`${UI_BASE}/login`, { waitUntil: 'domcontentloaded' })
    await pOther.evaluate((tok) => {
      localStorage.setItem('access_token', tok)
      localStorage.setItem('refresh_token', tok)
    }, OTHER_TOKEN)
    await pOther.goto(`${UI_BASE}/epix`, { waitUntil: 'networkidle' })
    await pOther.waitForTimeout(1500)
    const otherText = await pOther.locator('body').innerText()
    if (/e-pix/i.test(otherText)) {
      throw new Error('FUGA DE SIGILO: usuario no-dev vio la palabra e-PIX en /epix')
    }
    const otherManifest = await pOther.evaluate(() => document.querySelector('link[rel="manifest"]')?.getAttribute('href') || '')
    if (/epix/i.test(otherManifest)) {
      throw new Error(`FUGA DE SIGILO: usuario no-dev recibió manifest ${otherManifest}`)
    }
    const otherSharedTok = await pOther.evaluate(() => localStorage.getItem('access_token'))
    if (otherSharedTok !== OTHER_TOKEN) {
      throw new Error('La página /epix modificó o borró el access_token compartido del ERP')
    }
    if (!/Iniciá sesión para continuar/i.test(otherText)) {
      throw new Error(`Se esperaba pantalla neutra de login en /epix para otro usuario, se vio: ${otherText.slice(0, 120)}`)
    }
    console.log('✓ Con otro usuario del ERP en localStorage, /epix muestra login neutro sin revelar e-PIX ni tocar su sesión')
    await ctxOther.close()

    // ── 2. Dual-context: POS (Desktop) + e-PIX PWA (Mobile) en Producción ───
    console.log('[2/5] Abriendo Caja POS en Producción (mock solo active-user y POST /sales)...')
    const ctxPos = await browser.newContext({ viewport: { width: 1366, height: 900 } })
    const pPos = await ctxPos.newPage()

    let interceptedSalePayload = null
    await pPos.route('**/api/v1/cash-sessions/active-user*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: SESSION_ID,
          register_id: '6ac902ab-f641-4a0f-bdb0-79224fc84139',
          register_nombre: 'Caja 1',
          register_codigo: 'POS-011',
          user_id: '49af8122-0875-4d4b-a90e-9b25bc52f310',
          cajero_nombre: 'Dev Admin',
          monto_apertura: 500000,
          monto_apertura_usd: 0,
          monto_apertura_brl: 300,
          fecha_apertura: new Date().toISOString(),
          estado: 'abierta',
          total_ventas: 0,
          total_cobrado: 0,
        }),
      })
    })
    await pPos.route('**/api/v1/sales', async (route) => {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON()
        interceptedSalePayload = body
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: body?.id || '00000000-0000-4000-8000-00000000e2e2',
            numero: body?.numero || '001-011-9999999',
            numero_interno: 'EPIX-E2E',
            total: body?.total || 15100,
            estado: 'completada',
          }),
        })
        return
      }
      await route.continue()
    })

    let createdPixData = null
    pPos.on('response', async (res) => {
      if (res.url().includes('/v1/plugpay/pix/create') && res.request().method() === 'POST') {
        try { createdPixData = await res.json() } catch { /* noop */ }
      }
    })

    await pPos.goto(`${UI_BASE}/login`, { waitUntil: 'domcontentloaded' })
    await pPos.evaluate((tok) => {
      localStorage.setItem('access_token', tok)
      localStorage.setItem('refresh_token', tok)
      localStorage.removeItem('current_cash_session')
      localStorage.setItem('pos_receipt_template_config', JSON.stringify({ usar_numero_interno_venta: true }))
    }, DEV_TOKEN)

    await pPos.goto(`${UI_BASE}/pos`, { waitUntil: 'networkidle', timeout: 30000 })
    await pPos.waitForTimeout(2500)

    const barcodeInput = pPos.locator('input[placeholder*="Escanear" i], input[placeholder*="código" i], input[placeholder*="Buscar" i]').first()
    await barcodeInput.waitFor({ state: 'visible', timeout: 15000 })
    await barcodeInput.click()
    await barcodeInput.fill(PRODUCT_BARCODE)
    await barcodeInput.press('Enter')
    await pPos.waitForTimeout(2000)

    const plugPayBtn = pPos.getByRole('button', { name: /Plug Pay/i }).first()
    if (!(await plugPayBtn.isVisible().catch(() => false))) {
      await pPos.keyboard.press('F2')
      await pPos.waitForTimeout(1000)
    }
    if (!(await plugPayBtn.isVisible().catch(() => false))) {
      const cobrarBtn = pPos.getByRole('button', { name: /Cobrar|Pagar/i }).first()
      if (await cobrarBtn.isVisible().catch(() => false)) {
        await cobrarBtn.click()
        await pPos.waitForTimeout(1000)
      }
    }

    await plugPayBtn.waitFor({ state: 'visible', timeout: 10000 })
    await plugPayBtn.click()
    await pPos.waitForTimeout(600)

    const pixTab = pPos.getByRole('button', { name: /PIX Brasil/i }).first()
    if (await pixTab.isVisible().catch(() => false)) {
      await pixTab.click()
      await pPos.waitForTimeout(400)
    }

    const cpfInput = pPos.locator('input[placeholder="52998224725"]').first()
    await cpfInput.waitFor({ state: 'visible', timeout: 8000 })
    await cpfInput.fill('84729163591')

    console.log('[3/5] Generando QR interno real en POS con CPF 84729163591...')
    await pPos.getByRole('button', { name: /Generar PIX/i }).first().click()

    const qrImg = pPos.locator('img[alt="PIX QR Code Brasil"]').first()
    await qrImg.waitFor({ state: 'visible', timeout: 20000 })
    await pPos.waitForTimeout(800)

    const posQrShot = path.join(SHOT_DIR, '1-pos-qr-esperando.png')
    await pPos.screenshot({ path: posQrShot })
    console.log(`✓ QR visible en POS y captura guardada: ${posQrShot}`)

    const decodedQrText = await decodeQrImageFromPage(pPos, qrImg)
    console.log(`✓ QR decodificado ópticamente con ZXing (${decodedQrText.length} chars)`)
    if (!decodedQrText.includes('br.gov.bcb.pix') || !decodedQrText.includes('EXTRA SUPERMERCADO')) {
      throw new Error(`QR decodificado inesperado: ${decodedQrText}`)
    }

    const txnLogId = createdPixData?.transaction_log_id
    const idTx = createdPixData?.data?.IdTransacao
    const refInterna = createdPixData?.data?.referenciaInterna
    const valueBrl = createdPixData?.data?.valueBRL
    console.log(`  -> txn_id=${txnLogId}, IdTransacao=${idTx}, ref=${refInterna}, valueBRL=R$ ${valueBrl}`)

    // ── 3. Abrir PWA privada e-PIX en móvil ─────────────────────────────────
    console.log('[4/5] Abriendo PWA privada /epix como dev@superextra.com.py (390x844)...')
    const ctxEpix = await browser.newContext({ viewport: { width: 390, height: 844 } })
    const pEpix = await ctxEpix.newPage()

    await pEpix.goto(`${UI_BASE}/login`, { waitUntil: 'domcontentloaded' })
    await pEpix.evaluate((tok) => {
      localStorage.setItem('access_token', tok)
      localStorage.setItem('refresh_token', tok)
    }, DEV_TOKEN)
    await pEpix.goto(`${UI_BASE}/epix`, { waitUntil: 'networkidle', timeout: 20000 })
    await pEpix.waitForTimeout(1500)

    const manifestHref = await pEpix.evaluate(() => document.querySelector('link[rel="manifest"]')?.getAttribute('href') || '')
    if (!manifestHref.includes('/api/v1/plugpay/epix/manifest.webmanifest?token=')) {
      throw new Error(`Manifest dinámico inválido en /epix: ${manifestHref}`)
    }
    const manifestCheck = await pEpix.evaluate(async (href) => {
      const r = await fetch(href)
      const json = await r.json()
      const icons = []
      for (const ic of json.icons || []) {
        const ir = await fetch(ic.src)
        icons.push({ status: ir.status, ct: ir.headers.get('content-type'), size: (await ir.blob()).size })
      }
      return { status: r.status, short_name: json.short_name, start_url: json.start_url, icons }
    }, manifestHref)
    if (manifestCheck.status !== 200 || manifestCheck.short_name !== 'e-PIX' || manifestCheck.icons.some((i) => i.status !== 200)) {
      throw new Error(`Manifest/íconos e-PIX fallaron: ${JSON.stringify(manifestCheck)}`)
    }
    console.log(`✓ Manifest dinámico e-PIX + íconos 192/512 OK: ${JSON.stringify(manifestCheck)}`)

    await pEpix.getByText(`ID ${idTx}`).first().waitFor({ state: 'visible', timeout: 10000 })
    console.log(`✓ Cobro ID ${idTx} visible en la bandeja en vivo de e-PIX`)

    const payloadInput = pEpix.locator('input[placeholder*="Pegar código PIX"]').first()
    await payloadInput.fill(decodedQrText)
    await pEpix.getByRole('button', { name: /^Validar$/ }).click()

    await pEpix.getByText('Confirmar Pago PIX').first().waitFor({ state: 'visible', timeout: 10000 })
    await pEpix.getByText('847.291.635-91').first().waitFor({ state: 'visible', timeout: 5000 })
    const epixConfirmShot = path.join(SHOT_DIR, '2-epix-confirmacion.png')
    await pEpix.screenshot({ path: epixConfirmShot })
    console.log(`✓ Modal canónico de confirmación abierto: ${epixConfirmShot}`)

    await pEpix.getByRole('button', { name: /Aprobar Pago PIX/i }).click()
    await pEpix.getByText(/Pago aprobado\. La caja imprimirá el voucher PIX/i).first().waitFor({ state: 'visible', timeout: 10000 })
    const epixApprovedShot = path.join(SHOT_DIR, '3-epix-aprobado.png')
    await pEpix.screenshot({ path: epixApprovedShot })
    console.log(`✓ Pago aprobado en e-PIX: ${epixApprovedShot}`)

    // ── 4. Verificar polling automático + Confirmar venta en POS ────────────
    console.log('[5/5] Esperando polling automático en POSPage.tsx y confirmando venta...')
    await pPos.bringToFront()
    await pPos.getByText(/Transacción PIX Aprobada/i).first().waitFor({ state: 'visible', timeout: 15000 })
    await pPos.waitForTimeout(800)
    const posApprovedShot = path.join(SHOT_DIR, '4-pos-pix-aprobado.png')
    await pPos.screenshot({ path: posApprovedShot })
    console.log(`✓ POS pasó automáticamente a «Transacción PIX Aprobada»: ${posApprovedShot}`)

    const finishBtn = pPos.getByRole('button', { name: /Confirmar Cobro e Imprimir Factura/i }).first()
    await finishBtn.waitFor({ state: 'visible', timeout: 10000 })
    await finishBtn.click()
    await pPos.waitForTimeout(2500)

    if (!interceptedSalePayload) {
      const errShot = path.join(SHOT_DIR, '4b-pos-after-confirm.png')
      await pPos.screenshot({ path: errShot })
      throw new Error(`Confirmar venta no emitió POST /api/v1/sales (captura: ${errShot})`)
    }
    const pixPayment = (interceptedSalePayload.payments || []).find(
      (p) => String(p.forma_pago).toUpperCase() === 'PIX' && p.proveedor === 'plugpay'
    )
    if (!pixPayment) {
      throw new Error(`POST /api/v1/sales no incluyó pago PIX plugpay: ${JSON.stringify(interceptedSalePayload.payments)}`)
    }
    console.log(`✓ Payload de venta verificado: ${JSON.stringify(pixPayment)}`)
    console.log('EPIX_E2E_RESULT=' + JSON.stringify({
      txn_log_id: txnLogId,
      id_transacao: idTx,
      referencia_interna: refInterna,
      value_brl: valueBrl,
      monto_pyg: pixPayment.monto,
      product_barcode: PRODUCT_BARCODE,
      sale_payments: interceptedSalePayload.payments,
    }))

    await ctxEpix.close()
    await ctxPos.close()
  } finally {
    await browser.close()
  }
}

run().catch((err) => {
  console.error('❌ FALLÓ E2E e-PIX:', err)
  process.exit(1)
})

/* === END E-PIX EXPERIMENT === */
