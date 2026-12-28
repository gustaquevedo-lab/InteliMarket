// 05-18 por pantalla: cartera por cobrador, pasar dos documentos a otro, por vendedor y por ruta.   node flujo_cartera.cjs SALIDA   (despues de cartera_cobrador.py)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out = "/tmp/flujo"] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(15000); p.on("pageerror", e => { mal++; console.log("ERROR", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400) { mal++; console.log("HTTP", r.status(), r.url().slice(0, 120)) } })
  const num = async (i) => Number((await p.locator("[data-grupo]").nth(i).locator("td").nth(1).innerText()).trim())
  try {
    await p.goto(UI + "/accounts-receivable"); await p.getByRole("button", { name: "Cartera por cobrador" }).click(); await p.locator("[data-grupo]").first().waitFor()
    const antes = await num(0), cod = await p.locator("[data-grupo]").nth(1).getAttribute("data-grupo")
    await p.locator("[data-grupo] button").first().click(); const c = p.locator('input[aria-label^="Elegir "]'); await c.nth(2).waitFor(); await c.nth(1).check(); await c.nth(2).check()
    const op = p.locator("select[name=destino] option", { hasText: `(${cod})` }); await p.locator("select[name=destino]").selectOption(await op.getAttribute("value"))
    await p.screenshot({ path: `${out}/cobrador.png` }); await p.getByRole("button", { name: "Cambiar cobrador" }).click(); await p.getByText("Cobrador cambiado").waitFor()
    await p.waitForFunction(n => Number(document.querySelector("[data-grupo] td:nth-child(2)").textContent) === n, antes - 2); console.log("ok pasa 2 documentos:", antes, "->", antes - 2)
    const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Excel", exact: true }).click()]); console.log("ok", d.suggestedFilename())
    for (const m of ["vendedor", "ruta"]) { await p.getByRole("button", { name: `Por ${m}` }).click(); await p.locator(`[data-cartera=${m}] [data-grupo]`).first().waitFor(); await p.locator("[data-grupo] button").first().click(); await p.locator('input[aria-label^="Elegir "]').nth(1).waitFor(); await p.screenshot({ path: `${out}/${m}.png` }); console.log("ok por", m) }
  } catch (e) { mal++; console.log("FALLO", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
