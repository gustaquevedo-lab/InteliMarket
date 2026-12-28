// El repartidor con el celular: sale con dos viajes el mismo día, entrega, le rechazan una parte y vuelve; la nota, el stock, la deuda y la caja quedan cuadrados (04-19).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_reparto.cjs SALIDA CLIENTE_1 CLIENTE_2 PRODUCTO_1 PRODUCTO_2 DEPOSITO ROL (ids de la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, c1, c2, p1, p2, dep, rol = "vendedor"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const entrar = async (rol, celu) => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${encodeURIComponent(rol)}`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const ctx = await b.newContext({ viewport: celu ? { width: 390, height: 844 } : { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => { window.top.__impresas = (window.top.__impresas || 0) + 1 } }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    const api = async (m, u, body) => { const r = await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) }); return { s: r.status, j: await r.json().catch(() => null) } }
    return { p, ctx, api, id: JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub }
  }
  const adm = await entrar("admin"), rep = await entrar(rol, true), p = rep.p
  try {
    const yo = rep.id, jefe = adm.id
    const hoy = new Date().toLocaleDateString("sv", { timeZone: "America/Asuncion" }), Q = `?company_id=${CIA}`, V = "/distribuidora/viajes"
    const ok = async (m, u, d) => { const r = await adm.api(m, u, d); if (r.s >= 300) throw new Error(`${m} ${u}: ${r.s} ${JSON.stringify(r.j).slice(0, 300)}`); return r.j }
    const viaje = async (cli, cond, precio) => {
      const o = await ok("POST", "/sales-orders", { company_id: CIA, warehouse_id: dep, customer_id: cli, condicion: cond, usar_precios_servidor: false, items: [{ product_id: p1, cantidad: 10, precio_unitario: precio, iva_tasa: 10 }, { product_id: p2, cantidad: 5, precio_unitario: precio, iva_tasa: 10 }] })
      if (o.estado !== "aprobado") await ok("POST", `/sales-orders/${o.id}/approve`, {})
      const t = await ok("POST", V + "/", { company_id: CIA, cobrador_id: yo, patente: "ACH 026", fecha: hoy, despachante_id: jefe, warehouse_id: dep, punto_emision: "001" })
      await ok("PATCH", `${V}/${t.id}/stops${Q}`, { stops: [{ sales_order_id: o.id, customer_id: cli, orden_visita: 1 }] })
      const f = await ok("POST", `${V}/${t.id}/invoice${Q}`, { punto_emision: "001", emitir_sifen: false, abrir_caja: true }); await ok("POST", `${V}/${t.id}/confirm${Q}&aceptar_exceso=true`)
      return { t: t.id, o: o.id, f: f.facturas[0], caja: f.route_session_id }
    }
    const A = await viaje(c1, "credito", 2000), B = await viaje(c2, "contado", 3000)
    const stock = async () => [].concat((await adm.api("GET", `/warehouses/${dep}/stock`)).j).filter(x => x.product_id === p1).reduce((a, x) => a + Number(x.cantidad), 0), antes = await stock()
    const salir = async (km) => { await p.getByRole("button", { name: "Ingresar km y salir" }).click(); await p.getByPlaceholder("Km odómetro").fill(String(km)); await p.getByRole("button", { name: "Salir", exact: true }).click(); await p.locator("button:not([disabled])", { hasText: /^1\. |1\. / }).first().waitFor() }
    const volver = async km => { await p.getByRole("button", { name: "Cerrar viaje" }).click(); await p.getByPlaceholder("Km final").fill(String(km)); await p.getByRole("button", { name: "Cerrar", exact: true }).click(); await p.waitForURL(/rendiciones/) }
    await p.goto(UI + "/distribuidora/mi-viaje"); await p.getByText(A.f.numero).waitFor(); await p.screenshot({ path: `${out}/viaje.png` })
    igual("no muestra códigos internos", /[0-9a-f]{8}/.test(await p.locator("main, body").last().innerText()), false)
    await salir(1000); await p.getByText(A.f.numero).click(); const cant = p.locator("input[type=number]"); await cant.first().waitFor(); const m = p.getByRole("button", { name: "Confirmar parada" })
    igual("cinco no se lee cinco mil", await cant.nth(1).inputValue(), "5"); await cant.nth(0).fill("6"); await cant.nth(0).fill("7"); igual("la diferencia queda como rechazo", await p.getByLabel("Rechazo").isChecked(), true); await p.getByLabel("Faltante").check(); await p.getByLabel("Rechazo").check(); await p.getByLabel("Firmado por cliente").check(); await p.screenshot({ path: `${out}/parada.png` })
    await m.click(); await p.getByText("Rechazo parcial").waitFor(); await p.screenshot({ path: `${out}/rechazo.png` })
    igual("vuelven 3 unidades al depósito", (await stock()) - antes, 3)
    const ret = [].concat((r => r.items || r)((await adm.api("GET", `/companies/${CIA}/returns?sale_id=${A.f.sale_id}&limit=500`)).j)).filter(r => r.sale_id === A.f.sale_id); igual("nota aprobada por lo rechazado", ret.map(r => [r.estado, Math.round(Number(r.total))]), [["aprobado", 6000]])
    await volver(1050)
    await p.goto(UI + "/distribuidora/mi-viaje"); await p.getByText(B.f.numero).waitFor(); igual("al terminar uno aparece el otro viaje del día", true, true)
    await salir(1050); await p.getByText(B.f.numero).click(); await cant.first().waitFor(); await m.click(); await p.locator("span", { hasText: /^Entregado$/ }).waitFor(); await volver(1080)
    const pl = (await adm.api("GET", `/distribuidora/route-sessions/${A.caja}/planilla${Q}`)); const fa = (pl.j.facturas || []).find(x => x.sale_id === A.f.sale_id); igual("la caja descuenta lo devuelto", pl.s === 200 && fa ? [Math.round(fa.total), Math.round(fa.devuelto)] : [pl.s, JSON.stringify(pl.j).slice(0, 200)], [30000, 6000])
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
