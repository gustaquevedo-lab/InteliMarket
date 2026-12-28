// Pasa cheques a plazo a cheque al dia y deposita uno en Tesoreria; en Cheques rechaza ese y otro depositado en el sistema anterior, que pide el banco (05-08, 05-10, 05-11).
//   PW=.../playwright-core node flujo_cheques.cjs SALIDA NUMERO_CHEQUE   (cheque migrado puesto en "acreditado" en la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out, viejo] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const b = await chromium.launch(); let mal = 0
  const bien = (q, ok, x = "") => { if (!ok) mal++; console.log(ok ? "OK   " : "FALLA", q, x) }
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000)
  p.on("pageerror", e => { mal++; console.log("ERROR de pantalla:", String(e).slice(0, 200)) })
  p.on("response", async r => { if (/\/v1\//.test(r.url()) && r.status() >= 400) console.log("HTTP", r.status(), r.url().replace(UI, "").slice(0, 100), (await r.text().catch(() => "")).slice(0, 200)) })
  const resp = (re, hacer) => Promise.all([p.waitForResponse(r => re.test(r.url()) && r.request().method() === "POST"), hacer()]).then(x => x[0])
  const cuantos = async re => Number((await p.getByText(re).first().innerText()).match(/\((\d+)\)/)[1])
  const plazo = /Cheques a plazo por vencer \(/, dia = /al día.*\(\d+\)/i
  await p.goto(UI + "/distribuidora/tesoreria"); await p.getByText(plazo).waitFor()
  const a = await cuantos(plazo), tabla = p.locator("table").filter({ hasText: "Vence" }).first(), f = tabla.locator("tbody tr").first(), num = (await f.innerText()).match(/\d{4}-\d\d-\d\d\s+(\S+)/)[1]
  await p.screenshot({ path: out + "/1_tesoreria.png" }); await f.locator("input").check()
  bien("pasa a cheque al dia", (await resp(/checks.*transfer|transfer.*checks|transfer-matured/, () => p.getByRole("button", { name: /Transferir \(1\)/ }).click())).ok(), num)
  await p.waitForTimeout(1500); bien("sale de los que vencen", await cuantos(plazo) === a - 1, `${a} -> ${a - 1}`)
  const g = p.locator("table").filter({ has: p.getByRole("button", { name: "Devuelto" }) }).first().locator("tbody tr").filter({ hasText: num }).first()
  bien("aparece para depositar", await g.count() === 1); await g.locator("input").check()
  await p.getByRole("button", { name: "Registrar depósito" }).click(); const s = p.locator("select").filter({ hasText: "Seleccionar cuenta..." }); await s.selectOption({ index: 1 }); await p.getByPlaceholder("Ej. BOL-000123").fill("ENSAYO-1")
  bien("depositado", (await resp(/bank-deposit/, () => p.getByRole("button", { name: "Registrar", exact: true }).click())).ok()); await p.screenshot({ path: out + "/2_depositado.png" })
  await p.goto(UI + "/cheques-recibidos"); const buscar = p.getByPlaceholder(/Buscar por N° cheque/)
  bien("no ofrece cargar cheques a mano", !(await p.getByRole("button", { name: /Nuevo Cheque/ }).count()) || (await p.waitForTimeout(2500), !(await p.getByRole("button", { name: /Nuevo Cheque/ }).count())))
  await p.locator("main").getByRole("button", { name: /Todos los Documentos/ }).first().click()
  for (const [n, pide] of [[num, false], [viejo, true]]) {
    await buscar.fill(n); const r = p.locator("tbody tr").filter({ hasText: n }).filter({ has: p.getByRole("button", { name: "Rechazar" }) }).first()
    await r.waitFor(); await r.getByRole("button", { name: "Rechazar" }).click(); const banco = p.locator("select").filter({ hasText: "Elegí la cuenta..." }), ok = p.getByRole("button", { name: /Confirmar Rechazo/i }).last()
    await ok.waitFor(); bien(pide ? "depositado en el sistema anterior: pide el banco" : "depositado aca: no pide el banco", await banco.count() === (pide ? 1 : 0))
    if (pide) { bien("sin banco no deja", await ok.isDisabled()); await banco.selectOption({ index: 1 }); await p.screenshot({ path: out + "/3_rechazo.png" }) }
    const x = await resp(/bounce/, () => ok.click()); bien("rechazado " + n, x.ok()); await p.waitForTimeout(1500)
    bien("queda rechazado y se cobra en la caja", /RECHAZADO[\s\S]*Se cobra en la caja/.test(await p.locator("tbody").first().innerText()))
  }
  await p.screenshot({ path: out + "/4_cheques.png" }); await b.close(); console.log(mal ? "CON FALLAS" : "COMPLETO")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 500)); process.exit(1) })
