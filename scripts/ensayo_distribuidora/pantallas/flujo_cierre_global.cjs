// 04-17 por pantalla en la copia: cierra el grupo de un día, imprime la hoja, lo revierte y la reimprime. node flujo_cierre_global.cjs SALIDA [fecha]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, fecha = "2026-12-23"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1200 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => ver("error de la pagina", false, String(e))); p.on("dialog", d => d.accept("ensayo de reverso"))
  const hoja = async (fila, nombre) => { const [w] = await Promise.all([ctx.waitForEvent("page"), fila.getByRole("button", { name: "Imprimir" }).click()]); await w.getByText("Resumen por concepto").waitFor(); const x = await w.locator("body").innerText(); await w.pdf({ path: `${out}/${nombre}.pdf`, format: "A4" }); await w.close(); return x }
  const num = s => Number(String(s).replace(/[^\d-]/g, ""))
  try {
    const r = await fetch(`${UI}/api/v1/distribuidora/treasury/global-close`, { method: "POST", headers: H, body: JSON.stringify({ fecha, sucursal: "1" }) }), g = await r.json(); ver("cierra el grupo", r.ok, `#${g.grupo_numero} ${g.detail || ""}`)
    await p.goto(UI + "/distribuidora/tesoreria"); const fila = p.locator("tr", { hasText: `#${g.grupo_numero}` }).first(); await fila.waitFor()
    const x = await hoja(fila, "cierre"), pie = x.split("\n").find(l => /^Total\t/.test(l)).split("\t"); ver("entra y sale cuadran", num(pie[1]) === num(pie[2]) && num(pie[1]) > 0, pie.join(" "))
    ver("lista las cajas y las firmas", new RegExp(`Cajas \\(${g.route_liquidation_ids.length}\\)`).test(x) && /Tesorería/.test(x))
    await fila.getByRole("button", { name: "Revertir" }).click(); await p.getByText("Cierre global revertido").waitFor(); await fila.getByText("revertido", { exact: true }).waitFor()
    ver("la reimpresión dice revertido, quién y por qué", /REVERTIDO por .*ensayo de reverso/.test(await hoja(fila, "revertido"))); await p.screenshot({ path: `${out}/tesoreria.png`, fullPage: true })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
