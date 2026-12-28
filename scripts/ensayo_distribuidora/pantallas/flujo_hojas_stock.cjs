// 06-08, 06-11, 06-14, 06-15 por pantalla: planilla de conteo por proveedor, carga en cajas, producto hallado, nota de traslado, baja a firmar y tablero.
//   PW=.../playwright-core node flujo_hojas_stock.cjs SALIDA "PROVEEDOR" CODIGO_AJENO
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", prov = "PARESA", ajeno = "20235"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0, n = 0
  const ver = (c, x) => { if (!c) mal++; console.log(c ? "ok" : "FALLO", x) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => {} }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => { mal++; console.log("ERROR", String(e).slice(0, 200)) }); p.on("dialog", d => d.accept())
  p.on("response", async r => { if (r.url().includes("/api/v1") && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 120), (await r.text().catch(() => "")).slice(0, 200)) })
  const foto = async (x, q = p) => { await q.waitForTimeout(600); await q.screenshot({ path: `${out}/${++n}_${x}.png` }) }
  const hoja = async (clic, x) => { const [w] = await Promise.all([ctx.waitForEvent("page"), clic()]); await w.waitForTimeout(500); await w.setViewportSize({ width: 900, height: 1250 }); fs.writeFileSync(`${out}/${x}.html`, await w.content()); await foto(x, w); return w }
  try {
    await p.goto(UI + "/inventory"); await p.getByRole("button", { name: /Toma Física/ }).first().click(); await p.getByRole("button", { name: /Nueva Toma/ }).click()
    const f = p.locator("form").last(); await f.locator("select").first().selectOption({ label: await f.locator("select").first().locator("option", { hasText: "Central" }).first().innerText() })
    await f.getByRole("button", { name: "Parcial", exact: true }).click(); const op = f.locator("#tf-prov option", { hasText: new RegExp(prov, "i") }).first(); await op.waitFor({ state: "attached" })
    await p.locator("#tf-prov").selectOption(await op.getAttribute("value")); ver(await f.locator("#tf-linea option").count() > 100, "lineas para filtrar"); await foto("alta")
    const creada = p.waitForResponse(r => r.request().method() === "GET" && /physical-sessions\/[0-9a-f-]{36}$/.test(r.url())); await f.getByRole("button", { name: /Crear/ }).click(); const s = await (await creada).json()
    fs.writeFileSync(`${out}/sesion.json`, JSON.stringify(s)); await p.getByPlaceholder(/Filtrar planilla/).waitFor()
    const w = await hoja(() => p.getByRole("button", { name: "Imprimir planilla" }).click(), "planilla"); ver(await w.locator("tbody tr:not(.g)").count() === s.items.length, `planilla con ${s.items.length} productos`); ver(!(await w.content()).includes("Existencia"), "la planilla del contador no muestra la existencia"); await w.close()
    const it = s.items.find(i => i.unidades_por_caja > 1 && i.cajas_por_pallet > 1), esperado = it.unidades_por_caja * it.cajas_por_pallet + 2 * it.unidades_por_caja + 3
    await p.getByPlaceholder(/Filtrar planilla/).fill(it.product_nombre); const put = p.waitForResponse(r => r.request().method() === "PUT")
    await p.getByLabel(`Pallets de ${it.product_nombre}`).fill("1"); await p.getByLabel(`Cajas de ${it.product_nombre}`).fill("2"); await p.getByLabel(`Unidades de ${it.product_nombre}`).fill("3"); await p.keyboard.press("Enter")
    ver((await (await put).json()).cantidad_conteo_1 === esperado, `1 pallet, 2 cajas y 3 sueltas = ${esperado}`); await foto("carga_en_cajas")
    await p.getByPlaceholder(/Pistoleá/).fill(ajeno); const post = p.waitForResponse(r => r.request().method() === "POST" && /items$/.test(r.url())); await p.keyboard.press("Enter"); ver((await (await post).json()).items.length === s.items.length + 1, "producto hallado agregado"); await foto("hallado")
    await p.goto(UI + "/shrinkage"); await p.getByText("Merma del período").waitFor(); await p.waitForTimeout(1500); await foto("mermas_mes"); ver(await p.getByText("Sin mermas en el período.").count() > 0, "mes sin mermas en cero")
    await p.getByLabel("Desde").fill("2026-11-01"); await p.getByLabel("Hasta").fill("2026-11-30"); await p.waitForTimeout(2500); ver((await p.locator("body").innerText()).includes("12.218.772"), "noviembre muestra la baja real"); await foto("mermas_noviembre")
    await p.getByRole("button", { name: /Bajas registradas/ }).click(); await foto("bajas")
    const cab = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }, pide = async (u, o = {}) => { const r = await fetch(UI + "/api/v1" + u, { headers: cab, ...o }); return [r.status, await r.json().catch(() => null)] }
    if (process.env.TRASLADO) { const [st, r] = await pide("/inventory/transfers", { method: "POST", body: process.env.TRASLADO }); ver(st === 201, `traslado cargado ${st} ${st === 201 ? r.codigo : JSON.stringify(r).slice(0, 200)}`)
      await p.goto(UI + "/transferencias"); await p.getByText(r.codigo).first().waitFor(); const h = await hoja(() => p.getByRole("button", { name: "Imprimir" }).first().click(), "traslado"); ver(await h.locator("section.hoja").count() === 2, "original y copia"); await h.close()
      await p.getByRole("button", { name: "Ver", exact: true }).first().click(); const c = await hoja(() => p.getByRole("button", { name: /Reimprimir/ }).click(), "traslado_reimpreso"); ver((await c.content()).includes("COPIA - REIMPRESO"), "copia reimpresa"); await c.close() }
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
