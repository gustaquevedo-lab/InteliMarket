import { useState, useEffect } from "react"
import { api } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import { RouteSession, RouteLiquidation } from "../../api"
import { hoyPy } from "../../api/distribuidoraB"
import {
  Loader2, AlertCircle, CheckCircle, Clock, Eye, Plus, Trash2,
} from "lucide-react"

const today = hoyPy()

const formatPYG = (n?: number | null) => {
  if (n == null) return "Gs 0"
  return `Gs ${Number(n).toLocaleString("es-PY")}`
}

const estadoBadge = (estado: string) => {
  const map: Record<string, string> = {
    abierta: "bg-blue-100 text-blue-800",
    cerrada: "bg-yellow-100 text-yellow-800",
    liquidada: "bg-green-100 text-green-800",
    observada: "bg-orange-100 text-orange-800",
  }
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${map[estado] || "bg-gray-100 text-gray-700"}`}>
      {estado}
    </span>
  )
}

type ItemForm = { tipo: string; numero: string; banco: string; monto: string; vencimiento: string; account_code: string; account_name: string }

const ITEM_TIPOS = [
  { value: "cheque", label: "Cheque" },
  { value: "pagare_entregado", label: "Pagaré entregado" },
  { value: "cheque_devuelto", label: "Cheque devuelto" },
  { value: "cobro", label: "Cobro factura" },
  { value: "cobro_cheque_plazo", label: "Cobro cheque a plazo" },
  { value: "cobro_cheque_devuelto", label: "Cobro cheque devuelto" },
  { value: "cobro_pagare", label: "Cobro pagaré" },
  { value: "otro_ingreso", label: "Otro ingreso (req. cuenta)" },
  { value: "gasto", label: "Gasto / Otro egreso (req. cuenta)" },
  { value: "anticipo", label: "Anticipo / Personal" },
  { value: "pago_proveedor", label: "Pago a proveedor" },
  { value: "deposito", label: "Depósito / Transferencia" },
  { value: "devolucion", label: "Devolución / NC" },
]

export default function RendicionesPage() {
  const { user } = useAuth()
  const toast = useToast()
  const companyId = user?.tenant_id || user?.id || ""
  const cobradorId = user?.id || ""

  const [sessionsList, setSessionsList] = useState<RouteSession[]>([])
  const [selectedSessionId, setSelectedSessionId] = useState<string>("")
  const [session, setSession] = useState<RouteSession | null>(null)
  const [loading, setLoading] = useState(true)
  const [showModal, setShowModal] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [requestingAuth, setRequestingAuth] = useState(false)
  const [showServiceModal, setShowServiceModal] = useState(false)
  const [serviceSaving, setServiceSaving] = useState(false)
  const [svcCustomerId, setSvcCustomerId] = useState("")
  const [svcCondicion, setSvcCondicion] = useState("contado")
  const [svcItems, setSvcItems] = useState<Array<{ descripcion: string; cantidad: string; precio_unitario: string; iva_tasa: string }>>([
    { descripcion: "", cantidad: "1", precio_unitario: "", iva_tasa: "10" },
  ])

  const [efectivo, setEfectivo] = useState("")
  const [cheques, setCheques] = useState("")
  const [pagares, setPagares] = useState("")
  const [items, setItems] = useState<ItemForm[]>([])

  const loadSession = async (targetId?: string) => {
    if (!companyId || !cobradorId) return
    setLoading(true)
    try {
      const sessions = await api.distribuidora.rutaCaja.listSessions({
        company_id: companyId,
        fecha: today,
        cobrador_id: cobradorId,
      })
      setSessionsList(sessions || [])
      if (sessions && sessions.length > 0) {
        const sid = targetId || selectedSessionId || sessions[0].id
        const validSid = sessions.some(s => s.id === sid) ? sid : sessions[0].id
        setSelectedSessionId(validSid)
        const detail = await api.distribuidora.rutaCaja.getSession(validSid)
        setSession(detail)
      } else {
        setSession(null)
        setSelectedSessionId("")
      }
    } catch {
      setSession(null)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { loadSession() }, [companyId, cobradorId])

  const addItem = () => setItems(prev => [...prev, { tipo: "cheque", numero: "", banco: "", monto: "", vencimiento: "", account_code: "", account_name: "" }])
  const removeItem = (i: number) => setItems(prev => prev.filter((_, idx) => idx !== i))
  const updateItem = (i: number, field: keyof ItemForm, value: string) =>
    setItems(prev => prev.map((it, idx) => idx === i ? { ...it, [field]: value } : it))

  const handleRequestAuth = async () => {
    if (!session) return
    const sumBy = (t: string) => items.filter(it => it.tipo === t).reduce((s, it) => s + (Number(it.monto) || 0), 0)
    setRequestingAuth(true)
    try {
      await api.distribuidora.rutaCaja.requestAuth(session.id, {
        anticipos: sumBy("anticipo"),
        pagares: (Number(pagares) || 0) + sumBy("pagare_entregado"),
        gastos: sumBy("gasto"),
        otros_ingresos: sumBy("otro_ingreso"),
        pagos_proveedores: sumBy("pago_proveedor"),
        descuentos: 0,
        efectivo_negativo: (Number(efectivo) || 0) < 0 ? Math.abs(Number(efectivo)) : 0,
      })
      toast.success("Autorización previa solicitada al supervisor")
    } catch (e: any) {
      toast.error(e?.message || "No se pudo solicitar autorización")
    } finally {
      setRequestingAuth(false)
    }
  }

  const handleVirtualClose = async () => {
    if (!session) return
    try {
      const detail = await api.distribuidora.rutaCaja.virtualClose(session.id)
      setSession(detail)
      setTimeout(() => window.print(), 300)
    } catch (e: any) {
      toast.error(e?.message || "No se pudo hacer el cierre virtual")
    }
  }

  const handleSubmit = async () => {
    if (!session) return
    const validItems = items.filter(it => it.numero && it.monto)
    const missingAcc = validItems.find(it => (it.tipo === "gasto" || it.tipo === "otro_ingreso") && !it.account_code.trim())
    if (missingAcc) {
      toast.error(`Falta la cuenta contable en la línea "${missingAcc.tipo}"`)
      return
    }
    setSubmitting(true)
    try {
      await api.distribuidora.rutaCaja.closeSession(session.id, {
        efectivo_declarado: Number(efectivo) || 0,
        cheques_declarado: Number(cheques) || 0,
        pagares_declarado: Number(pagares) || 0,
        nc_aplicadas: 0,
        descuentos_autorizados: 0,
        items: validItems.map(it => ({
          tipo: it.tipo,
          numero: it.numero,
          banco: it.banco || undefined,
          monto: Number(it.monto),
          vencimiento: it.vencimiento || undefined,
          account_code: it.account_code.trim() || undefined,
          account_name: it.account_name.trim() || undefined,
        })),
      })
      toast.success("Rendición enviada al supervisor")
      setShowModal(false)
      loadSession(session.id)
    } catch (e: any) {
      toast.error(e?.message || "Error al rendir")
    } finally {
      setSubmitting(false)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="animate-spin text-gray-400 w-8 h-8" />
      </div>
    )
  }

  const liq: RouteLiquidation | undefined = session?.liquidation
  const ar = session?.ar_summary

  return (
    <div className="max-w-2xl mx-auto p-4 space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h1 className="text-xl font-bold">Mi Rendición</h1>
        <div className="flex items-center gap-2 print:hidden">
          {sessionsList.length > 1 && (
            <select
              value={selectedSessionId}
              onChange={e => loadSession(e.target.value)}
              className="border rounded-lg px-2 py-1 text-sm"
            >
              {sessionsList.map((s, idx) => (
                <option key={s.id} value={s.id}>Caja #{idx + 1} ({s.estado})</option>
              ))}
            </select>
          )}
          {session && (
            <button
              type="button"
              onClick={() => window.print()}
              className="border rounded-lg px-3 py-1 text-sm hover:bg-gray-50"
            >
              Imprimir Planilla
            </button>
          )}
        </div>
      </div>

      {!session ? (
        <div className="rounded-lg border border-yellow-200 bg-yellow-50 p-4 flex items-start gap-3">
          <AlertCircle className="text-yellow-500 mt-0.5 flex-shrink-0" size={20} />
          <p className="text-yellow-800 text-sm">No tenés sesión abierta hoy — contactá al supervisor para que te abra una.</p>
        </div>
      ) : (
        <>
          <div className="rounded-lg border p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-gray-700">Sesión del día</span>
              {estadoBadge(session.estado)}
            </div>
            <p className="text-xs text-gray-500">Apertura: {new Date(session.opened_at).toLocaleTimeString("es-PY", { timeZone: "America/Asuncion" })}</p>
            {(session as any).cierre_virtual_at && (
              <p className="text-xs font-bold text-amber-700">
                Cierre virtual (no rinde la caja): {new Date((session as any).cierre_virtual_at).toLocaleString("es-PY", { timeZone: "America/Asuncion" })}
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="rounded-lg border p-3 bg-gray-50">
              <p className="text-xs text-gray-500">Fondo inicial</p>
              <p className="font-bold text-gray-800">{formatPYG(session.fondo_inicial)}</p>
            </div>
            <div className="rounded-lg border p-3 bg-blue-50">
              <p className="text-xs text-gray-500">Cobrado en AR (efectivo)</p>
              <p className="font-bold text-blue-700">{formatPYG(ar?.total_efectivo)}</p>
            </div>
            <div className="rounded-lg border p-3 bg-purple-50">
              <p className="text-xs text-gray-500">Pagarés del día</p>
              <p className="font-bold text-purple-700">{formatPYG(ar?.total_pagares)}</p>
            </div>
            <div className="rounded-lg border p-3 bg-green-50">
              <p className="text-xs text-gray-500">NCs aplicadas</p>
              <p className="font-bold text-green-700">{formatPYG(ar?.total_nc)}</p>
            </div>
          </div>

          {session.rendicion && (
            <div className="rounded-lg border p-4 space-y-1 text-sm">
              <p className="font-semibold">Qué tenés que entregar</p>
              {([
                ["facturas", "+ Facturas de la carga"],
                ["cobros", "+ Cobros de facturas"],
                ["cobros_cheques_plazo", "+ Cobros cheques a plazo"],
                ["cobros_cheques_devueltos", "+ Cobros cheques devueltos"],
                ["cobros_pagares", "+ Cobros pagarés"],
                ["otros_ingresos", "+ Otros ingresos"],
                ["credito", "− Facturas firmadas (crédito)"],
                ["devoluciones", "− Devoluciones / notas de crédito"],
                ["depositos", "− Depósitos y transferencias de clientes"],
                ["gastos", "− Gastos / Otros egresos"],
                ["pagares", "− Pagarés entregados"],
                ["cheques_devueltos", "− Cheques devueltos"],
                ["pagos_proveedores", "− Pagos a proveedores"],
                ["anticipos", "− Anticipos / Personales"],
              ] as const).map(([k, label]) => (
                <div key={k} className="flex justify-between"><span className="text-gray-600">{label}</span><span>{formatPYG(session.rendicion?.[k])}</span></div>
              ))}
              <div className="flex justify-between border-t pt-1 font-bold"><span>= Efectivo y cheques a entregar</span><span>{formatPYG(session.rendicion.total)}</span></div>
            </div>
          )}

          {liq && (
            <div className="rounded-lg border p-4 space-y-2">
              <div className="flex items-center gap-2">
                <Eye size={16} className="text-gray-400" />
                <span className="font-semibold text-sm">Liquidación</span>
                {estadoBadge(liq.estado)}
              </div>
              <div className="grid grid-cols-2 gap-2 text-sm">
                <div><span className="text-gray-500">Declarado:</span> <span className="font-medium">{formatPYG(liq.efectivo_declarado)}</span></div>
                <div><span className="text-gray-500">Esperado:</span> <span className="font-medium">{formatPYG(liq.efectivo_esperado)}</span></div>
                <div className="col-span-2">
                  <span className="text-gray-500">Diferencia:</span>{" "}
                  <span className={`font-bold ${Number(liq.diferencia) < 0 ? "text-red-600" : "text-green-600"}`}>
                    {formatPYG(liq.diferencia)}
                  </span>
                </div>
              </div>
              {liq.estado === "observada" && liq.observaciones && (
                <div className="rounded bg-orange-50 border border-orange-200 p-2 text-sm text-orange-800">
                  <strong>Nota del supervisor:</strong> {liq.observaciones}
                </div>
              )}
              {liq.estado === "autorizada" && (
                <div className="flex items-center gap-2 text-green-700 text-sm">
                  <CheckCircle size={16} /> Liquidación autorizada
                </div>
              )}
            </div>
          )}

          {session.estado === "abierta" && !liq && (
            <div className="flex gap-2">
              <button
                onClick={() => setShowServiceModal(true)}
                className="border border-blue-600 text-blue-700 px-4 py-3 rounded-lg font-semibold hover:bg-blue-50 transition"
              >
                + Factura de Servicio
              </button>
              <button
                onClick={handleVirtualClose}
                className="border border-amber-500 text-amber-700 px-4 py-3 rounded-lg font-semibold hover:bg-amber-50 transition"
              >
                Cierre virtual
              </button>
              <button
                onClick={() => setShowModal(true)}
                className="flex-1 bg-blue-600 text-white py-3 rounded-lg font-semibold hover:bg-blue-700 transition"
              >
                Rendir al supervisor
              </button>
            </div>
          )}
        </>
      )}

      {showModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-end sm:items-center justify-center p-4">
          <div className="bg-white rounded-xl w-full max-w-lg max-h-[90vh] overflow-y-auto space-y-4 p-5">
            <h2 className="text-lg font-bold">Rendir al supervisor</h2>

            <div className="space-y-3">
              <div>
                <label className="text-sm font-medium text-gray-700">Efectivo en mano (Gs)</label>
                <input
                  type="number"
                  value={efectivo}
                  onChange={e => setEfectivo(e.target.value)}
                  className="mt-1 w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="0"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-gray-700">Cheques (total, Gs)</label>
                <input
                  type="number"
                  value={cheques}
                  onChange={e => setCheques(e.target.value)}
                  className="mt-1 w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="0"
                />
              </div>
              <div>
                <label className="text-sm font-medium text-gray-700">Pagarés (total, Gs)</label>
                <input
                  type="number"
                  value={pagares}
                  onChange={e => setPagares(e.target.value)}
                  className="mt-1 w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                  placeholder="0"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm font-medium text-gray-700">Detalle cheques / pagarés</span>
                <button onClick={addItem} className="text-blue-600 text-sm flex items-center gap-1 hover:underline">
                  <Plus size={14} /> Agregar
                </button>
              </div>
              {items.map((item, i) => (
                <div key={i} className="border rounded-lg p-3 mb-2 space-y-2 bg-gray-50">
                  <div className="flex gap-2">
                    <select
                      value={item.tipo}
                      onChange={e => updateItem(i, "tipo", e.target.value)}
                      className="border rounded px-2 py-1 text-sm"
                    >
                      {ITEM_TIPOS.map(t => (
                        <option key={t.value} value={t.value}>{t.label}</option>
                      ))}
                    </select>
                    <input
                      placeholder="Número"
                      value={item.numero}
                      onChange={e => updateItem(i, "numero", e.target.value)}
                      className="flex-1 border rounded px-2 py-1 text-sm"
                    />
                    <button onClick={() => removeItem(i)} className="text-red-400 hover:text-red-600">
                      <Trash2 size={14} />
                    </button>
                  </div>
                  <div className="flex gap-2">
                    <input
                      placeholder="Banco (opt)"
                      value={item.banco}
                      onChange={e => updateItem(i, "banco", e.target.value)}
                      className="flex-1 border rounded px-2 py-1 text-sm"
                    />
                    <input
                      type="number"
                      placeholder="Monto Gs"
                      value={item.monto}
                      onChange={e => updateItem(i, "monto", e.target.value)}
                      className="flex-1 border rounded px-2 py-1 text-sm"
                    />
                  </div>
                  <input
                    type="date"
                    value={item.vencimiento}
                    onChange={e => updateItem(i, "vencimiento", e.target.value)}
                    className="w-full border rounded px-2 py-1 text-sm"
                  />
                  {(item.tipo === "gasto" || item.tipo === "otro_ingreso") && (
                    <div className="flex gap-2">
                      <input
                        placeholder="Cuenta contable *"
                        value={item.account_code}
                        onChange={e => updateItem(i, "account_code", e.target.value)}
                        className="w-36 border border-amber-400 rounded px-2 py-1 text-sm"
                      />
                      <input
                        placeholder="Nombre cuenta (opt)"
                        value={item.account_name}
                        onChange={e => updateItem(i, "account_name", e.target.value)}
                        className="flex-1 border rounded px-2 py-1 text-sm"
                      />
                    </div>
                  )}
                </div>
              ))}
            </div>

            <div className="flex gap-2 pt-2">
              <button
                onClick={() => setShowModal(false)}
                className="border rounded-lg px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleRequestAuth}
                disabled={requestingAuth}
                className="border border-amber-400 bg-amber-50 text-amber-800 rounded-lg px-3 py-2 text-sm font-medium hover:bg-amber-100 disabled:opacity-50"
              >
                {requestingAuth ? "..." : "Solicitar Autorización"}
              </button>
              <button
                onClick={handleSubmit}
                disabled={submitting}
                className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50 flex items-center justify-center gap-2"
              >
                {submitting && <Loader2 size={14} className="animate-spin" />}
                Enviar rendición
              </button>
            </div>
          </div>
        </div>
      )}

      {showServiceModal && session && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl w-full max-w-lg max-h-[90vh] overflow-y-auto space-y-4 p-5">
            <h2 className="text-lg font-bold">Factura de Servicio (texto libre)</h2>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="text-xs font-medium text-gray-700">ID Cliente *</label>
                <input value={svcCustomerId} onChange={e => setSvcCustomerId(e.target.value)} className="mt-1 w-full border rounded-lg px-2 py-1.5 text-sm" placeholder="UUID cliente" />
              </div>
              <div>
                <label className="text-xs font-medium text-gray-700">Condición</label>
                <select value={svcCondicion} onChange={e => setSvcCondicion(e.target.value)} className="mt-1 w-full border rounded-lg px-2 py-1.5 text-sm">
                  <option value="contado">Contado</option>
                  <option value="credito">Crédito</option>
                </select>
              </div>
            </div>
            <div className="space-y-2">
              {svcItems.map((it, idx) => (
                <div key={idx} className="border rounded p-2 space-y-1.5 bg-gray-50">
                  <input
                    placeholder="Descripción del servicio *"
                    value={it.descripcion}
                    onChange={e => setSvcItems(prev => prev.map((x, i) => i === idx ? { ...x, descripcion: e.target.value } : x))}
                    className="w-full border rounded px-2 py-1 text-sm"
                  />
                  <div className="flex gap-2">
                    <input type="number" placeholder="Cant." value={it.cantidad} onChange={e => setSvcItems(prev => prev.map((x, i) => i === idx ? { ...x, cantidad: e.target.value } : x))} className="w-20 border rounded px-2 py-1 text-sm" />
                    <input type="number" placeholder="Precio Gs" value={it.precio_unitario} onChange={e => setSvcItems(prev => prev.map((x, i) => i === idx ? { ...x, precio_unitario: e.target.value } : x))} className="flex-1 border rounded px-2 py-1 text-sm" />
                    <select value={it.iva_tasa} onChange={e => setSvcItems(prev => prev.map((x, i) => i === idx ? { ...x, iva_tasa: e.target.value } : x))} className="w-20 border rounded px-2 py-1 text-sm">
                      <option value="10">10%</option>
                      <option value="5">5%</option>
                      <option value="0">Exenta</option>
                    </select>
                  </div>
                </div>
              ))}
              <button type="button" onClick={() => setSvcItems(p => [...p, { descripcion: "", cantidad: "1", precio_unitario: "", iva_tasa: "10" }])} className="text-xs text-blue-600 hover:underline">+ Agregar línea</button>
            </div>
            <div className="flex gap-2 pt-2">
              <button onClick={() => setShowServiceModal(false)} className="border rounded-lg px-4 py-2 text-sm">Cancelar</button>
              <button
                disabled={serviceSaving || !svcCustomerId.trim()}
                onClick={async () => {
                  setServiceSaving(true)
                  try {
                    const res = await api.distribuidora.rutaCaja.createServiceInvoice(session.id, {
                      customer_id: svcCustomerId.trim(),
                      condicion: svcCondicion,
                      items: svcItems.filter(x => x.descripcion.trim()).map(x => ({
                        descripcion: x.descripcion.trim(),
                        cantidad: Number(x.cantidad) || 1,
                        precio_unitario: Number(x.precio_unitario) || 0,
                        iva_tasa: Number(x.iva_tasa),
                      })),
                    })
                    toast.success(`Factura ${res.numero} emitida (${formatPYG(res.total)})`)
                    setShowServiceModal(false)
                    loadSession(session.id)
                  } catch (e: any) {
                    toast.error(e?.message || "Error al emitir factura de servicio")
                  } finally {
                    setServiceSaving(false)
                  }
                }}
                className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium disabled:opacity-50"
              >
                {serviceSaving ? "Emitiendo..." : "Emitir Factura"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
