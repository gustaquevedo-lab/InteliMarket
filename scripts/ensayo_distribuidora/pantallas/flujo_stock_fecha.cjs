// 06-17 por pantalla: stock valorizado de hoy, con foto, reconstruido, sin datos, por proveedor, PDF y Excel.   node flujo_stock_fecha.cjs SALIDA FECHA_FOTO FECHA_KARDEX FECHA_SIN_DATOS
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", foto = "2026-03-31", kardex = "2026-11-30", nada = "2026-06-15"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => { mal++; console.log("ERROR", String(e).slice(0, 200)) })
  const total = () => p.locator("p.text-emerald-600.text-2xl").first().innerText(), fecha = p.locator('input[type=date]').first()
  const pedir = async (hacer) => { const r = p.waitForResponse(x => x.url().includes("/inventory/valuation")); await hacer(); const x = await r; await p.waitForTimeout(400); return x.status() }
  try {
    await p.goto(UI + "/inventory"); await pedir(() => p.getByRole("button", { name: /Stock Valorizado/ }).click())
    await p.getByText("Existencia y costo de ahora").waitFor(); console.log("ok hoy", await total(), await p.locator("tbody tr").count(), "filas"); await p.screenshot({ path: `${out}/hoy.png`, fullPage: false })
    await pedir(() => fecha.fill(foto)); await p.getByText("Cantidad y costo guardados al cierre de ese día").waitFor(); console.log("ok foto", await total()); await p.screenshot({ path: `${out}/foto.png` })
    const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Exportar Excel" }).click()]); console.log("ok", d.suggestedFilename())
    const [e] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "PDF Oficial" }).click()]); console.log("ok", e.suggestedFilename())
    await pedir(() => fecha.fill(kardex)); await p.getByText("Cantidad según movimientos, al costo de hoy").waitFor(); console.log("ok movimientos", await total())
    const st = await pedir(() => fecha.fill(nada)); await p.getByText(/No se puede saber la existencia/).first().waitFor(); console.log("ok sin datos avisa", st, await total()); await p.screenshot({ path: `${out}/sin_datos.png` })
    await pedir(() => p.getByRole("button", { name: /Actual/ }).first().click()); const todos = await total(), sel = p.locator("select", { hasText: "Todos los Proveedores" })
    const op = await sel.locator("option", { hasText: /paresa/i }).first().getAttribute("value"); await pedir(() => sel.selectOption(op)); const uno = await total()
    if (uno === todos) { mal++; console.log("FALLO el proveedor no filtra") } else console.log("ok por proveedor", uno, "de", todos)
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
