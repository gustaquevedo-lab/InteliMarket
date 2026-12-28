// Emite desde la caja una factura de servicio a crédito a un cliente no habilitado y mira el aviso, el vencimiento y el texto impreso (03-09).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_servicio.cjs SALIDA CODIGO_CLIENTE
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cod] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const entrar = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => {} }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    const api = async (m, u, body) => { const r = await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) }); return { s: r.status, j: await r.json().catch(() => null) } }
    return { p, ctx, api, id: JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub }
  }
  const adm = await entrar("admin"), ger = await entrar("gerente_comercial"), p = adm.p, fecha = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
  let s = (await adm.api("POST", "/distribuidora/route-sessions", { company_id: CIA, cobrador_id: adm.id, fecha, created_by: adm.id })).j
  if (!s.id) s = (await adm.api("GET", `/distribuidora/route-sessions?company_id=${CIA}&fecha=${fecha}`)).j.find(x => x.cobrador_id === adm.id && x.estado === "abierta") || s
  if (!s.id) throw new Error("no abrio la caja: " + JSON.stringify(s).slice(0, 200))
  try {
    const v = p.locator("div.fixed.inset-0").last()
    const ver = async () => { await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), s.id); await p.locator("select[name=caja]").selectOption(s.id); await p.locator("[data-dato=debe]").waitFor() }
    await ver(); await p.getByRole("button", { name: /servicio/i }).first().click()
    await v.locator("input").first().fill(cod); await p.waitForTimeout(1500); await p.screenshot({ path: `${out}/buscar.png` })
    await v.getByText(cod, { exact: false }).first().click()
    await v.locator("input[name=svc-desc]").fill("COMISION POR META OCTUBRE 2026"); await v.locator("input[name=svc-precio]").fill("8129998"); await v.locator("select").last().selectOption("credito")
    await p.screenshot({ path: `${out}/servicio.png` })
    const [r] = await Promise.all([p.waitForResponse(r => /service-invoice/.test(r.url())), v.getByRole("button", { name: "Emitir factura" }).click()]), f = await r.json()
    const vence = new Date(Date.now() - 3 * 3600e3 + 15 * 864e5).toISOString().slice(0, 10)
    igual("emitida sin retener, a 15 dias", [f.estado, f.total, f.fecha_vencimiento], ["confirmado", 8129998, vence])
    await p.getByText(`vence el ${vence.split("-").reverse().join("/")}`).waitFor(); await p.screenshot({ path: `${out}/emitida.png` }); igual("aviso con el vencimiento", true, true)
    const d = (await adm.api("GET", "/sales/" + f.id + "/items")).j; igual("texto en la factura", (d || []).map(x => x.descripcion), ["COMISION POR META OCTUBRE 2026"])
    await ver(); await p.getByText(f.numero).waitFor(); await p.screenshot({ path: `${out}/caja.png` }); igual("la factura queda en la caja", true, true)
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log("sesion", s.id, mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
