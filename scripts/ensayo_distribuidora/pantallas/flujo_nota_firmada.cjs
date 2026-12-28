// En una caja real con una factura a credito, descuenta de ella una nota de otra factura del cliente (05-03).
//   antes: ENSAYO_PREPARAR=273892 ENSAYO_NOTAS=... ENSAYO_PLAN=... ENSAYO_DB=pantallas dia_real.py cajas ...
//   PW=.../playwright-core node flujo_nota_firmada.cjs SALIDA SESION FECHA CLIENTE FACTURA_VIEJA MONTO
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, sesion, fecha, cliente, vieja, monto] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true }); const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { if (a !== e) mal++; console.log(a === e ? "IGUAL " : "DIFER ", q, a, "esperado", e) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/returns|route-sessions/.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().slice(-80), (await r.text().catch(() => "")).slice(0, 250)) })
  try {
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha)
    await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), sesion); await p.locator("select[name=caja]").selectOption(sesion)
    const v = p.locator("div.fixed.inset-0").last(), dato = async d => num(await p.locator(`[data-dato=${d}]`).innerText())
    await p.locator("tr[data-factura]").first().waitFor(); const antes = await dato("debe")
    const cargar = async m => {
      await p.getByRole("button", { name: /^\s*Nota de crédito$/ }).click(); await v.locator("input").first().fill(cliente); await v.locator("button, li, [role=option], .cursor-pointer").filter({ hasText: cliente }).first().click()
      await v.locator("input[name=filtro-factura]").fill(vieja); await v.locator("tr[data-vieja]").first().getByRole("button", { name: "Elegir" }).click()
      await v.locator("input[name=solo-descuento]").check(); await v.locator("select[name=motivo-dev]").selectOption("promocion_2x1"); await v.locator("input[name=monto-descuento]").fill(String(m))
      await v.locator("select[name=aplicar-a]").selectOption({ index: 1 }); await p.screenshot({ path: `${out}/nota.png` }); await v.getByRole("button", { name: "Registrar devolución" }).click()
    }
    await cargar(monto); await p.getByText(/descontado de otras notas/).waitFor()
    igual("descontado", num(await p.getByText(/descontado de otras notas/).innerText()), Number(monto)); igual("el efectivo a entregar no cambia", await dato("debe"), antes)
    await p.waitForTimeout(400); await p.screenshot({ path: `${out}/caja.png`, fullPage: true })
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log(mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
