import { useEffect, useState } from "react"
import { client } from "../../api"
import { useAuth } from "../../context/AuthContext"
import { useToast } from "../../context/ToastContext"
import {
  Activity,
  Edit2,
  FileText,
  Loader2,
  Plus,
  Power,
  Printer,
  Sliders,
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
  clientes_ids?: string[] | null
  clientes_detalle?: { id: string; nombre: string; ruc?: string | null }[] | null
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
    iva: number
    grav10: number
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
  listas_detalle?: { id: number; nombre: string }[]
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

interface ProductoItem {
  id: number
  codigo: string
  nombre: string
  impuesto: number
  precio: number
}

const BASE = "/v1/distribuidora/cargos-columbia"
const formatPYG = (n?: number | string | null) =>
  `Gs ${Number(n || 0).toLocaleString("es-PY")}`

function parseReceptorFromTxt(txt: string): { ruc: string; nombre: string; dir: string } {
  const line = txt.split("\n").find((l) => l.startsWith("D200;"))
  if (!line) return { ruc: "80105645-4", nombre: "DAVIDA SA MAXI 2", dir: "PEDRO JUAN CABALLERO" }
  const parts = line.split(";")
  const ruc = parts[6] ? `${parts[6]}-${parts[7] || "0"}` : "-"
  const nombre = parts[10] || "CLIENTE"
  const dir = parts[12] || "-"
  return { ruc, nombre, dir }
}

export default function CargosColumbiaPage() {
  const { user } = useAuth()
  const toast = useToast()

  const [tab, setTab] = useState<"reglas" | "practicar" | "contabilidad">("practicar")
  const [config, setConfig] = useState<CargoConfig | null>(null)
  const [reglas, setReglas] = useState<CargoRegla[]>([])
  const [logs, setLogs] = useState<CargoLog[]>([])
  const [catalogos, setCatalogos] = useState<Catalogos>({ depositos: [], listas: [], zonas: [] })
  const [loading, setLoading] = useState(true)
  const [savingConfig, setSavingConfig] = useState(false)
  const [defaultPct, setDefaultPct] = useState("0")

  // Reglas form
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
  const [showForm, setShowForm] = useState(false)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [form, setForm] = useState(emptyForm)
  const [selectedClientes, setSelectedClientes] = useState<{ id: string; nombre: string; ruc?: string | null }[]>([])
  const [reglaCliQuery, setReglaCliQuery] = useState("")
  const [reglaCliSug, setReglaCliSug] = useState<ClienteItem[]>([])

  // Practicar Factura (Sandbox E2E)
  const [pracCliId, setPracCliId] = useState("1286")
  const [pracCliQuery, setPracCliQuery] = useState("1286 - DAVIDA SA MAXI 2")
  const [pracCliSug, setPracCliSug] = useState<ClienteItem[]>([])
  const [pracTipoVenta, setPracTipoVenta] = useState("1")
  const [pracDeposito, setPracDeposito] = useState("1")
  const [prodQuery, setProdQuery] = useState("")
  const [prodSug, setProdSug] = useState<ProductoItem[]>([])
  const [carrito, setCarrito] = useState<
    { id_producto: string; codigo: string; nombre: string; impuesto: number; cantidad: number | string; precio_unitario: number | string }[]
  >([])
  const [emisionLoading, setEmisionLoading] = useState(false)
  const [emisionOut, setEmisionOut] = useState<SimularEmisionOut | null>(null)
  const [docView, setDocView] = useState<"kude" | "asiento" | "sicfe">("kude")

  // Contabilidad
  const today = new Date().toISOString().split("T")[0]
  const [desde, setDesde] = useState(today.slice(0, 8) + "01")
  const [hasta, setHasta] = useState(today)
  const [resumen, setResumen] = useState<ResumenContable | null>(null)

  const loadResumen = async (d = desde, h = hasta) => {
    try {
      const res = await client.get<ResumenContable>(`${BASE}/resumen-contable?desde=${d}&hasta=${h}`)
      setResumen(res)
    } catch {
      // ignore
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
      toast.success(next.activo ? "Cargo automático ACTIVADO (ON)" : "Cargo automático APAGADO (OFF)")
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

  const searchClientes = async (q: string, setter: (v: ClienteItem[]) => void) => {
    if (q.trim().length < 2) {
      setter([])
      return
    }
    try {
      const res = await client.get<ClienteItem[]>(`${BASE}/clientes?q=${encodeURIComponent(q)}`)
      setter(res)
    } catch {
      setter([])
    }
  }

  const searchProductos = async (q: string) => {
    setProdQuery(q)
    if (q.trim().length < 2) {
      setProdSug([])
      return
    }
    try {
      const res = await client.get<ProductoItem[]>(`${BASE}/productos?q=${encodeURIComponent(q)}`)
      setProdSug(res)
    } catch {
      setProdSug([])
    }
  }

  const handleSaveRegla = async (e: React.FormEvent) => {
    e.preventDefault()
    const cliIds = selectedClientes.map((c) => c.id)
    const manualTyped = reglaCliQuery.trim()
    if (cliIds.length === 0 && manualTyped && /^\d+(,\s*\d+)*$/.test(manualTyped)) {
      manualTyped.split(",").forEach((x) => {
        const s = x.trim()
        if (s && !cliIds.includes(s)) cliIds.push(s)
      })
    }
    const payload = {
      nombre: form.nombre.trim(),
      prioridad: Number(form.prioridad || 100),
      id_cliente: cliIds.length > 0 ? cliIds.join(",") : null,
      clientes_ids: cliIds.length > 0 ? cliIds : null,
      grupo_cliente: form.grupo_cliente !== "" ? Number(form.grupo_cliente) : null,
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
        toast.success("Regla actualizada")
      } else {
        await client.post(`${BASE}/reglas`, payload)
        toast.success("Regla creada")
      }
      setShowForm(false)
      setEditingId(null)
      setForm(emptyForm)
      setSelectedClientes([])
      setReglaCliQuery("")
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
    if (r.clientes_detalle && r.clientes_detalle.length > 0) {
      setSelectedClientes(r.clientes_detalle)
    } else if (r.id_cliente) {
      setSelectedClientes(
        r.id_cliente
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean)
          .map((id) => ({ id, nombre: `Cliente #${id}` }))
      )
    } else {
      setSelectedClientes([])
    }
    setReglaCliQuery("")
    setShowForm(true)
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

  const applyPreset = (preset: "exento" | "credito" | "deposito" | "escala" | "salon" | "zona") => {
    setEditingId(null)
    setSelectedClientes([])
    setReglaCliQuery("")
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

  const handleEmitirPractica = async () => {
    if (carrito.length === 0) {
      toast.error("Agregá al menos 1 producto real de Columbia para emitir la factura de práctica")
      return
    }
    setEmisionLoading(true)
    try {
      const res = await client.post<SimularEmisionOut>(`${BASE}/simular-emision-sandbox`, {
        id_cliente: pracCliId || "1286",
        id_tipo_venta: Number(pracTipoVenta),
        id_deposito: Number(pracDeposito),
        items: carrito.map((c) => ({
          id_producto: c.id_producto,
          cantidad: Math.max(1, Number(c.cantidad) || 1),
          precio_unitario: Math.max(0, Number(c.precio_unitario) || 0),
        })),
      })
      setEmisionOut(res)
      setDocView("kude")
      if (res.monto_cargo > 0) {
        toast.success(`Factura #${res.numfac} emitida con cargo ${formatPYG(res.monto_cargo)}`)
      } else {
        toast.info(`Factura #${res.numfac} emitida SIN cargo (verificá el switch ON o reglas exentas)`)
      }
      loadAll()
    } catch (err: unknown) {
      toast.error(err instanceof Error ? err.message : "Error al emitir factura de práctica")
    } finally {
      setEmisionLoading(false)
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center p-16">
        <Loader2 className="h-8 w-8 animate-spin text-emerald-600" />
      </div>
    )
  }

  const totalCarrito = carrito.reduce(
    (acc, c) => acc + (Number(c.cantidad) || 0) * (Number(c.precio_unitario) || 0),
    0
  )
  const receptor = emisionOut ? parseReceptorFromTxt(emisionOut.txt_sicfe) : null

  return (
    <div className="mx-auto max-w-7xl space-y-5 p-6">
      {/* HEADER ÚNICO: Estado + % Default + Switch ON/OFF */}
      <div className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:flex-row lg:items-center lg:justify-between print:hidden">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-xl font-bold text-slate-900">
              Cargos Logísticos Columbia
            </h1>
            {config && (
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                  config.target_env === "SANDBOX"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-red-100 text-red-800"
                }`}
              >
                {config.target_env} ({config.target_host}:{config.target_port})
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-500">
            Ítem #{config?.id_producto ?? "-"} · SERVICIOS LOGISTICOS Y ADMINISTRATIVOS (IVA 10% incluido)
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5">
            <span className="text-xs font-medium text-slate-600">% General:</span>
            <input
              type="number"
              step="0.01"
              min="0"
              max="100"
              value={defaultPct}
              onChange={(e) => setDefaultPct(e.target.value)}
              className="w-20 rounded border border-slate-300 bg-white px-2 py-1 text-sm font-semibold text-slate-900"
            />
            <button
              onClick={handleSaveDefaultPct}
              disabled={savingConfig}
              className="rounded bg-slate-900 px-2.5 py-1 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Guardar
            </button>
          </div>

          <button
            onClick={handleToggleActivo}
            disabled={savingConfig}
            className={`inline-flex items-center gap-2 rounded-lg px-4 py-2.5 text-sm font-bold text-white shadow-sm transition ${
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

      {/* PESTAÑAS */}
      <div className="flex gap-2 border-b border-slate-200 print:hidden">
        <button
          onClick={() => setTab("practicar")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
            tab === "practicar"
              ? "border-emerald-600 text-emerald-700"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <FileText className="h-4 w-4" />
          Practicar Factura (Sandbox)
        </button>
        <button
          onClick={() => setTab("reglas")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
            tab === "reglas"
              ? "border-emerald-600 text-emerald-700"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Sliders className="h-4 w-4" />
          Escenarios & Reglas ({reglas.length})
        </button>
        <button
          onClick={() => setTab("contabilidad")}
          className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-semibold transition ${
            tab === "contabilidad"
              ? "border-emerald-600 text-emerald-700"
              : "border-transparent text-slate-500 hover:text-slate-800"
          }`}
        >
          <Activity className="h-4 w-4" />
          Contabilidad & Auditoría
        </button>
      </div>

      {/* TAB 1: PRACTICAR FACTURA (SANDBOX) */}
      {tab === "practicar" && (
        <div className="space-y-5">
          {!config?.activo && (
            <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 print:hidden">
              El interruptor maestro está <strong>APAGADO (OFF)</strong>. Encendelo arriba (y definí un <strong>% General</strong> o una regla) para que la factura incluya <strong>SERVICIOS LOGISTICOS Y ADMINISTRATIVOS</strong>.
            </div>
          )}

          {/* Constructor */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm print:hidden">
            <div className="mb-4 grid grid-cols-1 gap-3 md:grid-cols-4">
              <div className="relative md:col-span-2">
                <label className="mb-1 block text-xs font-semibold text-slate-600">Cliente</label>
                <input
                  value={pracCliQuery}
                  onChange={(e) => {
                    setPracCliQuery(e.target.value)
                    searchClientes(e.target.value, setPracCliSug)
                  }}
                  placeholder="Buscar cliente por nombre, RUC o ID..."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
                {pracCliSug.length > 0 && (
                  <div className="absolute z-20 mt-1 max-h-48 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg">
                    {pracCliSug.map((c) => (
                      <button
                        type="button"
                        key={c.id}
                        onClick={() => {
                          setPracCliId(c.id)
                          setPracCliQuery(`${c.id} - ${c.nombre}`)
                          setPracCliSug([])
                        }}
                        className="block w-full px-3 py-2 text-left text-xs hover:bg-emerald-50"
                      >
                        <strong>{c.id}</strong> — {c.nombre} {c.ruc ? `(RUC ${c.ruc})` : ""}
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">Condición</label>
                <select
                  value={pracTipoVenta}
                  onChange={(e) => setPracTipoVenta(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  <option value="1">Contado</option>
                  <option value="2">Crédito</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-600">Depósito / Sucursal</label>
                <select
                  value={pracDeposito}
                  onChange={(e) => setPracDeposito(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                >
                  {catalogos.depositos.length > 0 ? (
                    catalogos.depositos.map((d) => (
                      <option key={d.id} value={String(d.id)}>{d.id} - {d.nombre}</option>
                    ))
                  ) : (
                    <option value="1">1 - Central</option>
                  )}
                </select>
              </div>
            </div>

            {/* Buscador de productos reales */}
            <div className="relative mb-4">
              <label className="mb-1 block text-xs font-semibold text-slate-600">
                Agregar Productos Reales de Columbia
              </label>
              <input
                value={prodQuery}
                onChange={(e) => searchProductos(e.target.value)}
                placeholder="Escribí nombre o código (ej. COCA, NIVEA, GALLETITA, ACEITE)..."
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
              {prodSug.length > 0 && (
                <div className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg">
                  {prodSug.map((p) => (
                    <button
                      type="button"
                      key={p.id}
                      onClick={() => {
                        setCarrito((prev) => [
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
                        setProdSug([])
                      }}
                      className="flex w-full items-center justify-between px-3 py-2 text-left text-xs hover:bg-emerald-50"
                    >
                      <span>
                        <strong>{p.codigo}</strong> — {p.nombre}{" "}
                        <span className="text-slate-400">(IVA {p.impuesto}%)</span>
                      </span>
                      <span className="font-semibold text-emerald-700">{formatPYG(p.precio)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            {carrito.length > 0 && (
              <div className="mb-4 overflow-x-auto rounded-lg border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 uppercase text-slate-500">
                    <tr>
                      <th className="px-3 py-2">Producto</th>
                      <th className="px-3 py-2">IVA</th>
                      <th className="px-3 py-2 w-24">Cant.</th>
                      <th className="px-3 py-2 w-32">Precio Gs</th>
                      <th className="px-3 py-2 text-right">Subtotal</th>
                      <th className="px-3 py-2 text-right"></th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {carrito.map((c, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-2 font-medium">{c.codigo} — {c.nombre}</td>
                        <td className="px-3 py-2">{c.impuesto}%</td>
                        <td className="px-3 py-2">
                          <input
                            type="number"
                            min="1"
                            value={c.cantidad}
                            onFocus={(e) => e.target.select()}
                            onChange={(e) => {
                              const raw = e.target.value
                              setCarrito((prev) => prev.map((it, i) => (i === idx ? { ...it, cantidad: raw } : it)))
                            }}
                            onBlur={() => {
                              const val = Math.max(1, Number(c.cantidad) || 1)
                              setCarrito((prev) => prev.map((it, i) => (i === idx ? { ...it, cantidad: val } : it)))
                            }}
                            className="w-20 rounded border border-slate-300 px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2">
                          <input
                            type="number"
                            min="0"
                            value={c.precio_unitario}
                            onFocus={(e) => e.target.select()}
                            onChange={(e) => {
                              const raw = e.target.value
                              setCarrito((prev) => prev.map((it, i) => (i === idx ? { ...it, precio_unitario: raw } : it)))
                            }}
                            onBlur={() => {
                              const val = Math.max(0, Number(c.precio_unitario) || 0)
                              setCarrito((prev) => prev.map((it, i) => (i === idx ? { ...it, precio_unitario: val } : it)))
                            }}
                            className="w-28 rounded border border-slate-300 px-2 py-1 text-xs"
                          />
                        </td>
                        <td className="px-3 py-2 text-right font-semibold">
                          {formatPYG((Number(c.cantidad) || 0) * (Number(c.precio_unitario) || 0))}
                        </td>
                        <td className="px-3 py-2 text-right">
                          <button
                            type="button"
                            onClick={() => setCarrito((prev) => prev.filter((_, i) => i !== idx))}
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

            <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
              <div className="text-sm text-slate-600">
                Subtotal mercaderías: <strong className="text-slate-900">{formatPYG(totalCarrito)}</strong>
              </div>
              <button
                onClick={handleEmitirPractica}
                disabled={emisionLoading || carrito.length === 0}
                className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-bold text-white shadow-sm hover:bg-emerald-700 disabled:opacity-50"
              >
                {emisionLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                Emitir Factura de Prueba (Sandbox)
              </button>
            </div>
          </div>

          {/* RESULTADO: PDF/KuDE + Asiento + TXT SICFE */}
          {emisionOut && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 print:hidden">
                <div className="flex gap-2">
                  <button
                    onClick={() => setDocView("kude")}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                      docView === "kude" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    Vista Factura / PDF (KuDE)
                  </button>
                  <button
                    onClick={() => setDocView("asiento")}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                      docView === "asiento" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    Asiento Contable
                  </button>
                  <button
                    onClick={() => setDocView("sicfe")}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                      docView === "sicfe" ? "bg-slate-900 text-white" : "bg-slate-100 text-slate-700"
                    }`}
                  >
                    TXT SICFE v150
                  </button>
                </div>
                {docView === "kude" && (
                  <button
                    onClick={() => window.print()}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                  >
                    <Printer className="h-3.5 w-3.5" />
                    Imprimir / Guardar PDF
                  </button>
                )}
              </div>

              {docView === "kude" && (
                <div className="rounded-xl border border-slate-300 bg-white p-8 shadow-sm">
                  {/* Cabecera KuDE */}
                  <div className="flex flex-col justify-between gap-4 border-b border-slate-300 pb-4 sm:flex-row">
                    <div>
                      <div className="text-lg font-bold text-slate-900">CASA GONZALITO S.A.</div>
                      <div className="text-xs text-slate-600">Jorge Casaccia casi Picuiba · Pedro Juan Caballero</div>
                      <div className="text-xs text-slate-600">RUC: 80005427-0 · Actividad: Comercio al por mayor</div>
                    </div>
                    <div className="rounded-lg border border-slate-300 bg-slate-50 p-3 text-right text-xs">
                      <div className="font-bold text-slate-900">FACTURA ELECTRÓNICA (SIMULACIÓN)</div>
                      <div>Timbrado Nº: <strong>17090459</strong></div>
                      <div>Factura Nº: <strong className="font-mono">{emisionOut.numfac}</strong></div>
                      <div>Condición: <strong>{pracTipoVenta === "1" ? "Contado" : "Crédito"}</strong></div>
                    </div>
                  </div>

                  {/* Receptor */}
                  <div className="my-4 grid grid-cols-1 gap-2 rounded-lg bg-slate-50 p-3 text-xs sm:grid-cols-3">
                    <div><span className="text-slate-500">Cliente:</span> <strong>{receptor?.nombre}</strong></div>
                    <div><span className="text-slate-500">RUC / CI:</span> <strong>{receptor?.ruc}</strong></div>
                    <div><span className="text-slate-500">Dirección:</span> <strong>{receptor?.dir}</strong></div>
                  </div>

                  {/* Líneas */}
                  <table className="w-full text-left text-xs">
                    <thead className="border-b-2 border-slate-300 uppercase text-slate-600">
                      <tr>
                        <th className="py-2">Cód</th>
                        <th className="py-2">Descripción</th>
                        <th className="py-2 text-right">Cant</th>
                        <th className="py-2 text-right">Precio Unit.</th>
                        <th className="py-2 text-right">IVA</th>
                        <th className="py-2 text-right">Subtotal</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      {emisionOut.items.map((it, idx) => {
                        const isCargo = it.nombre === "SERVICIOS LOGISTICOS Y ADMINISTRATIVOS"
                        return (
                          <tr key={idx} className={isCargo ? "bg-emerald-50 font-semibold text-emerald-900" : ""}>
                            <td className="py-2 font-mono">{it.codigo}</td>
                            <td className="py-2">{it.nombre}</td>
                            <td className="py-2 text-right">{it.cantidad}</td>
                            <td className="py-2 text-right">{formatPYG(it.precio_unitario)}</td>
                            <td className="py-2 text-right">{formatPYG(it.iva)}</td>
                            <td className="py-2 text-right">{formatPYG(it.subtotal)}</td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>

                  {/* Totales */}
                  <div className="mt-4 flex flex-col items-end border-t-2 border-slate-300 pt-4 text-xs">
                    <div>Subtotal Mercaderías: <strong>{formatPYG(emisionOut.monto_base)}</strong></div>
                    <div className="text-emerald-700">
                      Servicios Logísticos y Adm.: <strong>{formatPYG(emisionOut.monto_cargo)}</strong>
                    </div>
                    <div className="mt-1 text-base font-bold text-slate-900">
                      TOTAL A PAGAR: {formatPYG(emisionOut.total_factura)}
                    </div>
                    <div className="mt-2 font-mono text-[11px] text-slate-500">
                      CDC Simulado (no enviado a SIFEN): {emisionOut.cdc_simulado}
                    </div>
                  </div>
                </div>
              )}

              {docView === "asiento" && (
                <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                  <h3 className="mb-3 text-sm font-bold text-slate-800">Asiento Contable en `ASSIENTO`</h3>
                  <table className="w-full text-left text-xs">
                    <thead className="border-b uppercase text-slate-500">
                      <tr>
                        <th className="py-2">Cuenta</th>
                        <th className="py-2">Concepto</th>
                        <th className="py-2 text-right">Debe</th>
                        <th className="py-2 text-right">Haber</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {emisionOut.asientos.map((a, idx) => (
                        <tr key={idx}>
                          <td className="py-2 font-mono font-semibold">{a.codicuent}</td>
                          <td className="py-2">{a.concepto}</td>
                          <td className="py-2 text-right">{a.debe > 0 ? formatPYG(a.debe) : "-"}</td>
                          <td className="py-2 text-right">{a.haber > 0 ? formatPYG(a.haber) : "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {docView === "sicfe" && (
                <div className="rounded-xl bg-slate-900 p-5 text-slate-100 shadow-sm">
                  <div className="mb-2 text-xs font-bold uppercase text-emerald-400">
                    TXT SICFE v150 Generado (Simulado)
                  </div>
                  <pre className="max-h-96 overflow-auto whitespace-pre-wrap font-mono text-[11px] leading-relaxed">
                    {emisionOut.txt_sicfe}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: ESCENARIOS & REGLAS */}
      {tab === "reglas" && (
        <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="mb-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-lg font-semibold text-slate-900">
                Escenarios y Reglas por Prioridad (menor número gana)
              </h2>
              <p className="text-xs text-slate-500">
                Si ninguna regla coincide, se aplica el <strong>% General</strong> de arriba ({config?.porcentaje_default ?? 0}%).
              </p>
            </div>
            <button
              onClick={() => {
                setEditingId(null)
                setForm(emptyForm)
                setEditingId(null)
                setForm(emptyForm)
                setSelectedClientes([])
                setReglaCliQuery("")
                setShowForm(!showForm)
              }}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700"
            >
              <Plus className="h-4 w-4" />
              Nueva Regla
            </button>
          </div>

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

              <div className="relative col-span-2 md:col-span-4">
                <label className="mb-1 block text-xs font-semibold text-slate-600">
                  Clientes específicos (opcional — podés buscar y agregar varios clientes a esta misma regla)
                </label>
                {selectedClientes.length > 0 && (
                  <div className="mb-2 flex flex-wrap gap-1.5">
                    {selectedClientes.map((sc) => (
                      <span
                        key={sc.id}
                        className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-900"
                      >
                        <span>
                          <strong>#{sc.id}</strong> {sc.nombre}
                        </span>
                        <button
                          type="button"
                          onClick={() => setSelectedClientes((prev) => prev.filter((x) => x.id !== sc.id))}
                          className="ml-0.5 rounded-full px-1 text-emerald-700 hover:bg-emerald-200"
                          title="Quitar cliente"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                )}
                <input
                  placeholder="Buscar cliente por nombre, RUC o ID para agregar a la lista..."
                  value={reglaCliQuery}
                  onChange={(e) => {
                    setReglaCliQuery(e.target.value)
                    searchClientes(e.target.value, setReglaCliSug)
                  }}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
                {reglaCliSug.length > 0 && (
                  <div className="absolute z-20 mt-1 max-h-52 w-full overflow-auto rounded-lg border border-slate-200 bg-white shadow-lg">
                    {reglaCliSug.map((c) => {
                      const already = selectedClientes.some((x) => x.id === c.id)
                      return (
                        <button
                          type="button"
                          key={c.id}
                          onClick={() => {
                            if (!already) {
                              setSelectedClientes((prev) => [...prev, { id: c.id, nombre: c.nombre, ruc: c.ruc }])
                            }
                            setReglaCliQuery("")
                            setReglaCliSug([])
                          }}
                          className="flex w-full items-center justify-between px-3 py-1.5 text-left text-xs hover:bg-emerald-50"
                        >
                          <span>
                            <strong>{c.id}</strong> — {c.nombre} {c.ruc ? `(RUC ${c.ruc})` : ""}
                          </span>
                          <span className="font-semibold text-emerald-700">
                            {already ? "Agregado ✓" : "+ Agregar"}
                          </span>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>

              <select
                value={form.grupo_cliente}
                onChange={(e) => setForm({ ...form, grupo_cliente: e.target.value })}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">Lista de Precios (Columbia): Todas</option>
                {(catalogos.listas_detalle && catalogos.listas_detalle.length > 0
                  ? catalogos.listas_detalle
                  : catalogos.listas.map((l) => ({ id: l, nombre: `Lista ${l}` }))
                ).map((l) => (
                  <option key={l.id} value={String(l.id)}>
                    Lista {l.nombre}
                  </option>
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
                        r.clientes_detalle && r.clientes_detalle.length > 0
                          ? `Clientes (${r.clientes_detalle.length}): ${r.clientes_detalle
                              .slice(0, 3)
                              .map((c) => `#${c.id} ${c.nombre}`)
                              .join(", ")}${r.clientes_detalle.length > 3 ? ` +${r.clientes_detalle.length - 3} más` : ""}`
                          : r.id_cliente
                          ? `Cli:${r.id_cliente}`
                          : null,
                        r.grupo_cliente != null ? `Lista Precios:${r.grupo_cliente}` : null,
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
                      No hay reglas específicas; se aplicará el % General ({config?.porcentaje_default ?? 0}%).
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* TAB 3: CONTABILIDAD & AUDITORÍA */}
      {tab === "contabilidad" && (
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">
                  Resumen Contable y Reclasificación (Cuenta 3112 → {resumen?.cuenta_destino ?? 31113})
                </h2>
                <p className="text-xs text-slate-500">
                  Totales facturados bajo SERVICIOS LOGISTICOS Y ADMINISTRATIVOS para separar en Contabilidad.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs" />
                <button onClick={() => loadResumen(desde, hasta)} className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800">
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
              </>
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
            <h3 className="mb-3 text-base font-semibold text-slate-900">Auditoría de Ejecuciones (`im_cargo_log`)</h3>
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
                      <td colSpan={8} className="py-6 text-center text-slate-500">Sin ejecuciones registradas aún.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
