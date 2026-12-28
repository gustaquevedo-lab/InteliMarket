// 11-12: cada accion que en Columbia pedia clave, probada con cada rol contra la copia. Los identificadores no existen: quien puede recibe
// 400/404/422 y no se toca nada.   node acciones_por_rol.cjs FACTURA_CON_CDC_APROBADO NOTA_MIGRADA
const [VENTA, NOTA] = process.argv.slice(2)
const UI = process.env.UI || "http://127.0.0.1:8099", X = "00000000-0000-0000-0000-0000000000ff", M = { motivo: "ensayo de permisos" }
const ROLES = { "Administrador": 0, "Gerente Comercial": "gerente_comercial", "Caja y Tesorería": 0, "Compras": 0, "Contabilidad": 0, "Créditos": 0, "Depósito": 0, "Facturación": 0, "Supervisor": 0, "Vendedor": "vendedor" }
const DINERO = ["accounting:write", "ruta_caja:deposit"], COMPRAS = ["purchases:create", "purchases:approve", "purchases:receive"]
const A = [ // accion de Columbia, metodo, ruta, permisos (alcanza uno), cuerpo
  ["ANTICIPOS", "POST", "employee-accounts/movements", null], ["PAGARES", "POST", `checks/${X}/status`, ["ruta_caja:operate", "credit:approve", ...DINERO]],
  ["CHEQUETERCEROS", "PATCH", `cheques/${X}/estado`, ["ruta_caja:operate", "credit:approve", ...DINERO]],
  ["AUTORIZACAJA / CAJAVACIA", "POST", `distribuidora/route-session-authorizations/${X}/approve`, ["ruta_caja:authorize"]],
  ["CIEREGLOBAL", "POST", `distribuidora/treasury/global-closings/${X}/revert`, ["NIVEL_GERENTE"], M], ["INVERSION / tesoreria", "POST", "vault/deposit", ["ruta_caja:authorize", ...DINERO]],
  ["LIMPRES / SISLIMITE / CREDITONO", "PATCH", `credit-accounts/${X}`, null], ["ELIMVENT", "POST", `sales/${VENTA}/cancel?motivo=ensayo`, ["sales:cancel"]],
  ["ELIMDEVOLUCION", "POST", `returns/${NOTA}/anular`, ["sales:cancel"], M], ["FACTURAZERO / modificar venta", "PUT", `sales/${X}`, ["sales:write", "orders:manage"], {}],
  ["INVENTA / EXISMOD / REGINV", "POST", "inventory/adjustments", ["inventory:adjust"]],
  ["RUTAELIM / RUTAMOD", "POST", `distribuidora/routes/${X}/optimize`, ["viajes:operate"], {}], ["CIERECOMPRAS", "POST", `purchase-receipts/${X}/cancel`, COMPRAS, M],
  ["MODPRECGLOB / COSTOALPRECIO6", "POST", "sales-agent/apply-price", ["price_lists:write", "products:write"]], ["TABLCONT / CERRARASSIENTO", "POST", "integrated-finance/account-plan", DINERO],
  ["SUELDOS", "POST", `sueldok/pagos/${X}/anular`, null, M], ["cargar datos en bloque", "POST", "migration/import", ["companies:write"]],
]
;(async () => {
  let mal = 0, n = 0; const tabla = []
  for (const [rol, atajo] of Object.entries(ROLES)) {
    const t = await (await fetch(`${UI}/api/ensayo/entrar?rol=${encodeURIComponent(atajo || "rbac:" + rol)}`)).json()
    if (!t.access_token) { mal++; console.log("SIN INGRESO", rol, JSON.stringify(t).slice(0, 200)); continue }
    const H = { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" }
    const r = await (await fetch(`${UI}/api/v1/rbac/me/permissions`, { headers: H })).json(), mios = (Array.isArray(r) ? r : r.permissions || []).map(p => p.name || p), todo = rol === "Administrador"; if (rol === "Gerente Comercial") mios.push("NIVEL_GERENTE")
    const si = []
    for (const [a, m, ruta, pide, cuerpo] of A) {
      const st = (await fetch(`${UI}/api/v1/${ruta}`, { method: m, headers: H, body: m === "DELETE" ? undefined : JSON.stringify(cuerpo || {}) })).status, puede = st !== 403; n++
      if (puede) si.push(a)
      if (st >= 500 || st < 400 || (pide && puede !== (todo || pide.some(p => mios.includes(p))))) { mal++; console.log("FALLA", rol, "|", a, "->", st, "tiene:", (pide || []).filter(p => mios.includes(p)).join(" ") || "ninguno") }
    }
    console.log(`${rol} (${mios.length} permisos) puede ${si.length} de ${A.length}: ${si.join(", ") || "nada"}`)
  }
  console.log(`${n} pruebas`, mal ? `CON ${mal} FALLAS` : "TODO BIEN")
})().catch(e => { console.log("CORTADO", String(e).slice(0, 400)); process.exit(1) })
