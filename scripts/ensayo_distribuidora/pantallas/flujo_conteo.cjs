// Hace un conteo fisico completo con clics sobre la copia: alta con un producto, dos conteos, cierre y ajuste.
//   PW=.../playwright-core node flujo_conteo.cjs SALIDA [codigo] [cantidad contada]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2] || "/tmp/flujo", cod = process.argv[3] || "20235", cant = process.argv[4] || "7", UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); let n = 0, paso = ""
  p.on("response", async r => { if (r.url().includes("/api/v1") && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 120), (await r.text().catch(() => "")).slice(0, 200)) })
  const foto = async x => { paso = x; await p.waitForTimeout(700); await p.screenshot({ path: `${out}/${++n}_${x}.png` }); console.log("ok", x) }
  try {
    await p.goto(UI + "/inventory"); await p.getByRole("button", { name: /Toma Física/ }).first().click()
    await p.getByRole("button", { name: /Nueva Toma/ }).click()
    const f = p.locator("form").last(); await f.locator("select").first().selectOption({ index: 2 })
    await f.getByRole("button", { name: "Parcial", exact: true }).click()
    await p.locator("#tf-prod").fill(cod); await f.getByRole("button", { name: new RegExp("^" + cod + " ") }).first().click(); await foto("alta")
    await f.getByRole("button", { name: /Crear/ }).click(); await p.getByPlaceholder(/Filtrar planilla/).waitFor(); await foto("planilla")
    const cargar = async () => { const c = p.getByPlaceholder("Ingrese cant...").first(); await c.fill(cant); await c.press("Enter"); await p.waitForTimeout(900) }
    await cargar(); await foto("conteo_1")
    await p.getByRole("button", { name: /Contador 2/ }).first().click(); await cargar(); await foto("conteo_2")
    await p.getByRole("button", { name: /Supervisión/ }).first().click(); await foto("supervisor")
    await p.getByRole("button", { name: /Cerrar Toma/i }).first().click(); await foto("cierre")
    await p.getByRole("button", { name: /Confirmar|Generar/i }).last().click(); await p.waitForTimeout(1500); await foto("cerrado")
    await p.goto(UI + "/inventory"); await p.getByRole("button", { name: /Ajustes/ }).first().click(); await p.waitForTimeout(1200); await foto("ajustes")
  } catch (e) { console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close()
})()
