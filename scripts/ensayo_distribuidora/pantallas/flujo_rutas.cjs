// Reglas de RUTA.exe por pantalla (01-20): alta, editar, cliente repetido, sin ubicacion, en otra ruta de la division, borrar.
//   PW=.../playwright-core node flujo_rutas.cjs SALIDA; clientes de la copia: 8081 (ruta 319, vend. 3336) y 4918 (sin ubicacion)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/rutas", conRuta = "8081", sinGeo = "4918"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", N = "9" + Date.now() % 1e6
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch(); let mal = 0
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(15000)
  const ver = async (q, re) => { let ok = true; try { await p.getByText(re).first().waitFor() } catch { ok = false; mal++ } console.log(ok ? "BIEN " : "DIFER", q); await p.screenshot({ path: `${out}/${q.replace(/\W+/g, "_")}.png` }); await p.waitForTimeout(600) }
  const elegir = async cod => {
    const i = p.getByPlaceholder(/para agregarlo a la ruta/)
    if (!await i.count()) await p.locator("button[title*=impiar], button[aria-label*=uitar]").first().click().catch(() => {})
    await i.fill(cod); await p.waitForTimeout(1500); await i.locator("xpath=ancestor::div[2]").getByText(new RegExp(`\\b${cod}\\b`)).first().click()
    await p.getByRole("button", { name: "Agregar a Ruta" }).click()
  }
  const abrir = async txt => { await p.locator("[name=buscar_ruta]").fill(txt); await p.locator("button", { hasText: "Preventista:" }).first().click(); await p.waitForTimeout(1500) }
  const alta = async (num, vend, div) => {
    await p.getByRole("button", { name: "Nueva ruta" }).click()
    await p.locator("[name=nombre_ruta]").fill("PRUEBA " + num); await p.locator("[name=codigo_ruta]").fill(num)
    await p.locator("[name=vendedor_ruta]").selectOption(vend); if (div) await p.locator("[name=division_ruta]").selectOption(div)
    await p.getByRole("button", { name: "Lun", exact: true }).click(); await p.getByRole("button", { name: "Crear Ruta" }).click()
  }
  try {
    await p.goto(UI + "/distribuidora"); await p.getByRole("button", { name: "Ruteo" }).click(); await p.waitForTimeout(2500)
    const rutas = await (await fetch(`${UI}/api/v1/distribuidora/routes/00000000-0000-0000-0000-000000000010`, { headers: { Authorization: `Bearer ${t.access_token}` } })).json()
    const r319 = rutas.find(r => r.codigo_legacy === "319"), otroVend = rutas.find(r => r.division_id === r319.division_id && r.funcionario_codigo !== r319.funcionario_codigo && r.vendedor).funcionario_codigo
    await alta(N, r319.funcionario_codigo); await ver("sin division", /Cargá nombre, número, vendedor y división/)
    await p.locator("[name=division_ruta]").selectOption(String(r319.division_id)); await p.getByRole("button", { name: "Crear Ruta" }).click(); await ver("ruta creada", /Ruta creada/)
    await alta("319", r319.funcionario_codigo, String(r319.division_id)); await ver("numero repetido", /Ya figura la ruta 319/)
    await p.getByRole("button", { name: "Cancelar" }).click()
    await abrir("PRUEBA " + N)
    await elegir(sinGeo); await ver("sin ubicacion", /no tiene ubicación/)
    // la oficina la carga en la ficha, pegada de Google Maps, y ahora si entra
    const cli = (await (await fetch(`${UI}/api/v1/companies/00000000-0000-0000-0000-000000000010/customers?search=${sinGeo}&limit=30`, { headers: { Authorization: `Bearer ${t.access_token}` } })).json()), c = (cli.data || cli).find(x => x.codigo_legacy === sinGeo)
    const ficha = async v => { await p.goto(UI + "/customers"); await p.getByPlaceholder(/Buscar por Nombre, Apellido/).fill(c.razon_social); await p.waitForTimeout(1500); await p.getByTitle("Editar Ficha").first().click(); await p.getByText("5. Comercial").click(); const u = p.locator("[data-campo=ubicacion]"); await u.fill(v); await u.blur() }
    await ficha("-22.5470"); await ver("ubicacion mal escrita avisa", /Pegá latitud y longitud/)
    await ficha("-22.547012, -55.733215"); await p.getByText("Guardar Ficha").first().click(); await ver("ubicacion guardada", /Ficha Actualizada/)
    await p.goto(UI + "/distribuidora"); await p.getByRole("button", { name: "Ruteo" }).click(); await p.waitForTimeout(2000); await abrir("PRUEBA " + N)
    await elegir(sinGeo); await ver("con ubicacion entra", /Cliente agregado a ruta/)
    await p.getByTitle("Remover de la ruta").first().click(); await p.getByRole("button", { name: "Quitar", exact: true }).click(); await ver("lo quito", /Cliente removido/)
    await ficha(""); await p.getByText("Guardar Ficha").first().click(); await ver("ubicacion borrada", /Ficha Actualizada/); await p.goto(UI + "/distribuidora"); await p.getByRole("button", { name: "Ruteo" }).click(); await p.waitForTimeout(2000); await abrir("PRUEBA " + N)
    await elegir(conRuta); await ver("misma division mismo vendedor pregunta", /¿Agregarlo también a esta\?/)
    await p.getByRole("button", { name: "Agregar", exact: true }).click(); await ver("agregado", /Cliente agregado a ruta/)
    await elegir(conRuta); await ver("repetido", /ya figura en esta ruta/)
    await p.getByRole("button", { name: "Eliminar ruta" }).click(); await p.getByRole("button", { name: "Eliminar", exact: true }).click(); await ver("no borra con clientes", /contiene clientes/)
    await p.getByTitle("Remover de la ruta").first().click(); await p.getByRole("button", { name: "Quitar", exact: true }).click(); await ver("quitado", /Cliente removido/)
    await p.getByRole("button", { name: "Editar ruta" }).click(); await p.locator("[name=vendedor_ruta]").selectOption(otroVend); await p.getByRole("button", { name: "Guardar" }).click(); await ver("editada", /Ruta actualizada/)
    await p.reload(); await p.getByRole("button", { name: "Ruteo" }).click(); await p.waitForTimeout(2000); await abrir("PRUEBA " + N)
    await elegir(conRuta); await ver("de otro vendedor se rechaza", /de la misma división, del vendedor/)
    await p.getByRole("button", { name: "Eliminar ruta" }).click(); await p.getByRole("button", { name: "Eliminar", exact: true }).click(); await ver("eliminada", /Ruta eliminada/)
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `MAL: ${mal}` : "TODO BIEN"); await b.close()
})()
