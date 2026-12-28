// Extracto por funcionario y mes, situación del mes y sus impresos (10-23). Cifras de noviembre de 2026 de Columbia
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [, , out, COD, DEB, CRE] = process.argv, UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0; const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => {} }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await p.goto(UI + (process.env.RUTA || "/personal")); await p.getByRole("button", { name: "Extracto", exact: true }).first().click()
  await p.getByLabel("Solo pendientes").uncheck(); await p.waitForFunction(c => [...document.querySelectorAll("select[name=funcionario-extracto] option")].some(o => o.value === c), COD)
  await p.locator("select[name=funcionario-extracto]").selectOption(COD); await p.locator("input[name=mes-extracto]").fill("2026-11"); await p.waitForTimeout(1500)
  const x = (await p.locator("main").innerText()); bien(`extracto ${COD} noviembre: ${DEB} y ${CRE}`, x.includes(DEB) && x.includes(CRE))
  const impr = async (n) => { const [w] = await Promise.all([ctx.waitForEvent("page"), p.getByRole("button", { name: "Imprimir", exact: true }).click()]); await w.waitForTimeout(500); await w.screenshot({ path: `${out}/${n}.png`, fullPage: true }); return w.locator("body").innerText() }
  const e = await impr("extracto"); bien("impreso del extracto con los totales", e.includes(DEB) && e.includes(CRE) && /Recibí conforme/.test(e))
  await p.getByRole("button", { name: "Resumen del período" }).click(); await p.locator("input[type=month]").first().fill("2026-11"); await p.getByText("96 funcionarios").waitFor()
  const r = await impr("resumen"); bien("impreso de la situación del mes con 96 funcionarios y neto 3.044.000", /96 funcionarios/.test(r) && r.includes("3.044.000"))
  await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
