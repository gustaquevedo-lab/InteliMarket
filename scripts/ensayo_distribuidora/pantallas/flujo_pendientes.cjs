// Pendientes por falta de mercadería: se elige un cliente, se vuelve a cargar y se quita (01-09). Antes: pendientes.py
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0; const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) }); p.on("dialog", d => d.accept())
  await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: "Pendientes", exact: true }).click()
  const filas = p.locator("tbody tr", { has: p.locator("input[type=checkbox][aria-label^=Elegir]") }); await filas.first().waitFor()
  const antes = await filas.count(); bien(`lineas pendientes: ${antes}`, antes > 300); await p.screenshot({ path: out + "/lista.png" })
  await filas.first().locator("input").check(); bien("no deja mezclar clientes", (await p.locator("input[aria-label^=Elegir]:disabled").count()) > 0)
  await p.getByRole("button", { name: "Volver a cargar" }).click(); await p.locator("p", { hasText: /Se creó el pedido|insuficiente/ }).waitFor(); console.log("     ", await p.locator("p", { hasText: /Se creó el pedido|insuficiente/ }).innerText())
  await p.getByLabel("Solo lo que ya hay").check(); const hay = await filas.count(); bien(`ya hay para ${hay}`, hay < antes)
  if (hay) { const n = await filas.count(); await filas.first().locator("input").check(); await p.getByRole("button", { name: "Volver a cargar" }).click(); await p.getByText(/Se creó el pedido/).waitFor(); await p.screenshot({ path: out + "/cargado.png" }); bien("sale de la lista", (await filas.count()) < n + 1) }
  await p.getByLabel("Solo lo que ya hay").uncheck(); const m = await filas.count(); await filas.last().locator("input").check(); await p.getByRole("button", { name: "Quitar", exact: true }).click(); await p.getByText(/Se quitaron 1/).waitFor(); await p.waitForTimeout(800); bien("quitar saca una", (await filas.count()) === m - 1)
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
