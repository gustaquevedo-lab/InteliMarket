// Dos pedidos a credito de un cliente N: retenidos, aprobado con motivo y rechazado desde Aprobaciones (02-06, 02-07).   PW=.../playwright-core node flujo_retenido.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0, texto = "Cliente conocido, paga el lunes"
  const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), h = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const api = async (m, u, body) => { const r = await fetch(UI + "/api" + u, { method: m, headers: h, body: body && JSON.stringify(body) }); if (!r.ok) throw Error(`${r.status} ${u} ${(await r.text()).slice(0, 300)}`); return r.json() }
  const CID = "00000000-0000-0000-0000-000000000010"
  const cuenta = (await api("GET", "/v1/credit-accounts?limit=400")).find(a => a.tipo_credito === "N" && a.activo)
  const base = { w: "7e15823c-05dd-5a99-95f5-c2abc39b145e", p: "f77d31cb-160f-5af2-b8b4-dd3d62dfe767" }  // deposito y producto con mercaderia en la copia
  const nuevo = () => api("POST", "/v1/sales-orders", { company_id: CID, warehouse_id: base.w, customer_id: cuenta.customer_id, condicion: "credito", items: [{ product_id: base.p, descripcion: "Prueba", cantidad: 1, precio_unitario: 1000, iva_tasa: 10 }] })
  const a = await nuevo(), r = await nuevo(); bien(`los dos quedan retenidos (${a.estado})`, a.estado === "pendiente_aprobacion" && r.estado === "pendiente_aprobacion")
  const pend = await api("GET", "/v1/credit-approval-requests"), sa = pend.find(x => x.order_id === a.id), sr = pend.find(x => x.order_id === r.id)
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("dialog", d => d.accept(texto)); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await p.goto(UI + "/credit-accounts"); await p.getByRole("button", { name: /Aprobaciones/ }).first().click()
  const fa = p.locator(`[data-pedido-credito="${sa.id}"]`), fr = p.locator(`[data-pedido-credito="${sr.id}"]`); await fa.waitFor()
  bien("se ve el motivo de la retencion", /No esta Habilitado/.test(await fa.innerText())); await p.screenshot({ path: out + "/bandeja.png" })
  await fa.getByRole("button", { name: "Aprobar" }).click(); await fa.waitFor({ state: "detached" })
  texto = "Debe mucho"; await fr.getByRole("button", { name: "Rechazar" }).click(); await fr.waitFor({ state: "detached" })
  const ea = await api("GET", `/v1/sales-orders/${a.id}`), er = await api("GET", `/v1/sales-orders/${r.id}`)
  bien(`aprobado: ${ea.estado}; rechazado: ${er.estado}`, ea.estado === "aprobado" && er.estado === "rechazado")
  const todas = await api("GET", "/v1/credit-approval-requests?estado=aprobado"), q = todas.find(x => x.id === sa.id)
  bien(`queda quien y por que: ${q && q.aprobado_motivo}`, !!q && !!q.aprobado_por && q.aprobado_motivo === "Cliente conocido, paga el lunes")
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
