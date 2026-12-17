import { useEffect, useState } from "react"
import { client } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import {
  Activity,
  Calculator,
  Edit2,
  Loader2,
  Plus,
  Power,
  ShieldAlert,
  Trash2,
} from "lucide-react"

interface CargoConfig {
  id: number
  activo: boolean
  id_producto: number
  porcentaje_default: number | string
  updated_at?: string | null
  updated_by?: string | null
  target_host: string
  target_port: number
  target_env: string
}

interface CargoRegla {
  id: number
  nombre: string
  prioridad: number
  id_cliente?: string | null
  grupo_cliente?: number | null
  id_tipo_venta?: number | null
  id_deposito?: number | null
  canal: "ALL" | "PREVENTA" | "SALON"
  zona_ruta?: string | null
  monto_min?: number | string | null
  monto_max?: number | string | null
  porcentaje: number | string
  activo: boolean
}

interface CargoSimularOut {
  activo: boolean
  regla_id?: number | null
  regla_nombre?: string | null
  porcentaje_aplicado: number | string
  monto_base: number
  monto_cargo: number
  iva_10: number
  gravada_10: number
  total_final: number
}

interface CargoLog {
  id: number
  canal: string
  id_pedido?: number | null
  id_venta?: number | null
  numfac?: string | null
  id_cliente?: string | null
  regla_id?: number | null
  porcentaje_aplicado: number | string
  base_calculo: number | string
  monto_cargo: number | string
  estado: string
  mensaje?: string | null
  created_at: string
}

interface ResumenContable {
  desde: string
  hasta: string
  id_producto: number
  cuenta_destino: number
  facturas_count: number
  total_bruto: number
  neto_gravado_10: number
  iva_10: number
  asiento_reclasificacion: {
    codicuent: number
    concepto: string
    debe: number
    haber: number
  }[]
}

interface SimularEmisionOut {
  id_pedido: number
  id_facventas: number
  numfac: string
  cdc_simulado: string
  monto_base: number
  monto_cargo: number
  total_factura: number
  items: {
    id_producto: string
    codigo: string
    nombre: string
    cantidad: number
    precio_unitario: number
    subtotal: number
  }[]
  asientos: {
    codicuent: number
    concepto: string
    debe: number
    haber: number
  }[]
  txt_sicfe: string
}

interface Catalogos {
  depositos: { id: number; nombre: string }[]
  listas: number[]
  zonas: string[]
}

interface ClienteItem {
  id: string
  nombre: string
  ruc?: string | null
  dv?: string | null
  lista?: number | null
  zona?: string | null
}

const BASE = "/v1/distribuidora/cargos-columbia"
const formatPYG = (n?: number | string | null) =>
  `Gs ${Number(n || 0).toLocaleString("es-PY")}`

