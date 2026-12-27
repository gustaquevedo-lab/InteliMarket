// En Cuenta del personal > Pagos registra un pago ya preparado, baja la lista y anula (10-21). Necesita dos órdenes "Sueldos 2026-10" cargadas en la copia.
//   PW=.../playwright-core node flujo_pago_sueldos.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const entrar = async (rol, viewport) => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json()
    const ctx = await b.newContext({ viewport, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block", acceptDownloads: true })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", r => { if (/sueldok|financial/.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 100)) })
    await p.goto(UI + "/personal/cuenta-corriente"); await p.getByRole("button", { name: "Pagos", exact: true }).click(); return p
  }
  const p = await entrar("admin", { width: 1440, height: 1000 })
  await p.getByRole("heading", { name: "Órdenes de pago" }).waitFor()
  bien("avisa que SueldOK no responde y muestra lo demás", await p.getByText("Solo se muestran los sueldos cerrados").isVisible())
  bien("noviembre cerrado, falta preparar", await p.getByText("Sueldos 2026-11").isVisible())
  await p.getByRole("button", { name: "Registrar pago" }).first().click()
  const sel = p.locator("select").filter({ hasText: "Elegir cuenta" }); await p.waitForFunction(() => document.querySelectorAll("select option").length > 1)
  console.log("cuentas:", (await sel.locator("option").allInnerTexts()).join(" | "))
  await sel.selectOption({ index: 1 }); await p.screenshot({ path: out + "/1_pagar.png", fullPage: true })
  await p.getByRole("button", { name: /^Registrar pago de/ }).click(); await p.waitForTimeout(400); await p.screenshot({ path: out + "/2_confirmar.png" })
  await p.getByRole("button", { name: "Registrar pago", exact: true }).last().click()
  await p.getByText(/^Pagada el/).waitFor(); bien("queda pagada", true)
  const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Lista en Excel" }).first().click()]); bien("baja " + d.suggestedFilename(), /^PS-.*xlsx$/.test(d.suggestedFilename()))
  await p.screenshot({ path: out + "/3_pagada.png", fullPage: true })
  p.once("dialog", x => x.accept("prueba")); await p.getByRole("button", { name: "Anular" }).first().click(); await p.getByText("Anulada: prueba").waitFor(); bien("anulada", true)
  const m = await entrar("admin", { width: 390, height: 844 }); await m.getByRole("heading", { name: "Órdenes de pago" }).waitFor(); await m.screenshot({ path: out + "/4_telefono.png", fullPage: true })
  bien("en el teléfono no se sale de ancho", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 400)); process.exit(1) })
