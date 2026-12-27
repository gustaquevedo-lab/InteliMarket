// En la caja paga facturas de un proveedor (con una nota de credito que resta), las autoriza otra persona y mira saldo y asiento (09-10, 07-10).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_pago.cjs SALIDA "PROVEEDOR" CUENTA_DE_FONDOS
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, prov, fondos] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const entrar = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    const api = async (m, u, body) => { const r = await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) }); return { s: r.status, j: await r.json().catch(() => null) } }
    return { p, api, id: JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub }
  }
  const adm = await entrar("admin"), ger = await entrar("gerente_comercial"), p = adm.p, fecha = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
  const s = (await adm.api("POST", "/distribuidora/route-sessions", { company_id: CIA, cobrador_id: adm.id, fecha, created_by: adm.id })).j
  if (!s.id) throw new Error("no abrio la caja: " + JSON.stringify(s).slice(0, 200))
  try {
    const docs = (await adm.api("GET", "/distribuidora/facturas-por-pagar")).j.filter(f => f.proveedor === prov), pos = docs.filter(f => f.saldo > 100000).slice(0, 2), neg = docs.find(f => f.saldo < 0)
    const parcial = pos[1].saldo - 1000, total = pos[0].saldo + parcial + neg.saldo, cuenta = pos[0].cuenta
    const ver = async () => { await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), s.id); await p.locator("select[name=caja]").selectOption(s.id); await p.locator("[data-dato=debe]").waitFor() }
    const v = p.locator("div.fixed.inset-0").last(), dato = async d => num(await p.locator(`[data-dato=${d}]`).innerText())
    await ver(); await p.getByRole("button", { name: "Pago a proveedor" }).click(); await v.locator("input[name=proveedor]").fill(prov.slice(0, 8)); await v.locator(`[data-proveedor="${pos[0].supplier_id}"]`).waitFor(); await p.screenshot({ path: `${out}/proveedores.png` })
    await v.locator(`[data-proveedor="${pos[0].supplier_id}"]`).click()
    for (const f of [...pos, neg]) await v.getByLabel(`Pagar ${f.numero}`, { exact: true }).check()
    const monto = v.locator(`input[name="paga-${pos[1].numero}"]`), agregar = v.getByRole("button", { name: "Agregar" })
    await monto.fill(String(pos[1].saldo + 1)); igual("no deja pagar de mas", await agregar.isDisabled(), true)
    await monto.fill(""); igual("vaciar el importe no saca la linea", [await monto.count(), await agregar.isDisabled()], [1, true])
    await monto.fill(String(parcial)); igual("total del pago", num(await v.locator("[data-dato=total-pago]").innerText()), total); await p.screenshot({ path: `${out}/facturas.png` }); await agregar.click()
    await p.getByRole("button", { name: "Movimiento", exact: true }).click(); await v.locator("select[name=tipo]").waitFor(); igual("el pago ya no es texto libre", await v.locator("select[name=tipo] option[value=pago_proveedor]").count(), 0)
    await v.locator("select[name=tipo]").selectOption("otro_ingreso"); await v.locator("input[name=concepto]").fill("Fondos para pagos"); await v.locator("input[name=cuenta]").fill(fondos); await v.locator("button").filter({ hasText: fondos }).first().click(); await v.locator("input[name=monto]").fill(String(total)); await v.getByRole("button", { name: "Agregar" }).click()
    igual("la caja queda en cero", [await dato("debe"), await dato("diferencia")], [0, 0]); await p.screenshot({ path: `${out}/caja.png`, fullPage: true })
    await p.getByRole("button", { name: "Pago a proveedor" }).click(); await v.locator("input[name=proveedor]").fill(prov.slice(0, 8)); await v.locator(`[data-proveedor="${pos[0].supplier_id}"]`).click(); igual("lo ya cargado no se ofrece otra vez", await v.getByLabel(`Pagar ${pos[0].numero}`, { exact: true }).count(), 0); await p.keyboard.press("Escape")
    await ver(); await p.getByRole("button", { name: "Pedir autorización" }).click(); await p.getByText("Esperando que un supervisor").waitFor()
    const a = (await ger.api("GET", "/distribuidora/route-sessions/" + s.id + "/planilla")).j.autorizacion; igual("otra persona autoriza", (await ger.api("POST", `/distribuidora/route-session-authorizations/${a.id}/approve`)).s, 200)
    await ver(); await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor()
    const saldos = async () => { const r = Object.fromEntries((await adm.api("GET", "/distribuidora/facturas-por-pagar")).j.map(f => [f.id, f.saldo])); return [...pos, neg].map(f => r[f.id] ?? 0) }
    igual("hasta autorizar no baja la deuda", await saldos(), [...pos, neg].map(f => f.saldo))
    const liq = (await ger.api("GET", "/distribuidora/route-sessions/" + s.id)).j.liquidation; igual("rendicion autorizada", (await ger.api("POST", `/distribuidora/route-liquidations/${liq.id}/authorize`)).s, 200)
    igual("saldo de cada factura", await saldos(), [0, 1000, 0])
    igual("no se revierte por afuera de la caja", (await adm.api("POST", `/financial/invoices/${pos[0].id}/revert-payment?company_id=${CIA}`)).s, 409)
    const d = (await adm.api("GET", `/integrated-finance/accounting/journal?fecha_desde=${fecha}&fecha_hasta=${fecha}&search=Cierre`)).j, fila = (d.items || d.asientos || d.filas || [])[0], c = (await adm.api("GET", `/integrated-finance/accounting/journal/${encodeURIComponent(fila.clave)}`)).j, ls = (c.lineas || c.items || c)
    igual("asiento de la caja", ls.map(l => [String(l.codigo || l.cuenta || l.account_code), num(Math.round(l.debe || 0)), num(Math.round(l.haber || 0))]).sort(), [[cuenta, pos[0].saldo, 0], [cuenta, parcial, 0], [cuenta, 0, -neg.saldo], [fondos, 0, total]].sort())
    await ver(); await p.screenshot({ path: `${out}/autorizada.png`, fullPage: true })
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log("sesion", s.id, mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
