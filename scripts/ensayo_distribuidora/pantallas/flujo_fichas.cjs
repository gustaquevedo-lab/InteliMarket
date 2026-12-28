// Fichas de cliente y de producto: se ve lo de Columbia, se guarda solo lo que cambia, y la lista de precios pide permiso (11-01, 11-05).
// Escribe en la base: usar solo contra la copia.   PW=.../playwright-core node flujo_fichas.cjs SALIDA CLIENTE PRODUCTO
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cli, prod] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
const CID = "00000000-0000-0000-0000-000000000010", marca = String(Date.now()).slice(-7)
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, ok ? JSON.stringify(a) : `${JSON.stringify(a)} / ${JSON.stringify(e)}`) }
  const entrar = async rol => (await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json())
  const t = await entrar("admin"), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const get = async u => (await fetch(UI + "/api/v1" + u, { headers: H })).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(40000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  const guardar = async (url, metodo, boton) => {
    const r = p.waitForResponse(x => url.test(x.url()) && x.request().method() === metodo); await boton.click(); const x = await r
    if (x.status() >= 400) { mal++; console.log("HTTP", x.status(), (await x.text()).slice(0, 300)) }
    await x.finished(); await p.waitForTimeout(500); return JSON.parse(x.request().postData())
  }
  const campo = k => p.locator(`[data-campo=${k}]`)
  // cliente: abrir, comparar, cambiar dos datos
  const c0 = (await get(`/companies/${CID}/customers?search=${cli}&limit=5`)).find(x => x.codigo_legacy === cli), antes = await get(`/customers/${c0.id}`)
  await p.goto(UI + "/customers"); await p.getByPlaceholder(/Buscar por Nombre, Apellido/).fill(antes.razon_social); await p.getByTitle("Editar Ficha").first().click()
  await p.getByText("5. Comercial").click(); await campo("barrio").waitFor()
  for (const k of ["barrio", "zona", "canal_venta", "categoria_cliente", "contribuyente", "cod_subramo", "cobrador_id"]) igual("cliente " + k, await campo(k).inputValue(), antes[k] ?? "")
  igual("cliente lista", Number(await campo("precio_politica").inputValue()), antes.precio_politica); await p.screenshot({ path: out + "/1_cliente.png" })
  await campo("observacion").fill("Prueba " + marca); await campo("precio_politica").selectOption("2")
  const m1 = await guardar(/customers\/[0-9a-f-]{36}$/, "PATCH", p.getByText("Guardar Ficha"))
  igual("cliente: viaja lo que cambio", ["observacion", "precio_politica", "barrio", "cod_subramo", "cobrador_id"].filter(k => k in m1), ["observacion", "precio_politica"])
  const d1 = await get(`/customers/${c0.id}`); igual("cliente guardado", [d1.observacion, d1.precio_politica, d1.barrio, d1.cobrador_id, d1.subramo_nombre], ["Prueba " + marca, 2, antes.barrio, antes.cobrador_id, antes.subramo_nombre])
  const listas = await get(`/companies/${CID}/customers?limit=50000`), otro = listas.find(x => x.precio_politica === 2 && x.id !== c0.id); igual("su lista base es la de los demas de lista 2", d1.price_list_id, otro.price_list_id)
  const cambioC = Object.keys(antes).filter(k => !["observacion", "precio_politica", "price_list_id", "updated_at"].includes(k) && JSON.stringify(antes[k]) !== JSON.stringify(d1[k])); igual("nada mas cambio en el cliente", cambioC.map(k => [k, antes[k], d1[k]]), [])
  // sin permiso de listas: la observacion si, la lista no
  const v = await entrar("rbac:Facturación"), HV = { ...H, Authorization: `Bearer ${v.access_token}` }
  const parche = async (h, cuerpo) => (await fetch(`${UI}/api/v1/customers/${c0.id}`, { method: "PATCH", headers: h, body: JSON.stringify(cuerpo) })).status
  console.log("       Facturación: observacion", await parche(HV, { observacion: "x" }), "lista", await parche(HV, { precio_politica: 5 }), "credito en preventa", await parche(HV, { credito_preventa_habilitado: !antes.credito_preventa_habilitado }))
  igual("subramo que no existe", await parche(H, { cod_subramo: "ZZZ" }), 400); igual("lista que no existe", await parche(H, { precio_politica: 77 }), 400)
  igual("vuelve a como estaba", await parche(H, { observacion: antes.observacion, precio_politica: antes.precio_politica, credito_preventa_habilitado: antes.credito_preventa_habilitado }), 200)
  const d2 = await get(`/customers/${c0.id}`); igual("lista restaurada", [d2.price_list_id, d2.precio_politica], [antes.price_list_id, antes.precio_politica])
  // alta de cliente: pide tipo de negocio y cobrador
  await p.goto(UI + "/customers"); await p.getByText("Nuevo Cliente").first().click(); await p.locator("form input, .fixed input[type=text]").first().waitFor()
  const razon = p.locator("label", { hasText: /Razón Social/i }).first().locator("xpath=..").locator("input").first(); await razon.fill("CLIENTE DE PRUEBA " + marca)
  await p.getByText("Registrar Cliente", { exact: true }).click(); await campo("cod_subramo").waitFor(); await campo("cod_subramo").selectOption({ index: 1 }); await campo("cobrador_id").selectOption({ index: 1 }); await p.screenshot({ path: out + "/2_alta.png" })
  const n1 = await guardar(/customers$/, "POST", p.getByText("Registrar Cliente", { exact: true })); igual("alta de cliente", [n1.razon_social, !!n1.cod_subramo, !!n1.cobrador_id], ["CLIENTE DE PRUEBA " + marca, true, true])
  // producto
  const q0 = (await get(`/companies/${CID}/products?search=${prod}&limit=20`)).find(x => x.sku === prod), qa = await get(`/products/${q0.id}`)
  await p.goto(UI + "/products"); await p.getByPlaceholder(/Buscar por Nombre, SKU/).fill(qa.nombre); await p.waitForTimeout(2500); await p.screenshot({ path: out + "/3_lista.png" }); await p.locator("tr", { hasText: qa.nombre }).first().getByTitle("Editar producto").click()
  await p.getByText("Caja, Bulto & Balanza").click(); await campo("cajas_por_piso").waitFor()
  for (const k of ["unidades_por_caja", "cajas_por_piso", "cajas_por_pallet", "peso_bruto_kg", "comision", "caja_unitaria_factor"]) igual("producto " + k, Number(await campo(k).inputValue()), Number(qa[k] ?? 0))
  for (const k of ["codisap", "referencia_proveedor", "presentacion"]) igual("producto " + k, await campo(k).inputValue(), qa[k] ?? "")
  await p.screenshot({ path: out + "/3_producto.png" }); await p.waitForTimeout(600); await p.screenshot({ path: out + "/3_producto.png" }); await campo("cajas_por_piso").fill("33")
  const boton = p.locator("button", { hasText: /Guardar|Actualizar/ }).last(), m2 = await guardar(/products\/[0-9a-f-]{36}$/, "PATCH", boton)
  igual("producto: viaja lo que cambio", ["cajas_por_piso", "cajas_por_pallet", "unidades_por_caja", "caja_unitaria_factor", "codisap"].filter(k => k in m2), ["cajas_por_piso"])
  const qd = await get(`/products/${q0.id}`); igual("producto guardado", [qd.cajas_por_piso, qd.cajas_por_pallet, qd.caja_unitaria_factor, qd.codisap], [33, qa.cajas_por_pallet, qa.caja_unitaria_factor, qa.codisap])
  const cambio = Object.keys(qa).filter(k => !["cajas_por_piso", "updated_at"].includes(k) && JSON.stringify(qa[k]) !== JSON.stringify(qd[k])); igual("nada mas cambio en el producto", cambio, [])
  await fetch(`${UI}/api/v1/products/${q0.id}`, { method: "PATCH", headers: H, body: JSON.stringify({ cajas_por_piso: qa.cajas_por_piso }) })
  // alta de producto: antes el servidor la rechazaba siempre, por faltar las unidades por caja
  await p.goto(UI + "/products"); await p.getByText("Nuevo Producto", { exact: true }).first().click(); const nom = p.locator("label", { hasText: /Nombre/ }).first().locator("xpath=..").locator("input").first(); await nom.fill("PRODUCTO DE PRUEBA " + marca)
  await p.getByText("Caja, Bulto & Balanza").click(); await campo("unidades_por_caja").fill("12"); await p.waitForTimeout(1500)
  const n2 = await guardar(/products$/, "POST", p.locator("button", { hasText: /Guardar|Crear|Registrar/ }).last()); igual("alta de producto", [n2.nombre, n2.unidades_por_caja], ["PRODUCTO DE PRUEBA " + marca, 12])
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 900)); process.exit(1) })
