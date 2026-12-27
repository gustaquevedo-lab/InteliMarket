// Con clics sobre la copia: crea una cotizacion para un cliente y cambia el plazo de su linea de credito.
//   PW=.../playwright-core node flujo_cotizacion.cjs SALIDA codigoCliente "codigo,codigo" cantidad plazoNuevo
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", cli = "2067", prods = "869,79317", cant = "12", plazo = "21"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${process.env.ROL || "admin"}`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); let n = 0, paso = ""
  p.on("response", async r => { const m = r.request().method(); if (/\/api\/v1/.test(r.url()) && (r.status() >= 400 && !/monitor|heartbeat/.test(r.url()) || m === "PATCH" || (m === "POST" && /(quotes|sales-orders|status.*)$/.test(r.url())))) console.log("  HTTP", m, r.status(), r.url().replace(UI, "").slice(0, 90), (await r.text().catch(() => "")).slice(0, 260)) })
  const foto = async x => { paso = x; await p.waitForTimeout(900); await p.screenshot({ path: `${out}/${++n}_${x}.png` }); console.log("ok", x) }
  try {
    await p.goto(UI + "/quotes"); await p.getByRole("button", { name: /Nueva Cotizaci/i }).first().click()
    await p.getByPlaceholder(/código de cliente/).fill(cli); await p.getByText(`Cód. ${cli}`, { exact: true }).first().click()
    for (const c of prods.split(",")) { await p.locator("[name=producto]").fill(c); await p.locator("button", { hasText: `(${c})` }).first().click() }
    const q = p.getByLabel(/^Cantidad de/); for (let i = 0; i < await q.count(); i++) await q.nth(i).fill(cant)
    await p.waitForTimeout(1500); await foto("cotizacion"); await p.getByRole("button", { name: "Crear cotización" }).click(); await p.waitForTimeout(1500); await foto("creada")
    await p.getByTitle("Ver detalle").first().click(); await foto("detalle"); await p.getByRole("button", { name: "Pasar a pedido" }).click()
    await p.waitForTimeout(1500); await foto("a_pedido"); await p.getByRole("button", { name: "Crear pedido" }).click(); await p.waitForTimeout(2500); await foto("convertida")
    await p.goto(UI + "/credit-accounts"); await p.getByRole("button", { name: /^Editar$/ }).first().click()
    console.log("  plazo actual", await p.locator("[name=plazo]").inputValue()); await p.locator("[name=plazo]").fill(plazo); await foto("plazo")
    await p.getByRole("button", { name: "Guardar Cambios" }).click(); await p.waitForTimeout(2000); await foto("guardado")
    await p.getByPlaceholder("Buscar por cliente o RUC...").fill("SUPER SEIS"); await p.waitForTimeout(1500); await foto("buscar_cuenta")
    await p.getByRole("button", { name: /Nueva Línea/ }).click(); await foto("nueva_linea")
  } catch (e) { console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close()
})()
