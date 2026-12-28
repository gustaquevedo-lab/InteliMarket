// En el pago a proveedor marca «Retener IVA» y mira el monto propuesto, los frenos y las dos lineas de la caja (09-11).
//   bash levantar.sh nueva; una factura con IVA y el rol retencion_iva_proveedores en la base pantallas; UI en 5199;  PW=.../playwright-core node flujo_retencion.cjs SALIDA NUMERO_DE_FACTURA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, numero] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true }); const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }, yo = JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  const api = async (m, u, body) => (await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) })).json()
  const fecha = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
  try {
    const s = await api("POST", "/distribuidora/route-sessions", { company_id: CIA, cobrador_id: yo, fecha, created_by: yo }), f = (await api("GET", "/distribuidora/facturas-por-pagar")).find(x => x.numero === numero)
    console.log("factura", f.proveedor, f.saldo, "iva", f.iva, JSON.stringify(f.retencion))
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), s.id); await p.locator("select[name=caja]").selectOption(s.id)
    const v = p.locator("div.fixed.inset-0").last(); await p.getByRole("button", { name: "Pago a proveedor" }).click(); await v.locator("input[name=proveedor]").fill(f.proveedor.slice(0, 8)); await v.locator(`[data-proveedor="${f.supplier_id}"]`).click()
    await v.getByLabel(`Pagar ${numero}`, { exact: true }).check(); const agregar = v.getByRole("button", { name: "Agregar" })
    igual("sin marcar no retiene", [await v.locator(`input[name="retiene-${numero}"]`).count(), await agregar.isDisabled()], [0, false])
    await v.getByLabel(`Retener IVA ${numero}`).check(); const monto = v.locator(`input[name="retiene-${numero}"]`)
    igual("monto propuesto", num(await monto.inputValue()), f.retencion.monto); igual("pide el comprobante", await agregar.isDisabled(), true)
    await v.locator(`input[name="comprobante-${numero}"]`).fill("11626"); igual("con comprobante deja agregar", await agregar.isDisabled(), false)
    igual("total y neto", await v.locator("[data-dato=total-pago]").innerText().then(x => x.match(/[\d.]{4,}/g).map(num)), [f.saldo, f.retencion.monto, f.saldo - f.retencion.monto]); await p.screenshot({ path: `${out}/retencion.png` })
    await agregar.click(); await p.waitForTimeout(400); const cuerpo = await p.locator("body").innerText(); igual("la linea de la retencion queda en la caja", [/Retención a /.test(cuerpo), cuerpo.includes("11626")], [true, true]); await p.screenshot({ path: `${out}/caja.png`, fullPage: true })
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
