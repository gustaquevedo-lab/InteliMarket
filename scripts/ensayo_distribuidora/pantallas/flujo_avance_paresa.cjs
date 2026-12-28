// Avance PARESA: se llega por el menu, la tabla por linea y la de por dia suman lo mismo, y por vendedor no hay compras ni stock (08-24).
//   PW=.../playwright-core node flujo_avance_paresa.cjs SALIDA MES(2026-11) VENTA_NETA_DEL_MES META VENDEDOR NETO_DEL_VENDEDOR
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, mes, neto, meta, vend, netoVend] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
const n = s => Number(s.replace(/\./g, "").replace(",", "."))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = typeof e === "number" ? Math.abs(a - e) < 0.3 : a === e; if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, ok ? a : `${a} / ${e}`) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=gerente_comercial`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block", acceptDownloads: true })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", r => { if (/paresa/.test(r.url()) && r.status() >= 400) { mal++; console.log("HTTP", r.status(), r.url().slice(0, 120)) } })
  await p.goto(UI + "/sales-targets"); await p.getByText("Avance PARESA", { exact: true }).first().click(); await p.waitForURL(/paresa\/avance/)
  const lineas = p.locator("table[data-tabla=lineas] tbody tr"), dias = p.locator("table[data-tabla=dias] tbody tr")
  const elegir = async f => { const r = p.waitForResponse(x => /paresa\/avance/.test(x.url())); await f(); await r; await lineas.first().waitFor(); await p.waitForTimeout(400) }
  await lineas.first().waitFor(); await elegir(() => p.getByLabel("Mes", { exact: true }).fill(mes))
  const col = (f, i) => f.locator(`td:nth-child(${i})`).allInnerTexts().then(l => l.map(n))
  const suma = l => l.reduce((a, x) => a + x, 0)
  const L = await col(lineas, 5), T = L.pop(); igual("venta neta del mes", T, Number(neto)); igual("las lineas suman el total", suma(L), T); igual("los dias suman el total", suma(await col(dias, 5)), T)
  igual("meta del mes", n(await lineas.last().locator("td:nth-child(2)").innerText()), Number(meta))
  await p.screenshot({ path: out + "/1_empresa.png", fullPage: true })
  const d = p.waitForEvent("download"); await p.getByRole("button", { name: "Excel" }).click(); const csv = fs.readFileSync(await (await d).path(), "utf8"); igual("el archivo trae todas las filas", csv.split("\r\n").length, 1 + L.length + 1 + 2 + await dias.count())
  await elegir(() => p.getByLabel("Vendedor").selectOption(vend)); igual("venta neta del vendedor", n(await lineas.last().locator("td:nth-child(5)").innerText()), Number(netoVend))
  igual("sin compras ni stock por vendedor", await p.locator("th", { hasText: /Compras|Stock/ }).count(), 0); await p.screenshot({ path: out + "/2_vendedor.png" })
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
