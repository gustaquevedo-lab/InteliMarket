// 06-21 en la copia: etiquetas por factura de compra, por precios cambiados y a mano. node flujo_etiquetas.cjs SALIDA (FACTURA=numero, SKU=producto con mayorista)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1500, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(25000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  const filas = () => p.locator("table tbody tr"), pedido = () => p.waitForResponse(r => r.url().includes("/label-printing/resolve"))
  try {
    await p.goto(UI + "/etiquetas"); await p.getByRole("button", { name: "Factura de compra" }).click()
    const f = p.locator("button", { hasText: /\d\d\/\d\d\/20\d\d/ }); await f.first().waitFor(); ver("facturas recientes", true, `${await f.count()}; ${(await f.first().innerText()).replace(/\n/g, " ")}`)
    if (process.env.FACTURA) { await p.getByPlaceholder("Número de factura o proveedor").fill(process.env.FACTURA); await p.locator("button", { hasText: process.env.FACTURA }).first().waitFor() }
    let r = pedido(); await f.first().click(); const it = await (await r).json(); await filas().first().waitFor()
    ver("trae los productos de la factura, una etiqueta de cada uno", it.length > 0 && await filas().count() === it.length && it.every(x => x.cantidad === 1), it.length); await p.screenshot({ path: `${out}/factura.png` })
    await p.getByRole("button", { name: "Precios cambiados" }).click(); r = pedido(); await p.getByRole("button", { name: "Esta semana" }).click(); const c = await (await r).json()
    ver("precios cambiados esta semana", Array.isArray(c), c.length); await p.screenshot({ path: `${out}/cambiados.png` })
    await p.getByRole("button", { name: "Manual", exact: true }).click(); await p.getByPlaceholder("Buscar por código de barras").fill(process.env.SKU)
    await p.locator("div", { hasText: new RegExp(`^${process.env.SKU}$`) }).first().waitFor().catch(() => {}); await p.getByRole("button", { name: "1", exact: true }).first().click()
    const fila = filas().filter({ hasText: process.env.SKU }).last(); await fila.waitFor(); ver("a mano lleva el mayorista real", /\d+\+/.test(await fila.innerText()), (await fila.innerText()).replace(/\s+/g, " ")); await p.screenshot({ path: `${out}/mano.png` })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
