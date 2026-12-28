// Orden de compra por cajas, recepcion y anulacion con clics sobre la copia (07-13, 07-20).   PW=... node flujo_orden.cjs SALIDA [proveedor] [codigo] [cajas]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/orden", prov = "Fortin", cod = "1445", cajas = "100"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch(); let mal = 0, n = 0
  const ctx = await b.newContext({ viewport: { width: 1500, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("dialog", d => d.accept())
  p.on("response", async r => { if (r.url().includes("/api/v1") && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 120), (await r.text().catch(() => "")).slice(0, 300)) })
  const foto = async x => { await p.waitForTimeout(600); await p.screenshot({ path: `${out}/${++n}_${x}.png` }) }
  const ver = (q, ok, d = "") => { mal += !ok; console.log(ok ? "OK   " : "DIFER", q, d) }
  const api = async u => (await fetch(UI + "/api/v1" + u, { headers: { Authorization: "Bearer " + t.access_token } })).json()
  const prod = async () => (await api(`/products?company_id=00000000-0000-0000-0000-000000000010&search=${cod}&limit=30`)).find(x => x.sku === cod)
  try {
    const a = await prod(); await p.goto(UI + "/purchases")
    await p.getByRole("button", { name: /Órdenes de Compra/ }).first().click(); await p.getByRole("button", { name: /Crear Orden Manual/ }).click()
    const f = p.locator("form", { has: p.getByText("Buscar y Agregar Productos a la Orden") }), s = f.locator("select").first()
    await s.locator("option", { hasText: new RegExp(prov, "i") }).first().waitFor({ state: "attached" })
    await s.selectOption(await s.evaluate((s, r) => [...s.options].find(o => new RegExp(r, "i").test(o.text)).value, prov))
    await f.getByPlaceholder(/Buscar en TODO/).fill(cod); await f.getByText(`SKU: ${cod} |`).first().click()
    await f.getByLabel("cajas").fill(cajas); const cant = Number(await f.locator('input[placeholder="0.00"]').inputValue()); await foto("orden")
    ver("cajas pasan a unidades", cant === Number(cajas) * Number(a.unidades_por_caja), `${cajas} de ${a.unidades_por_caja} = ${cant}`)
    const [rq] = await Promise.all([p.waitForResponse(r => r.request().method() === "POST" && /purchase-orders$/.test(r.url())), f.getByRole("button", { name: /Emitir Orden/ }).click()]); const o = await rq.json(); await foto("emitida")
    ver("orden creada", rq.status() === 201, `${o.numero} por ${o.total}`)
    await p.keyboard.press("Escape"); await p.goto(UI + "/purchases"); await p.getByRole("button", { name: /Órdenes de Compra/ }).first().click()
    const fila = p.locator("tr", { hasText: o.numero }); await fila.getByTitle("Confirmar Orden").click()
    await fila.getByTitle("Recibir en Muelle").click(); const fm = p.locator("form", { has: p.getByText("Depósito al que entra") }), dep = fm.getByLabel("Depósito al que entra"), aviso = await dep.evaluate(e => !e.checkValidity()); await dep.selectOption({ label: "Santa Rosa" }); const santaRosa = await dep.inputValue(); await fm.getByPlaceholder("Ej. 001-001-0045892").fill("001-001-" + String(Date.now()).slice(-7))
    ver("sin deposito no deja recibir", aviso); ver("se puede recibir por caja", (await fm.locator("tbody").innerText()).includes(`Caja (x${Number(a.unidades_por_caja)}`)); await foto("recepcion")
    const [rr] = await Promise.all([p.waitForResponse(r => r.request().method() === "POST" && /purchase-receipts$/.test(r.url())), p.getByRole("button", { name: /Confirmar Recepción/ }).click()]); const rec = await rr.json(); await foto("recibida")
    const d = await prod(); ver("recepcion registrada", rr.status() === 201, rec.numero); ver("entro al deposito elegido", !!rec.warehouse_id && rec.warehouse_id === santaRosa); ver("el costo cambia al recibir", Number(d.ultimo_costo) > 0, `${a.costo_promedio} -> ${d.costo_promedio}`)
    await p.goto(UI + "/purchases"); await p.getByRole("button", { name: /Recepción en Muelle\s*\d+/ }).click(); const fr = p.locator("tr", { hasText: rec.numero })
    ver("la lista muestra proveedor y orden", new RegExp(prov, "i").test(await fr.innerText()) && (await fr.innerText()).includes(o.numero)); await foto("lista")
    const [rc] = await Promise.all([p.waitForResponse(r => /cancel$/.test(r.url())), fr.getByRole("button", { name: "Anular" }).click()]); await p.waitForTimeout(1500); await foto("anulada")
    const z = await prod(); ver("anulada, costos como antes", rc.status() === 200 && z.costo_promedio === a.costo_promedio && z.ultimo_costo === a.ultimo_costo, `${z.costo_promedio} ${z.ultimo_costo}`); ver("ya no se ofrece anular", !(await fr.getByRole("button", { name: "Anular" }).count()))
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
