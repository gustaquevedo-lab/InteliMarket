// Carga por la pantalla una caja real que dejó lista dia_real.py (ENSAYO_PREPARAR) y mira que llegue a la misma diferencia que el legacy.
//   ssh servidor cat .../plan_caja.json | PW=.../playwright-core node flujo_caja.cjs SALIDA     (el plan tiene nombres: no se guarda acá)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const out = process.argv[2] || "/tmp/flujo", UI = process.env.UI || "http://127.0.0.1:5199", P = JSON.parse(fs.readFileSync(0, "utf8"))
fs.mkdirSync(out, { recursive: true })
const num = s => Number(String(s).replace(/[^\d-]/g, "")), t0 = Date.now()
const MOTIVO = { "sin dinero": "sin_dinero", "no es su pedido": "no_es_su_pedido", "faltante en deposito": "faltante", "pvd cerrado": "pvd_cerrado", "averiados": "averiados", "vencidos o por vencer": "vencido", "corto vencimiento y|o averiado": "corto_vencimiento" }
;(async () => {
  const b = await chromium.launch(); let n = 0, paso = "", mal = 0
  const abrir = async rol => {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${rol}`)).json()
    const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
    await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
    const p = await ctx.newPage(); p.setDefaultTimeout(12000)
    p.on("dialog", d => { console.log("  pregunta:", d.message().slice(0, 80)); d.accept("corregir el efectivo") })
    p.on("pageerror", e => { mal++; console.log("  ERROR de pantalla:", String(e).slice(0, 200)) })
    p.on("response", async r => { if (/\/api\/v1/.test(r.url()) && r.status() >= 400 && !/monitor|heartbeat/.test(r.url())) console.log("  HTTP", rol, r.status(), r.url().replace(UI, "").slice(0, 110), (await r.text().catch(() => "")).slice(0, 250)) })
    return p
  }
  const foto = async (p, x) => { paso = x; await p.waitForTimeout(500); await p.screenshot({ path: `${out}/${++n}_${x}.png`, fullPage: true }); console.log("ok", x, Math.round((Date.now() - t0) / 1000) + "s") }
  const igual = (que, a, l) => { if (a !== l) mal++; console.log(a === l ? "IGUAL " : "DIFER ", que, a, "legacy", l) }
  const caja = await abrir(process.env.ROL || "admin"); let p = caja
  const ventana = () => p.locator("div.fixed.inset-0").last(), cerrada = () => p.waitForFunction(() => !document.querySelector("div.fixed.inset-0.z-\\[9999\\]"))
  const dato = async d => num(await p.locator(`[data-dato=${d}]`).innerText())
  const ver = async () => { await p.locator("input[name=fecha]").fill(P.fecha); await p.waitForFunction(id => [...document.querySelectorAll("select[name=caja] option")].some(o => o.value === id), P.sesion); await p.locator("select[name=caja]").selectOption(P.sesion); await p.locator("tr[data-factura]").first().waitFor() }
  const mov = async (tipo, m) => {
    await p.getByRole("button", { name: /^\s*Movimiento$/ }).click(); const v = ventana()
    await v.locator("select[name=tipo]").selectOption(tipo); await v.locator("input[name=concepto]").fill(m.concepto); await v.locator("input[name=cuenta]").fill(m.cuenta)
    await v.locator("button").filter({ hasText: m.busca || m.cuenta }).first().click(); await v.locator("input[name=monto]").fill(String(m.monto)); await v.getByRole("button", { name: "Agregar" }).click(); await cerrada()
  }
  try {
    await p.goto(UI + (process.env.RUTA || "/distribuidora/rendiciones")); await p.locator("input[name=fecha]").waitFor(); await ver(); await foto(p, "abierta")
    igual("facturas", num(await p.getByText(/Facturas de la carga \(/).locator("span").innerText()), P.legacy.facturas)
    for (const f of P.firmadas) {
      if (await p.locator(`tr[data-factura="${f.factura}"]`).getByText(/Firmada|A crédito/).count()) continue   // a crédito ya queda por cobrar; o vuelta anterior
      await p.locator(`tr[data-factura="${f.factura}"]`).getByRole("button", { name: "Firmó" }).click(); const v = ventana(); await v.locator("input[name=firmado]").fill(String(f.monto))
      if (await v.locator("input[name=motivo-firma]").count()) await v.locator("input[name=motivo-firma]").fill("ensayo")
      if (f === P.firmadas[0]) await foto(p, "firma"); await v.getByRole("button", { name: "Dejar por cobrar" }).click(); await cerrada(); await p.locator(`tr[data-factura="${f.factura}"]`).getByText(/Firmada/).waitFor()
    }
    igual("con firmadas", await dato("debe"), P.legacy.facturas - P.legacy.firmadas)
    for (const d of P.devoluciones) {
      if (await p.locator(`tr[data-factura="${d.factura}"]`).getByText(/devolvió/).count()) continue
      await p.locator(`tr[data-factura="${d.factura}"]`).getByRole("button", { name: "Devolvió" }).click(); const v = ventana(); await v.locator("table tbody tr").first().waitFor()
      await v.locator("select[name=motivo-dev]").selectOption(MOTIVO[d.motivo.toLowerCase()] || "error_pedido")
      const suma = {}; for (const i of d.items) suma[i.sku] = (suma[i.sku] || 0) + i.cantidad
      for (const [sku, q] of Object.entries(suma)) await v.locator(`input[name="dev-${sku}"]`).first().fill(String(q))
      if (d === P.devoluciones[0]) await foto(p, "devolucion"); await v.getByRole("button", { name: "Registrar devolución" }).click(); await cerrada(); await p.locator(`tr[data-factura="${d.factura}"]`).getByText(/devolvió/).waitFor()
    }
    igual("con devoluciones", await dato("debe"), P.legacy.facturas - P.legacy.firmadas - P.legacy.devoluciones)
    for (const m of P.movimientos) await mov("deposito", m)
    for (const c of P.cheques) {
      await p.getByRole("button", { name: /^\s*Cheque$/ }).click(); const v = ventana(); await v.locator("input").first().fill((await p.locator("tr[data-factura]").first().getAttribute("data-codigo")) || "a")
      await p.waitForTimeout(1200); await v.getByText(/Cód\. /).first().click()
      await v.locator("input[name=numero]").fill("12345"); await v.locator("input[name=monto]").fill(String(c.monto)); await v.locator("input[name=banco]").fill("Continental"); await v.locator("input[name=vence]").fill(c.vence); await foto(p, "cheque")
      await v.getByRole("button", { name: "Agregar" }).click(); await cerrada()
    }
    // un gasto pide autorización de otra persona; el borrador tiene que sobrevivir a recargar la página
    await mov("gasto", { concepto: "Combustible del reparto", cuenta: "combus", busca: /combus/i, monto: 50000 })
    await p.locator("input[name=efectivo]").fill(String(P.efectivo - 50000)); await p.getByRole("button", { name: "Pedir autorización" }).click(); await p.getByText("Esperando que un supervisor").waitFor(); await foto(p, "autorizacion_pedida")
    const sup = await abrir("gerente_comercial"); p = sup; await p.goto(UI + "/distribuidora/liquidaciones"); await p.getByText("Combustible del reparto").waitFor(); await foto(p, "pedido_en_supervisor")
    const aprobar = p.getByRole("button", { name: /Autorizar|Aprobar/ }).first(); await aprobar.click(); await p.getByText("Combustible del reparto").waitFor({ state: "detached" })
    p = caja; await p.reload(); await p.locator("input[name=fecha]").waitFor(); await ver(); await p.getByText(/Movimientos autorizados/).waitFor(); igual("diferencia con el gasto", await dato("diferencia"), 0)
    // se quita el gasto inventado y queda la caja como en el legacy
    await p.locator("tr").filter({ hasText: "Combustible del reparto" }).getByTitle("Quitar").click(); await p.locator("input[name=efectivo]").fill(String(P.efectivo)); await foto(p, "completa")
    const l = P.legacy, debe = l.facturas - l.firmadas - l.devoluciones - P.movimientos.reduce((a, m) => a + m.monto, 0)
    igual("tiene que entregar", await dato("debe"), debe); igual("diferencia", await dato("diferencia"), Math.abs(P.efectivo + P.cheques.reduce((a, c) => a + c.monto, 0) - debe))
    await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor(); await foto(p, "enviada")
    for (const vuelta of ["observar", "autorizar"]) {
      p = sup; await p.reload(); await p.locator("input[type=date]").first().fill(P.fecha); await p.getByRole("button", { name: "Revisar" }).first().click()
      if (vuelta === "observar") await p.locator("textarea").fill("Falta el recibo"); await foto(p, "liquidacion_" + vuelta)
      await p.getByRole("button", { name: vuelta === "observar" ? "Observar" : "Autorizar" }).last().click(); await p.locator("textarea").waitFor({ state: "detached" })
      p = caja; await p.reload(); await p.locator("input[name=fecha]").waitFor(); await ver(); await foto(p, "despues_de_" + vuelta)
      if (vuelta === "observar") { igual("reabierta: misma diferencia", await dato("diferencia"), 0); await p.getByRole("button", { name: "Enviar rendición" }).click(); await p.getByText(/Falta que otro supervisor/).waitFor() }
    }
  } catch (e) { mal++; console.log("FALLO despues de", paso, String(e).slice(0, 500)); await p.screenshot({ path: `${out}/fallo.png`, fullPage: true }) }
  console.log(mal ? `CON ${mal} PROBLEMAS` : "TODO BIEN"); await b.close()
})()
