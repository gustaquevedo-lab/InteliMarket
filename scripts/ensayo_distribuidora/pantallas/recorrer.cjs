// Abre cada pantalla del menu sobre la copia y anota lo que falla.   node recorrer.cjs [rol] [salida] [ruta,ruta]
// rol puede ser uno de permisos: "rbac:Compras". La pantalla que ese rol no puede ver sale como "cerrada".
// PW = carpeta de playwright-core. Guarda una foto por pantalla y resumen.json en la salida.
const fs = require("fs"), path = require("path")
const { chromium } = require(process.env.PW || "playwright-core")
const rol = process.argv[2] || "admin", out = process.argv[3] || "/tmp/pantallas", solo = process.argv[4]
const UI = process.env.UI || "http://127.0.0.1:5199", raiz = path.join(__dirname, "../../..")
const menu = fs.readFileSync(path.join(raiz, "ui-web/src/components/Layout.tsx"), "utf8")
const items = [...menu.matchAll(/label: "([^"]+)", path: "([^"]+)"/g)].map(m => ({ n: m[1], p: m[2] }))
const lista = (solo ? solo.split(",").map(p => ({ n: p, p })) : items).filter(x => solo || x.p !== "/portal/proveedores/dashboard")   // ese es el ingreso de los proveedores, no del ERP
fs.mkdirSync(out, { recursive: true })
;(async () => {
  const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${encodeURIComponent(rol)}`)).json()
  if (!t.access_token) throw new Error(JSON.stringify(t))
  const b = await chromium.launch(), R = []
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, timezoneId: "America/Asuncion", locale: "es-PY", serviceWorkers: "block" })
  await ctx.addInitScript(t => { localStorage.setItem("access_token", t.access_token); localStorage.setItem("refresh_token", t.refresh_token) }, t)
  const cola = [...lista]
  await Promise.all(Array.from({ length: Number(process.env.PESTANAS || 6) }, async () => {
    for (let it; (it = cola.shift());) {
      const pg = await ctx.newPage(), e = { ...it, http: [], js: [], lento: [] }, t0 = Date.now(), veces = {}, vivos = new Set()
      pg.on("request", r => { if (r.url().includes("/api/") && !/monitor|heartbeat/.test(r.url())) vivos.add(r) }); for (const f of ["requestfinished", "requestfailed"]) pg.on(f, r => vivos.delete(r))
      pg.on("request", r => { const u = r.method() + " " + r.url().replace(UI, ""); if (u.includes(" /api") && !/monitor|heartbeat/.test(u)) veces[u] = (veces[u] || 0) + 1 })
      pg.on("response", async r => { const u = r.url().replace(UI, ""); if (u.startsWith("/api") && r.status() >= 400) e.http.push(`${r.status()} ${r.request().method()} ${u.slice(0, 150)} ${(await r.text().catch(() => "")).slice(0, 160)}`)
        const ms = r.request().timing().responseEnd; if (u.startsWith("/api") && ms > 2500) e.lento.push(`${Math.round(ms)}ms ${u.slice(0, 110)}`) })
      pg.on("pageerror", x => e.js.push(String(x).slice(0, 250)))
      pg.on("console", m => { if (m.type() === "error" && !/Failed to load resource|WebSocket/.test(m.text())) e.js.push(m.text().slice(0, 250)) })
      try { await pg.goto(UI + it.p, { waitUntil: "domcontentloaded", timeout: 30000 }); await pg.waitForTimeout(600)
        for (let quieto = 0; quieto < 4 && Date.now() - t0 < 30000;) { await pg.waitForTimeout(200); quieto = vivos.size ? 0 : quieto + 1 }
        for (const r of vivos) e.lento.push("SIN RESPUESTA en 30 s " + r.url().replace(UI, "").slice(0, 110))
        e.carga = Date.now() - t0; await pg.waitForTimeout(700)
        for (const [u, n] of Object.entries(veces)) if (n > 3) e.js.push(`PIDE ${n} VECES ${u.slice(0, 130)}`)
        e.pide = Object.keys(veces)
        e.url = pg.url().replace(UI, ""); e.txt = (await pg.locator("main").first().innerText().catch(() => pg.innerText("body"))).slice(0, 700)
        await pg.screenshot({ path: path.join(out, it.p.replace(/\W+/g, "_") + ".png") }) } catch (x) { e.js.push("NO ABRE " + String(x).slice(0, 200)) }
      e.ms = Date.now() - t0; e.http = [...new Set(e.http)]; e.js = [...new Set(e.js)]; R.push(e); await pg.close()
    }
  }))
  await b.close(); fs.writeFileSync(path.join(out, "resumen.json"), JSON.stringify(R, null, 1))
  for (const e of R.sort((a, b) => lista.findIndex(x => x.p === a.p) - lista.findIndex(x => x.p === b.p))) {
    const mal = e.http.length || e.js.length || e.lento.length; console.log(`${mal ? "MAL" : /^🔒|No tenés acceso/.test(e.txt || "") ? "cerrada" : "ok "} ${e.p}${e.url && e.url !== e.p ? " -> " + e.url : ""} ${e.ms}ms ${e.txt ? "" : "VACIA"}`)
    for (const x of [...e.http, ...e.js, ...e.lento]) console.log("      " + x.replace(/\s+/g, " "))
  }
  console.log(`${rol}: ${R.length} pantallas, ${R.filter(e => e.http.length || e.js.length).length} con error`)
})().catch(e => { console.error(e); process.exit(1) })
