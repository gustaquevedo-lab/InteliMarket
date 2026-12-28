// En la caja, carga notas de credito de facturas de OTRA carga: una con mercaderia y una de descuento (09-06, 04-08).
//   bash levantar.sh; UI en 5199;  PW=.../playwright-core node flujo_nota.cjs SALIDA CLIENTE FACTURA_CON_MERCADERIA FACTURA_DESCUENTO
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, cliente, f1, f2] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, ""))
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const igual = (q, a, e) => { if (a !== e) mal++; console.log(a === e ? "IGUAL " : "DIFER ", q, a, "esperado", e) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(12000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
  const yo = JSON.parse(Buffer.from(t.access_token.split(".")[1], "base64url")), fecha = new Date().toLocaleDateString("en-CA", { timeZone: "America/Asuncion" })
  const s = await (await fetch(`${UI}/api/v1/distribuidora/route-sessions`, { method: "POST", headers: H, body: JSON.stringify({ company_id: "00000000-0000-0000-0000-000000000010", cobrador_id: yo.sub, fecha, created_by: yo.sub }) })).json()
  if (!s.id && process.env.CAJA) s.id = process.env.CAJA   // quedo abierta de una vuelta anterior
  if (!s.id) throw new Error("no abrio la caja: " + JSON.stringify(s).slice(0, 200))

  try {
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha)
    await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), s.id); await p.locator("select[name=caja]").selectOption(s.id)
    const v = p.locator("div.fixed.inset-0").last(), dato = async d => num(await p.locator(`[data-dato=${d}]`).innerText())
    const abrir = async f => {
      await p.getByRole("button", { name: /^\s*Nota de crédito$/ }).click(); await v.locator("input").first().fill(cliente); await v.locator("button, li, [role=option], .cursor-pointer").filter({ hasText: cliente }).first().click()
      await v.locator("input[name=filtro-factura]").fill(f); await v.locator(`tr[data-vieja="${f}"]`).waitFor(); await p.screenshot({ path: `${out}/lista.png` }); await v.locator(`tr[data-vieja="${f}"]`).getByRole("button", { name: "Elegir" }).click(); await v.locator("table tbody tr").first().waitFor()
    }
    const antes = await dato("debe"), habia = await p.locator("tr[data-nota]").count(); await abrir(f1); await v.locator("input[name^=dev-]").first().fill("1"); igual("sin motivo no deja registrar", await v.getByRole("button", { name: "Registrar devolución" }).isDisabled(), true); await v.locator("select[name=motivo-dev]").selectOption("averiados"); await p.screenshot({ path: `${out}/nota.png` })
    const m1 = num(await v.locator("span.font-bold").filter({ hasText: /^Devuelve/ }).innerText()); await v.getByRole("button", { name: "Registrar devolución" }).click(); await p.waitForFunction(n => document.querySelectorAll("tr[data-nota]").length === n, habia + 1)
    igual("baja lo que hay que entregar", await dato("debe"), antes - m1)
    await abrir(f2); await v.locator("input[name=solo-descuento]").check(); igual("ofrece solo motivos de descuento", (await v.locator("select[name=motivo-dev] option").allInnerTexts()).includes("Averiados"), false); await v.locator("select[name=motivo-dev]").selectOption("promocion_2x1"); await v.locator("input[name=monto-descuento]").fill("21780"); await p.screenshot({ path: `${out}/descuento.png` })
    await v.getByRole("button", { name: "Registrar devolución" }).click(); await p.waitForFunction(n => document.querySelectorAll("tr[data-nota]").length === n, habia + 2)
    igual("con el descuento", await dato("debe"), antes - m1 - 21780); await p.waitForTimeout(500); await p.screenshot({ path: `${out}/caja.png`, fullPage: true })
  } catch (e) { mal++; console.log("ERROR", String(e).slice(0, 400)); await p.screenshot({ path: `${out}/error.png` }) }
  console.log("sesion", s.id, mal ? "CON FALLAS" : "TODO BIEN"); await b.close()
})()
