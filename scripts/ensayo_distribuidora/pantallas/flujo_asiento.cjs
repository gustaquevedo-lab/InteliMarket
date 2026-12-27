// Asiento a mano desde Contabilidad: no deja grabar sin cuadrar, entra al balance y se reversa una sola vez (09-01, 09-05).
//   bash levantar.sh; UI en 5199;  PW=.../playwright-core node flujo_asiento.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199", C = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, a, "esperado", e) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const get = async u => (await fetch(`${UI}/api/v1/integrated-finance/accounting/${u}`, { headers: H })).json()
  const periodo = (await get(`periods?company_id=${C}`)).find(p => p.fecha_inicio === "2026-12-01")
  const saldo = async () => { const i = (await get(`trial-balance?company_id=${C}&period_id=${periodo.id}`)).items; const f = c => i.find(x => x.codigo === c) || { debe: 0, haber: 0 }; return [f("1115").debe - f("1115").haber, f("4222").debe - f("4222").haber] }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/integrated-finance/.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
  p.on("dialog", d => d.accept("prueba"))
  try {
    const antes = await saldo()
    await p.goto(UI + "/integrated-finance"); await p.getByRole("button", { name: "Libro Diario & Cierre" }).click()
    await p.locator("tr[data-asiento]").first().waitFor(); await p.screenshot({ path: `${out}/diario.png`, fullPage: true })
    await p.locator("tr[data-asiento]").first().click(); await p.waitForTimeout(700); await p.screenshot({ path: `${out}/lineas.png` })
    await p.getByRole("button", { name: "Nuevo Asiento Manual" }).click()
    const v = p.locator("div.fixed.inset-0").last(), g = v.getByRole("button", { name: "Grabar asiento" })
    await v.locator("input[name=fecha-asiento]").fill("2026-12-22"); await v.locator("input[name=concepto-asiento]").fill("Ajuste de prueba del ensayo")
    await v.locator("input[name=cuenta-0]").fill("4222"); await v.locator("input[name=debe-0]").fill("150000")
    await v.locator("input[name=cuenta-1]").fill("1115"); await v.locator("input[name=haber-1]").fill("140000")
    igual("sin cuadrar no se puede grabar", await g.isDisabled(), true); await p.screenshot({ path: `${out}/sin_cuadrar.png` })
    const cuentas = await get(`../account-plan?company_id=${C}`), id = c => cuentas.find(x => x.codigo === c).id
    const mandar = (lines, fecha = "2026-12-22") => fetch(`${UI}/api/v1/integrated-finance/accounting/entries/manual?company_id=${C}`, { method: "POST", headers: H, body: JSON.stringify({ fecha, concepto: "x", lines }) })
    igual("debe sin haber, directo al servidor", (await mandar([{ account_id: id("4222"), tipo: "debe", monto: 1000 }])).status, 400)
    igual("desbalanceado, directo al servidor", (await mandar([{ account_id: id("4222"), tipo: "debe", monto: 1000 }, { account_id: id("1115"), tipo: "haber", monto: 900 }])).status, 400)
    igual("periodo cerrado", (await mandar([{ account_id: id("4222"), tipo: "debe", monto: 1000 }, { account_id: id("1115"), tipo: "haber", monto: 1000 }], "2026-05-10")).status, 400)
    await v.locator("input[name=haber-1]").fill("150000"); await g.click(); await v.waitFor({ state: "detached" }).catch(() => {})
    const d1 = await saldo(); igual("entra al balance", [d1[0] - antes[0], d1[1] - antes[1]], [-150000, 150000])
    await p.locator("input[name=buscar-asiento]").fill("ajuste de prueba del ensayo"); const f = p.locator('tr[data-asiento^="M261222"]').first(); await f.click()
    await p.getByRole("button", { name: "Reversar este asiento" }).click(); await p.getByText(/Reversado con el asiento/).first().waitFor(); await p.locator("input[name=buscar-asiento]").fill("reverso de m261222"); await p.locator('tr[data-asiento^="R"]').first().waitFor(); await p.locator('tr[data-asiento^="R"]').first().click(); await p.waitForTimeout(600); await p.screenshot({ path: `${out}/reversado.png`, fullPage: true })
    igual("el reverso deja el balance como estaba", await saldo(), antes)
    await p.locator("input[name=buscar-asiento]").fill("ajuste de prueba del ensayo"); await p.locator('tr[data-asiento^="M261222"]').first().waitFor()
    const n = await p.locator('tr[data-asiento^="M261222"]').first().getAttribute("data-asiento")
    igual("no se reversa dos veces", (await fetch(`${UI}/api/v1/integrated-finance/accounting/entries/${n}/reverse?company_id=${C}`, { method: "POST", headers: H, body: '{"motivo":"otra"}' })).status, 400)
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
