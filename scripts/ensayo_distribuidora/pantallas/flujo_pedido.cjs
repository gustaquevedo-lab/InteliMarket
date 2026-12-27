// Toma con clics un pedido de oficina sobre la copia: cliente por codigo, dos productos, una actividad y un plazo mayor al registrado.
//   PW=.../playwright-core node flujo_pedido.cjs SALIDA codigoCliente "codigo,codigo" cantidad "actividad" [plazo]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", cli = "2067", prods = "869,879", cant = "60", act = "DASANI", plazo = ""] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${process.env.ROL || "admin"}`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(15000); let n = 0, paso = ""
  p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && (r.status() >= 400 && !/monitor|heartbeat/.test(r.url()) || (/sales-orders(\/cotizar)?$/.test(r.url()) && r.request().method() === "POST"))) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 90), (await r.text().catch(() => "")).slice(0, +process.env.LARGO || 260)) })
  const foto = async x => { paso = x; await p.waitForTimeout(900); await p.screenshot({ path: `${out}/${++n}_${x}.png` }); console.log("ok", x) }
  try {
    await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: /Nuevo Pedido/i }).first().click(); await foto("vacio")
    await p.getByPlaceholder(/código de cliente/).fill(cli); await p.waitForTimeout(1500); await foto("cliente")
    await p.getByText(`Cód. ${cli}`, { exact: true }).first().click()
    if (plazo) { await p.locator("[name=condicion]").selectOption("credito"); await p.locator("[name=plazo]").fill(plazo) }
    for (const c of prods.split(",")) { await p.locator("[name=producto]").fill(c); await p.locator("button", { hasText: `(${c})` }).first().click() }
    const q = p.getByLabel(/^Cantidad de/); for (let i = 0; i < await q.count(); i++) await q.nth(i).fill(cant)
    await p.waitForTimeout(1500); await foto("sin_actividad")
    if (act) { if (!await p.locator("label", { hasText: act }).count()) await p.getByRole("button", { name: /^Ver las \d+ que alcanzan/ }).click(); await p.locator("label", { hasText: act }).first().click(); await p.waitForTimeout(1500); await foto("con_actividad") }
    await p.getByRole("button", { name: "Crear pedido" }).click(); await p.waitForTimeout(2500); await foto("creado")
  } catch (e) { console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close()
})()
