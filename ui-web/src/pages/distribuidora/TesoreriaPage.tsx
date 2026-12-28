import { useState, useEffect } from "react"
import { escribirBoleta, escribirCierre } from "./rendicion/imprimirCierre"
import { api, TreasuryDailySummary, TreasuryGlobalClosing, MaturingCheck, COMPANY_ID } from "../../api"
import { formatDate } from "../../utils/format"
import { hoyPy } from "../../api/distribuidoraB"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import { Loader2, Building2, Truck, Plus, DollarSign, AlertTriangle, Lock, RotateCcw, ArrowRightLeft } from "lucide-react"

const today = hoyPy()

const formatPYG = (n?: number | null) => {
  if (n == null) return "Gs 0"
  return `Gs ${Number(n).toLocaleString("es-PY")}`
}

export default function TesoreriaPage() {
  const { user } = useAuth()
  const toast = useToast()
  const companyId = COMPANY_ID

  const [summary, setSummary] = useState<TreasuryDailySummary | null>(null)
  const [closings, setClosings] = useState<TreasuryGlobalClosing[]>([])
  const [maturing, setMaturing] = useState<MaturingCheck[]>([])
  const [loading, setLoading] = useState(true)
  const [fecha, setFecha] = useState(today)
  const [suc, setSuc] = useState("1")
  const [sucursales, setSucursales] = useState<{ codigo: string; nombre: string }[]>([])
  useEffect(() => { api.distribuidora.rutaCaja.sucursales().then(setSucursales).catch(() => {}) }, [])
  const [showDepositModal, setShowDepositModal] = useState(false)
  const [depositing, setDepositing] = useState(false)
  const [closingGlobal, setClosingGlobal] = useState(false)
  const [selectedCheckIds, setSelectedCheckIds] = useState<string[]>([])
  const [selectedMaturingIds, setSelectedMaturingIds] = useState<string[]>([])
  const [depositForm, setDepositForm] = useState({
    bank_account_id: "",
    bank_name: "",
    account_number: "",
    referencia: "",
    monto_efectivo: "",
    monto_menudo: "",
    monto_cheques: "",
  })

  const load = async () => {
    if (!companyId) return
    setLoading(true)
    try {
      const [data, cls, mat] = await Promise.all([
        api.distribuidora.rutaCaja.getDailySummary(companyId, fecha),
        api.distribuidora.rutaCaja.listGlobalClosings(companyId).catch(() => []),
        api.distribuidora.rutaCaja.listMaturingChecks(fecha).catch(() => ({ items: [] })),
      ])
      setSummary(data)
      setClosings(cls || [])
      setMaturing((mat as any)?.items || [])
    } catch {
      setSummary(null)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => { load() }, [companyId, fecha])

  const rutas = (summary?.rutas || []).filter(r => (r.sucursal || "1") === suc)
  const abiertas = summary?.abiertas_por_sucursal?.[suc] || 0
  const nombreSuc = (c: string) => sucursales.find(s => s.codigo === c)?.nombre || c
  const pendingChecks = summary?.pending_checks_al_dia || []
  const selectedChecksTotal = pendingChecks
    .filter(c => selectedCheckIds.includes(c.id))
    .reduce((s, c) => s + Number(c.monto || 0), 0)

  const toggleCheck = (id: string) =>
    setSelectedCheckIds(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])

  const toggleMaturing = (id: string) =>
    setSelectedMaturingIds(prev => prev.includes(id) ? prev.filter(x => x !== id) : [...prev, id])

  const handleSelectBank = (baId: string) => {
    const ba = (summary?.bank_accounts || []).find(b => b.id === baId)
    setDepositForm(f => ({
      ...f,
      bank_account_id: baId,
      bank_name: ba ? ba.banco : f.bank_name,
      account_number: ba ? ba.numero_cuenta : f.account_number,
    }))
  }

  const handleDeposit = async () => {
    if (!depositForm.referencia.trim()) {
      toast.error("El número de boleta es obligatorio")
      return
    }
    setDepositing(true)
    try {
      const pendingLiqIds = rutas
        .filter(r => !r.depositado)
        .map(r => r.liquidation_id)
        .filter(Boolean)

      await api.distribuidora.rutaCaja.createBankDeposit({
        company_id: companyId,
        fecha,
        sucursal: suc,
        bank_account_id: depositForm.bank_account_id || undefined,
        bank_name: depositForm.bank_name,
        account_number: depositForm.account_number,
        referencia: depositForm.referencia.trim(),
        monto_efectivo: Number(depositForm.monto_efectivo) || 0,
        monto_menudo: Number(depositForm.monto_menudo) || 0,
        monto_cheques: selectedCheckIds.length > 0 ? selectedChecksTotal : (Number(depositForm.monto_cheques) || 0),
        route_liquidation_ids: pendingLiqIds,
        cash_session_ids: [],
        check_ids: selectedCheckIds,
        created_by: user?.id || "",
      })
      toast.success("Depósito bancario registrado con asiento")
      setShowDepositModal(false)
      setSelectedCheckIds([])
      setDepositForm({ bank_account_id: "", bank_name: "", account_number: "", referencia: "", monto_efectivo: "", monto_menudo: "", monto_cheques: "" })
      load()
    } catch (e: any) {
      toast.error(e?.message || "Error al registrar depósito")
    } finally {
      setDepositing(false)
    }
  }

  const handleGlobalClose = async () => {
    setClosingGlobal(true)
    try {
      const res = await api.distribuidora.rutaCaja.globalClose({ fecha, sucursal: suc })
      toast.success(`Cierre Global #${res.grupo_numero} generado`)
      load()
    } catch (e: any) {
      toast.error(e?.message || "No se pudo ejecutar el cierre global")
    } finally {
      setClosingGlobal(false)
    }
  }

  const imprimir = async <T,>(pedir: () => Promise<T>, escribir: (w: Window, d: T) => void) => {
    const w = window.open("", "_blank")  // antes de pedir los datos: si no, el navegador la bloquea
    if (!w) { toast.error("El navegador bloqueó la ventana de impresión"); return }
    try { escribir(w, await pedir()) }
    catch (e: any) { w.close(); toast.error(e?.message || "No se pudo imprimir") }
  }

  const handleRevertClosing = async (id: string) => {
    const motivo = window.prompt("Se anulan los depósitos de este cierre (con su asiento) y las cajas y los cheques vuelven a quedar pendientes. ¿Por qué se revierte?")
    if (!motivo || !motivo.trim()) return
    try {
      await api.distribuidora.rutaCaja.revertGlobalClosing(id, motivo.trim())
      toast.success("Cierre global revertido")
      load()
    } catch (e: any) {
      toast.error(e?.message || "No se pudo revertir")
    }
  }

  const handleTransferMaturing = async () => {
    if (selectedMaturingIds.length === 0) return
    try {
      await api.distribuidora.rutaCaja.transferMaturedChecks(selectedMaturingIds)
      toast.success(`${selectedMaturingIds.length} cheque(s) transferido(s) a cheque al día`)
      setSelectedMaturingIds([])
      load()
    } catch (e: any) {
      toast.error(e?.message || "Error al transferir cheques")
    }
  }

  const handleBounceCheck = async (id: string) => {
    const motivo = window.prompt("Motivo de devolución del cheque:")
    if (!motivo || !motivo.trim()) return
    try {
      await api.distribuidora.rutaCaja.bounceCheck(id, motivo.trim())
      toast.success("Cheque marcado como devuelto; deuda actualizada")
      load()
    } catch (e: any) {
      toast.error(e?.message || "Error al marcar devuelto")
    }
  }

  const sumar = (k: "efectivo" | "cheques" | "pagares") => rutas.reduce((a, r) => a + r[k], 0)
  const retail = summary?.retail
  const ultimoActivo = (c: TreasuryGlobalClosing) => closings.find(x => x.estado === "cerrado" && x.sucursal === c.sucursal)?.id === c.id

  return (
    <div className="max-w-6xl mx-auto p-4 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-bold">Tesorería y Cierre Global</h1>
        <div className="flex flex-wrap items-center gap-2">
          <select name="sucursal" aria-label="Sucursal" value={suc} onChange={e => setSuc(e.target.value)} className="border rounded-lg px-3 py-1.5 text-sm">
            {(sucursales.length ? sucursales : [{ codigo: "1", nombre: "Casa Central" }]).map(s => <option key={s.codigo} value={s.codigo}>{s.nombre}</option>)}
          </select>
          <input
            type="date"
            value={fecha}
            onChange={e => setFecha(e.target.value)}
            className="border rounded-lg px-3 py-1.5 text-sm"
          />
          <button
            onClick={() => setShowDepositModal(true)}
            className="flex items-center gap-2 bg-blue-600 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-blue-700"
          >
            <Plus size={16} /> Registrar depósito
          </button>
          <button
            onClick={handleGlobalClose}
            disabled={closingGlobal || abiertas > 0}
            className="flex items-center gap-2 bg-emerald-600 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-emerald-700 disabled:opacity-50"
          >
            <Lock size={15} /> {closingGlobal ? "Cerrando..." : "Cierre Global"}
          </button>
        </div>
      </div>

      {abiertas > 0 && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 flex items-center gap-2 text-sm text-amber-800">
          <AlertTriangle size={16} />
          Hay {abiertas} caja(s) abierta(s) con movimientos en esta fecha en {nombreSuc(suc)}. El cierre global está bloqueado hasta cerrarlas.
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center h-48">
          <Loader2 className="animate-spin text-gray-400 w-8 h-8" />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <div className="rounded-xl border p-4 bg-blue-50">
              <p className="text-xs text-gray-500 mb-1">Total efectivo rutas</p>
              <p className="text-lg font-bold text-blue-700">{formatPYG(sumar("efectivo"))}</p>
            </div>
            <div className="rounded-xl border p-4 bg-purple-50">
              <p className="text-xs text-gray-500 mb-1">Cheques / pagarés</p>
              <p className="text-lg font-bold text-purple-700">{formatPYG(sumar("cheques") + sumar("pagares"))}</p>
            </div>
            <div className="rounded-xl border p-4 bg-amber-50">
              <p className="text-xs text-gray-500 mb-1">Cheques al día sin depositar</p>
              <p className="text-lg font-bold text-amber-700">{pendingChecks.length} ({formatPYG(pendingChecks.reduce((s, c) => s + c.monto, 0))})</p>
            </div>
            <div className="rounded-xl border p-4 bg-green-50">
              <p className="text-xs text-gray-500 mb-1">Salón / Retail ({retail?.session_count ?? 0})</p>
              <p className="text-lg font-bold text-green-700">{formatPYG(retail?.total_efectivo)}</p>
            </div>
          </div>

          <div>
            <h2 className="font-semibold text-gray-800 mb-2 flex items-center gap-2">
              <Truck size={16} className="text-gray-400" /> Resumen por cobrador
            </h2>
            {rutas.length === 0 ? (
              <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 text-center text-gray-500 text-sm">
                Sin liquidaciones autorizadas este día en {nombreSuc(suc)}.
              </div>
            ) : (
              <div className="rounded-lg border overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50">
                    <tr>
                      <th className="text-left px-4 py-2 text-xs font-medium text-gray-500">Cobrador</th>
                      <th className="text-right px-4 py-2 text-xs font-medium text-gray-500">Efectivo</th>
                      <th className="text-right px-4 py-2 text-xs font-medium text-gray-500">Cheques</th>
                      <th className="text-right px-4 py-2 text-xs font-medium text-gray-500">Pagarés</th>
                      <th className="text-right px-4 py-2 text-xs font-medium text-gray-500">Diferencia</th>
                      <th className="text-center px-4 py-2 text-xs font-medium text-gray-500">Depósito</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {rutas.map((r, i) => (
                      <tr key={i} className="hover:bg-gray-50">
                        <td className="px-4 py-2 font-medium text-gray-800">{r.cobrador_nombre || r.cobrador_id}</td>
                        <td className="px-4 py-2 text-right">{formatPYG(r.efectivo)}</td>
                        <td className="px-4 py-2 text-right">{formatPYG(r.cheques)}</td>
                        <td className="px-4 py-2 text-right">{formatPYG(r.pagares)}</td>
                        <td className={`px-4 py-2 text-right font-medium ${(r.diferencia || 0) < 0 ? "text-red-600" : "text-gray-700"}`}>
                          {formatPYG(r.diferencia)}
                        </td>
                        <td className="px-4 py-2 text-center">
                          <span className={`px-2 py-0.5 rounded text-xs font-medium ${r.depositado ? "bg-green-100 text-green-700" : "bg-yellow-100 text-yellow-700"}`}>
                            {r.depositado ? "Depositado" : "Pendiente"}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="grid md:grid-cols-2 gap-4">
            <div>
              <h2 className="font-semibold text-gray-800 mb-2 flex items-center gap-2">
                <Building2 size={16} className="text-gray-400" /> Cheques al día en cartera ({pendingChecks.length})
              </h2>
              <div className="rounded-lg border max-h-72 overflow-y-auto">
                {pendingChecks.length === 0 ? (
                  <p className="p-4 text-sm text-gray-500 text-center">Sin cheques al día pendientes de depósito.</p>
                ) : (
                  <table className="w-full text-xs">
                    <thead className="bg-gray-50 sticky top-0">
                      <tr>
                        <th className="p-2"></th>
                        <th className="text-left p-2">Número / Banco</th>
                        <th className="text-left p-2">Cliente</th>
                        <th className="text-right p-2">Monto</th>
                        <th className="p-2"></th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {pendingChecks.map(c => (
                        <tr key={c.id}>
                          <td className="p-2">
                            <input type="checkbox" checked={selectedCheckIds.includes(c.id)} onChange={() => toggleCheck(c.id)} />
                          </td>
                          <td className="p-2 font-medium">{c.numero} · {c.banco}</td>
                          <td className="p-2">{c.customer_name || "—"}</td>
                          <td className="p-2 text-right">{formatPYG(c.monto)}</td>
                          <td className="p-2">
                            <button onClick={() => handleBounceCheck(c.id)} className="text-red-600 hover:underline">Devuelto</button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              {selectedCheckIds.length > 0 && (
                <p className="text-xs text-blue-700 mt-1">
                  Seleccionados: {selectedCheckIds.length} cheque(s) · {formatPYG(selectedChecksTotal)}
                </p>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <h2 className="font-semibold text-gray-800 flex items-center gap-2">
                  <ArrowRightLeft size={16} className="text-gray-400" /> Cheques a plazo por vencer ({maturing.length})
                </h2>
                {selectedMaturingIds.length > 0 && (
                  <button
                    onClick={handleTransferMaturing}
                    className="text-xs bg-indigo-600 text-white px-2.5 py-1 rounded hover:bg-indigo-700"
                  >
                    Transferir ({selectedMaturingIds.length}) a al día
                  </button>
                )}
              </div>
              <div className="rounded-lg border max-h-72 overflow-y-auto">
                {maturing.length === 0 ? (
                  <p className="p-4 text-sm text-gray-500 text-center">Sin cheques a plazo vencidos hasta {fecha}.</p>
                ) : (
                  <table className="w-full text-xs">
                    <thead className="bg-gray-50 sticky top-0">
                      <tr>
                        <th className="p-2"></th>
                        <th className="text-left p-2">Vence</th>
                        <th className="text-left p-2">Número / Banco</th>
                        <th className="text-left p-2">Cliente</th>
                        <th className="text-right p-2">Monto</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {maturing.map(c => (
                        <tr key={c.id}>
                          <td className="p-2">
                            <input type="checkbox" checked={selectedMaturingIds.includes(c.id)} onChange={() => toggleMaturing(c.id)} />
                          </td>
                          <td className="p-2 whitespace-nowrap">{formatDate(c.fecha_vencimiento)}</td>
                          <td className="p-2 font-medium">{c.numero} · {c.banco}</td>
                          <td className="p-2">{c.customer_name || "—"}</td>
                          <td className="p-2 text-right">{formatPYG(c.monto)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>

          {!!summary?.deposits?.length && (
            <div>
              <h2 className="font-semibold text-gray-800 mb-2">Depósitos del día</h2>
              <div className="rounded-lg border overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50"><tr>{["Boleta", "Banco", "Cuenta", "Efectivo", "Cheques", ""].map((h, i) => <th key={i} className={`px-3 py-2 text-xs text-gray-500 ${i === 3 || i === 4 ? "text-right" : "text-left"}`}>{h}</th>)}</tr></thead>
                  <tbody className="divide-y">
                    {summary.deposits.map(d => (
                      <tr key={d.id}>
                        <td className="px-3 py-2 font-medium">{d.referencia}</td><td className="px-3 py-2">{d.bank_name}</td><td className="px-3 py-2">{d.account_number}</td>
                        <td className="px-3 py-2 text-right">{formatPYG(d.monto_efectivo + d.monto_menudo)}</td><td className="px-3 py-2 text-right">{formatPYG(d.monto_cheques)}</td>
                        <td className="px-3 py-2 text-right"><button onClick={() => imprimir(() => api.distribuidora.rutaCaja.boletaDeposito(d.id), escribirBoleta)} className="text-xs text-blue-600 hover:underline">Imprimir boleta</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div>
            <h2 className="font-semibold text-gray-800 mb-2">Últimos cierres globales</h2>
            {closings.length === 0 ? (
              <div className="rounded-lg border bg-gray-50 p-4 text-sm text-gray-500 text-center">Sin cierres globales registrados aún.</div>
            ) : (
              <div className="rounded-lg border overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="bg-gray-50">
                    <tr>
                      <th className="text-left px-3 py-2 text-xs text-gray-500">Grupo</th>
                      <th className="text-left px-3 py-2 text-xs text-gray-500">Fecha</th>
                      <th className="text-left px-3 py-2 text-xs text-gray-500">Suc.</th>
                      <th className="text-right px-3 py-2 text-xs text-gray-500">Efectivo</th>
                      <th className="text-right px-3 py-2 text-xs text-gray-500">Cheques</th>
                      <th className="text-right px-3 py-2 text-xs text-gray-500">Depositado</th>
                      <th className="text-center px-3 py-2 text-xs text-gray-500">Estado</th>
                      <th className="px-3 py-2"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {closings.map(c => (
                      <tr key={c.id}>
                        <td className="px-3 py-2 font-medium">#{c.grupo_numero}</td>
                        <td className="px-3 py-2">{c.fecha}</td>
                        <td className="px-3 py-2">{nombreSuc(c.sucursal)}</td>
                        <td className="px-3 py-2 text-right">{formatPYG(c.total_efectivo)}</td>
                        <td className="px-3 py-2 text-right">{formatPYG(c.total_cheques)}</td>
                        <td className="px-3 py-2 text-right">{formatPYG(c.total_depositado)}</td>
                        <td className="px-3 py-2 text-center">
                          <span className={`px-2 py-0.5 rounded text-xs ${c.estado === "cerrado" ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"}`}>
                            {c.estado}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right whitespace-nowrap">
                          <button onClick={() => imprimir(() => api.distribuidora.rutaCaja.planillaCierreGlobal(c.id), escribirCierre)} className="mr-3 text-xs text-blue-600 hover:underline">Imprimir</button>
                          {ultimoActivo(c) && (
                            <button onClick={() => handleRevertClosing(c.id)} className="text-xs text-red-600 hover:underline inline-flex items-center gap-1">
                              <RotateCcw size={12} /> Revertir
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}

      {showDepositModal && (
        <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
          <div className="bg-white rounded-xl w-full max-w-md space-y-4 p-5">
            <h2 className="text-lg font-bold flex items-center gap-2">
              <DollarSign size={18} className="text-blue-600" /> Registrar depósito bancario
            </h2>
            <div className="space-y-3">
              <div>
                <label className="text-sm font-medium text-gray-700">Cuenta bancaria</label>
                <select
                  value={depositForm.bank_account_id}
                  onChange={e => handleSelectBank(e.target.value)}
                  className="mt-1 w-full border rounded-lg px-3 py-2 text-sm"
                >
                  <option value="">Seleccionar cuenta...</option>
                  {(summary?.bank_accounts || []).map(b => (
                    <option key={b.id} value={b.id}>{b.banco} — {b.numero_cuenta}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-sm font-medium text-gray-700">N° de boleta *</label>
                <input
                  value={depositForm.referencia}
                  onChange={e => setDepositForm(f => ({ ...f, referencia: e.target.value }))}
                  className="mt-1 w-full border rounded-lg px-3 py-2 text-sm"
                  placeholder="Ej. BOL-000123"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="text-xs font-medium text-gray-700">Efectivo (Gs)</label>
                  <input type="number" value={depositForm.monto_efectivo} onChange={e => setDepositForm(f => ({ ...f, monto_efectivo: e.target.value }))} className="mt-1 w-full border rounded-lg px-2 py-1.5 text-sm" placeholder="0" />
                </div>
                <div>
                  <label className="text-xs font-medium text-gray-700">Menudo (Gs)</label>
                  <input type="number" value={depositForm.monto_menudo} onChange={e => setDepositForm(f => ({ ...f, monto_menudo: e.target.value }))} className="mt-1 w-full border rounded-lg px-2 py-1.5 text-sm" placeholder="0" />
                </div>
                <div>
                  <label className="text-xs font-medium text-gray-700">Cheques (Gs)</label>
                  <input
                    type="number"
                    value={selectedCheckIds.length > 0 ? String(selectedChecksTotal) : depositForm.monto_cheques}
                    disabled={selectedCheckIds.length > 0}
                    onChange={e => setDepositForm(f => ({ ...f, monto_cheques: e.target.value }))}
                    className="mt-1 w-full border rounded-lg px-2 py-1.5 text-sm disabled:bg-gray-100"
                    placeholder="0"
                  />
                </div>
              </div>
              {selectedCheckIds.length > 0 && (
                <p className="text-xs text-blue-700">Incluye {selectedCheckIds.length} cheque(s) al día seleccionado(s).</p>
              )}
            </div>
            <div className="flex gap-3 pt-2">
              <button onClick={() => setShowDepositModal(false)} className="flex-1 border rounded-lg py-2 text-sm font-medium text-gray-700 hover:bg-gray-50">
                Cancelar
              </button>
              <button
                onClick={handleDeposit}
                disabled={depositing || !depositForm.bank_name || !depositForm.account_number || !depositForm.referencia.trim()}
                className="flex-1 bg-blue-600 text-white rounded-lg py-2 text-sm font-medium hover:bg-blue-700 disabled:opacity-50 flex items-center justify-center gap-2"
              >
                {depositing && <Loader2 size={14} className="animate-spin" />}
                Registrar
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
