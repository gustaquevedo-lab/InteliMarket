// Pantallas de 01-15, 01-16 y 03-14: pedido con forma de pago, ficha para habilitar credito, planilla de caja y documentos sin aprobar.
//   node flujo_condiciones.cjs SALIDA codigo_cliente        (despues de condiciones_pedido.py dejar, que deja una factura rechazada)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", cli] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0, n = 0
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const probar = async (nombre, f) => {
    const p = await ctx.newPage(); p.setDefaultTimeout(15000); p.on("pageerror", e => { mal++; console.log("  ERROR de pantalla", nombre, String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) { mal++; console.log("  HTTP", nombre, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 200)) } })
    try { await f(p); console.log("ok", nombre) } catch (e) { mal++; console.log("FALLO", nombre, String(e).slice(0, 400)) }
    await p.waitForTimeout(400); await p.screenshot({ path: `${out}/${nombre}.png`, fullPage: true })
  }
  const elegir = async (caja) => { await caja.locator("input").first().fill(cli); await caja.getByText(`Cód. ${cli}`, { exact: true }).click() }
  await Promise.all([
    probar("sifen", async p => {
      await p.goto(UI + "/sifen"); await p.getByText("RUC del receptor inexistente").waitFor(); await p.waitForTimeout(400); await p.screenshot({ path: `${out}/sifen_antes.png`, fullPage: true })
      await p.getByRole("button", { name: "Reenviar" }).first().click(); await p.getByText("No hay facturas ni notas de crédito sin aprobar.").waitFor() }),
    probar("pedido", async p => {
      await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: /Nuevo pedido/i }).first().click(); const v = p.locator("div.fixed.inset-0").last(); await v.locator("select[name=condicion]").waitFor(); await elegir(v)
      await v.locator("select[name=condicion]").selectOption("credito"); await v.locator("select[name=forma]").selectOption("cheque_plazo") }),
    probar("habilitar", async p => {
      await p.goto(UI + "/credit-accounts"); await p.getByRole("button", { name: /Aprobaciones/ }).first().click(); await elegir(p.locator("form").filter({ hasText: "Autorizar" }).first())
      const f = p.locator("[data-ficha]"); await f.getByText(/El vendedor (no )?puede venderle a crédito/).waitFor(); const antes = await f.getByRole("button").first().innerText()
      await f.getByRole("button").first().click(); await f.getByRole("button", { name: antes === "Quitar" ? "Habilitar" : "Quitar" }).waitFor() }),
    probar("caja", async p => { await p.goto(UI + "/distribuidora/rendiciones"); await p.getByText("con cheque a plazo").waitFor() })])
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
