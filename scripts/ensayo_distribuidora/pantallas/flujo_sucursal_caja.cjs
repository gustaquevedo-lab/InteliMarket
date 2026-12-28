// 04-22 en la copia: abre una caja, le cambia la sucursal, y cierra un día de Santa Rosa sin tocar casa central. node flujo_sucursal_caja.cjs SALIDA FECHA_SUC2
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, fecha] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const api = async (u, body) => { const r = await fetch(`${UI}/api/v1/distribuidora/${u}`, { method: body ? "POST" : "GET", headers: H, body: body && JSON.stringify(body) }); return { ok: r.status, ...(await r.json().then(x => Array.isArray(x) ? { l: x } : x)) } }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => ver("error de la pagina", false, String(e))); p.on("dialog", d => d.accept("ensayo de sucursal"))
  try {
    const C = "00000000-0000-0000-0000-000000000010", hoy = new Date(Date.now() - 3 * 36e5).toISOString().slice(0, 10)
    const U = process.env.COBRADOR  // user_id de un funcionario de Santa Rosa
    const s = await api("route-sessions", { company_id: C, cobrador_id: U, fecha: hoy, fondo_inicial: 0, created_by: C }); ver("abre la caja en la sucursal del cobrador (quien abre no está en el padrón)", s.sucursal === "2", `${s.ok} suc ${s.sucursal} ${s.detail || ""}`)
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("select[name=caja]").selectOption(s.id)
    const sel = p.locator("select[name=sucursal]"); await sel.selectOption({ label: "CAP BADO" }); await p.getByText("Sucursal cambiada").waitFor()
    ver("cambia y queda guardada", (await api("route-sessions/" + s.id)).sucursal === "3"); await p.screenshot({ path: `${out}/caja.png` })
    await p.goto(UI + "/distribuidora/tesoreria"); await p.locator("input[type=date]").first().fill(fecha); await p.locator("select[name=sucursal]").selectOption("2")
    await p.waitForTimeout(2500); const n = await p.locator("table").first().locator("tbody tr").count(); ver("muestra solo las cajas de Santa Rosa", n > 0 && n < 15, `${n} cajas`)
    await p.getByRole("button", { name: "Cierre Global" }).click(); await p.getByText(/Cierre Global #\d+ generado/).waitFor()
    const g = (await api("treasury/global-closings")).l[0]; ver("el cierre es de esa sucursal y con esas cajas", g.sucursal === "2" && g.liquidaciones_count === n, `#${g.grupo_numero} suc ${g.sucursal}, ${g.liquidaciones_count} cajas`)
    await p.screenshot({ path: `${out}/tesoreria.png`, fullPage: true })
    const cerrada = await api("treasury/daily-summary?company_id=" + C + "&fecha=" + fecha); const una = cerrada.rutas.filter(r => r.sucursal === "2"); ver("casa central sigue pendiente", una.every(r => r.global_closing_id) && cerrada.rutas.filter(r => r.sucursal === "1").every(r => !r.global_closing_id))
    ver("se revierte", (await api(`treasury/global-closings/${g.id}/revert`, { motivo: "fin del ensayo" })).estado === "revertido")
  } catch (e) { ver("FALLO", false, String(e).slice(0, 300)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
