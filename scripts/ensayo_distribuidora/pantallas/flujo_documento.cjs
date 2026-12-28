// 04-08 por pantalla: cobra en una caja sin carga un cheque a plazo, uno devuelto (en parte) y un pagaré; al autorizar quedan cobrados.
//   PW=.../playwright-core node flujo_documento.cjs SALIDA AAAA-MM-DD      (solo contra la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, fecha] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true }); let mal = 0
const num = s => Number(String(s).replace(/[^\d-]/g, "")), ver = (que, ok, det = "") => { console.log(ok ? "BIEN " : "MAL  ", que, det); if (!ok) mal++ }
;(async () => {
  const b = await chromium.launch(); let p
  const abrir = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json(), ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const q = await ctx.newPage(); q.setDefaultTimeout(12000); q.on("dialog", d => d.accept()); q.token = t.access_token
    q.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", rol, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) }); return q
  }
  const caja = await abrir("admin"), sup = await abrir("gerente_comercial"); p = caja
  const pedir = async ruta => (await fetch(UI + "/api/v1" + ruta, { headers: { Authorization: "Bearer " + caja.token } })).json()
  const buscar = (tipo, q) => pedir(`/distribuidora/documentos-por-cobrar?tipo=${tipo}&search=${encodeURIComponent(q)}`)
  const conciliacion = async () => (await pedir("/integrated-finance/accounting/reconciliation?fecha_corte=2099-01-01")).items
  try {
    const antes = await conciliacion(), casos = []
    for (const [tipo, parte] of [["cobro_cheque_plazo", 1], ["cobro_cheque_devuelto", 2], ["cobro_pagare", 1]]) { const d = (await buscar(tipo, ""))[0]; casos.push({ tipo, d, cobra: Math.floor(d.saldo / parte) }) }
    await p.goto(UI + "/distribuidora/rendiciones"); await p.locator("input[name=fecha]").fill(fecha); await p.getByRole("button", { name: /Abrir caja/ }).first().click()
    const m = () => p.locator("div.fixed.inset-0").last(); await p.waitForFunction(() => document.querySelector("select[name=cobrador]")?.options.length > 1); await m().locator("select[name=cobrador]").selectOption({ index: 1 }); await m().getByRole("button", { name: "Abrir caja" }).click(); await p.waitForTimeout(2000)
    for (const c of casos) {
      await p.getByRole("button", { name: /^\s*Movimiento$/ }).click(); await m().locator("select[name=tipo]").selectOption(c.tipo); await m().locator("input[name=documento]").fill(c.d.numero)
      await m().locator("button").filter({ hasText: c.d.cliente }).first().click(); const puesto = num(await m().locator("input[name=monto]").inputValue())
      ver(`${c.tipo}: trae el saldo`, puesto === c.d.saldo, `${puesto}`); await m().locator("input[name=monto]").fill(String(c.d.saldo + 1)); ver("no deja pasar el saldo", await m().getByRole("button", { name: "Agregar" }).isDisabled())
      await m().locator("input[name=monto]").fill(String(c.cobra)); if (c === casos[0]) await p.screenshot({ path: `${out}/documento.png` }); await m().getByRole("button", { name: "Agregar" }).click(); await p.waitForTimeout(600)
    }
    // 09-20: un cheque devuelto recibido en la caja queda en la cartera de su cliente
    await p.getByRole("button", { name: /^\s*Movimiento$/ }).click(); await m().locator("select[name=tipo]").selectOption("cheque_devuelto")
    await m().locator("input[name=monto]").fill("300000"); await m().locator("input[name=concepto]").fill("Sin fondos"); await m().locator("input[name=numero]").fill("ENSAYO-1125")
    ver("cheque devuelto sin cliente no se agrega", await m().getByRole("button", { name: "Agregar" }).isDisabled())
    await m().locator("input").first().fill(casos[0].d.cliente.slice(0, 18)); await p.waitForTimeout(1500); await m().getByText(casos[0].d.cliente.slice(0, 18), { exact: false }).last().click(); await p.screenshot({ path: `${out}/devuelto.png` })
    await m().getByRole("button", { name: "Agregar" }).click(); await p.waitForTimeout(500)
    const total = casos.reduce((a, c) => a + c.cobra, 0) - 300000; ver("tiene que entregar lo cobrado", num(await p.locator("[data-dato=debe]").innerText()) === total, `${total}`)
    await p.locator("input[name=efectivo]").fill(String(total)); await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor(); await p.screenshot({ path: `${out}/enviada.png` })
    ver("enviada, todavía pendiente", (await buscar(casos[0].tipo, casos[0].d.numero)).some(x => x.id === casos[0].d.id))
    await sup.goto(UI + "/distribuidora/liquidaciones"); await sup.locator("input[type=date]").first().fill(fecha); await sup.getByRole("button", { name: "Revisar" }).first().click(); await sup.getByRole("button", { name: "Autorizar" }).last().click(); await sup.locator("textarea").waitFor({ state: "detached" })
    for (const c of casos) { const q = (await buscar(c.tipo, c.d.numero)).find(x => x.id === c.d.id); ver(`${c.tipo}: autorizada`, c.cobra === c.d.saldo ? !q : q?.saldo === c.d.saldo - c.cobra, q ? `queda ${q.saldo}` : "cobrado") }
    ver("el cheque devuelto queda en cartera", (await buscar("cobro_cheque_devuelto", "ENSAYO-1125")).some(x => x.saldo === 300000))
    for (const [i, x] of (await conciliacion()).entries()) ver(`conciliación ${x.cuenta} no se mueve`, x.diferencia === antes[i].diferencia, `contable ${x.saldo_contable - antes[i].saldo_contable}, documentos ${x.saldo_auxiliar - antes[i].saldo_auxiliar}`)
    // 09-18: mayor de una cuenta
    await p.goto(UI + "/integrated-finance"); await p.getByRole("button", { name: "Mayor & Conciliación" }).click(); const f1 = p.locator("tr[data-cuenta='1125']"); await f1.waitFor(); await f1.getByRole("button").click()
    await p.locator("[data-dato=final]").waitFor(); ver("el saldo del mayor es el de la conciliación", num(await p.locator("[data-dato=final]").innerText()) === num(await f1.locator("td").nth(1).innerText()), await p.locator("[data-dato=final]").innerText())
    const [d] = await Promise.all([p.waitForEvent("download"), p.getByRole("button", { name: "Excel" }).click()]); ver("Excel del mayor", fs.statSync(await d.path()).size > 4000, d.suggestedFilename()); await p.screenshot({ path: `${out}/mayor.png` })
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }); await sup.screenshot({ path: `${out}/fallo_sup.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
