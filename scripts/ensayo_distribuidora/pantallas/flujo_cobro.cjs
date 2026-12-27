// Abre una caja sin carga, cobra en efectivo y con cheque por la pantalla, rinde y otro usuario autoriza.   node flujo_cobro.cjs SALIDA codigo_cliente
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", cli] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let n = 0, paso = "", mal = 0
  const abrir = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000); p.on("dialog", d => d.accept()); p.on("pageerror", e => { mal++; console.log("  ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) { mal++; console.log("  HTTP", rol, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) } }); return p
  }
  const p = await abrir("admin"), foto = async (x, q = p) => { paso = x; await q.waitForTimeout(500); await q.screenshot({ path: `${out}/${++n}_${x}.png`, fullPage: true }); console.log("ok", x) }
  const v = () => p.locator("div.fixed.inset-0").last(), cerrada = () => p.waitForFunction(() => !document.querySelector("div.fixed.inset-0.z-\\[9999\\]"))
  const cobro = async (monto, ch) => {
    await p.getByRole("button", { name: /^\s*Cobro$/ }).click(); await v().locator("input").first().fill(cli); await v().getByText(`Cód. ${cli}`, { exact: true }).click(); await v().locator("input[name^=cobra-]").first().fill(String(monto))
    if (ch) { await v().getByLabel("Cheque").check(); await v().locator("input[name=ch-numero]").fill("777"); await v().locator("input[name=ch-banco]").fill("GNB") }
    await foto(ch ? "cobro_cheque" : "cobro"); await v().getByRole("button", { name: "Registrar cobro" }).click(); await cerrada()
  }
  try {
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").waitFor(); const fecha = await p.locator("input[name=fecha]").inputValue()
    await p.getByRole("button", { name: "Abrir caja" }).click(); const s = v().locator("select[name=cobrador]"); await p.waitForFunction(() => document.querySelector("select[name=cobrador]")?.options.length > 3)
    await s.selectOption({ index: Number(process.env.QUIEN || 3) }); await v().getByRole("button", { name: "Abrir caja" }).click(); await cerrada(); await p.getByText("Cuenta de la caja").waitFor(); await foto("caja_abierta")
    await cobro(40000); await cobro(30000, true); await p.locator("td").filter({ hasText: /^cheque$/i }).waitFor()
    await p.locator("input[name=efectivo]").fill("39000"); await p.waitForTimeout(600)
    for (const [d, l] of [["debe", 70000], ["diferencia", 1000]]) { const a = num(await p.locator(`[data-dato=${d}]`).innerText()); if (a !== l) mal++; console.log(a === l ? "IGUAL" : "DIFER", d, a, "esperado", l) }
    await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor(); await foto("enviada")
    const q = await abrir("gerente_comercial"); await q.goto(UI + "/distribuidora/liquidaciones"); await q.locator("input[type=date]").first().fill(fecha); await q.getByRole("button", { name: "Revisar" }).first().click(); await foto("revision", q)
    await q.getByRole("button", { name: "Autorizar" }).last().click(); await q.locator("textarea").waitFor({ state: "detached" }); await foto("autorizada", q)
  } catch (e) { mal++; console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png`, fullPage: true }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
