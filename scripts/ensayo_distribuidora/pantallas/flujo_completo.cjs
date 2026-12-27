// Punta a punta por pantalla: dos pedidos, carga, orden de carga, factura A4, cobro y rendición autorizada.
//   PW=.../playwright-core node flujo_completo.cjs SALIDA cliContado cliCredito sku PATENTE      (solo contra la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cont, cred, sku, patente] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true }); let mal = 0, n = 0
const num = s => Number(String(s).replace(/[^\d-]/g, "")), ver = (que, ok, det = "") => { console.log(ok ? "BIEN " : "MAL  ", que, det); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(); let p, tok
  const abrir = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => { window.__impreso = (window.__impreso || 0) + 1 } }, t); tok = tok || t.access_token
    const q = await ctx.newPage(); q.setDefaultTimeout(9000); q.on("dialog", d => d.accept()); q.on("pageerror", e => ver("error de pantalla", false, String(e).slice(0, 200)))
    q.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", rol, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 300)) }); return q
  }
  const foto = async x => { await p.waitForTimeout(500); await p.screenshot({ path: `${out}/${++n}_${x}.png` }) }
  p = await abrir("admin"); const sup = await abrir("gerente_comercial")
  const pedido = async (cli, credito, cant) => {
    await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: /Nuevo Pedido/i }).first().click(); await p.getByPlaceholder(/código de cliente/).fill(cli); await p.getByText(`Cód. ${cli}`, { exact: true }).first().click()
    if (credito) await p.locator("[name=condicion]").selectOption("credito")
    await p.locator("[name=producto]").fill(sku); await p.locator("button", { hasText: `(${sku})` }).first().click(); await p.getByLabel(/^Cantidad de/).last().fill(String(cant)); await p.waitForTimeout(1200)
    const r = p.waitForResponse(r => /\/sales-orders$/.test(r.url()) && r.request().method() === "POST"); await p.getByRole("button", { name: "Crear pedido" }).click(); const o = await (await r).json(); return { id: o.id, numero: o.numero, total: Math.round(Number(o.total)), estado: o.estado }
  }
  const camion = () => p.locator(`[data-patente="${patente}"]`).last()
  const arrastrar = async (numero, destino) => {
    const de = p.getByText(numero, { exact: true }).first(); await de.scrollIntoViewIfNeeded(); const a = await de.boundingBox(), z = await destino.boundingBox()
    await p.mouse.move(a.x + 20, a.y + 5); await p.mouse.down(); await p.mouse.move(a.x + 60, a.y + 25, { steps: 5 }); await p.mouse.move(z.x + z.width / 2, z.y + z.height - 25, { steps: 15 }); await p.waitForTimeout(200); await p.mouse.up(); await p.waitForTimeout(400)
  }
  const confirmar = async () => { await p.getByRole("button", { name: /Confirmar despacho|Despachar con sobrepeso/ }).click(); await p.getByText("Confirmando...").waitFor({ state: "detached" }); await p.waitForTimeout(1500) }
  try {
    const A = await pedido(cont, false, 3), B = await pedido(cred, true, 2); ver("el de contado queda listo para cargar", A.estado === "aprobado", `${A.numero} ${A.total}`); console.log("  el de crédito:", B.estado, B.numero, B.total)
    if (B.estado === "pendiente_aprobacion") { await p.goto(UI + "/sales-orders"); await p.locator("tr").filter({ hasText: B.numero }).getByTitle("Aprobar pedido").click(); await p.getByRole("button", { name: "Aprobar Pedido", exact: true }).click(); await p.getByText("Pedido Aprobado").first().waitFor(); ver("el retenido se aprueba", true) }
    const C = await pedido(cont, false, 1); await p.goto(UI + "/sales-orders"); await p.locator("tr").filter({ hasText: C.numero }).getByTitle("Ver detalle").click(); await foto("detalle"); await p.getByRole("button", { name: "Cancelar pedido", exact: true }).click(); await p.getByRole("button", { name: "Sí, cancelar" }).click(); await p.getByText("Estado actualizado").first().waitFor(); ver("se cancela un pedido", true)
    await p.setViewportSize({ width: 3200, height: 1100 }); await p.goto(UI + "/distribuidora/despacho"); await p.getByRole("button", { name: "Nuevo Viaje" }).click(); const f = p.locator("form").last()
    await f.locator("select").first().selectOption(patente); await p.waitForFunction(() => document.querySelector("select[name=cobrador]")?.options.length > 1); await f.locator("select[name=cobrador]").selectOption({ index: 1 }); await f.locator("input").first().fill("Chofer ensayo"); const antes = await p.locator("[data-patente]").count(); await f.getByRole("button", { name: "Crear Viaje" }).click(); await p.waitForFunction(n => document.querySelectorAll("[data-patente]").length > n, antes)
    const fecha = await p.locator("input[type=date]").first().inputValue()
    await p.locator("input[name=buscar]").fill(A.numero); await p.getByText(A.numero, { exact: true }).click(); await p.locator("select[name=pasar]").selectOption({ index: await p.locator("select[name=pasar] option").count() - 1 }); ver("elegir y pasar a un camión", (await camion().getByText(A.numero).count()) === 1); ver("no deja facturar sin confirmar", await camion().getByRole("button", { name: "Facturar Lote" }).isDisabled() && await p.getByText(/Hay cambios sin confirmar/).isVisible()); await confirmar(); ver("el camión muestra lo confirmado", (await camion().getByText(A.numero).count()) === 1)
    await p.reload(); await camion().waitFor(); await p.waitForTimeout(1500); await arrastrar(B.numero, camion().getByText(A.numero)); await confirmar(); await p.reload(); await camion().waitFor(); await p.waitForTimeout(1500); await foto("carga")
    ver("agregar otro no pisa el primero", (await camion().getByText(A.numero).count()) === 1 && (await camion().getByText(B.numero).count()) === 1)
    await camion().getByRole("button", { name: "Romaneo" }).click(); const h = p.locator("div.fixed").filter({ hasText: "Orden de Carga / Romaneo" }); await h.waitFor(); const txt = await h.innerText(); ver("orden de carga con los dos clientes y el total", txt.includes(A.numero) && txt.includes(B.numero) && num(txt.match(/Total: Gs ([\d.]+)/)[1]) === A.total + B.total); await foto("orden_carga")
    await h.getByRole("button", { name: "Imprimir" }).click(); await p.waitForTimeout(1500); ver("manda a imprimir", (await p.evaluate(() => window.__impreso)) === 1); await h.locator("button").nth(1).click()
    const rf = p.waitForResponse(r => /\/invoice/.test(r.url())); await camion().getByRole("button", { name: "Facturar Lote" }).click(); const emitidas = (await (await rf).json()).facturas.map(x => x.sale_id).sort().join(); await p.getByText(/Lote facturado/).waitFor({ timeout: 40000 }); const nota = await p.getByText(/Lote facturado/).innerText(); ver("factura la carga", /2 factura/.test(nota) && num(nota.match(/Total Gs ([\d.]+)/)[1]) === A.total + B.total && /Caja abierta/.test(nota), nota); await foto("facturada")
    await p.setViewportSize({ width: 1440, height: 1100 }); await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForTimeout(1500)
    const cajas = await p.locator("select[name=caja] option").evaluateAll(o => o.map(x => x.value).filter(Boolean)); let ses = null
    for (const c of cajas) { const pl = await (await fetch(`${UI}/api/v1/distribuidora/route-sessions/${c}/planilla`, { headers: { Authorization: "Bearer " + tok } })).json(); if (pl.facturas?.map(x => x.sale_id).sort().join() === emitidas) ses = { c, fs: pl.facturas } }
    ver("la caja tiene las dos facturas", !!ses); await p.locator("select[name=caja]").selectOption(ses.c); await p.locator("tr[data-factura]").first().waitFor(); const deCredito = ses.fs.find(x => x.condicion === "credito"), deContado = ses.fs.find(x => x.condicion !== "credito")
    ver("a crédito no se le pide al cobrador", num(await p.locator("[data-dato=debe]").innerText()) === deContado.total, String(deContado.total)); await p.locator("input[name=efectivo]").fill(String(deContado.total)); await foto("caja"); await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor()
    await sup.goto(UI + "/distribuidora/liquidaciones"); await sup.locator("input[type=date]").first().fill(fecha); await sup.getByRole("button", { name: "Revisar" }).first().click(); await sup.getByRole("button", { name: "Autorizar" }).last().click(); await sup.locator("textarea").waitFor({ state: "detached" }); ver("rendición autorizada", true)
    await p.goto(UI + "/sales"); await p.waitForTimeout(2500); const fila = p.locator("tr").filter({ hasText: deCredito.numero }).first(); ver("la factura está en Ventas", (await fila.count()) === 1, deCredito.numero); await foto("ventas"); console.log("  botones:", await fila.locator("button").evaluateAll(l => l.map(x => x.title || x.innerText)))
    await fila.locator("button[title*=A4], button[title*=actura]").first().click(); await p.getByTitle("Imprimir documento oficial en hoja A4").waitFor(); await foto("a4"); const a4 = await p.locator("body").innerText(); ver("A4 con número, total y crédito", a4.includes(deCredito.numero) && a4.replace(/\D/g, "").includes(String(deCredito.total)) && /CR[EÉ]DITO/i.test(a4))
    const d = await p.evaluate(async ({ cred, tok }) => (await (await fetch(`/api/v1/distribuidora/route-sessions/${cred}/planilla`, { headers: { Authorization: "Bearer " + tok } })).json()).facturas, { cred: ses.c, tok }); ver("queda una a crédito por cobrar", d.filter(x => x.condicion === "credito").length === 1)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
