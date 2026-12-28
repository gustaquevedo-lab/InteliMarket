// Rinde con clics las actividades de un proveedor sobre la copia: previa, Excel para revisar, cierre y Excel final.
//   PW=.../playwright-core node flujo_rendicion.cjs SALIDA "proveedor" ciclo   (MONTO=... escribe otro importe en la primera cuenta)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo", prov = "TROVATO", ciclo = "202611"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${process.env.ROL || "admin"}`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block", acceptDownloads: true })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("dialog", d => { console.log("  pregunta:", d.message().replace(/\n+/g, " ")); d.accept() }); let n = 0, paso = ""
  p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && (r.status() >= 400 && !/monitor|heartbeat/.test(r.url()) || /rendiciones\/cerrar/.test(r.url()))) console.log("  HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 400)) })
  const foto = async x => { paso = x; await p.waitForTimeout(900); await p.screenshot({ path: `${out}/${++n}_${x}.png` }); console.log("ok", x) }
  const bajar = async (re, f) => { const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: re }).first().click()]); await d.saveAs(`${out}/${f}`); console.log("ok", f, fs.statSync(`${out}/${f}`).size, d.suggestedFilename()) }
  try {
    await p.goto(UI + "/actividades"); await p.waitForTimeout(3000); await foto("actividades"); await p.locator("main").getByRole("button", { name: /Rendici.*Liquida|Liquidaci|Rendici/ }).first().click()
    const s = p.locator("select").filter({ hasText: "Seleccione un Proveedor" }); await p.waitForFunction(() => [...document.querySelectorAll("select")].some(s => /Seleccione un Proveedor/.test(s.innerText) && s.options.length > 5))
    const v = await s.evaluate((s, r) => [...s.options].find(o => new RegExp(r, "i").test(o.text))?.value, prov); if (!v) throw Error("sin proveedor " + prov); await s.selectOption(v)
    await p.getByPlaceholder(/AAAAMM/).last().fill(ciclo); await p.getByRole("button", { name: /Calcular Previa/ }).click(); await p.waitForTimeout(2500); await foto("previa")
    await bajar(/para revisar/, "previa.xlsx")
    const notas = p.getByLabel(/^Reclamar nota/); console.log("notas propuestas", await notas.count(), "marcadas", await p.locator('input[aria-label^="Reclamar nota"]:checked').count())
    if (await notas.count()) { // desmarcar y volver a marcar tiene que dejar el mismo total
      const total = () => p.getByText(/^Total a recuperar:/).innerText(), a = await total(), n0 = p.locator('input[aria-label^="Reclamar nota"]:checked').first()
      const l = await n0.getAttribute("aria-label"); await p.getByLabel(l, { exact: true }).uncheck(); const m = await total(); await p.getByLabel(l, { exact: true }).check(); const z = await total()
      console.log(a !== m && a === z ? "BIEN" : "MAL", "marcar y desmarcar", a, "|", m)
    }
    if (process.env.MONTO) { await p.getByLabel(/A recuperar en la cuenta/).first().fill(process.env.MONTO); await foto("monto") }
    if (process.env.INCENTIVO) { // el premio por objetivos suma al total y va en el mismo asiento
      const total = async () => Number((await p.getByText(/^Total a recuperar:/).innerText()).split(".  ")[0].replace(/Si el.*/, "").replace(/\D/g, "")), i = p.getByLabel("Incentivo por objetivos", { exact: true }), a = await total(), prop = Number((await i.inputValue()).replace(/\D/g, ""))
      await i.fill(process.env.INCENTIVO); const z = await total(); console.log(z - a === Number(process.env.INCENTIVO) - prop ? "BIEN" : "MAL", "incentivo propuesto", prop, "total", a, "->", z); await foto("incentivo")
    }
    await p.getByRole("button", { name: /Cerrar Rendición Formal/ }).click()
    await p.waitForTimeout(3000); await foto("cerrada"); await bajar(/Descargar Informe Excel/, "cerrada.xlsx")
    const h = p.locator("tr").filter({ hasText: ciclo }).filter({ hasText: new RegExp(prov, "i") }).last(); await h.scrollIntoViewIfNeeded(); console.log("historial", (await h.innerText()).replace(/\s+/g, " ")); console.log(await h.getByRole("button", { name: "Cobrar" }).count() ? "MAL: ofrece cobrar a mano" : "BIEN: se cobra solo"); await foto("historial")
  } catch (e) { console.log("FALLO despues de", paso, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close()
})()
