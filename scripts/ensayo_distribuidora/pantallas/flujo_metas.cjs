// 08-22 por pantalla: abre el mes siguiente, trae los indicadores del anterior, carga metas y tramos y el rebate sale de las compras.
//   PW=.../playwright-core node flujo_metas.cjs SALIDA      (solo contra la copia)
const { chromium } = require(process.env.PW || "playwright-core"), fs = require("fs")
const [out] = process.argv.slice(2), UI = process.env.UI || "http://127.0.0.1:5199"; fs.mkdirSync(out, { recursive: true }); let mal = 0
const ver = (que, ok, det = "") => { console.log(ok ? "BIEN " : "MAL  ", que, det); if (!ok) mal++ }
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=admin`)).json(), b = await chromium.launch()
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1100 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const p = await ctx.newPage(); p.setDefaultTimeout(20000); let sum = null
  p.on("response", async r => { if (/supplier-kpis/.test(r.url())) { if (r.status() >= 400) console.log("  HTTP", r.status(), r.url().replace(UI, ""), (await r.text()).slice(0, 300)); else if (/summary|recalculate/.test(r.url())) sum = await r.json().catch(() => sum) } })
  const ganado = i => i.rebate_ganado_pct || 0
  try {
    await p.goto(UI + "/supplier-kpis"); await p.getByRole("button", { name: /Programa Especial PARESA/ }).click(); await p.getByRole("button", { name: "Abrir mes siguiente" }).waitFor(); await p.waitForTimeout(2500); await p.screenshot({ path: `${out}/mes.png` })
    const antes = sum; ver("hay un mes cargado", !!antes?.indicadores?.length, `${antes?.period?.periodo} ${antes?.indicadores?.length} indicadores`)
    await p.getByRole("button", { name: "Abrir mes siguiente" }).click(); await p.waitForTimeout(3000)
    ver("mes nuevo con la misma estructura", sum.period.periodo !== antes.period.periodo && sum.indicadores.length === antes.indicadores.length, sum.period.periodo)
    ver("sin metas no paga", sum.monto_rebate_calculado === 0); const productos = sum.indicadores.map(i => i.product_ids?.length || 0).join()
    await p.getByRole("button", { name: /Editar Metas/ }).click(); const metas = p.getByLabel("Meta", { exact: true }), n = await metas.count()
    for (let i = 0; i < n; i++) await metas.nth(i).fill("2")
    await p.getByRole("button", { name: "+ Tramo" }).first().click(); await p.getByLabel("Paga %").nth(1).fill("0.5"); await p.screenshot({ path: `${out}/editor.png` })
    await p.getByRole("button", { name: /Guardar Metas/ }).click(); await p.waitForTimeout(5000); await p.screenshot({ path: `${out}/guardado.png` })
    ver("guarda las metas", sum.indicadores.every(i => Number(i.meta) === 2)); ver("no borra los productos de cada foco", sum.indicadores.map(i => i.product_ids?.length || 0).join() === productos, productos)
    const pct = sum.indicadores.reduce((a, i) => a + ganado(i), 0); ver("rebate = % ganado por las compras", pct > 0 && Math.abs(sum.monto_rebate_calculado - Math.ceil(sum.monto_compras_sin_iva * pct / 100 - 1e-6)) <= 1, `${pct}% de ${sum.monto_compras_sin_iva} = ${sum.monto_rebate_calculado}`)
  } catch (e) { ver("FALLO", false, String(e).slice(0, 400)); await p.screenshot({ path: `${out}/fallo.png` }) }
  console.log(mal ? `${mal} MAL` : "TODO BIEN"); await b.close()
})()
