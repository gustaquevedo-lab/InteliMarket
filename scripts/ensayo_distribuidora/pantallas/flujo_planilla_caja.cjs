// 04-13: la hoja impresa de una caja real de Columbia, con sus conceptos y el lugar de las firmas. node flujo_planilla_caja.cjs SALIDA [fecha caja a-rendir]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, fecha = "2026-12-01", caja = "273468", total = "1.962.600"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}` }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    const r = p.waitForResponse(r => /route-sessions\?/.test(r.url()) && r.url().includes(fecha)); await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("[name=fecha]").fill(fecha)
    const s = (await (await r).json()).find(x => String(x.legacy_caja_id) === caja); ver("esta la caja", !!s); await p.locator("[name=caja]").selectOption(s.id)
    await p.getByText("Cuenta de la caja").waitFor(); await p.waitForTimeout(1500); await p.emulateMedia({ media: "print" })
    const txt = await p.locator("body").innerText(); ver("las facturas de la caja", txt.includes(total), total); ver("lugar para las firmas", await p.locator("[data-panel=firmas]").isVisible())
    ver("numero de caja y cobrador", txt.includes("N° " + caja) && !/Sin cobrador/.test(txt)); ver("sin la barra del programa", !(await p.getByText("Cerebro de la Empresa").isVisible()) && !(await p.getByText("Nueva Venta").first().isVisible()))
    ver("sin botones en la hoja", !(await p.getByRole("button", { name: "Imprimir" }).isVisible()))
    await p.pdf({ path: `${out}/planilla.pdf`, format: "A4", printBackground: true }); await p.screenshot({ path: `${out}/planilla.png`, fullPage: true })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
