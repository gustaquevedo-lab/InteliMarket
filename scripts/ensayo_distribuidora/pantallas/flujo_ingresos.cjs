// 11-17 en la copia: lista de ingresos de un usuario. Antes correr periodo_e_ingresos.py. node flujo_ingresos.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1500, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(40000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    await p.goto(UI + (process.env.RUTA || "/usuarios")); await p.getByPlaceholder(/buscar/i).last().fill("Ensayo Ingresos")
    await p.getByTitle("Ver ingresos y equipos").first().click(); await p.locator("tr[data-ingreso]").first().waitFor()
    const f = await p.locator("tr[data-ingreso]").allInnerTexts(); ver("dos ingresos con equipo e IP", f.length === 2 && /Chrome en Android/.test(f[0]) && /Chrome en Windows/.test(f[1]), JSON.stringify(f)); await p.screenshot({ path: `${out}/ingresos.png` })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
