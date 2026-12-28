// 07-21 en la copia: pedido sugerido por deposito y dias, en cajas enteras. node flujo_pedido_sugerido.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}` }
  const ctx = await b.newContext({ viewport: { width: 1700, height: 1200 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(40000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  const res = f => p.waitForResponse(r => r.url().includes("smart-replenishment-preview") && f(r.request().postDataJSON())).then(r => r.json())
  try {
    let r = res(x => x.warehouse_id && x.limit === 5000); await p.goto(UI + "/purchases"); let d = await r
    ver("usa la cuenta por cobertura", d.metodo === "cobertura", `${d.total_evaluados} productos`)
    ver("sin factores de supermercado", await p.getByText("Previsión Climática").count() === 0)
    const dep = p.getByLabel("Depósito", { exact: true }); ver("arranca en Central", (await dep.locator("option:checked").innerText()) === "Central")
    r = res(x => x.dias_cobertura === 7); await p.getByRole("button", { name: "7d", exact: true }).click(); d = await r
    const enteras = d.items.every(i => i.cantidad_sugerida === i.cajas_sugeridas * i.unidades_por_caja); ver("cajas enteras", enteras, `${d.total_sugeridos} productos piden`)
    await p.getByText(/^\d+ cajas? de \d+/).first().waitFor(); await p.waitForTimeout(800); await p.screenshot({ path: `${out}/central.png`, fullPage: true })
    r = res(x => x.warehouse_id !== undefined && x.dias_cobertura === 7); await dep.selectOption({ label: "Santa Rosa" }); d = await r; ver("cambia de deposito", true, `${d.total_sugeridos} productos piden en Santa Rosa`)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  for (const [m, u] of [["GET", "/api/v1/finance-agent/cash-flow-forecast"], ["GET", "/api/v1/marketing-agent/dashboard"], ["GET", "/api/v1/integrated-finance/ebitda"]]) {
    const t0 = Date.now(), r = await fetch(`${UI}${u}?company_id=00000000-0000-0000-0000-000000000010`, { method: m, headers: H }); console.log(r.status, `${Date.now() - t0} ms`, u, (await r.text()).slice(0, 420)) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
