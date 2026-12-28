// 06-12 en la copia: poner minimo y maximo de Santa Rosa en la ficha del producto y ver que el traslado sugerido lo traiga. node flujo_min_max.cjs SALIDA
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199", SKU = process.env.SKU || "101"; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { console.log(ok ? "BIEN " : "MAL  ", q, d); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(), t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(25000); p.on("pageerror", e => ver("error de la pagina", false, String(e)))
  try {
    await p.goto(UI + "/products"); await p.getByPlaceholder("Buscar por Nombre, SKU").fill(SKU)
    const fila = p.locator("tr", { has: p.getByText(new RegExp(`^SKU:\\s*${SKU}$`)) }).first(); await fila.waitFor(); await fila.locator('button[title*="360"], button[title*="Ficha"]').first().click()
    await p.getByRole("button", { name: "Stock", exact: true }).click()
    const mn = p.getByLabel("Mínimo en Santa Rosa"), mx = p.getByLabel("Máximo en Santa Rosa"), dep = p.locator("tr", { has: mn }); await mn.waitFor()
    const hay = Number((await dep.locator("td").nth(1).innerText()).replace(/\./g, "")), max = hay + 40
    await mn.fill(String(hay + 10)); await mx.fill(String(hay + 5)); await dep.getByRole("button", { name: "Guardar" }).click()
    await p.getByText("El máximo no puede ser menor que el mínimo").waitFor(); ver("rechaza maximo menor que minimo", true)
    await mx.fill(String(max)); await dep.getByRole("button", { name: "Guardar" }).click(); await p.getByText(`Santa Rosa: mínimo ${hay + 10}, máximo ${max}`).waitFor(); ver("guarda", true, `hay ${hay}, minimo ${hay + 10}, maximo ${max}`)
    await p.screenshot({ path: `${out}/ficha.png` })
    await p.goto(UI + "/transferencias"); await p.getByRole("button", { name: "Nuevo Traslado" }).click()
    const s = p.locator("div.fixed select"); await s.nth(0).selectOption({ label: "Central" }); await s.nth(1).selectOption({ label: "Santa Rosa" }); await p.getByRole("button", { name: /Sugerir por/ }).click()
    await p.getByText("Sugerencia cargada").waitFor(); const n = await p.locator("div.fixed input[type=number]").evaluateAll(x => x.map(i => Number(i.value)))
    ver("el traslado sugerido completa hasta el maximo", n.includes(40), JSON.stringify(n.slice(0, 6))); await p.screenshot({ path: `${out}/traslado.png` })
    await p.locator("div.fixed select").nth(1).selectOption({ label: "Salon" }); await p.getByRole("button", { name: /Sugerir por/ }).click(); await p.getByText(/\d{2,} producto\(s\) bajo mínimo/).waitFor()
    ver("salon", true, await p.getByText(/\d{2,} producto\(s\) bajo mínimo/).first().innerText())
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
