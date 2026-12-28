// 02-03: en la linea de credito, el estado S pide atraso tolerado y facturas permitidas; se guardan y quedan en el historial. Deja la cuenta como estaba.
//   PW=.../playwright-core node flujo_tolerancia.cjs SALIDA CODIGO_CLIENTE
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cli] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", V = UI + "/api/v1", C = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  let mal = 0; const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const pide = async (m, r, d) => { const x = await fetch(V + r, { method: m, headers: H, body: d && JSON.stringify(d) }); const j = await x.json().catch(() => null); if (x.status >= 400) { mal++; console.log("FALLA", m, r, x.status, JSON.stringify(j).slice(0, 300)) } return j }
  const l = await pide("GET", `/companies/${C}/customers?q=${cli}&search=${cli}&limit=50`), c = (l.items || l).find(x => String(x.codigo_legacy) === cli), antes = await pide("GET", `/credit-accounts/customer/${c.id}`)
  console.log("       antes:", antes.tipo_credito, "tolera", antes.dias_tolerancia, "permitidas", antes.facturas_permitidas)
  const b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const g = await ctx.newPage(); g.setDefaultTimeout(30000); g.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await g.goto(UI + "/credit-accounts"); await g.getByPlaceholder("Buscar por cliente o RUC...").fill(c.razon_social); await g.waitForTimeout(1500)
  await g.screenshot({ path: out + '/0_lista.png' })
  const fila = g.locator("tr", { hasText: c.razon_social }).first(); await fila.waitFor(); await fila.getByTitle(/Editar|Modificar/).first().click()
  const estado = g.locator("select[name=estado]"); await estado.waitFor()
  igual("en otro estado no se piden", await g.locator("input[name=tolerancia]").count(), 0)
  await estado.selectOption("S"); await g.locator("input[name=tolerancia]").fill("7"); await g.locator("input[name=permitidas]").fill("3"); await g.locator("input[name=motivo]").last().fill("ensayo")
  await g.screenshot({ path: out + "/1_linea.png" })
  await g.getByRole("button", { name: /Guardar/ }).last().click(); await g.getByText("Línea de crédito modificada correctamente").waitFor()
  const d = await pide("GET", `/credit-accounts/customer/${c.id}`); igual("guardado", [d.tipo_credito, d.dias_tolerancia, d.facturas_permitidas], ["S", 7, 3])
  const h = (await pide("GET", `/credit-accounts/${antes.id}/history`)).slice(0, 6).map(x => x.campo); igual("historial", ["dias_tolerancia", "facturas_permitidas", "tipo_credito"].every(k => h.includes(k)), true)
  await pide("PATCH", `/credit-accounts/${antes.id}`, { tipo_credito: antes.tipo_credito, dias_tolerancia: antes.dias_tolerancia ?? 0, facturas_permitidas: antes.facturas_permitidas, motivo: "ensayo: vuelve" })
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e.stack || e).slice(0, 700)); process.exit(1) })
