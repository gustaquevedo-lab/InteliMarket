// Carga con clics una factura de proveedor sobre la copia: dos lineas (mercaderia por caja y un gasto), y verifica que registre.
//   PW=.../playwright-core node flujo_compra.cjs SALIDA "proveedor" codigo gasto
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", prov = "Fortin", cod = "1445", gasto = "FLETE"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); let n = 0, paso = ""
  p.on("response", async r => { if (r.url().includes("/api/v1") && (r.status() >= 400 && !/monitor|heartbeat/.test(r.url()) || /direct-invoice/.test(r.url()))) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 120), (await r.text().catch(() => "")).slice(0, 300)) })
  const foto = async x => { paso = x; await p.waitForTimeout(700); await p.screenshot({ path: `${out}/${++n}_${x}.png` }); console.log("ok", x) }
  try {
    await p.goto(UI + "/purchases"); await p.getByRole("button", { name: /Factura directa/ }).click(); await foto("vacia")
    const f = p.locator("form.modal-content"), sel = f.locator("select")
    await p.waitForFunction(() => document.querySelectorAll("form.modal-content select")[0]?.options.length > 50)
    const elegir = async (i, re) => { const v = await sel.nth(i).evaluate((s, r) => [...s.options].find(o => o.value && new RegExp(r, "i").test(o.text))?.value, re); if (!v) throw Error("sin opcion " + re); await sel.nth(i).selectOption(v) }
    await elegir(0, prov); await elegir(1, "."); await p.waitForFunction(() => [...document.querySelectorAll("form.modal-content select")].some(s => /vence/.test(s.innerText)))
    const it = await sel.evaluateAll(l => l.findIndex(s => /vence/.test(s.innerText))); await elegir(it, "vence")
    await f.getByLabel("Número de factura").fill("001-001-" + String(Date.now()).slice(-7))
    for (const q of [cod, gasto]) { await f.getByPlaceholder(/Buscar producto/).fill(q); await f.getByRole("button", { name: new RegExp(q === gasto ? "\\(gasto\\)" : `^${cod} `) }).first().click() }
    const c = (k, i) => f.getByLabel(k, { exact: true }).nth(i)
    await c("cantidad", 0).fill("50"); await c("precio", 0).fill("45000"); await c("total", 0).fill("2092500"); await c("precio", 1).fill("11000"); await f.locator("tbody select").nth(1).selectOption("10")
    await f.getByLabel(/Total gravado 10/).fill("2103500"); await foto("cargada")
    if (await f.getByLabel("Confirmar timbrado vencido").count()) await f.getByLabel("Confirmar timbrado vencido").check()
    await f.getByRole("button", { name: "Registrar", exact: true }).click(); await p.waitForTimeout(2500); await foto("registrada")
    const pr = p.getByRole("dialog", { name: "Precios de lo que entró" }); await pr.locator(`tr[data-sku="${cod}"]`).waitFor(); console.log("precios de lo que entro:", (await pr.locator(`tr[data-sku="${cod}"]`).innerText()).replace(/\s+/g, " "), "| costo y margen P1", await pr.locator("[data-margen=pl1]").first().innerText()); await foto("precios")
  } catch (e) { console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close()
})()
