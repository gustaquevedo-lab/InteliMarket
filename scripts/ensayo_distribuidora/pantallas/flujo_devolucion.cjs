// En Devoluciones hace una nota por parte de un renglon, la aprueba y comprueba que solo queda el saldo (03-16); y una de descuento (03-19).
//   PW=.../playwright-core node flujo_devolucion.cjs SALIDA NUMERO_VENTA   (venta con algo ya devuelto en el sistema anterior)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, venta] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const bien = (q, ok, x = "") => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, x) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/\/v1\//.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 100), (await r.text().catch(() => "")).slice(0, 200)) })
  const abrir = async () => {
    await p.goto(UI + "/returns"); await p.getByRole("button", { name: /Nueva Devoluci|Registrar Devoluci|Nueva NC/i }).first().click()
    await p.getByPlaceholder("Buscar por Nº comprobante, RUC o cliente...").last().fill(venta); await p.getByRole("button", { name: new RegExp("Venta #" + venta) }).first().click()
    await p.getByText("Ítems a Devolver").waitFor(); await p.waitForTimeout(500)
  }
  const motivo = (m = "faltante") => p.locator("select").filter({ hasText: "Seleccionar motivo..." }).selectOption(m)
  const crear = async () => { const [r] = await Promise.all([p.waitForResponse(r => /\/v1\/returns$/.test(r.url()) && r.request().method() === "POST"), p.getByRole("button", { name: "Registrar Devolución" }).last().click()]); return [r.status(), await r.json()] }
  const aprobar = async n => {
    const f = p.locator("tbody tr").filter({ hasText: n }).first(); await f.waitFor(); await f.locator("button[title*=prob], button:has-text('Aprobar')").first().click()
    const [r] = await Promise.all([p.waitForResponse(r => /approve$/.test(r.url())), p.getByRole("button", { name: "Aprobar", exact: true }).last().click()]); return [r.status(), await r.json()]
  }
  await abrir()
  const filas = p.locator("tbody tr").filter({ hasText: "Comprado:" }), n = await filas.count(); let k = -1
  for (let i = 0; i < n; i++) if (/Ya devuelto/.test(await filas.nth(i).innerText())) { k = i; break }
  bien("muestra lo ya devuelto en el sistema anterior", k >= 0, k >= 0 ? (await filas.nth(k).innerText()).split("\n")[1] : "")
  const max = Number(await filas.nth(k).locator("input[type=number]").getAttribute("max"))
  bien("arranca sin nada marcado", (await filas.locator("input[type=number]").evaluateAll(x => x.map(e => e.value))).every(v => v === "0"))
  bien("muestra el cliente de la factura", !(await p.getByText("Cliente: Consumidor Final").count()))
  await filas.nth(k).locator("input[type=number]").fill("1")
  await motivo(); await p.screenshot({ path: out + "/1_devolver.png" })
  const [s, d] = await crear(); bien("nota por 1 unidad", s === 201, d.numero + " " + d.total)
  const [a, da] = await aprobar(d.numero); bien("aprobada con numero", a === 200 && !!da.nota_credito_numero, da.nota_credito_numero || JSON.stringify(da).slice(0, 200))
  await abrir(); bien("queda una unidad menos", Number(await filas.nth(k).locator("input[type=number]").getAttribute("max")) === max - 1, `${max} -> ${max - 1}`)
  await filas.nth(k).locator("input[type=number]").fill(String(max + 50)); bien("no deja escribir mas que el saldo", Number(await filas.nth(k).locator("input[type=number]").inputValue()) === max - 1)
  await p.locator("#nc-descuento-toggle").check(); await p.getByPlaceholder("Ej. 110000").fill("1100"); await motivo("promocion_2x1"); await p.screenshot({ path: out + "/2_descuento.png" })
  const [s2, d2] = await crear(); bien("nota por descuento con su IVA", s2 === 201 && Number(d2.iva_10) + Number(d2.iva_5) === (Number(d2.iva_10) ? 100 : 52), `${d2.total} iva ${d2.iva_10}/${d2.iva_5}`)
  const [a2] = await aprobar(d2.numero); bien("descuento aprobado", a2 === 200); await p.screenshot({ path: out + "/3_lista.png" })
  await p.getByRole("button", { name: "Notas por motivo" }).click(); const fila = p.locator("tr[data-motivo=promocion_2x1]"); await fila.waitFor()
  bien("el informe por motivo muestra el descuento", /Acciones 2x1/.test(await fila.innerText()), (await fila.innerText()).replace(/\s+/g, " ")); await p.screenshot({ path: out + "/4_por_motivo.png" })
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
