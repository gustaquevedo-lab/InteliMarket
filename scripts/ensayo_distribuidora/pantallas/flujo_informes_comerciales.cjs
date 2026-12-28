// 08-25 y 08-26 en la copia: descuentos dados, clientes sin compra y dias de stock. node flujo_informes_comerciales.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1600, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block", acceptDownloads: true })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(40000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  const inf = (...x) => p.waitForResponse(r => r.url().includes("/reports/comercial/") && x.every(y => r.url().includes(y))).then(async r => { if (r.status() !== 200) throw Error(r.status() + " " + await r.text()); return r.json() })
  const filas = n => p.waitForFunction(n => document.querySelectorAll("tr[data-fila]").length === n, Math.min(n, 300))
  try {
    await p.goto(UI + "/reports"); let r = inf("descuentos"); await p.getByRole("button", { name: "Descuentos, clientes y stock" }).click(); let d = await r
    await filas(d.filas.length); ver("descuentos por vendedor", d.filas.length > 0, `${d.filas.length} filas, ${d.totales.total}`); await p.screenshot({ path: `${out}/descuentos.png`, fullPage: true })
    const suma = d.totales.total
    r = inf("por=cliente"); await p.getByLabel("Agrupar por").selectOption("cliente"); d = await r; ver("por cliente suma lo mismo", d.totales.total === suma, `${d.filas.length} clientes`)
    r = inf("por=nota"); await p.getByLabel("Agrupar por").selectOption("nota"); d = await r; await filas(d.filas.length); ver("notas una por una", true, `${d.filas.length} notas`)
    r = inf("sin_compra"); await p.getByRole("button", { name: "Clientes sin compra" }).click(); d = await r; const n30 = d.filas.length
    r = inf("dias=90"); await p.getByLabel("Días sin comprar").selectOption("90"); d = await r; ver("a 90 dias hay menos que a 30", d.filas.length < n30, `${d.filas.length} < ${n30}`)
    await filas(d.filas.length); await p.screenshot({ path: `${out}/sin_compra.png` })
    r = inf("dias_stock"); await p.getByRole("button", { name: "Días de stock" }).click(); d = await r
    r = inf("dias_stock", "warehouse_id"); await p.getByLabel("Depósito").selectOption({ label: "Santa Rosa" }); d = await r; await filas(d.filas.length); ver("solo ese deposito", d.filas.every(f => f.deposito === "Santa Rosa"), `${d.filas.length} productos`)
    await p.screenshot({ path: `${out}/dias_stock.png` })
    const [x] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Excel", exact: true }).click()]); await x.saveAs(`${out}/dias_stock.xlsx`); ver("baja el Excel", fs.statSync(`${out}/dias_stock.xlsx`).size > 5000)
    r = inf("sin_movimiento"); await p.getByRole("button", { name: "Productos muertos" }).click(); d = await r; await filas(d.filas.length); ver("productos muertos", d.filas.length > 0, `${d.filas.length}`)
    const cod = d.filas[0].codigo; await p.getByPlaceholder("Buscar en el informe").fill(d.filas[0].producto); await p.getByRole("button", { name: "Inactivar los de la lista" }).click()
    await p.screenshot({ path: `${out}/muertos.png` }); const n = d.filas.filter(f => Object.values(f).some(v => String(v ?? "").toLowerCase().includes(d.filas[0].producto.toLowerCase()))).length
    r = inf("sin_movimiento?"); await p.getByRole("button", { name: "Sí, inactivar" }).click(); const d2 = await r; ver("inactiva solo los filtrados", d2.filas.length === d.filas.length - n && !d2.filas.some(f => f.codigo === cod), `${d.filas.length} -> ${d2.filas.length}`)
    await p.getByPlaceholder("Buscar en el informe").fill(""); r = inf("stock_kardex"); await p.getByRole("button", { name: "Existencia que no cierra" }).click(); d = await r; await p.waitForTimeout(500); ver("existencia que no cierra", true, `${d.filas.length}: ${d.titulo}`); await p.screenshot({ path: `${out}/kardex.png` })
    r = inf("detalle"); await p.getByRole("button", { name: "Detalle de ventas" }).click(); d = await r; await filas(d.filas.length); ver("detalle: 300 en pantalla y totales de todo", d.filas.length === 300 && d.cantidad > 300, `${d.cantidad} renglones, ${d.totales.total}`); await p.screenshot({ path: `${out}/detalle.png` })
    const [y] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Excel", exact: true }).click()]); await y.saveAs(`${out}/detalle.xlsx`); ver("baja el Excel del detalle", fs.statSync(`${out}/detalle.xlsx`).size > 50000, fs.statSync(`${out}/detalle.xlsx`).size)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
