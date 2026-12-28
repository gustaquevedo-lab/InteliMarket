// 02-20 por pantalla: cartera con cheques a plazo y contabilidad contra documentos, con proveedores.   node flujo_deudas.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0; const ok = (t, v) => { if (!v) mal++; console.log(v ? "BIEN " : "MAL  ", t) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => { mal++; console.log("ERROR", String(e).slice(0, 200)) })
  p.on("response", r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400) { mal++; console.log("HTTP", r.status(), r.url().slice(0, 120)) } })
  const total = async () => Number((await p.locator("[data-cartera] .card b").first().innerText()).replace(/\D/g, ""))
  try {
    await p.goto(UI + "/accounts-receivable"); await p.getByRole("button", { name: "Cartera por cobrador" }).click(); await p.locator("[data-grupo]").first().waitFor()
    const antes = await total(); await p.locator("input[name=plazo]").check(); await p.getByText("Con cheques a plazo").waitFor()
    await p.waitForFunction(a => { const e = document.querySelector("[data-cartera] .card b"); return e && Number(e.textContent.replace(/\D/g, "")) !== a }, antes)
    console.log(antes, await total()); ok("suma los cheques a plazo", await total() > antes)
    await p.locator("[data-grupo='4371'] button").click(); await p.getByText("Cheque a plazo").first().waitFor(); await p.screenshot({ path: `${out}/cartera.png` })
    await p.goto(UI + "/integrated-finance"); await p.getByRole("button", { name: "Mayor & Conciliación" }).click(); await p.locator("[data-cuenta='1212']").waitFor()
    ok("personal", await p.locator("[data-cuenta='1131']").count()); ok("proveedores", await p.locator("[data-cuenta^='21']").count() > 10)
    ok("ninguna fila enorme", await p.evaluate(() => [...document.querySelectorAll("[data-panel=conciliacion] tr")].every(r => r.getBoundingClientRect().height < 90)))
    await p.locator("[data-panel=conciliacion]").screenshot({ path: `${out}/conciliacion.png` })
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `MAL: ${mal}` : "TODO BIEN"); await b.close()
})()
