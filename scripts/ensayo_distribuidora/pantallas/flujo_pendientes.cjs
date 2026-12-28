// Operaciones sin asiento en Contabilidad: se ven con su motivo y desaparecen al reintentar (03-10).   Antes: el INSERT de flujo_pendientes.sql en la base pantallas
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0; const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/pendientes/.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), (await r.text().catch(() => "")).slice(0, 300)) })
  await p.goto(UI + "/integrated-finance"); await p.getByRole("button", { name: "Libro Diario & Cierre" }).click()
  const c = p.locator("[data-panel=asientos-pendientes]"); await c.waitFor(); await c.scrollIntoViewIfNeeded(); await p.screenshot({ path: out + "/pendientes.png" })
  const x = await c.innerText(); bien("se ve la operacion y su motivo", /Venta/.test(x) && /cerrado/.test(x))
  await c.getByRole("button", { name: "Reintentar" }).click(); await c.waitFor({ state: "detached" }); bien("al reintentar no queda ninguna", true)
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
