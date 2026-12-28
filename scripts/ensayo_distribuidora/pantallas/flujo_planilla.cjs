// 07-19 por pantalla: margen, precio por "12%", bajo costo, historial y cambio por porcentaje (solo contra la copia; usa el producto 1445).
//   PW=.../playwright-core node flujo_planilla.cjs SALIDA [margenes.tsv = codigo, precio neto y costo del legacy]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, tsv] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, "")), pct = s => Number(s.replace(/[^\d,-]/g, "").replace(",", ".")); let mal = 0
const ver = (que, ok, det = "") => { console.log(ok ? "BIEN " : "MAL  ", que, det); if (!ok) mal++ }
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(15000); const avisos = []; let aceptar = true
  p.on("dialog", d => { avisos.push(d.message()); aceptar ? d.accept() : d.dismiss() }); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  const fila = c => p.locator(`tr[data-sku="${c}"]`), campo = (n, c = "1445") => p.getByLabel(`${n} de ${c}`, { exact: true })
  const buscar = async c => { await p.locator("[name=buscar]").fill(c); await fila(c).waitFor(); await p.waitForFunction(c => document.querySelectorAll("tr[data-sku]").length < 50 && document.querySelector(`tr[data-sku="${c}"]`), c) }
  const guardar = async () => { const r = p.waitForResponse(r => /planilla-precios$/.test(r.url()) && r.request().method() === "POST" && r.status() !== 409); await p.getByRole("button", { name: "Guardar", exact: true }).click(); const s = (await r).status(); await p.waitForTimeout(900); return s }
  try {
    await p.goto(UI + "/price-lists"); await p.getByRole("button", { name: "Planilla de precios" }).click(); await p.locator("tr[data-sku]").first().waitFor(); await p.screenshot({ path: `${out}/planilla.png` })
    ver("las pestañas que se saltean el control no estan", !(await p.getByRole("button", { name: /Precios por Producto|Escalones por Volumen/ }).count()))
    await buscar("1445"); const m = () => fila("1445").locator("[data-margen=pl1]").innerText().then(pct)
    const antes = num(await campo("Precio 1").inputValue()), costo = num(await fila("1445").locator("td").nth(1).innerText()); ver("margen del 1445", (await m()) === 4, `${antes} costo ${costo}: ${await m()} %`)
    await campo("Precio 1").fill("12%"); await campo("Precio 1").blur(); const v = num(await campo("Precio 1").inputValue()); ver("12% es costo mas 12 % mas IVA, hacia arriba", v === Math.ceil(Number((costo * 1.12 * 1.1).toFixed(4))), String(v))
    await p.locator("[name=motivo]").fill("ensayo pantalla"); ver("guarda", (await guardar()) === 200); await buscar("1445"); ver("queda guardado", num(await campo("Precio 1").inputValue()) === v)
    aceptar = false; await campo("Precio 1").fill("1000"); await campo("Precio 1").blur(); ver("margen negativo mientras se escribe", (await m()) < 0); await p.getByRole("button", { name: "Guardar", exact: true }).click(); await p.waitForTimeout(1500)
    ver("bajo costo pregunta", /por debajo del costo/.test(avisos.at(-1) || ""), avisos.at(-1)); await p.screenshot({ path: `${out}/bajo_costo.png` }); await p.getByRole("button", { name: "Descartar" }).click(); await p.reload()
    await p.getByRole("button", { name: "Planilla de precios" }).click(); await buscar("1445"); ver("al decir que no, no cambia", num(await campo("Precio 1").inputValue()) === v)
    aceptar = true; await campo("Precio 1").fill(String(antes)); await campo("Precio 1").blur(); await guardar(); await fila("1445").getByTitle("Historial de cambios").click(); await p.getByText(/ensayo pantalla/).first().waitFor(); ver("historial", true); await p.screenshot({ path: `${out}/historial.png` })
    await p.getByRole("button", { name: "Cambiar por porcentaje" }).click(); await p.locator("[name=pct]").fill("3"); await p.getByRole("button", { name: "Ver cómo quedan" }).click(); await p.getByRole("button", { name: /^Aplicar a/ }).waitFor()
    await p.screenshot({ path: `${out}/porcentaje.png` }); const r = p.waitForResponse(r => /planilla-precios$/.test(r.url()) && r.request().method() === "POST"); await p.getByRole("button", { name: /^Aplicar a/ }).click(); ver("porcentaje se aplica", (await r).status() === 200); await p.waitForTimeout(900)
    ver("3 % hacia arriba", num(await campo("Precio 1").inputValue()) === Math.ceil(antes * 103 / 100), await campo("Precio 1").inputValue())
    const H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }, pr = (await (await fetch(`${UI}/api/v1/distribuidora/planilla-precios?q=1445`, { headers: H })).json()).productos.find(x => x.sku === "1445")
    const dir = await fetch(`${UI}/api/v1/products/${pr.id}`, { method: "PATCH", headers: H, body: JSON.stringify({ precio_venta: 100 }) }), igual = await fetch(`${UI}/api/v1/products/${pr.id}`, { method: "PATCH", headers: H, body: JSON.stringify({ precio_venta: pr.precios.pl1 }) })
    ver("la ficha del producto no saltea la planilla", dir.status === 409 && igual.status === 200, `${dir.status} ${igual.status}`)
    if (tsv) {
      let bien = 0, dif = []; const l = fs.readFileSync(tsv, "utf8").trim().split("\n").map(x => x.split("\t"))
      for (const [c, precio, costo] of l) { if (c === "1445") { bien++; continue }; await buscar(c); const a = pct(await fila(c).locator("[data-margen=pl1]").innerText()), e = (precio - costo) / precio * 100; Math.abs(a - e) <= 0.1 ? bien++ : dif.push([c, a, e.toFixed(1)]) }
      ver("margen igual al legacy", bien === l.length, `${bien} de ${l.length} ${JSON.stringify(dif.slice(0, 5))}`)
    }
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
