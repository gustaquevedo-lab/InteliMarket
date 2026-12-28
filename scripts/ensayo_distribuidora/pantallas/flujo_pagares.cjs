// Pagares: desde Cuentas por Cobrar llega a la lista unica, con motivo, saldo y mora; se busca por motivo; no se carga ni se cobra ahi (05-13).
//   PW=.../playwright-core node flujo_pagares.cjs SALIDA CANTIDAD SALDO TEXTO_DE_UN_MOTIVO
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cuantos, saldo, motivo] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { if (a !== e) mal++; console.log(a === e ? "OK   " : "FALLA", q, a === e ? a : `${a} / ${e}`) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=gerente_comercial`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(30000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", r => { if (/\/v1\//.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 100)) })
  await p.goto(UI + "/accounts-receivable"); await p.getByRole("button", { name: "Pagarés", exact: true }).click(); await p.waitForURL(/cheques-recibidos/)
  const filas = p.locator("tbody tr").filter({ hasText: "PAGARE #" }); await filas.first().waitFor(); await p.waitForTimeout(1500)
  const abiertas = filas.filter({ hasText: "CARTERA" }); igual("pagares abiertos", String(await abiertas.count()), cuantos)
  const montos = await abiertas.locator("td:nth-child(5)").evaluateAll(l => l.map(x => Number(x.childNodes[0].textContent.replace(/\D/g, "")))); igual("saldo", String(montos.reduce((a, x) => a + x, 0)), saldo)
  const mora = p.locator(".card").filter({ hasText: "Pagarés en Mora" }); igual("en mora", (await mora.locator("p").innerText()).replace(/\D/g, ""), saldo)
  igual("sin marcas internas a la vista", /LEGACY/.test(await p.locator("main").innerText()), false)
  const caja = await abiertas.first().locator("td:nth-child(5)").boundingBox(); igual("el saldo se ve sin correr la tabla", caja.x + caja.width <= 1440, true)
  igual("cada uno dice cuantos dias lleva vencido", await abiertas.filter({ hasText: /Vencido \(\d+d\)/ }).count(), Number(cuantos))
  igual("no se carga a mano", await p.getByRole("button", { name: /Nuevo Cheque/ }).count(), 0)
  igual("dice donde se cobra", await abiertas.filter({ hasText: "Se cobra en la caja" }).count(), Number(cuantos)); await p.screenshot({ path: out + "/1_pagares.png" })
  await p.getByPlaceholder(/Buscar por N° cheque/).fill(motivo); await p.waitForTimeout(500); igual("se encuentra por motivo", (await filas.count()) > 0 && (await filas.first().innerText()).toLowerCase().includes(motivo.toLowerCase()), true)
  await filas.first().getByTitle("Ver trazabilidad e historial").click(); await p.getByText("Observaciones / Notas:").waitFor(); await p.screenshot({ path: out + "/2_detalle.png" })
  await b.close(); console.log(mal ? "CON FALLAS" : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