export default function CargosColumbiaPage() {
  const { user } = useAuth()
  const toast = useToast()

  const [config, setConfig] = useState<CargoConfig | null>(null)
  const [reglas, setReglas] = useState<CargoRegla[]>([])
  const [logs, setLogs] = useState<CargoLog[]>([])
  const [catalogos, setCatalogos] = useState<Catalogos>({ depositos: [], listas: [], zonas: [] })
  const [clientesSugeridos, setClientesSugeridos] = useState<ClienteItem[]>([])
  const [clienteQuery, setClienteQuery] = useState("")
  const [editingId, setEditingId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)
  const [savingConfig, setSavingConfig] = useState(false)
  const [defaultPct, setDefaultPct] = useState("0")

  // Nueva regla
  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({
    nombre: "",
    prioridad: "100",
    id_cliente: "",
    grupo_cliente: "",
    id_tipo_venta: "",
    id_deposito: "",
    canal: "ALL" as "ALL" | "PREVENTA" | "SALON",
    zona_ruta: "",
    monto_min: "",
    monto_max: "",
    porcentaje: "2.50",
  })

  // Simulador
  const [simIn, setSimIn] = useState({
    id_cliente: "",
    id_tipo_venta: "1",
    id_deposito: "1",
    canal: "PREVENTA" as "PREVENTA" | "SALON",
    monto_base: "1000000",
  })
  const [simOut, setSimOut] = useState<CargoSimularOut | null>(null)

  const today = new Date().toISOString().split("T")[0]
  const [desde, setDesde] = useState(today.slice(0, 8) + "01")
  const [hasta, setHasta] = useState(today)
  const [resumen, setResumen] = useState<ResumenContable | null>(null)
  const [emisionLoading, setEmisionLoading] = useState(false)
  const [emisionOut, setEmisionOut] = useState<SimularEmisionOut | null>(null)
  const [prodQuery, setProdQuery] = useState("")
  const [prodSugeridos, setProdSugeridos] = useState<
    { id: number; codigo: string; nombre: string; impuesto: number; precio: number }[]
  >([])
  const [carritoPractica, setCarritoPractica] = useState<
    { id_producto: string; codigo: string; nombre: string; impuesto: number; cantidad: number; precio_unitario: number }[]
  >([])

  const handleBuscarProductos = async (q: string) => {
    setProdQuery(q)
    if (q.trim().length < 2) {
      setProdSugeridos([])
      return
    }
    try {
      const res = await client.get<
        { id: number; codigo: string; nombre: string; impuesto: number; precio: number }[]
      >(`${BASE}/productos?q=${encodeURIComponent(q)}`)
      setProdSugeridos(res)
    } catch {
      setProdSugeridos([])
    }
  }

  const handleSimularEmision = async () => {
    setEmisionLoading(true)
    try {
      const res = await client.post<SimularEmisionOut>(`${BASE}/simular-emision-sandbox`, {
        id_cliente: simIn.id_cliente.trim() || "1286",
        id_tipo_venta: Number(simIn.id_tipo_venta),
        id_deposito: Number(simIn.id_deposito || 1),
        monto_base: Number(simIn.monto_base || 1000000),
        items:
          carritoPractica.length > 0
            ? carritoPractica.map((c) => ({
                id_producto: c.id_producto,
                cantidad: c.cantidad,
                precio_unitario: c.precio_unitario,
              }))
            : null,
      })
      setEmisionOut(res)
      toast.success(`Factura sandbox #${res.numfac} generada (sin enviar a SIFEN)`)
      loadAll()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Error al simular emisión")
    } finally {
      setEmisionLoading(false)
    }
  }

  const loadResumen = async (d = desde, h = hasta) => {
    try {
      const res = await client.get<ResumenContable>(
        `${BASE}/resumen-contable?desde=${d}&hasta=${h}`
      )
      setResumen(res)
    } catch {
      // ignore initial if empty
    }
  }

  const loadAll = async () => {
    try {
      const [cfg, rgs, lgs, cats] = await Promise.all([
        client.get<CargoConfig>(`${BASE}/config`),
        client.get<CargoRegla[]>(`${BASE}/reglas`),
        client.get<CargoLog[]>(`${BASE}/logs?limit=50`),
        client.get<Catalogos>(`${BASE}/catalogos`).catch(() => ({ depositos: [], listas: [], zonas: [] })),
      ])
      setConfig(cfg)
      setDefaultPct(String(cfg.porcentaje_default ?? "0"))
      setReglas(rgs)
      setLogs(lgs)
      setCatalogos(cats)
      await loadResumen()
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : "Error al cargar configuración de Columbia")
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleToggleActivo = async () => {
    if (!config) return
    setSavingConfig(true)
    try {
      const next = await client.put<CargoConfig>(`${BASE}/config`, {
        activo: !config.activo,
        porcentaje_default: Number(defaultPct || 0),
        updated_by: user?.email || "admin",
      })
      setConfig(next)
      toast.success(next.activo ? "Cargo automático ACTIVADO" : "Cargo automático APAGADO (revertido)")
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : "No se pudo actualizar el interruptor")
    } finally {
      setSavingConfig(false)
    }
  }

  const handleSaveDefaultPct = async () => {
    if (!config) return
    setSavingConfig(true)
    try {
      const next = await client.put<CargoConfig>(`${BASE}/config`, {
        activo: config.activo,
        porcentaje_default: Number(defaultPct || 0),
        updated_by: user?.email || "admin",
      })
      setConfig(next)
      toast.success("Porcentaje default actualizado en Columbia")
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : "Error al guardar porcentaje default")
    } finally {
      setSavingConfig(false)
    }
  }

  const emptyForm = {
    nombre: "",
    prioridad: "100",
    id_cliente: "",
    grupo_cliente: "",
    id_tipo_venta: "",
    id_deposito: "",
    canal: "ALL" as "ALL" | "PREVENTA" | "SALON",
    zona_ruta: "",
    monto_min: "",
    monto_max: "",
    porcentaje: "2.50",
  }

  const handleSaveRegla = async (e: React.FormEvent) => {
    e.preventDefault()
    const payload = {
      nombre: form.nombre.trim(),
      prioridad: Number(form.prioridad || 100),
      id_cliente: form.id_cliente.trim() || null,
      grupo_cliente: form.grupo_cliente ? Number(form.grupo_cliente) : null,
      id_tipo_venta: form.id_tipo_venta ? Number(form.id_tipo_venta) : null,
      id_deposito: form.id_deposito ? Number(form.id_deposito) : null,
      canal: form.canal,
      zona_ruta: form.zona_ruta.trim() || null,
      monto_min: form.monto_min ? Number(form.monto_min) : null,
      monto_max: form.monto_max ? Number(form.monto_max) : null,
      porcentaje: Number(form.porcentaje || 0),
      activo: true,
    }
    try {
      if (editingId) {
        await client.put(`${BASE}/reglas/${editingId}`, payload)
        toast.success("Regla actualizada y sincronizada")
      } else {
        await client.post(`${BASE}/reglas`, payload)
        toast.success("Regla creada y sincronizada")
      }
      setShowForm(false)
      setEditingId(null)
      setForm(emptyForm)
      loadAll()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Error al guardar regla")
    }
  }

  const handleEditRegla = (r: CargoRegla) => {
    setEditingId(r.id)
    setForm({
      nombre: r.nombre,
      prioridad: String(r.prioridad),
      id_cliente: r.id_cliente || "",
      grupo_cliente: r.grupo_cliente != null ? String(r.grupo_cliente) : "",
      id_tipo_venta: r.id_tipo_venta != null ? String(r.id_tipo_venta) : "",
      id_deposito: r.id_deposito != null ? String(r.id_deposito) : "",
      canal: r.canal,
      zona_ruta: r.zona_ruta || "",
      monto_min: r.monto_min != null ? String(r.monto_min) : "",
      monto_max: r.monto_max != null ? String(r.monto_max) : "",
      porcentaje: String(r.porcentaje),
    })
    setShowForm(true)
  }

  const applyPreset = (preset: "exento" | "credito" | "deposito" | "escala" | "salon" | "zona") => {
    setEditingId(null)
    setShowForm(true)
    if (preset === "exento") {
      setForm({ ...emptyForm, nombre: "Cliente Exento (0%)", prioridad: "10", porcentaje: "0.00" })
    } else if (preset === "credito") {
      setForm({ ...emptyForm, nombre: "Ventas a Crédito", prioridad: "30", id_tipo_venta: "2", porcentaje: "3.00" })
    } else if (preset === "deposito") {
      setForm({ ...emptyForm, nombre: "Sucursal / Depósito específico", prioridad: "40", id_deposito: String(catalogos.depositos[0]?.id ?? 1), porcentaje: "2.00" })
    } else if (preset === "escala") {
      setForm({ ...emptyForm, nombre: "Escala Monto >= 5.000.000", prioridad: "20", monto_min: "5000000", porcentaje: "1.50" })
    } else if (preset === "salon") {
      setForm({ ...emptyForm, nombre: "Canal Salón / Mostrador", prioridad: "50", canal: "SALON", porcentaje: "1.00" })
    } else if (preset === "zona") {
      setForm({ ...emptyForm, nombre: "Por Zona / Ruta", prioridad: "60", zona_ruta: catalogos.zonas[0] || "", porcentaje: "2.50" })
    }
  }

  const handleSearchClientes = async (q: string) => {
    setClienteQuery(q)
    if (q.trim().length < 2) {
      setClientesSugeridos([])
      return
    }
    try {
      const res = await client.get<ClienteItem[]>(`${BASE}/clientes?q=${encodeURIComponent(q)}`)
      setClientesSugeridos(res)
    } catch {
      setClientesSugeridos([])
    }
  }

  const handleDeleteRegla = async (id: number) => {
    try {
      await client.delete(`${BASE}/reglas/${id}`)
      toast.success("Regla eliminada")
      loadAll()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Error al eliminar regla")
    }
  }

  const handleSimular = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const res = await client.post<CargoSimularOut>(`${BASE}/simular`, {
        id_cliente: simIn.id_cliente.trim() || null,
        id_tipo_venta: Number(simIn.id_tipo_venta),
        id_deposito: Number(simIn.id_deposito || 1),
        canal: simIn.canal,
        monto_base: Number(simIn.monto_base || 0),
      })
      setSimOut(res)
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Error al simular")
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center p-16">
        <Loader2 className="h-8 w-8 animate-spin text-emerald-600" />
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-6">
      {/* Header + Target Banner */}
      <div className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm md:flex-row md:items-center md:justify-between">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-bold text-slate-900">
              Cargos Logísticos y Administrativos (Columbia)
            </h1>
            {config && (
              <span
                className={`rounded-full px-3 py-1 text-xs font-semibold ${
                  config.target_env === "SANDBOX"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-red-100 text-red-800"
                }`}
              >
                {config.target_env} ({config.target_host}:{config.target_port})
              </span>
            )}
          </div>
          <p className="mt-1 text-sm text-slate-600">
            Producto ID #{config?.id_producto ?? "-"} · SERVICIOS LOGISTICOS Y ADMINISTRATIVOS (IVA 10% incluido)
          </p>
        </div>

        {/* Master Kill Switch */}
        <div className="flex items-center gap-4">
          <button
            onClick={handleToggleActivo}
            disabled={savingConfig}
            className={`inline-flex items-center gap-2 rounded-lg px-5 py-3 text-sm font-bold text-white shadow-sm transition ${
              config?.activo
                ? "bg-emerald-600 hover:bg-emerald-700"
                : "bg-slate-600 hover:bg-slate-700"
            }`}
          >
            <Power className="h-4 w-4" />
            {config?.activo ? "ACTIVO (ON)" : "APAGADO (OFF)"}
          </button>
        </div>
      </div>

      {/* Default % + Simulador */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center gap-2 text-lg font-semibold text-slate-800">
            <ShieldAlert className="h-5 w-5 text-emerald-600" />
            Porcentaje Default (sin regla específica)
          </div>
          <div className="flex items-end gap-3">
            <div className="flex-1">
              <label className="block text-xs font-medium text-slate-600">Porcentaje (%)</label>
              <input
                type="number"
                step="0.01"
                min="0"
                max="100"
                value={defaultPct}
                onChange={(e) => setDefaultPct(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button
              onClick={handleSaveDefaultPct}
              disabled={savingConfig}
              className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-800"
            >
              Guardar Default
            </button>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-4 flex items-center gap-2 text-lg font-semibold text-slate-800">
            <Calculator className="h-5 w-5 text-emerald-600" />
            Simulador de Cálculo
          </div>
          <form onSubmit={handleSimular} className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <input
              placeholder="ID Cliente (opc)"
              value={simIn.id_cliente}
              onChange={(e) => setSimIn({ ...simIn, id_cliente: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <select
              value={simIn.id_tipo_venta}
              onChange={(e) => setSimIn({ ...simIn, id_tipo_venta: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="1">Contado</option>
              <option value="2">Crédito</option>
            </select>
            <select
              value={simIn.id_deposito}
              onChange={(e) => setSimIn({ ...simIn, id_deposito: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              {catalogos.depositos.length > 0 ? (
                catalogos.depositos.map((d) => (
                  <option key={d.id} value={String(d.id)}>{d.id} - {d.nombre}</option>
                ))
              ) : (
                <option value="1">1 - Central</option>
              )}
            </select>
            <select
              value={simIn.canal}
              onChange={(e) => setSimIn({ ...simIn, canal: e.target.value as "PREVENTA" | "SALON" })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            >
              <option value="PREVENTA">Preventa</option>
              <option value="SALON">Salón</option>
            </select>
            <input
              type="number"
              placeholder="Monto Base Gs"
              value={simIn.monto_base}
              onChange={(e) => setSimIn({ ...simIn, monto_base: e.target.value })}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
            <button
              type="submit"
              className="col-span-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 sm:col-span-5"
            >
              Simular Cargo
            </button>
          </form>
          {simOut && (
            <div className="mt-4 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">
              <div>
                <strong>Estado:</strong> {simOut.activo ? "ACTIVO" : "APAGADO"} ·{" "}
                <strong>Regla:</strong> {simOut.regla_nombre || "-"} ({simOut.porcentaje_aplicado}%)
              </div>
              <div className="mt-1">
                <strong>Cargo:</strong> {formatPYG(simOut.monto_cargo)} (IVA 10%: {formatPYG(simOut.iva_10)}) ·{" "}
                <strong>Total Final:</strong> {formatPYG(simOut.total_final)}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Reglas por prioridad */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">Escenarios y Reglas por Prioridad (menor número gana)</h2>
            <p className="text-xs text-slate-500">
              Combiná múltiples escenarios: cliente exento (0%), Contado vs Crédito, sucursal/depósito, escala de monto, canal o zona.
            </p>
          </div>
          <button
            onClick={() => {
              setEditingId(null)
              setForm(emptyForm)
              setShowForm(!showForm)
            }}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
          >
            <Plus className="h-4 w-4" />
            Nueva Regla
          </button>
        </div>

        {/* Presets rápidos de escenarios */}
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-slate-500">Escenarios rápidos:</span>
          <button type="button" onClick={() => applyPreset("exento")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Cliente Exento (0%)</button>
          <button type="button" onClick={() => applyPreset("credito")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Crédito vs Contado</button>
          <button type="button" onClick={() => applyPreset("deposito")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Por Sucursal / Depósito</button>
          <button type="button" onClick={() => applyPreset("escala")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Escala de Monto</button>
          <button type="button" onClick={() => applyPreset("salon")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Canal Salón / Preventa</button>
          <button type="button" onClick={() => applyPreset("zona")} className="rounded-full border border-slate-300 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100">+ Por Zona / Ruta</button>
        </div>

        {showForm && (
          <form onSubmit={handleSaveRegla} className="mb-6 grid grid-cols-2 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4 md:grid-cols-4">
            <input
              required
              placeholder="Nombre escenario / regla"
              value={form.nombre}
              onChange={(e) => setForm({ ...form, nombre: e.target.value })}
              className="col-span-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            />
            <input
              type="number"
              required
              placeholder="Prioridad (ej. 10)"
              value={form.prioridad}
              onChange={(e) => setForm({ ...form, prioridad: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            />
            <input
              type="number"
              step="0.01"
              required
              placeholder="Porcentaje %"
              value={form.porcentaje}
              onChange={(e) => setForm({ ...form, porcentaje: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            />

            {/* Buscador cliente + ID directo */}
            <div className="relative col-span-2">
              <input
                placeholder="Buscar cliente por nombre/RUC o escribir ID..."
                value={form.id_cliente || clienteQuery}
                onChange={(e) => {
                  setForm({ ...form, id_cliente: e.target.value })
                  handleSearchClientes(e.target.value)
                }}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              />
              {clientesSugeridos.length > 0 && (
                <div className="absolute z-20 mt-1 max-h-48 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg">
                  {clientesSugeridos.map((c) => (
                    <button
                      type="button"
                      key={c.id}
                      onClick={() => {
                        setForm({ ...form, id_cliente: c.id })
                        setClienteQuery(`${c.id} - ${c.nombre}`)
                        setClientesSugeridos([])
                      }}
                      className="block w-full px-3 py-1.5 text-left text-xs hover:bg-emerald-50"
                    >
                      <strong>{c.id}</strong> — {c.nombre} {c.ruc ? `(RUC ${c.ruc})` : ""}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <select
              value={form.grupo_cliente}
              onChange={(e) => setForm({ ...form, grupo_cliente: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Grupo/Lista: Todos</option>
              {catalogos.listas.map((l) => (
                <option key={l} value={String(l)}>Lista / Grupo {l}</option>
              ))}
            </select>

            <select
              value={form.id_tipo_venta}
              onChange={(e) => setForm({ ...form, id_tipo_venta: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Condición: Todas</option>
              <option value="1">Contado</option>
              <option value="2">Crédito</option>
            </select>

            <select
              value={form.canal}
              onChange={(e) => setForm({ ...form, canal: e.target.value as "ALL" | "PREVENTA" | "SALON" })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="ALL">Canal: Todos</option>
              <option value="PREVENTA">Preventa</option>
              <option value="SALON">Salón</option>
            </select>

            <select
              value={form.id_deposito}
              onChange={(e) => setForm({ ...form, id_deposito: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Depósito/Sucursal: Todos</option>
              {catalogos.depositos.map((d) => (
                <option key={d.id} value={String(d.id)}>{d.id} - {d.nombre}</option>
              ))}
            </select>

            <select
              value={form.zona_ruta}
              onChange={(e) => setForm({ ...form, zona_ruta: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="">Zona/Ruta: Todas</option>
              {catalogos.zonas.map((z) => (
                <option key={z} value={z}>{z}</option>
              ))}
            </select>

            <input
              type="number"
              placeholder="Monto Mín Gs (opc)"
              value={form.monto_min}
              onChange={(e) => setForm({ ...form, monto_min: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            />
            <input
              type="number"
              placeholder="Monto Máx Gs (opc)"
              value={form.monto_max}
              onChange={(e) => setForm({ ...form, monto_max: e.target.value })}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            />
            <div className="col-span-2 flex justify-end gap-2 md:col-span-4">
              <button
                type="button"
                onClick={() => {
                  setShowForm(false)
                  setEditingId(null)
                }}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm"
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white"
              >
                {editingId ? "Actualizar Regla" : "Guardar Regla"}
              </button>
            </div>
          </form>
        )}

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Prio</th>
                <th className="py-2 pr-3">Nombre</th>
                <th className="py-2 pr-3">Canal</th>
                <th className="py-2 pr-3">Filtros</th>
                <th className="py-2 pr-3">%</th>
                <th className="py-2 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {reglas.map((r) => (
                <tr key={r.id}>
                  <td className="py-2.5 pr-3 font-mono font-semibold">{r.prioridad}</td>
                  <td className="py-2.5 pr-3 font-medium text-slate-900">{r.nombre}</td>
                  <td className="py-2.5 pr-3">{r.canal}</td>
                  <td className="py-2.5 pr-3 text-xs text-slate-600">
                    {[
                      r.id_cliente ? `Cli:${r.id_cliente}` : null,
                      r.grupo_cliente != null ? `Grupo:${r.grupo_cliente}` : null,
                      r.id_tipo_venta ? (r.id_tipo_venta === 1 ? "Contado" : "Crédito") : null,
                      r.id_deposito != null ? `Dep:${r.id_deposito}` : null,
                      r.zona_ruta ? `Zona:${r.zona_ruta}` : null,
                      r.monto_min != null ? `>=${r.monto_min}` : null,
                      r.monto_max != null ? `<=${r.monto_max}` : null,
                    ]
                      .filter(Boolean)
                      .join(" · ") || "Todos"}
                  </td>
                  <td className="py-2.5 pr-3 font-bold text-emerald-700">{r.porcentaje}%</td>
                  <td className="py-2.5 text-right">
                    <button
                      onClick={() => handleEditRegla(r)}
                      className="mr-1 rounded p-1 text-slate-600 hover:bg-slate-100"
                      title="Editar regla"
                    >
                      <Edit2 className="h-4 w-4" />
                    </button>
                    <button
                      onClick={() => handleDeleteRegla(r.id)}
                      className="rounded p-1 text-red-600 hover:bg-red-50"
                      title="Eliminar regla"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
              {reglas.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-slate-500">
                    No hay reglas configuradas; se aplicará el porcentaje default.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Resumen Contable & Reclasificación */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">
              Resumen Contable y Reclasificación (Cuenta 3112 → {resumen?.cuenta_destino ?? 31113})
            </h2>
            <p className="text-xs text-slate-500">
              Totales facturados bajo el ítem SERVICIOS LOGISTICOS Y ADMINISTRATIVOS para separar en Contabilidad.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="date"
              value={desde}
              onChange={(e) => setDesde(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="date"
              value={hasta}
              onChange={(e) => setHasta(e.target.value)}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <button
              onClick={() => loadResumen(desde, hasta)}
              className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Consultar
            </button>
          </div>
        </div>

        {resumen && (
          <>
            <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Facturas con cargo</div>
                <div className="text-xl font-bold text-slate-900">{resumen.facturas_count}</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">Total Cobrado (Bruto)</div>
                <div className="text-xl font-bold text-slate-900">{formatPYG(resumen.total_bruto)}</div>
              </div>
              <div className="rounded-lg bg-emerald-50 p-3">
                <div className="text-xs text-emerald-700">Neto Servicios (Cta {resumen.cuenta_destino})</div>
                <div className="text-xl font-bold text-emerald-800">{formatPYG(resumen.neto_gravado_10)}</div>
              </div>
              <div className="rounded-lg bg-slate-50 p-3">
                <div className="text-xs text-slate-500">IVA 10% Débito Fiscal</div>
                <div className="text-xl font-bold text-slate-900">{formatPYG(resumen.iva_10)}</div>
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 uppercase text-slate-500">
                  <tr>
                    <th className="py-2 pr-3">Cuenta</th>
                    <th className="py-2 pr-3">Concepto Asiento Reclasificación</th>
                    <th className="py-2 pr-3 text-right">Debe</th>
                    <th className="py-2 text-right">Haber</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {resumen.asiento_reclasificacion.map((a) => (
                    <tr key={a.codicuent}>
                      <td className="py-2 pr-3 font-mono font-semibold">{a.codicuent}</td>
                      <td className="py-2 pr-3">{a.concepto}</td>
                      <td className="py-2 pr-3 text-right">{a.debe > 0 ? formatPYG(a.debe) : "-"}</td>
                      <td className="py-2 text-right">{a.haber > 0 ? formatPYG(a.haber) : "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {/* Simulador E2E Legacy + TXT SICFE (Solo Sandbox) */}
      {config?.target_env === "SANDBOX" && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-6 shadow-sm">
          <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">
                Simulador E2E Legacy: Pedido → Factura → Asiento → TXT SICFE (Solo Sandbox)
              </h2>
              <p className="text-xs text-slate-600">
                Dispara una venta real en el sandbox usando los parámetros del Simulador (sin enviar a SET/SIFEN).
              </p>
            </div>
            <button
              onClick={handleSimularEmision}
              disabled={emisionLoading}
              className="inline-flex items-center gap-2 rounded-lg bg-amber-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
            >
              {emisionLoading && <Loader2 className="h-4 w-4 animate-spin" />}
              {carritoPractica.length > 0
                ? `Disparar Factura (${carritoPractica.length} ítems)`
                : "Disparar Venta Ejemplo en Sandbox"}
            </button>
          </div>

          {/* Constructor de factura con productos reales de Columbia */}
          <div className="mb-4 rounded-lg border border-amber-200 bg-white p-4 shadow-sm">
            <div className="mb-2 text-xs font-bold uppercase text-slate-600">
              Practicar con productos reales de Columbia (opcional; si queda vacío usa monto base del simulador)
            </div>
            <div className="relative mb-3">
              <input
                placeholder="Buscar producto por nombre o código (ej. COCA, NIVEA, LECHE)..."
                value={prodQuery}
                onChange={(e) => handleBuscarProductos(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              {prodSugeridos.length > 0 && (
                <div className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg">
                  {prodSugeridos.map((p) => (
                    <button
                      type="button"
                      key={p.id}
                      onClick={() => {
                        setCarritoPractica((prev) => [
                          ...prev,
                          {
                            id_producto: String(p.id),
                            codigo: p.codigo,
                            nombre: p.nombre,
                            impuesto: p.impuesto,
                            cantidad: 1,
                            precio_unitario: Number(p.precio || 10000),
                          },
                        ])
                        setProdQuery("")
                        setProdSugeridos([])
                      }}
                      className="flex w-full items-center justify-between px-3 py-2 text-left text-xs hover:bg-amber-50"
                    >
                      <span>
                        <strong>{p.codigo}</strong> — {p.nombre} <span className="text-slate-400">(IVA {p.impuesto}%)</span>
                      </span>
                      <span className="font-semibold text-emerald-700">{formatPYG(p.precio)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            {carritoPractica.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b text-slate-500">
                      <th className="py-1">Producto</th>
                      <th className="py-1">IVA</th>
                      <th className="py-1 w-24">Cant.</th>
                      <th className="py-1 w-32">Precio Gs</th>
                      <th className="py-1 text-right">Subtotal</th>
                      <th className="py-1 text-right">Quitar</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {carritoPractica.map((c, idx) => (
                      <tr key={idx}>
                        <td className="py-1.5 font-medium">{c.codigo} — {c.nombre}</td>
                        <td className="py-1.5">{c.impuesto}%</td>
                        <td className="py-1.5">
                          <input
                            type="number"
                            min="1"
                            step="1"
                            value={c.cantidad}
                            onChange={(e) => {
                              const val = Math.max(1, Number(e.target.value || 1))
                              setCarritoPractica((prev) =>
                                prev.map((item, i) => (i === idx ? { ...item, cantidad: val } : item))
                              )
                            }}
                            className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="py-1.5">
                          <input
                            type="number"
                            min="0"
                            value={c.precio_unitario}
                            onChange={(e) => {
                              const val = Math.max(0, Number(e.target.value || 0))
                              setCarritoPractica((prev) =>
                                prev.map((item, i) => (i === idx ? { ...item, precio_unitario: val } : item))
                              )
                            }}
                            className="w-28 rounded border border-slate-300 px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="py-1.5 text-right font-semibold">
                          {formatPYG(c.cantidad * c.precio_unitario)}
                        </td>
                        <td className="py-1.5 text-right">
                          <button
                            type="button"
                            onClick={() =>
                              setCarritoPractica((prev) => prev.filter((_, i) => i !== idx))
                            }
                            className="text-red-600 hover:underline"
                          >
                            Quitar
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {emisionOut && (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-3 rounded-lg bg-white p-4 text-xs shadow-sm md:grid-cols-4">
                <div><span className="text-slate-500">Pedido ID:</span> <strong>#{emisionOut.id_pedido}</strong></div>
                <div><span className="text-slate-500">Factura Nº:</span> <strong className="font-mono">{emisionOut.numfac}</strong></div>
                <div><span className="text-slate-500">Cargo Aplicado:</span> <strong className="text-emerald-700">{formatPYG(emisionOut.monto_cargo)}</strong></div>
                <div><span className="text-slate-500">Total Factura:</span> <strong>{formatPYG(emisionOut.total_factura)}</strong></div>
              </div>

              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                <div className="rounded-lg bg-white p-4 shadow-sm">
                  <h3 className="mb-2 text-xs font-bold uppercase text-slate-600">Ítems en FAC_VENTAS / ITEM_VENTAS</h3>
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b text-slate-500">
                        <th className="py-1">Producto</th>
                        <th className="py-1 text-right">Cant</th>
                        <th className="py-1 text-right">Subtotal</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {emisionOut.items.map((it, idx) => (
                        <tr key={idx}>
                          <td className="py-1.5 font-medium">{it.nombre}</td>
                          <td className="py-1.5 text-right">{it.cantidad}</td>
                          <td className="py-1.5 text-right font-semibold">{formatPYG(it.subtotal)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>

                  <h3 className="mb-2 mt-4 text-xs font-bold uppercase text-slate-600">Asiento Contable (ASSIENTO)</h3>
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b text-slate-500">
                        <th className="py-1">Cta</th>
                        <th className="py-1">Concepto</th>
                        <th className="py-1 text-right">Debe</th>
                        <th className="py-1 text-right">Haber</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {emisionOut.asientos.map((a, idx) => (
                        <tr key={idx}>
                          <td className="py-1 font-mono">{a.codicuent}</td>
                          <td className="py-1">{a.concepto}</td>
                          <td className="py-1 text-right">{a.debe > 0 ? formatPYG(a.debe) : "-"}</td>
                          <td className="py-1 text-right">{a.haber > 0 ? formatPYG(a.haber) : "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                <div className="rounded-lg bg-slate-900 p-4 text-slate-100 shadow-sm">
                  <div className="mb-2 text-xs font-bold uppercase text-emerald-400">
                    TXT SICFE v150 Generado (Simulado · CDC {emisionOut.cdc_simulado})
                  </div>
                  <pre className="max-h-72 overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed">
                    {emisionOut.txt_sicfe}
                  </pre>
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Auditoría */}
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2 text-lg font-semibold text-slate-900">
          <Activity className="h-5 w-5 text-emerald-600" />
          Auditoría de Ejecuciones (`im_cargo_log`)
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Fecha</th>
                <th className="py-2 pr-3">Canal</th>
                <th className="py-2 pr-3">Pedido/Venta</th>
                <th className="py-2 pr-3">Cliente</th>
                <th className="py-2 pr-3">%</th>
                <th className="py-2 pr-3">Base</th>
                <th className="py-2 pr-3">Cargo</th>
                <th className="py-2 pr-3">Estado</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((l) => (
                <tr key={l.id}>
                  <td className="py-2 pr-3 text-slate-500">{new Date(l.created_at).toLocaleString("es-PY")}</td>
                  <td className="py-2 pr-3">{l.canal}</td>
                  <td className="py-2 pr-3">{l.numfac || l.id_pedido || l.id_venta || "-"}</td>
                  <td className="py-2 pr-3">{l.id_cliente || "-"}</td>
                  <td className="py-2 pr-3">{l.porcentaje_aplicado}%</td>
                  <td className="py-2 pr-3">{formatPYG(l.base_calculo)}</td>
                  <td className="py-2 pr-3 font-semibold">{formatPYG(l.monto_cargo)}</td>
                  <td className="py-2 pr-3">{l.estado}</td>
                </tr>
              ))}
              {logs.length === 0 && (
                <tr>
                  <td colSpan={8} className="py-6 text-center text-slate-500">
                    Sin ejecuciones registradas aún.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
