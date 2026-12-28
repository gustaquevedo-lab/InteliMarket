// 11-14: cambia limite, precio, telefono, permisos y clave de fichas reales de la copia y mira en Historial de Cambios quien, cuando y que decia antes.
//   PW=.../playwright-core node flujo_historial.cjs SALIDA CODIGO_CLIENTE SKU     (deja todo como estaba)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cli, sku] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", V = UI + "/api/v1", C = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, ok ? JSON.stringify(a).slice(0, 200) : `${JSON.stringify(a)} / ${JSON.stringify(e)}`) }
  const entrar = async rol => { const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${encodeURIComponent(rol)}`)).json(); return [t, { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }] }
  const [t, H] = await entrar("admin")
  const pide = async (m, r, d, h = H) => { const x = await fetch(V + r, { method: m, headers: h, body: d && JSON.stringify(d) }); const j = await x.json().catch(() => null); if (x.status >= 400) { mal++; console.log("FALLA", m, r, x.status, JSON.stringify(j).slice(0, 300)) } return j }
  const hist = async q => pide("GET", "/historial-cambios?" + new URLSearchParams(q))
  const yo = (await pide("GET", "/auth/me"))?.nombre
  const lista = await pide("GET", `/companies/${C}/customers?q=${cli}&search=${cli}&limit=50`), c = (lista.items || lista).find(x => String(x.codigo_legacy) === cli), ficha = await pide("GET", `/customers/${c.id}`)
  const cuenta = await pide("GET", `/credit-accounts/customer/${c.id}`), p = (await pide("GET", `/distribuidora/planilla-precios?q=${sku}`)).productos.find(x => x.sku === sku)
  const total0 = (await hist({ limit: 1 })).total

  const lim = Number(cuenta.limite_credito), pr = p.precios.pl1
  const limite = v => pide("PATCH", `/credit-accounts/${cuenta.id}`, { limite_credito: v }), precio = v => pide("POST", "/distribuidora/planilla-precios", { cambios: [{ product_id: p.id, precios: { pl1: v } }], motivo: "ensayo", acepta_bajo_costo: true })
  const tel = v => pide("PATCH", `/customers/${c.id}`, { telefono: v })
  await limite(lim + 1000); await precio(pr + 5); await tel("0981 555 000")
  const de = async (registro, campo, tipo) => { const r = (await hist({ registro, tipo, limit: 20 })).items.find(x => x.cambios.some(y => y.campo === campo)); if (!r) return null; const y = r.cambios.find(y => y.campo === campo); return [Number(y.antes) || y.antes, Number(y.despues) || y.despues, r.usuario === yo || r.usuario, Date.now() - new Date(r.created_at) < 60000] }
  igual("limite de credito", await de(c.id, "limite_credito", "cliente"), [lim || 0, lim + 1000, true, true])
  igual("precio de lista", await de(p.id, "precio", "producto"), [pr, pr + 5, true, true])
  igual("telefono", await de(c.id, "telefono", "cliente"), [ficha.telefono, "0981 555 000", true, true])

  const roles = await pide("GET", "/rbac/roles"), rol = (roles.items || roles).find(x => x.name === "Depósito"), det = rol.permissions ? rol : await pide("GET", `/rbac/roles/${rol.id}`), ids = det.permissions.map(x => x.id)
  await pide("POST", `/rbac/roles/${rol.id}/permissions`, { permission_ids: ids.slice(1) })
  const baja = (await hist({ tipo: "rol", registro: rol.id, limit: 5 })).items; igual("permiso quitado: una sola baja", [baja[0].accion, baja[0].detalle, baja[0].ficha], ["baja", det.permissions[0].name, "Depósito"])
  await pide("POST", `/rbac/roles/${rol.id}/permissions`, { permission_ids: ids })

  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const g = await ctx.newPage(); g.setDefaultTimeout(30000); g.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await g.goto(UI + "/rbac"); await g.getByText("Historial de Cambios", { exact: true }).first().click(); await g.waitForURL(/historial-cambios/)
  await g.locator("table[data-tabla=historial] tbody tr").first().waitFor(); await g.screenshot({ path: out + "/1_todo.png" })
  await g.getByLabel("Qué se cambió").selectOption("cliente"); await g.getByPlaceholder("Cliente, producto o quién lo cambió").fill(c.razon_social); await g.getByText("Límite de crédito:").first().waitFor(); await g.waitForTimeout(800); await g.screenshot({ path: out + "/2_cliente.png" })

  await limite(lim); await precio(pr); await tel(ficha.telefono)
  const [, HG] = await entrar("gerente_comercial"); igual("sin permiso de usuarios no lo ve", (await fetch(V + "/historial-cambios", { headers: HG })).status, 403)
  igual("quedo como estaba", [Number((await pide("GET", `/credit-accounts/customer/${c.id}`)).limite_credito), (await pide("GET", `/distribuidora/planilla-precios?q=${sku}`)).productos.find(x => x.sku === sku).precios.pl1], [lim, pr])
  console.log("anotados en este ensayo:", (await hist({ limit: 1 })).total - total0)
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e.stack || e).slice(0, 700)); process.exit(1) })
