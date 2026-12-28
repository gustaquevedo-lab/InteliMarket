// Base mensual de comisión: pantalla, detalle del crédito vencido y descargas (10-18 a 10-20)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2], UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0; const bien = (q, ok) => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000); p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  await p.goto(UI + (process.env.RUTA || "/commissions")); await p.locator("input[type=month]").fill("2026-11")
  bien("no ofrece el cálculo por ticket ni crear reglas", (await p.getByText("Reglas de Comisión").count()) === 0)
  await p.getByRole("button", { name: "Calcular base" }).click(); await p.locator("tbody tr").first().waitFor()
  const filas = await p.locator("tbody tr").count(); bien(`vendedores: ${filas}`, filas >= 22); await p.locator("tbody details").first().click(); bien("muestra las facturas vencidas", /vence/.test(await p.locator("tbody details").first().innerText()))
  const suma = async (boton, col) => { const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: boton }).click()]); const a = `${out}/${d.suggestedFilename()}`; await d.saveAs(a)
    const L = fs.readFileSync(a, "utf8").replace(/^\uFEFF/, "").trim().split(/\r?\n/), i = L[0].split(",").indexOf(col); return L.slice(1).reduce((s, l) => { const c = l.match(/("([^"]|"")*"|[^,]*)(,|$)/g).map(x => x.replace(/,$/, "")); return s + Number(c[i]) }, 0) }
  const base = await suma("Descargar base", "venta_neta_sin_iva_gs"), linea = await suma("Por proveedor y línea", "neto_sin_iva_gs")
  bien(`la suma por línea (${linea}) es la neta de la base (${base})`, Math.abs(base - linea) < 5000)
  await p.screenshot({ path: out + "/comision.png" }); await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
