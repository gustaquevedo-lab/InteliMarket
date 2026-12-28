// 05-09 en la copia: cambia la fecha de un cheque a plazo y mira el historial y la agenda de Tesorería. node flujo_fecha_cheque.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
const mas = (f, n) => new Date(Date.parse(f + "T12:00:00Z") + n * 864e5).toISOString().slice(0, 10)
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}` }
  const agenda = async f => (await (await fetch(`${UI}/api/v1/checks/maturing?hasta=${f}`, { headers: H })).json()).items
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    const ch = (await agenda("2027-12-31")).filter(c => c.fecha_vencimiento > "2026-12-24" && c.numero.length > 5).pop(), nueva = mas(ch.fecha_vencimiento, 20)
    await p.goto(UI + "/cheques-recibidos"); await p.locator("main").getByRole("button", { name: /Todos los Documentos/ }).first().click(); await p.getByPlaceholder(/Buscar por N° cheque/).fill(ch.numero)
    await p.getByTitle("Ver trazabilidad e historial").first().click(); await p.locator("[name=nueva_fecha]").fill(nueva); await p.locator("[name=motivo_fecha]").fill("Lo pidió el cliente")
    await p.getByRole("button", { name: "Cambiar fecha" }).click(); const dmy = f => f.split("-").reverse().join("/")
    await p.getByText(`Fecha de cobro ${dmy(ch.fecha_vencimiento)} → ${dmy(nueva)}: Lo pidió el cliente`).waitFor(); ver("queda en el historial", true, `${ch.numero} ${ch.fecha_vencimiento} -> ${nueva}`)
    await p.screenshot({ path: `${out}/historial.png` })
    ver("sale de la agenda del día viejo", !(await agenda(ch.fecha_vencimiento)).some(c => c.id === ch.id)); ver("aparece en la del día nuevo", (await agenda(nueva)).some(c => c.id === ch.id && c.fecha_vencimiento === nueva))
    await p.goto(UI + "/distribuidora/tesoreria"); await p.locator("input[type=date]").first().fill(nueva); await p.locator("tr", { hasText: ch.numero }).first().waitFor(); ver("Tesorería lo muestra al vencer", true)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
