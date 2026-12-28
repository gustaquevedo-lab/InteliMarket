// Cheque a plazo de un cliente pasado de su limite: la caja lo rechaza, Creditos lo autoriza viendo la ficha, la caja lo toma, se anula, y el diario baja a Excel.
//   node flujo_autorizacion.cjs SALIDA codigo_cliente
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", cli] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let n = 0, paso = "", mal = 0, esperado = false
  const abrir = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${encodeURIComponent(rol)}`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block", acceptDownloads: true })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("dialog", d => d.accept(d.type() === "prompt" ? "Se cargó mal" : undefined)); p.on("pageerror", e => { mal++; console.log("  ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url()) && !(esperado && r.status() === 400)) { mal++; console.log("  HTTP", rol, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) } }); return p
  }
  const p = await abrir("admin"), foto = async (x, q = p) => { paso = x; await q.waitForTimeout(500); await q.screenshot({ path: `${out}/${++n}_${x}.png`, fullPage: true }); console.log("ok", x) }
  const v = (q = p) => q.locator("div.fixed.inset-0").last(), cerrada = () => p.waitForFunction(() => !document.querySelector("div.fixed.inset-0.z-\\[9999\\]"))
  const elegir = async (q, caja) => { await caja.locator("input").first().fill(cli); await caja.getByText(`Cód. ${cli}`, { exact: true }).click() }
  try {
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").waitFor()
    await p.getByRole("button", { name: "Abrir caja" }).click(); const s = v().locator("select[name=cobrador]"); await p.waitForFunction(() => document.querySelector("select[name=cobrador]")?.options.length > 3)
    await s.selectOption({ index: Number(process.env.QUIEN || 5) }); await v().getByRole("button", { name: "Abrir caja" }).click(); await cerrada(); await p.getByText("Cuenta de la caja").waitFor()
    await p.getByRole("button", { name: /^\s*Cobro$/ }).click(); await elegir(p, v()); await v().locator("input[name^=cobra-]").first().fill("50000")
    await v().getByLabel("Cheque").check(); await v().locator("input[name=ch-numero]").fill("888001"); await v().locator("input[name=ch-banco]").fill("GNB"); await v().locator("input[name=ch-vence]").fill("2027-02-15")
    esperado = true; await v().getByRole("button", { name: "Registrar cobro" }).click(); await p.getByText(/no está autorizado/).first().waitFor(); await foto("rechazado"); esperado = false
    const q = await abrir("rbac:Créditos"); await q.goto(UI + "/credit-accounts"); await q.getByRole("button", { name: /Aprobaciones/ }).first().click()
    const f = q.locator("form").filter({ hasText: "Autorizar" }).first(); await elegir(q, f); await q.locator("[data-ficha]").getByText("Compras por trimestre").waitFor(); await q.locator("[data-ficha]").screenshot({ path: `${out}/ficha_cliente.png` }); await foto("ficha", q)
    await f.getByLabel("Número").fill("888001"); await f.getByLabel("Monto (Gs)").fill("50000"); await f.getByRole("button", { name: "Autorizar" }).click(); await q.locator("td", { hasText: "888001" }).first().waitFor(); await foto("autorizado", q)
    await v().getByRole("button", { name: "Registrar cobro" }).click(); await cerrada(); const a = p.getByRole("button", { name: "Anular", exact: true }); await a.waitFor(); await foto("cobrado")
    await a.click(); await p.getByText("Sin cobros de facturas anteriores.").waitFor(); await foto("anulado")
    await q.reload(); await q.getByRole("button", { name: /Aprobaciones/ }).first().click(); await q.locator("td", { hasText: "888001" }).first().waitFor(); console.log("ok la autorizacion volvio a la lista")
    await p.goto(UI + "/integrated-finance"); await p.getByText("Libro Diario & Cierre").click(); await p.locator("input[name=diario-desde]").fill("2026-12-23"); await p.locator("input[name=diario-hasta]").fill("2026-12-23")
    const [d] = await Promise.all([p.waitForEvent("download"), p.locator("button[name=exportar-diario]").click()]); await d.saveAs(`${out}/${d.suggestedFilename()}`); console.log("ok excel", d.suggestedFilename(), fs.statSync(`${out}/${d.suggestedFilename()}`).size, "bytes"); await foto("diario")
  } catch (e) { mal++; console.log("FALLO despues de", paso, String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png`, fullPage: true }); for (const c of b.contexts().slice(1)) await c.pages()[0].screenshot({ path: `${out}/fallo_creditos.png`, fullPage: true }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
