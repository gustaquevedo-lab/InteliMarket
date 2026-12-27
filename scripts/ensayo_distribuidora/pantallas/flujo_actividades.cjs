// Copia el ciclo dos veces, crea una bonificacion y edita sus tramos desde la pantalla de actividades (08-15).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_actividades.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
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
  const adm = await entrar("admin"), p = adm.p, hoy = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" }).slice(0, 7).replace("-", ""), sig = hoy.endsWith("12") ? `${+hoy.slice(0, 4) + 1}01` : String(+hoy + 1)
  const lista = async c => (await adm.api("GET", `/actividades?ciclo=${c}`)).j, m = p.locator(".modal-content")
  try {
    const antes = await lista(sig), origen = (await lista(hoy)).filter(a => a.activa), clave = a => a.supplier_id + a.nombre.trim().toUpperCase(), faltan = origen.filter(a => !antes.some(b => clave(b) === clave(a))).length
    const copiar = async () => { await p.getByRole("button", { name: "Copiar ciclo" }).click(); await m.waitFor(); const d = await m.locator("input[name=ciclo_destino]").inputValue(); await p.screenshot({ path: `${out}/copiar.png` }); const [r] = await Promise.all([p.waitForResponse(r => /copy-cycle/.test(r.url())), m.getByRole("button", { name: "Guardar" }).click()]); await m.waitFor({ state: "detached" }); return [d, (await r.json()).copied] }
    await p.goto(UI + "/actividades"); await p.getByRole("button", { name: "Copiar ciclo" }).waitFor()
    igual("propone el mes siguiente y copia las que faltan", await copiar(), [sig, faltan]); await p.locator("tr").filter({ hasText: sig }).first().waitFor(); await p.screenshot({ path: `${out}/copiado.png` })
    igual("la segunda vez no copia nada", await copiar(), [sig, 0]); igual("total del ciclo", (await lista(sig)).length, antes.length + faltan)
    await p.getByRole("button", { name: "Nueva actividad" }).click(); await m.locator("input[name=nombre]").fill("PRUEBA 10+1"); await m.locator("select[name=proveedor]").selectOption({ index: 1 })
    await m.locator("input[name=ciclo]").fill(sig); await m.locator("select[name=tipo]").selectOption("bonificacion"); await m.locator("input[name=presupuesto]").fill("1000000"); await m.locator("input[name=referencia]").fill(sig + "PRUEBA")
    for (const q of ["coca", "sprite"]) { await m.getByPlaceholder(/Buscar producto/).fill(q); await m.locator("button.block").first().click() }
    await m.locator("input[name=cada]").fill("10"); await m.locator("input[name=bonifica]").fill("1"); await m.locator("[data-tramo] select").selectOption({ index: 2 }); await p.screenshot({ path: `${out}/alta.png` })
    await m.getByRole("button", { name: "Guardar" }).click(); await m.waitFor({ state: "detached" })
    const nueva = async () => (await lista(sig)).find(a => a.nombre === "PRUEBA 10+1"), a = await nueva()
    igual("alta", [a.vigente_desde, a.referencia_proveedor, a.alcance_ids.length, a.tramos.length, a.tramos[0].cada, a.tramos[0].bonifica, a.tramos[0].producto_bonificado_id === a.alcance_ids[1]], [`${sig.slice(0, 4)}-${sig.slice(4)}-01`, sig + "PRUEBA", 2, 1, 10, 1, true])
    await p.locator("tr").filter({ hasText: "PRUEBA 10+1" }).getByRole("button", { name: "Editar" }).click(); await m.locator("[data-producto]").nth(1).waitFor()
    await m.getByRole("button", { name: "Agregar tramo" }).click(); const t = m.locator("[data-tramo]").last(); await t.locator("input[name=desde_cantidad]").fill("50"); await t.locator("input[name=cada]").fill("50"); await t.locator("input[name=bonifica]").fill("7"); await p.screenshot({ path: `${out}/editar.png` })
    await m.getByRole("button", { name: "Guardar" }).click(); await m.waitFor({ state: "detached" }); const e = await nueva()
    igual("edicion conserva productos y suma el tramo", [e.alcance_ids.length, e.tramos.map(x => x.bonifica).sort()], [2, [1, 7]])
    igual("referencia repetida rechazada", (await adm.api("PUT", `/actividades/${origen[0].id}`, { referencia_proveedor: sig + "PRUEBA" })).s, 400)
    igual("un vendedor no copia", (await (await entrar("vendedor")).api("POST", "/actividades/copy-cycle", { ciclo_origen: hoy, ciclo_destino: sig })).s, 403)
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
