// En la caja da un anticipo en cuotas a un funcionario, lo autoriza otra persona y mira su cuenta, el comprobante y el asiento (10-01, 10-02).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_anticipo.cjs SALIDA CODIGO_FUNCIONARIO CUENTA_DE_FONDOS
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cod, fondos] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const entrar = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => {} }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    const api = async (m, u, body) => { const r = await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) }); return { s: r.status, j: await r.json().catch(() => null) } }
    return { p, ctx, api, id: JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub }
  }
  const adm = await entrar("admin"), ger = await entrar("gerente_comercial"), p = adm.p, fecha = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
  const mas = n => { const [a, m, d] = fecha.split("-").map(Number), x = new Date(Date.UTC(a, m - 1 + n, 1)), u = new Date(Date.UTC(a, m + n, 0)).getUTCDate(); return `${x.getUTCFullYear()}-${String(x.getUTCMonth() + 1).padStart(2, "0")}-${String(Math.min(d, u)).padStart(2, "0")}` }
  const s = (await adm.api("POST", "/distribuidora/route-sessions", { company_id: CIA, cobrador_id: adm.id, fecha, created_by: adm.id })).j
  if (!s.id) throw new Error("no abrio la caja: " + JSON.stringify(s).slice(0, 200))
  try {
    const cuenta = async () => (await adm.api("GET", `/employee-accounts/statement?employee_codigo=${cod}`)).j.movimientos.filter(m => m.route_session_id === s.id).map(m => [m.fecha_vencimiento, m.monto, m.signo]).sort()
    const v = p.locator("div.fixed.inset-0").last(), dato = async d => num(await p.locator(`[data-dato=${d}]`).innerText())
    const ver = async () => { await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), s.id); await p.locator("select[name=caja]").selectOption(s.id); await p.locator("[data-dato=debe]").waitFor() }
    await ver(); await p.getByRole("button", { name: "Movimiento", exact: true }).click()
    const agregar = v.getByRole("button", { name: "Agregar" })
    await v.locator("select[name=tipo]").selectOption("anticipo"); await v.locator("input[name=concepto]").fill("COMPRA DE MERCADERIAS"); await v.locator("input[name=monto]").fill("243932")
    igual("sin funcionario no deja agregar", await agregar.isDisabled(), true)
    await v.locator("input[name=funcionario]").fill(cod); await v.locator(`[data-funcionario="${cod}"]`).click(); await v.locator("input[name=cuotas]").fill("3"); await p.screenshot({ path: `${out}/anticipo.png` }); await agregar.click()
    await p.getByRole("button", { name: "Movimiento", exact: true }).click(); await v.locator("select[name=tipo]").selectOption("otro_ingreso"); await v.locator("input[name=concepto]").fill("Fondos"); await v.locator("input[name=cuenta]").fill(fondos); await v.locator("button").filter({ hasText: fondos }).first().click(); await v.locator("input[name=monto]").fill("243932"); await agregar.click()
    igual("la caja queda en cero", [await dato("debe"), await dato("diferencia")], [0, 0])
    const [w] = await Promise.all([adm.ctx.waitForEvent("page"), p.getByRole("button", { name: "Comprobante para firmar" }).click()]), txt = await w.locator("body").innerText()
    igual("comprobante", ["243.932", cod, "3 cuotas", "Hecho por", "Autorizado por", "Recibí conforme"].filter(x => !txt.includes(x)), []); await w.screenshot({ path: `${out}/comprobante.png` }); await w.close()
    await p.screenshot({ path: `${out}/caja.png`, fullPage: true })
    await ver(); await p.getByRole("button", { name: "Pedir autorización" }).click(); await p.getByText("Esperando que un supervisor").waitFor()
    const a = (await ger.api("GET", "/distribuidora/route-sessions/" + s.id + "/planilla")).j.autorizacion; igual("otra persona autoriza", (await ger.api("POST", `/distribuidora/route-session-authorizations/${a.id}/approve`)).s, 200)
    await ver(); await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor()
    igual("hasta autorizar no hay deuda", await cuenta(), [])
    const liq = (await ger.api("GET", "/distribuidora/route-sessions/" + s.id)).j.liquidation; igual("rendicion autorizada", (await ger.api("POST", `/distribuidora/route-liquidations/${liq.id}/authorize`)).s, 200)
    igual("deuda en tres cuotas", await cuenta(), [[mas(0), 83932, "debito"], [mas(1), 80000, "debito"], [mas(2), 80000, "debito"]])
    const d = (await adm.api("GET", `/integrated-finance/accounting/journal?fecha_desde=${fecha}&fecha_hasta=${fecha}&search=Cierre`)).j, fila = (d.items || d.asientos || d.filas || [])[0], c = (await adm.api("GET", `/integrated-finance/accounting/journal/${encodeURIComponent(fila.clave)}`)).j, ls = (c.lineas || c.items || c)
    igual("asiento de la caja", ls.map(l => [String(l.codigo || l.cuenta || l.account_code), num(Math.round(l.debe || 0)), num(Math.round(l.haber || 0))]).sort(), [["1131", 243932, 0], [fondos, 0, 243932]].sort())
    await ver(); await p.screenshot({ path: `${out}/autorizada.png`, fullPage: true })
    const men = await entrar("vendedor"); igual("un vendedor no ve la lista de funcionarios", (await men.api("GET", "/distribuidora/funcionarios")).s, 403)
    igual("alta de un funcionario nuevo", (await adm.api("POST", "/employee-accounts/employees", { codigo: "99901", nombre: "Persona De Prueba" })).s, 201); igual("codigo repetido", (await adm.api("POST", "/employee-accounts/employees", { codigo: "99901", nombre: "Otra Persona" })).s, 409)
    await p.goto(UI + "/personal/cuenta-corriente"); await p.getByRole("button", { name: "Extracto" }).first().click(); await p.locator("select.input-field").first().selectOption(cod); await p.getByText("COMPRA DE MERCADERIAS-Cuota #2 de 3").first().waitFor(); await p.screenshot({ path: `${out}/extracto.png` })
    await p.getByRole("button", { name: "Cargar movimiento" }).first().click(); await p.getByText("El funcionario es nuevo").click(); await p.screenshot({ path: `${out}/alta.png` })
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log("sesion", s.id, mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
