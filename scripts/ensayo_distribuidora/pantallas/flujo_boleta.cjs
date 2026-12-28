// 05-21 y 05-25 en la copia: boleta impresa del último depósito del día y Cajas y Bancos por mes. node flujo_boleta.cjs SALIDA   (antes: disponibilidades.py, que deja un depósito hoy)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(25000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    await p.goto(UI + "/distribuidora/tesoreria"); const fila = p.locator("tr", { hasText: "ENS-" }).first(); await fila.waitFor()
    const [w] = await Promise.all([ctx.waitForEvent("page"), fila.getByRole("button", { name: "Imprimir boleta" }).click()]); await w.getByText("Total del depósito").waitFor()
    const x = await w.locator("body").innerText(); ver("boleta con letras y cheques", /Son guaraníes: \S+ MILLONES/.test(x) && /Cheques de otros bancos \(\d+\)/.test(x), x.match(/Son guaraníes: .*/)[0]); await w.pdf({ path: `${out}/boleta.pdf`, format: "A4" }); await w.close()
    await p.goto(UI + "/integrated-finance"); await p.getByRole("button", { name: "Cajas y Bancos" }).click(); await p.getByText("INTERFISA BANCO GS.").waitFor(); ver("cajas y bancos por mes", (await p.locator("tbody tr").count()) > 8, `${await p.locator("tbody tr").count()} cuentas`)
    await p.screenshot({ path: `${out}/bancos.png` })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
