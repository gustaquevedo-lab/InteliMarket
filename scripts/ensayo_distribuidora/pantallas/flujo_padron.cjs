// Padron del personal: buscar, filtrar, editar, cedula repetida y permiso (11-07). Escribe en la base: usar solo contra la copia.
//   PW=.../playwright-core node flujo_padron.cjs SALIDA CODIGO ACTIVOS
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cod, activos] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", EA = UI + "/api/v1/employee-accounts"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, ok ? JSON.stringify(a) : `${JSON.stringify(a)} / ${JSON.stringify(e)}`) }
  const entrar = async rol => { const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(); return [t, { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }] }
  const [t, H] = await entrar("admin"), padron = async () => (await fetch(EA + "/padron", { headers: H })).json()
  const parche = async (h, c, d) => { const r = await fetch(`${EA}/employees/${c}`, { method: "PATCH", headers: h, body: JSON.stringify(d) }); return [r.status, r.status >= 400 ? (await r.json()).detail : ""] }
  const antes = await padron(), yo = antes.find(x => x.codigo === cod), otro = antes.find(x => x.activo && x.cedula && x.codigo !== cod)
  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await p.goto(UI + "/personal/cuenta-corriente"); await p.getByText("Padrón del Personal", { exact: true }).first().click(); await p.waitForURL(/personal\/padron/)
  const filas = p.locator("table[data-tabla=padron] tbody tr"); await filas.first().waitFor(); igual("personas activas", await filas.count(), Number(activos))
  await p.getByLabel("Tarea").selectOption("chofer"); igual("choferes", await filas.count(), antes.filter(x => x.activo && x.tareas.includes("chofer")).length); await p.screenshot({ path: out + "/1_choferes.png" }); await p.getByLabel("Tarea").selectOption("")
  await p.getByPlaceholder("Código, nombre o cédula").fill(yo.nombre.toLowerCase()); await filas.first().getByText("Editar").click()
  await p.getByLabel("Teléfono", { exact: true }).fill("0981 000 111"); await p.getByLabel("Cargo", { exact: true }).last().fill("Cargo de prueba"); await p.screenshot({ path: out + "/2_editar.png" })
  const r = p.waitForRequest(x => x.method() === "PATCH"); await p.getByRole("button", { name: "Guardar" }).click(); igual("viaja lo que cambio", JSON.parse((await r).postData()), { cargo: "Cargo de prueba", telefono: "0981 000 111" })
  await filas.first().getByText("Cargo de prueba").waitFor()
  const d = (await padron()).find(x => x.codigo === cod); igual("el resto quedo igual", { ...d, cargo: yo.cargo, telefono: yo.telefono }, yo)
  igual("cedula de otra persona", await parche(H, cod, { cedula: otro.cedula.replace(/\W/g, "") }), [409, `La cédula ${otro.cedula.replace(/\W/g, "")} ya es de ${otro.nombre} (código ${otro.codigo})`])
  igual("persona que no existe", (await parche(H, "NOESTA", { cargo: "x" }))[0], 404)
  const [, HG] = await entrar("gerente_comercial"); igual("sin permiso de usuarios no edita", (await parche(HG, cod, { cargo: "x" }))[0], 403)
  const [, HV] = await entrar("vendedor"); igual("un vendedor no ve el padron", (await fetch(EA + "/padron", { headers: HV })).status, 403)
  igual("vuelve a como estaba", (await parche(H, cod, { cargo: yo.cargo, telefono: yo.telefono }))[0], 204); igual("padron restaurado", await padron(), antes)
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 600)); process.exit(1) })
