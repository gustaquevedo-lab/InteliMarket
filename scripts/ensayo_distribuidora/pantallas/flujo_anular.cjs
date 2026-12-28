// 03-22 por pantalla: hace una nota sobre una factura real, la aprueba y la anula desde Devoluciones.   node flujo_anular.cjs SALIDA   (con levantar.sh corriendo)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", C = "00000000-0000-0000-0000-000000000010"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const api = async (m, r, d) => { const x = await fetch(`${UI}/api/v1${r}`, { method: m, headers: { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }, body: d && JSON.stringify(d) }), j = await x.json(); if (!x.ok) throw Error(`${r} ${x.status} ${JSON.stringify(j).slice(0, 200)}`); return j }
  const dep = (await api("GET", `/companies/${C}/warehouses`))[0].id   // la copia es anterior a que la factura trajera su deposito
  const l = await api("GET", `/companies/${C}/sales?limit=100`), ventas = l.items || l; let nota
  const motivo = (await api("GET", "/returns/motivos/catalogo")).find(m => !m.es_descuento).codigo
  for (const v of ventas.filter(v => v.tipo_comprobante !== "notacredito").slice(0, 8)) {
    const i = (await api("GET", `/sales/${v.id}/items`))[0]; if (!i) continue
    try { nota = await api("POST", "/returns", { company_id: C, sale_id: v.id, warehouse_id: dep, tipo: "devolucion", motivo, items: [{ sale_item_id: i.id, product_id: i.product_id, cantidad: 1, precio_unitario: i.precio_unitario, iva_tasa: i.iva_tasa }] }); await api("POST", `/returns/${nota.id}/approve`, {}); break } catch (e) { console.log("  otra factura:", String(e).slice(0, 160)) }
  }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(15000); p.on("pageerror", e => { mal++; console.log("ERROR", String(e).slice(0, 200)) })
  p.on("response", r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400) { mal++; console.log("HTTP", r.status(), r.url().slice(0, 120)) } })
  try {
    await p.goto(UI + "/returns"); const f = p.locator("tr", { hasText: nota.numero }); await f.getByRole("button", { name: "Anular" }).click()
    await p.locator("textarea").fill("Producto equivocado"); await p.screenshot({ path: `${out}/anular.png` }); await p.getByRole("button", { name: "Anular nota" }).click()
    await p.getByText("Nota anulada").first().waitFor(); await f.getByText("Anulada", { exact: true }).waitFor(); console.log("ok", nota.numero, "anulada")
    await f.getByTitle("Ver Detalle RMA").click(); await p.getByText(/ANULADA .* Producto equivocado/).waitFor(); await p.screenshot({ path: `${out}/anulada.png` }); console.log("ok queda quien y por que")
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
