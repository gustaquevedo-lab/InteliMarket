// En Cuentas de crédito cambia un cliente N a L con motivo y mira el historial (02-09).   PW=.../playwright-core node flujo_credito.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", r => { if (/credit/.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 100)) })
  await p.goto(UI + "/credit-accounts")
  const fila = p.locator("tbody tr").filter({ hasText: "N · No habilitado" }).first(); await fila.waitFor()
  const cliente = (await fila.locator("td").first().locator("div").first().innerText()).trim(), ruc = (await fila.locator("td").nth(1).innerText()).trim()
  await p.screenshot({ path: out + "/1_lista.png" })
  await fila.getByRole("button", { name: "Editar" }).click(); await p.getByText("Sin cambios hechos en InteliMarket").waitFor()
  await p.locator("select[name=estado]").selectOption("L"); await p.locator("input[name=motivo]").fill("Autorizado por gerencia")
  await p.getByRole("button", { name: "Guardar Cambios" }).click(); await p.locator("select[name=estado]").waitFor({ state: "detached" })
  const nueva = p.locator("tbody tr").filter({ hasText: cliente }).filter({ hasText: ruc }).filter({ hasText: "L · Libre" }).first(); await nueva.waitFor(); bien("la lista muestra L", true)
  await nueva.getByRole("button", { name: "Editar" }).click(); await p.getByText("N No habilitado → L Libre").waitFor()
  bien("historial con autor y motivo", await p.getByText(/· .+ · Autorizado por gerencia/).isVisible()); await p.screenshot({ path: out + "/2_historial.png" })
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 400)); process.exit(1) })
