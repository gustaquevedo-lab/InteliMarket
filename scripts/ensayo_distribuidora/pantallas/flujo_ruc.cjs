// 09-23 en la copia: al escribir el RUC, el alta de proveedor trae el nombre del padrón. node flujo_ruc.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    await p.goto(UI + "/purchases"); await p.getByRole("button", { name: /Proveedores & Scorecard/ }).click(); await p.getByRole("button", { name: /Registrar Proveedor/ }).click()
    const ruc = p.getByPlaceholder("Ej: 80012345-6"), nom = p.getByPlaceholder("Ej: Frigorífico Concepción S.A.")
    await ruc.fill("1.000.060"); await ruc.blur(); await p.waitForTimeout(1500)
    ver("completa el digito", await ruc.inputValue() === "1000060-7", await ruc.inputValue()); ver("trae el nombre", /BENITEZ CENTURION/.test(await nom.inputValue()), await nom.inputValue())
    await p.screenshot({ path: `${out}/proveedor.png` })
    await ruc.fill("1000080-1"); await ruc.blur(); await p.waitForTimeout(1500); ver("no pisa un nombre ya escrito", /BENITEZ/.test(await nom.inputValue()))
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
