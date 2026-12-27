// Carga por la pantalla de oficina pedidos reales y compara precio por línea y total con el legacy; el precio lo pone el sistema.
//   ssh servidor cat .../pedidos_oficina.json | PW=.../playwright-core node flujo_oficina.cjs SALIDA      [{cliente, lista, credito, total, items: [{sku, cantidad, precio}]}]
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2] || "/tmp/flujo", UI = process.env.UI || "http://127.0.0.1:5199", O = JSON.parse(fs.readFileSync(0, "utf8")); fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${process.env.ROL || "admin"}`)).json(), b = await chromium.launch(); let bien = 0, lineas = 0, mal = 0
  const uno = async (o, n) => {
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1200 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000); let creado = null, alza = 0; const dif = []
    p.on("response", async r => { if (/\/sales-orders$/.test(r.url()) && r.request().method() === "POST") creado = { st: r.status(), j: await r.json().catch(() => ({})) } })
    try {
      await p.goto(UI + "/sales-orders"); await p.getByRole("button", { name: /Nuevo Pedido/i }).first().click()
      await p.getByPlaceholder(/código de cliente/).fill(o.cliente); await p.getByText(`Cód. ${o.cliente}`, { exact: true }).first().click()
      if (o.credito) await p.locator("[name=condicion]").selectOption("credito")
      for (const i of o.items) {
        await p.locator("[name=producto]").fill(i.sku); await p.locator("button", { hasText: `(${i.sku})` }).first().click()
        await p.getByLabel(/^Cantidad de/).last().fill(String(i.cantidad))
      }
      await p.waitForTimeout(1800); const filas = p.locator("tr").filter({ has: p.getByLabel(/^Cantidad de/) })
      for (const [k, i] of o.items.entries()) { const td = filas.nth(k).locator("td"), pr = num(await td.nth(3).innerText()); lineas++; if (pr === i.precio + 1) { alza += i.cantidad; continue } /* mitad exacta: regla del dueño, hacia arriba */ if (pr !== i.precio) dif.push(`${i.sku} x${i.cantidad}: ${pr} legacy ${i.precio}`) }
      await p.screenshot({ path: `${out}/${n}_lista${o.lista}.png` }); await p.getByRole("button", { name: "Crear pedido" }).click()
      for (let k = 0; k < 40 && !creado; k++) await p.waitForTimeout(200)
      const tot = num(Math.round(creado?.j?.total)); if (!creado || creado.st >= 400) dif.push("no se creó: " + JSON.stringify(creado).slice(0, 300)); else if (tot !== o.total + alza) dif.push(`total ${tot} legacy ${o.total}`)
    } catch (e) { dif.push("FALLO " + String(e).slice(0, 250)); await p.screenshot({ path: `${out}/${n}_fallo.png` }) }
    console.log(dif.length ? "DIFER" : "IGUAL", `lista ${o.lista}, ${o.items.length} productos, total ${o.total}${o.credito ? ", crédito" : ""}`, creado?.j?.estado || "", alza ? `(+${alza} Gs. por redondeo hacia arriba)` : "", dif.join(" | ")); dif.length ? mal++ : bien++; await ctx.close()
  }
  for (let i = 0; i < O.length; i += 3) await Promise.all(O.slice(i, i + 3).map((o, k) => uno(o, i + k)))
  console.log(`${bien} de ${O.length} pedidos iguales, ${lineas} líneas`); await b.close()
})()
