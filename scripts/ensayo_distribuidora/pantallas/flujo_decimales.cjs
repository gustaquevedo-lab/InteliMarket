// 03-21: 2,5 en el pedido de oficina y en el traslado entre depositos.   PW=.../playwright-core node flujo_decimales.cjs SALIDA
const { chromium } = require(process.env.PW), fs = require("fs"), W = "http://127.0.0.1:5199", out = process.argv[2]; fs.mkdirSync(out, { recursive: true })
let mal = 0; const ver = (q, ok, d = "") => { mal += !ok; console.log(ok ? "BIEN " : "MAL  ", q, String(d).slice(0, 220)) }
;(async () => {
  const t = await (await fetch(`${W}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch(), ctx = await b.newContext({ viewport: { width: 1440, height: 950 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000)
  const post = re => p.waitForResponse(r => re.test(r.url()) && r.request().method() === "POST")
  try {
    await p.goto(W + "/sales-orders"); await p.getByRole("button", { name: /Nuevo Pedido/i }).first().click()
    await p.getByPlaceholder(/código de cliente/).fill("1056"); await p.getByText("Cód. 1056", { exact: true }).first().click()
    await p.locator("[name=producto]").fill("101"); await p.locator("button", { hasText: "(101)" }).first().click()
    const q = p.getByLabel(/^Cantidad de/).first(); await q.click(); await q.press("ControlOrMeta+a"); await q.pressSequentially("0.75", { delay: 80 }); ver("se puede escribir 0.75 tecla por tecla", await q.inputValue() === "0.75", await q.inputValue())
    await q.fill(""); await q.blur(); ver("vacio vuelve al ultimo valor", await q.inputValue() === "0.75", await q.inputValue())
    await q.click(); await q.press("ControlOrMeta+a"); await q.pressSequentially("2.5", { delay: 80 }); await p.waitForTimeout(1500); await p.screenshot({ path: `${out}/pedido.png` })
    let r = post(/sales-orders$/); await p.getByRole("button", { name: "Crear pedido" }).click(); r = await r; let d = await r.json(), c = r.request().postDataJSON()
    ver("el pedido sale con 2,5 y total entero", r.status() === 201 && c.items[0].cantidad === 2.5 && Number.isInteger(+d.total), `${r.status()} ${c.items[0].cantidad} ${d.total}`)
    await p.goto(W + "/transferencias"); await p.getByRole("button", { name: "Nuevo Traslado" }).click()
    const s = p.locator("select"), n = await s.count(); await s.nth(n - 2).selectOption({ label: "Central" }); await s.nth(n - 1).selectOption({ index: 1 }); if (await s.nth(n - 1).inputValue() === await s.nth(n - 2).inputValue()) await s.nth(n - 1).selectOption({ index: 2 })
    await p.getByPlaceholder("Buscar producto...").fill("101"); await p.locator("button", { hasText: /^101 — / }).first().click()
    const z = p.getByLabel(/^Cantidad de/).first(); await z.click(); await z.press("ControlOrMeta+a"); await z.pressSequentially("1.25", { delay: 80 }); await p.screenshot({ path: `${out}/traslado.png` })
    r = post(/inventory\/transfers$/); await p.getByRole("button", { name: /^(Crear|Guardar|Confirmar)/ }).last().click(); r = await r; c = r.request().postDataJSON()
    ver("el traslado sale con 1,25", r.status() === 201 && +c.items[0].cantidad === 1.25, `${r.status()} ${JSON.stringify(c.items)}`)
    await p.waitForTimeout(1500); await p.screenshot({ path: `${out}/traslados.png` })
  } catch (e) { ver("FALLO", false, e); await p.screenshot({ path: `${out}/fallo.png` }) }
  await b.close(); console.log(mal ? `${mal} MAL` : "TODO BIEN")
})()
