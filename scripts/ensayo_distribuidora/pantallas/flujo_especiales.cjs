// 01-05 por pantalla: agrega un precio especial, rechaza el repetido, el pedido de oficina lo aplica y se quita.
//   PW=.../playwright-core node flujo_especiales.cjs SALIDA CLIENTE SKU "NOMBRE DEL CLIENTE"      (cliente sin regla para ese producto; solo contra la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cli, sku] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, "")); let mal = 0
const ver = (que, ok, det = "") => { console.log(ok ? "BIEN " : "MAL  ", que, det); if (!ok) mal++ }
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("dialog", d => d.accept())
  const precio = async () => {
    await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: /Nuevo Pedido/i }).first().click()
    await p.getByPlaceholder(/código de cliente/).fill(cli); await p.getByText(`Cód. ${cli}`, { exact: true }).first().click()
    await p.locator("[name=producto]").fill(sku); await p.locator("button", { hasText: `(${sku})` }).first().click(); await p.waitForTimeout(1500)
    return num(await p.locator("tr").filter({ has: p.getByLabel(/^Cantidad de/) }).first().locator("td").nth(3).innerText())
  }
  const agregar = async () => {
    const buscar = p.getByPlaceholder(/Buscar por Razón Social/); if (await buscar.count()) { await buscar.first().fill(cli); await p.waitForTimeout(1200); await p.getByText(new RegExp(`\\b${cli}\\b`)).first().click() }
    await p.locator("[name=alcance]").selectOption("producto"); await p.locator("[name=referencia]").fill(sku); await p.locator("button", { hasText: `(${sku})` }).first().click()
    await p.locator("[name=signo]").selectOption("-1"); await p.locator("[name=porcentaje]").fill("5,5")
    const r = p.waitForResponse(r => /precios-especiales$/.test(r.url()) && r.request().method() === "POST"); await p.getByRole("button", { name: "Agregar" }).click(); return (await r).status()
  }
  const abrir = async () => { await p.goto(UI + "/price-lists"); await p.getByRole("button", { name: "Precios especiales por cliente" }).click(); await p.locator("[name=filtro]").waitFor(); await p.waitForTimeout(800) }
  try {
    const antes = await precio(); await abrir(); await p.screenshot({ path: `${out}/lista.png` })
    ver("lista las del legacy", (await p.locator("tbody tr").count()) >= 51, `${await p.locator("tbody tr").count()} filas`)
    ver("agrega", (await agregar()) === 201); await p.waitForTimeout(800); ver("repetido se rechaza", (await agregar()) === 409); await p.waitForTimeout(500); await p.screenshot({ path: `${out}/repetido.png` })
    const con = await precio(); ver("el pedido lo aplica", con === Math.ceil(antes * 945 / 1000), `${antes} -> ${con}`)
    await abrir(); await p.locator("[name=filtro]").fill(`(${sku})`.slice(1, -1)); const fila = p.locator("tbody tr").filter({ hasText: `(${sku})` }).filter({ hasText: "5,5 %" }); ver("una sola fila", (await fila.count()) === 1)
    await fila.first().getByTitle("Quitar").click(); await p.waitForTimeout(1200); ver("se quita", (await precio()) === antes)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
