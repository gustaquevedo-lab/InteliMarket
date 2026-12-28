// Imprime todas las facturas de una caja real de Columbia y mira hoja por hoja que no falte ni se repita ninguna (03-11).
//   bash levantar.sh nueva; UI en 5199;  PW=.../playwright-core node flujo_impresion.cjs SALIDA FECHA SESION [COPIAS]
// Al final da una huella de «número:total» para compararla con fac_ventas del legacy: sha256 de las líneas ordenadas, 16 letras
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, fecha, sesion, copias = "2"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199", CIA = "00000000-0000-0000-0000-000000000010"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { const ok = JSON.stringify(a) === JSON.stringify(e); if (!ok) mal++; console.log(ok ? "IGUAL " : "DIFER ", q, JSON.stringify(a), ok ? "" : "esperado " + JSON.stringify(e)) }
  const entrar = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token); window.print = () => { window.top.__impresas = (window.top.__impresas || 0) + 1 } }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    const api = async (m, u, body) => { const r = await fetch(UI + "/api/v1" + u, { method: m, headers: H, body: body && JSON.stringify(body) }); return { s: r.status, j: await r.json().catch(() => null) } }
    return { p, ctx, api, id: JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")).sub }
  }
  const adm = await entrar("admin"), p = adm.p, crypto = require("crypto")
  try {
    const ver = async () => { await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), sesion); await p.locator("select[name=caja]").selectOption(sesion); await p.getByRole("button", { name: "Facturas", exact: true }).click() }
    await ver(); const v = p.locator("div.fixed.inset-0").last(), filas = v.locator("tr[data-factura]"); await filas.first().waitFor()
    const lista = await filas.evaluateAll(l => l.map(f => f.dataset.factura)), n = lista.length
    for (const t of await v.locator("[data-salto]").allInnerTexts()) console.log("       aviso:", t)
    await p.screenshot({ path: `${out}/lista.png` })
    await v.locator("select[name=copias]").selectOption(copias); const t0 = Date.now()
    await v.getByLabel("Elegir todas").check(); await v.getByRole("button", { name: `Imprimir ${n} facturas` }).click()
    const otra = p.getByRole("button", { name: "Imprimir de nuevo" }); if (await otra.waitFor({ timeout: 1000 }).then(() => true, () => false)) { console.log("       ya estaban impresas"); await otra.click() }
    await v.getByText("¿Salieron bien").waitFor({ timeout: 60000 }); console.log("       hojas listas en", ((Date.now() - t0) / 1000).toFixed(1), "s")
    const html = await p.evaluate(() => document.getElementById("factura-print-iframe").contentDocument.documentElement.outerHTML)
    const hojas = await p.evaluate(() => [...document.getElementById("factura-print-iframe").contentDocument.querySelectorAll(".factura-a4-page")].map(h => {
      const t = h.textContent; return { n: (t.match(/Nº (\d{3}-\d{3}-\d{7})/) || [])[1], total: (t.match(/TOTAL A PAGAR EN GUARANÍES:Gs\. ([\d.]+)/) || [])[1], copia: (t.match(/ORIGINAL|DUPLICADO|TRIPLICADO/) || [])[0], cdc: !!h.querySelector("[data-cdc]"), alto: h.scrollHeight - h.clientHeight } }))
    const ult = hojas.filter(h => h.total), orden = [...new Set(hojas.map(h => h.n))]
    igual("facturas impresas, en el orden de la lista", orden, lista); igual("ninguna repetida en la lista", new Set(lista).size, n)
    igual("cada una con sus copias", lista.filter(x => ult.filter(h => h.n === x).map(h => h.copia).join() !== ["ORIGINAL", "DUPLICADO", "TRIPLICADO"].slice(0, +copias).join()), [])
    igual("hojas con contenido cortado", hojas.filter(h => h.alto > 1).map(h => [h.n, h.alto]), []); console.log("       facturas", n, "hojas", hojas.length, "con CDC", ult.filter(h => h.cdc).length)
    const larga = hojas.findIndex((h, i) => i && h.n === hojas[i - 1].n && h.copia === hojas[i - 1].copia)
    const pdf = await adm.ctx.newPage(); await pdf.goto(UI + "/login"); await pdf.setContent(html, { waitUntil: "load" }); await pdf.pdf({ path: `${out}/facturas.pdf`, format: "A4", printBackground: true, preferCSSPageSize: true }); if (larga > 0) for (const k of [larga - 1, larga]) await pdf.locator(".factura-a4-page").nth(k).screenshot({ path: `${out}/larga_${k - larga + 2}.png` }); await pdf.close()
    igual("páginas del papel", (fs.readFileSync(`${out}/facturas.pdf`, "latin1").match(/\/Type \/Page\b(?!s)/g) || []).length, hojas.length)
    await v.getByRole("button", { name: "Sí, marcar" }).click(); await v.getByRole("button", { name: "Imprimir 0 facturas" }).waitFor(); igual("quedan marcadas y sin elegir", await v.getByRole("button", { name: "Imprimir 0 facturas" }).isDisabled(), true)
    await filas.first().locator("input").check(); await v.getByRole("button", { name: "Imprimir 1 factura" }).click(); await p.getByText("Hay facturas ya impresas").waitFor(); await p.screenshot({ path: `${out}/repetida.png` }); igual("avisa antes de repetir", true, true)
    const men = await entrar("vendedor"); igual("un vendedor no puede marcar impresas", (await men.api("POST", "/distribuidora/viajes/facturas/impresion", { sale_ids: [sesion] })).s, 403)
    const unicas = ult.filter(h => h.copia === "ORIGINAL").map(h => `${h.n.replace(/-/g, "")}:${num(h.total)}`).sort()
    console.log("huella", n, unicas.reduce((a, x) => a + Number(x.split(":")[1]), 0), crypto.createHash("sha256").update(unicas.join("\n")).digest("hex").slice(0, 16))
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 500)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
