import { useEffect, useState } from "react"
import { createPortal } from "react-dom"
import { useNavigate } from "react-router-dom"
import {
  DndContext,
  DragOverlay,
  PointerSensor,
  useSensor,
  useSensors,
  DragEndEvent,
  DragStartEvent,
} from "@dnd-kit/core"
import { SortableContext, useSortable, verticalListSortingStrategy, arrayMove } from "@dnd-kit/sortable"
import { useDroppable } from "@dnd-kit/core"
import { CSS } from "@dnd-kit/utilities"
import { Truck, Check, AlertTriangle, Plus, FileText, Receipt, X, Printer } from "lucide-react"
import ImprimirFacturasModal from "../sales/ImprimirFacturasModal"
import { useAuth } from "../../context/AuthContext"
import { api, COMPANY_ID } from "../../api"
import { formatDate, getTodayAsuncion } from "../../utils/format"
import type { Trip, TripVehicle, TripRomaneo, PendingOrderForDispatch } from "../../api"

const formatPYG = (n?: number | null) =>
  n != null ? "Gs " + Math.round(n).toLocaleString("es-PY") : "–"

const formatKg = (n: number) => Number(n || 0).toFixed(1) + " kg"

/** Con la orden impresa o facturada la carga no se toca (04-02). */
const cerrada = (t: Trip) => Boolean(t.facturado_at || t.orden_carga_impresa || !["armando", "listo"].includes(t.estado))

// ─── WeightBar ────────────────────────────────────────────────────────────────
function WeightBar({ current, max }: { current: number; max: number }) {
  const pct = max > 0 ? Math.min((current / max) * 100, 100) : 0
  const color = current > max ? "bg-red-500" : current / max > 0.8 ? "bg-yellow-400" : "bg-green-500"
  return (
    <div className="mt-1">
      <div className="h-2 bg-gray-200 rounded-full overflow-hidden">
        <div className={`h-full ${color} transition-all`} style={{ width: `${pct}%` }} />
      </div>
      <p className={`text-xs mt-0.5 ${current > max ? "text-red-600 font-semibold" : "text-gray-500"}`}>
        {formatKg(current)} / {formatKg(max)}
        {current > max && " ⚠ Sobrepeso"}
      </p>
    </div>
  )
}

// ─── DraggableOrderCard ───────────────────────────────────────────────────────
function OrderCard({ order, dragging }: { order: PendingOrderForDispatch; dragging?: boolean }) {
  return (
    <div className={`bg-white border rounded-lg p-3 shadow-sm text-sm select-none ${dragging ? "opacity-50" : ""}`}>
      <div className="font-medium truncate">{order.customer_name || order.customer_id.slice(0, 8)}</div>
      <div className="text-gray-500 text-xs">{order.numero}</div>
      <div className="flex justify-between mt-1">
        <span className="text-blue-600 font-semibold">{formatPYG(order.total)}</span>
        <span className="text-gray-400">{formatKg(order.peso_kg)}</span>
      </div>
    </div>
  )
}

function SortableOrderCard({ order, fija = false, elegido = false, onClick }: { order: PendingOrderForDispatch; fija?: boolean; elegido?: boolean; onClick?: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: order.id,
    data: { order },
    disabled: fija,
  })
  const style = { transform: CSS.Transform.toString(transform), transition }
  return (
    <div ref={setNodeRef} style={style} {...attributes} {...listeners} onClick={onClick} aria-pressed={onClick ? elegido : undefined} className={elegido ? "rounded-lg ring-2 ring-blue-500" : undefined}>
      <OrderCard order={order} dragging={isDragging} />
    </div>
  )
}

// ─── DroppableColumn ─────────────────────────────────────────────────────────
function DroppableColumn({
  trip,
  vehicle,
  orders,
  onRomaneo,
  onInvoice,
  onImprimir,
  invoicing,
  cobrador,
  bloqueado,
}: {
  cobrador?: string
  bloqueado: boolean
  trip: Trip
  vehicle?: TripVehicle
  orders: PendingOrderForDispatch[]
  onRomaneo: (trip: Trip) => void
  onInvoice: (trip: Trip) => void
  onImprimir: (trip: Trip) => void
  invoicing: boolean
}) {
  const { setNodeRef, isOver } = useDroppable({ id: trip.id, disabled: cerrada(trip) })
  const totalWeight = orders.reduce((s, o) => s + Number(o.peso_kg || 0), 0)
  const totalMonto = orders.reduce((s, o) => s + Number(o.total || 0), 0) || (trip.total_monto || 0)
  const maxWeight = vehicle?.max_weight_kg || 0

  return (
    <div
      ref={setNodeRef}
      data-patente={trip.patente}
      className={`flex flex-col border-2 rounded-xl p-3 min-w-[240px] max-w-[280px] flex-shrink-0 transition-colors ${
        isOver ? "border-blue-400 bg-blue-50" : "border-gray-200 bg-gray-50"
      }`}
    >
      <div className="mb-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <Truck className="h-4 w-4 text-gray-600" />
            <span className="font-semibold text-sm">{trip.patente}</span>
          </div>
          {trip.facturado_at ? (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-green-100 text-green-700 font-semibold">Facturado</span>
          ) : trip.route_session_id ? (
            <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-100 text-blue-700 font-semibold">Caja abierta</span>
          ) : null}
        </div>
        <p className="text-xs text-gray-500 truncate">
          {trip.chofer_nombre ? `Chofer: ${trip.chofer_nombre}` : `Cobrador: ${cobrador || "sin asignar"}`}
        </p>
        {trip.ayudante_nombre && (
          <p className="text-[11px] text-gray-400 truncate">Ayudante: {trip.ayudante_nombre}</p>
        )}
        {maxWeight > 0 && <WeightBar current={totalWeight} max={maxWeight} />}
        <div className="flex justify-between text-xs text-gray-500 mt-1">
          <span>{orders.length} pedido(s)</span>
          <span className="font-semibold text-blue-700">{formatPYG(totalMonto)}</span>
        </div>
        <div className="flex gap-1.5 mt-2">
          <button
            type="button"
            onClick={() => onRomaneo(trip)}
            disabled={bloqueado}
            className="disabled:opacity-50 flex-1 flex items-center justify-center gap-1 px-2 py-1 text-xs border rounded-md bg-white hover:bg-gray-100 text-gray-700"
          >
            <FileText className="h-3.5 w-3.5" /> Romaneo
          </button>
          <button
            type="button"
            onClick={() => onInvoice(trip)}
            disabled={invoicing || bloqueado || orders.length === 0 || Boolean(trip.facturado_at)}
            className="flex-1 flex items-center justify-center gap-1 px-2 py-1 text-xs rounded-md bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            <Receipt className="h-3.5 w-3.5" /> {trip.facturado_at ? "Emitido" : invoicing ? "..." : "Facturar Lote"}
          </button>
          {trip.facturado_at && (
            <button type="button" onClick={() => onImprimir(trip)} className="flex flex-1 items-center justify-center gap-1 rounded-md bg-blue-600 px-2 py-1 text-xs text-white hover:bg-blue-700">
              <Printer className="h-3.5 w-3.5" /> Facturas
            </button>
          )}
        </div>
      </div>
      <SortableContext items={orders.map((o) => o.id)} strategy={verticalListSortingStrategy}>
        <div className="flex flex-col gap-2 flex-1 min-h-[80px]">
          {orders.map((order) => (
            <SortableOrderCard key={order.id} order={order} fija={cerrada(trip)} />
          ))}
        </div>
      </SortableContext>
    </div>
  )
}

// ─── PendingPanel ─────────────────────────────────────────────────────────────
function PendingPanel({ orders, trips, onPasar }: { orders: PendingOrderForDispatch[]; trips: Trip[]; onPasar: (ids: string[], tripId: string) => void }) {
  const [buscar, setBuscar] = useState("")
  const [elegidos, setElegidos] = useState<string[]>([])
  const q = buscar.trim().toLowerCase()
  const visibles = orders.filter((o) => !q || `${o.customer_name} ${o.numero} ${o.vendedor_codigo || ""}`.toLowerCase().includes(q))
  // solo lo que se ve: no pasar a un camión algo que el filtro esconde
  const marcados = visibles.filter((o) => elegidos.includes(o.id)).map((o) => o.id)
  const abiertos = trips.filter((t) => !cerrada(t))
  const { setNodeRef, isOver } = useDroppable({ id: "pending" })
  return (
    <div
      ref={setNodeRef}
      className={`flex flex-col border-2 rounded-xl p-3 w-[240px] flex-shrink-0 transition-colors ${
        isOver ? "border-orange-400 bg-orange-50" : "border-gray-200 bg-white"
      }`}
    >
      <h2 className="font-semibold text-sm mb-2 text-gray-700">
        Pedidos pendientes ({orders.length})
      </h2>
      <input name="buscar" value={buscar} onChange={(e) => setBuscar(e.target.value)} placeholder="Cliente, pedido o vendedor" className="mb-2 w-full border rounded-lg px-2 py-1 text-xs" />
      <div className="mb-2 flex gap-2 text-xs">
        <button type="button" className="text-blue-600 hover:underline whitespace-nowrap" onClick={() => setElegidos(marcados.length === visibles.length ? [] : visibles.map((o) => o.id))}>{marcados.length && marcados.length === visibles.length ? "Ninguno" : "Todos"}</button>
        <select name="pasar" disabled={!marcados.length || !abiertos.length} value="" onChange={(e) => { onPasar(marcados, e.target.value); setElegidos([]) }} className="min-w-0 flex-1 border rounded px-1 py-0.5 disabled:opacity-50">
          <option value="">{marcados.length ? `Pasar ${marcados.length} a…` : "Tocá pedidos para elegir"}</option>
          {abiertos.map((t) => <option key={t.id} value={t.id}>{t.patente}{t.chofer_nombre ? ` · ${t.chofer_nombre}` : ""}</option>)}
        </select>
      </div>
      <SortableContext items={visibles.map((o) => o.id)} strategy={verticalListSortingStrategy}>
        <div className="flex flex-col gap-2 flex-1 min-h-[80px] max-h-[calc(100vh-200px)] overflow-y-auto">
          {visibles.map((order) => (
            <SortableOrderCard key={order.id} order={order} elegido={elegidos.includes(order.id)} onClick={() => setElegidos((p) => p.includes(order.id) ? p.filter((x) => x !== order.id) : [...p, order.id])} />
          ))}
        </div>
      </SortableContext>
    </div>
  )
}

// ─── Main Page ────────────────────────────────────────────────────────────────
export default function DespachoPage() {
  const navigate = useNavigate()
  const { user } = useAuth()
  const companyId = COMPANY_ID

  const today = getTodayAsuncion()
  const [fecha, setFecha] = useState(today)
  const [vehicles, setVehicles] = useState<TripVehicle[]>([])
  const [trips, setTrips] = useState<Trip[]>([])
  const [pendingOrders, setPendingOrders] = useState<PendingOrderForDispatch[]>([])
  // tripStops: { [trip_id]: PendingOrderForDispatch[] }
  const [guardado, setGuardado] = useState<Record<string, string>>({}) // lo que el servidor tiene en cada camión
  const [cobradores, setCobradores] = useState<{ user_id: string; nombre: string }[]>([])
  const [tripStops, setTripStops] = useState<Record<string, PendingOrderForDispatch[]>>({})
  const [activeOrder, setActiveOrder] = useState<PendingOrderForDispatch | null>(null)
  const [confirming, setConfirming] = useState(false)
  const [invoicingTripId, setInvoicingTripId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [showNewTrip, setShowNewTrip] = useState(false)
  const [showNewVehicle, setShowNewVehicle] = useState(false)
  const [imprimiendo, setImprimiendo] = useState<Trip | null>(null)
  const [romaneo, setRomaneo] = useState<TripRomaneo | null>(null)
  const [tripForm, setTripForm] = useState({ patente: "", cobrador_id: "", chofer_nombre: "", ayudante_nombre: "", punto_emision: "001", observaciones: "" })
  const [vehicleForm, setVehicleForm] = useState({ patente: "", descripcion: "", max_weight_kg: "3500" })

  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 8 } }))

  useEffect(() => {
    if (!companyId) return
    loadAll()
  }, [companyId, fecha])

  useEffect(() => {
    api.salesTargets.listReps()
      .then((l: any[]) => setCobradores(l.filter((v) => v.user_id && v.activo !== false).sort((a, b) => a.nombre.localeCompare(b.nombre))))
      .catch(() => setError("No se pudo leer la lista de cobradores"))
  }, [])

  async function loadAll() {
    try {
      const [vs, ts, pos, asignados] = await Promise.all([
        api.distribuidora.viajes.listVehicles(companyId),
        api.distribuidora.viajes.listTrips(companyId, fecha),
        api.distribuidora.viajes.listPendingOrders(companyId, fecha),
        api.distribuidora.viajes.listAssignedOrders(fecha),
      ])
      setVehicles(vs)
      setTrips(ts)
      setPendingOrders(pos)
      const initialStops: Record<string, PendingOrderForDispatch[]> = {}
      ts.forEach((t) => { initialStops[t.id] = asignados.filter((o) => o.trip_id === t.id) })
      setTripStops(initialStops)
      setGuardado(Object.fromEntries(ts.map((t) => [t.id, initialStops[t.id].map((o) => o.id).join()])))
    } catch (e) {
      setError("Error cargando datos")
    }
  }

  function getVehicle(trip: Trip) {
    return vehicles.find((v) => v.patente === trip.patente)
  }

  function findContainer(orderId: string): string | null {
    if (pendingOrders.find((o) => o.id === orderId)) return "pending"
    for (const [tripId, orders] of Object.entries(tripStops)) {
      if (orders.find((o) => o.id === orderId)) return tripId
    }
    return null
  }

  function onDragStart(e: DragStartEvent) {
    const order = (e.active.data.current as any)?.order as PendingOrderForDispatch
    setActiveOrder(order || null)
  }

  function onDragEnd(e: DragEndEvent) {
    setActiveOrder(null)
    const { active, over } = e
    if (!over) return

    const fromContainer = findContainer(active.id as string)
    if (!fromContainer) return

    // soltar sobre otro pedido es soltar en la columna de ese pedido
    const toContainer = over.id === "pending" || trips.some((t) => t.id === over.id) ? (over.id as string) : findContainer(over.id as string)
    if (!toContainer || trips.some((t) => t.id === toContainer && cerrada(t))) return
    if (fromContainer === toContainer) {
      // Reorder within same container
      if (toContainer === "pending") {
        setPendingOrders((prev) => {
          const oldIdx = prev.findIndex((o) => o.id === active.id)
          const newIdx = prev.findIndex((o) => o.id === over.id)
          if (oldIdx === -1 || newIdx === -1) return prev
          return arrayMove(prev, oldIdx, newIdx)
        })
      } else {
        setTripStops((prev) => {
          const list = [...(prev[toContainer] || [])]
          const oldIdx = list.findIndex((o) => o.id === active.id)
          const newIdx = list.findIndex((o) => o.id === over.id)
          if (oldIdx === -1 || newIdx === -1) return prev
          return { ...prev, [toContainer]: arrayMove(list, oldIdx, newIdx) }
        })
      }
      return
    }

    // Move between containers
    const order = [
      ...pendingOrders,
      ...Object.values(tripStops).flat(),
    ].find((o) => o.id === active.id)
    if (!order) return

    if (fromContainer === "pending") {
      setPendingOrders((prev) => prev.filter((o) => o.id !== active.id))
    } else {
      setTripStops((prev) => ({
        ...prev,
        [fromContainer]: (prev[fromContainer] || []).filter((o) => o.id !== active.id),
      }))
    }

    if (toContainer === "pending") {
      setPendingOrders((prev) => [...prev, order])
    } else if (tripStops.hasOwnProperty(toContainer)) {
      setTripStops((prev) => ({
        ...prev,
        [toContainer]: [...(prev[toContainer] || []), order],
      }))
    }
  }

  function pasar(ids: string[], tripId: string) {
    const nuevos = pendingOrders.filter((o) => ids.includes(o.id))
    setPendingOrders((prev) => prev.filter((o) => !ids.includes(o.id)))
    setTripStops((prev) => ({ ...prev, [tripId]: [...(prev[tripId] || []), ...nuevos] }))
  }

  function hasOverweight() {
    return trips.some((t) => {
      const vehicle = getVehicle(t)
      if (!vehicle) return false
      const totalKg = (tripStops[t.id] || []).reduce((s, o) => s + Number(o.peso_kg || 0), 0)
      return vehicle.max_weight_kg > 0 && totalKg > vehicle.max_weight_kg
    })
  }

  async function confirmDespacho() {
    const exceso = hasOverweight()
    if (exceso && !window.confirm("Hay un camión con más peso que su capacidad. ¿Despachar igual?")) return
    setConfirming(true)
    setError(null)
    try {
      for (const trip of trips) {
        const stops = tripStops[trip.id] || []
        if (cerrada(trip) || stops.map((o) => o.id).join() === (guardado[trip.id] ?? "")) continue
        await api.distribuidora.viajes.updateTripStops(
          trip.id,
          stops.map((o, i) => ({ sales_order_id: o.id, customer_id: o.customer_id, orden_visita: i + 1 })),
          companyId,
        )
        if (stops.length) await api.distribuidora.viajes.confirmTrip(trip.id, companyId, exceso)
      }
      await loadAll()
    } catch (e: any) {
      setError(e?.message || "Error al confirmar despacho")
    } finally {
      setConfirming(false)
    }
  }

  async function handleCreateTrip(e: React.FormEvent) {
    e.preventDefault()
    if (!tripForm.patente || !tripForm.cobrador_id) return
    setError(null)
    try {
      const nuevo = await api.distribuidora.viajes.createTrip({
        company_id: companyId,
        cobrador_id: tripForm.cobrador_id,
        patente: tripForm.patente,
        fecha,
        despachante_id: user?.id || tripForm.cobrador_id,
        chofer_nombre: tripForm.chofer_nombre || undefined,
        ayudante_nombre: tripForm.ayudante_nombre || undefined,
        punto_emision: tripForm.punto_emision || "001",
        observaciones: tripForm.observaciones || undefined,
      })
      setShowNewTrip(false)
      setTripForm({ patente: "", cobrador_id: "", chofer_nombre: "", ayudante_nombre: "", punto_emision: "001", observaciones: "" })
      // sin recargar: lo arrastrado y todavía no confirmado se perdería
      setTrips((prev) => [...prev, nuevo])
      setTripStops((prev) => ({ ...prev, [nuevo.id]: [] }))
    } catch (err: any) {
      setError(err?.message || "No se pudo crear el viaje")
    }
  }

  async function handleCreateVehicle(e: React.FormEvent) {
    e.preventDefault()
    if (!vehicleForm.patente) return
    setError(null)
    try {
      const nuevo = await api.distribuidora.viajes.createVehicle({
        company_id: companyId,
        patente: vehicleForm.patente.trim().toUpperCase(),
        descripcion: vehicleForm.descripcion || undefined,
        max_weight_kg: Number(vehicleForm.max_weight_kg) || 3500,
      })
      setShowNewVehicle(false)
      setVehicleForm({ patente: "", descripcion: "", max_weight_kg: "3500" })
      setVehicles((prev) => [...prev, nuevo])
    } catch (err: any) {
      setError(err?.message || "No se pudo registrar el vehículo")
    }
  }

  async function handleOpenRomaneo(trip: Trip) {
    setError(null)
    try {
      const data = await api.distribuidora.viajes.getRomaneo(trip.id, companyId, false)
      setRomaneo(data)
    } catch (err: any) {
      setError(err?.message || "Error al cargar romaneo")
    }
  }

  async function handlePrintRomaneo() {
    if (!romaneo) return
    try {
      await api.distribuidora.viajes.getRomaneo(romaneo.trip_id, companyId, true)
      window.print()
      await loadAll()
    } catch (err: any) {
      setError(err?.message || "No se pudo marcar orden de carga impresa")
    }
  }

  async function handleInvoiceTrip(trip: Trip) {
    setInvoicingTripId(trip.id)
    setError(null)
    setNotice(null)
    try {
      const res = await api.distribuidora.viajes.invoiceTrip(trip.id, companyId, {
        punto_emision: trip.punto_emision || "001",
        emitir_sifen: true,
        abrir_caja: true,
      })
      setNotice(`Lote facturado: ${res.facturas.length} factura(s) · Total ${formatPYG(res.total_facturado)}${res.route_session_id ? " · Caja abierta" : ""}`)
      await loadAll()
    } catch (err: any) {
      setError(err?.message || "Error al facturar el lote")
    } finally {
      setInvoicingTripId(null)
    }
  }

  const overweight = hasOverweight()
  const sinConfirmar = trips.some((t) => (tripStops[t.id] || []).map((o) => o.id).join() !== (guardado[t.id] ?? ""))

  return (
    <div className="min-h-screen bg-gray-100 p-4">
      <div className="flex items-center justify-between mb-4 flex-wrap gap-2">
        <h1 className="text-xl font-bold flex items-center gap-2">
          <Truck className="h-5 w-5" /> Armado de Despacho
        </h1>
        <div className="flex items-center gap-2 flex-wrap">
          <input
            type="date"
            value={fecha}
            onChange={(e) => setFecha(e.target.value)}
            className="border rounded-lg px-3 py-1.5 text-sm"
          />
          <button
            type="button"
            onClick={() => setShowNewVehicle(true)}
            className="flex items-center gap-1.5 bg-white border text-gray-700 px-3 py-2 rounded-lg text-sm font-medium hover:bg-gray-50"
          >
            <Plus className="h-4 w-4" /> Vehículo
          </button>
          <button
            type="button"
            onClick={() => setShowNewTrip(true)}
            className="flex items-center gap-1.5 bg-indigo-600 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" /> Nuevo Viaje
          </button>
          <button
            onClick={confirmDespacho}
            disabled={confirming || trips.length === 0}
            className="flex items-center gap-2 bg-blue-600 text-white px-4 py-2 rounded-lg text-sm font-medium disabled:opacity-50 hover:bg-blue-700 transition-colors"
          >
            {confirming ? (
              "Confirmando..."
            ) : overweight ? (
              <><AlertTriangle className="h-4 w-4" /> Despachar con sobrepeso</>
            ) : (
              <><Check className="h-4 w-4" /> Confirmar despacho</>
            )}
          </button>
        </div>
      </div>

      {error && (
        <div className="bg-red-50 border border-red-200 text-red-700 rounded-lg p-3 mb-4 text-sm">{error}</div>
      )}
      {notice && (
        <div className="bg-green-50 border border-green-200 text-green-700 rounded-lg p-3 mb-4 text-sm">{notice}</div>
      )}

      {sinConfirmar && (
        <div className="bg-amber-50 border border-amber-200 text-amber-800 rounded-lg p-3 mb-4 text-sm">Hay cambios sin confirmar. Confirmá el despacho antes de imprimir o facturar.</div>
      )}
      {trips.length === 0 && (
        <div className="bg-yellow-50 border border-yellow-200 text-yellow-800 rounded-lg p-4 text-sm mb-4">
          No hay camiones asignados para esta fecha. Use <strong>+ Nuevo Viaje</strong> para crear una carga.
        </div>
      )}

      <DndContext sensors={sensors} onDragStart={onDragStart} onDragEnd={onDragEnd}>
        <div className="flex gap-4 overflow-x-auto pb-4">
          <PendingPanel orders={pendingOrders} trips={trips} onPasar={pasar} />
          {trips.map((trip) => (
            <DroppableColumn
              key={trip.id}
              trip={trip}
              vehicle={getVehicle(trip)}
              orders={tripStops[trip.id] || []}
              onRomaneo={handleOpenRomaneo}
              onInvoice={handleInvoiceTrip}
              onImprimir={setImprimiendo}
              invoicing={invoicingTripId === trip.id}
              bloqueado={sinConfirmar}
              cobrador={cobradores.find((c) => c.user_id === trip.cobrador_id)?.nombre}
            />
          ))}
        </div>
        <DragOverlay>
          {activeOrder && <OrderCard order={activeOrder} />}
        </DragOverlay>
      </DndContext>

      {showNewTrip && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <form onSubmit={handleCreateTrip} className="bg-white rounded-xl p-5 w-full max-w-md space-y-3 shadow-xl">
            <div className="flex justify-between items-center">
              <h2 className="font-bold text-base">Nuevo Viaje / Carga</h2>
              <button type="button" onClick={() => setShowNewTrip(false)}><X className="h-4 w-4" /></button>
            </div>
            <div>
              <label className="text-xs text-gray-600">Vehículo (patente)</label>
              <select
                required
                value={tripForm.patente}
                onChange={(e) => setTripForm({ ...tripForm, patente: e.target.value })}
                className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1"
              >
                <option value="">Seleccionar...</option>
                {vehicles.map((v) => (
                  <option key={v.id} value={v.patente}>{v.patente} ({v.max_weight_kg} kg)</option>
                ))}
              </select>
            </div>
            <div>
              <label className="text-xs text-gray-600">Cobrador (rinde la caja de esta carga)</label>
              <select name="cobrador" required value={tripForm.cobrador_id} onChange={(e) => setTripForm({ ...tripForm, cobrador_id: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1">
                <option value="">Seleccionar...</option>
                {cobradores.map((c) => <option key={c.user_id} value={c.user_id}>{c.nombre}</option>)}
              </select>
            </div>
            <div>
              <label className="text-xs text-gray-600">Chofer</label>
              <input type="text" value={tripForm.chofer_nombre} onChange={(e) => setTripForm({ ...tripForm, chofer_nombre: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" placeholder="Nombre del chofer" />
            </div>
            <div>
              <label className="text-xs text-gray-600">Ayudante</label>
              <input type="text" value={tripForm.ayudante_nombre} onChange={(e) => setTripForm({ ...tripForm, ayudante_nombre: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" placeholder="Nombre del ayudante (opcional)" />
            </div>
            <div>
              <label className="text-xs text-gray-600">Punto de expedición</label>
              <input type="text" value={tripForm.punto_emision} onChange={(e) => setTripForm({ ...tripForm, punto_emision: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" placeholder="001" />
            </div>
            <div>
              <label className="text-xs text-gray-600">Observaciones</label>
              <input type="text" value={tripForm.observaciones} onChange={(e) => setTripForm({ ...tripForm, observaciones: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewTrip(false)} className="px-3 py-1.5 text-sm border rounded-lg">Cancelar</button>
              <button type="submit" className="px-4 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700">Crear Viaje</button>
            </div>
          </form>
        </div>
      )}

      {showNewVehicle && (
        <div className="fixed inset-0 bg-black/40 flex items-center justify-center p-4 z-50">
          <form onSubmit={handleCreateVehicle} className="bg-white rounded-xl p-5 w-full max-w-sm space-y-3 shadow-xl">
            <div className="flex justify-between items-center">
              <h2 className="font-bold text-base">Nuevo Vehículo</h2>
              <button type="button" onClick={() => setShowNewVehicle(false)}><X className="h-4 w-4" /></button>
            </div>
            <div>
              <label className="text-xs text-gray-600">Patente / Chapa</label>
              <input required type="text" value={vehicleForm.patente} onChange={(e) => setVehicleForm({ ...vehicleForm, patente: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" />
            </div>
            <div>
              <label className="text-xs text-gray-600">Descripción</label>
              <input type="text" value={vehicleForm.descripcion} onChange={(e) => setVehicleForm({ ...vehicleForm, descripcion: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" />
            </div>
            <div>
              <label className="text-xs text-gray-600">Capacidad máxima (kg)</label>
              <input required type="number" min="1" value={vehicleForm.max_weight_kg} onChange={(e) => setVehicleForm({ ...vehicleForm, max_weight_kg: e.target.value })} className="w-full border rounded-lg px-3 py-1.5 text-sm mt-1" />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewVehicle(false)} className="px-3 py-1.5 text-sm border rounded-lg">Cancelar</button>
              <button type="submit" className="px-4 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700">Guardar</button>
            </div>
          </form>
        </div>
      )}

      {imprimiendo && <ImprimirFacturasModal de={{ trip_id: imprimiendo.id }} titulo={`Carga ${imprimiendo.patente} del ${formatDate(imprimiendo.fecha)}`} onClose={() => setImprimiendo(null)} />}
      {romaneo && createPortal(
        <div id="hoja-carga" className="fixed inset-0 bg-black/50 flex items-center justify-center p-4 z-50">
          {/* Al imprimir sale solo esta hoja y sigue en las que hagan falta */}
          <style>{`@media print { @page { size: A4; margin: 10mm } body > *:not(#hoja-carga) { display: none !important }
            #hoja-carga { position: static !important; display: block !important; padding: 0 !important; background: #fff !important }
            #hoja-carga > div { max-width: none !important; max-height: none !important; overflow: visible !important; box-shadow: none !important; padding: 0 !important }
            html, body { height: auto !important; overflow: visible !important; background: #fff !important }
            #hoja-carga thead { display: table-header-group } #hoja-carga tr { break-inside: avoid } }`}</style>
          <div className="bg-white text-gray-900 rounded-xl p-6 w-full max-w-4xl max-h-[90vh] overflow-y-auto shadow-2xl">
            <div className="flex justify-between items-start mb-4">
              <div>
                <h2 className="text-lg font-bold">Orden de Carga / Romaneo — {romaneo.patente}</h2>
                <p className="text-xs text-gray-500">
                  Fecha: {formatDate(romaneo.fecha)} · Pedidos: {romaneo.total_pedidos} · Total: {formatPYG(romaneo.total_monto)} · Peso: {formatKg(romaneo.total_peso_kg)}
                  {romaneo.chofer_nombre ? ` · Chofer: ${romaneo.chofer_nombre}` : ""}
                  {romaneo.ayudante_nombre ? ` · Ayudante: ${romaneo.ayudante_nombre}` : ""}
                </p>
              </div>
              <div className="flex gap-2 print:hidden">
                <button type="button" onClick={handlePrintRomaneo} className="flex items-center gap-1 px-3 py-1.5 text-sm bg-blue-600 text-white rounded-lg hover:bg-blue-700">
                  <Printer className="h-4 w-4" /> Imprimir
                </button>
                <button type="button" onClick={() => setRomaneo(null)} className="px-2 py-1.5 border rounded-lg"><X className="h-4 w-4" /></button>
              </div>
            </div>

            <h3 className="font-semibold text-sm mb-2">Consolidado por sector</h3>
            {romaneo.sectores.length === 0 ? (
              <p className="text-xs text-gray-400 mb-4">Sin productos asignados.</p>
            ) : (
              romaneo.sectores.map((sec) => (
                <div key={sec.sector} className="mb-4">
                  <div className="text-xs font-bold uppercase text-gray-600 bg-gray-100 px-2 py-1 rounded">{sec.sector}</div>
                  <table className="w-full text-xs border mt-1">
                    <thead className="bg-gray-50">
                      <tr>
                        <th className="text-left p-1.5">SKU</th>
                        <th className="text-left p-1.5">Producto</th>
                        <th className="text-right p-1.5">Cajas</th>
                        <th className="text-right p-1.5">Sueltas</th>
                        <th className="text-right p-1.5">Total u.</th>
                        <th className="text-right p-1.5">Peso (kg)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {sec.productos.map((p) => (
                        <tr key={p.product_id} className="border-t">
                          <td className="p-1.5">{p.sku || "–"}</td>
                          <td className="p-1.5">{p.nombre}</td>
                          <td className="p-1.5 text-right">{p.cajas}</td>
                          <td className="p-1.5 text-right">{p.unidades_sueltas}</td>
                          <td className="p-1.5 text-right font-medium">{p.cantidad_total}</td>
                          <td className="p-1.5 text-right">{formatKg(p.peso_kg)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ))
            )}

            <h3 className="font-semibold text-sm mt-4 mb-2">Detalle por cliente</h3>
            <table className="w-full text-xs border">
              <thead className="bg-gray-50">
                <tr>
                  <th className="text-left p-1.5">#</th>
                  <th className="text-left p-1.5">Cliente</th>
                  <th className="text-left p-1.5">Pedido / Factura</th>
                  <th className="text-left p-1.5">Cond.</th>
                  <th className="text-right p-1.5">Peso</th>
                  <th className="text-right p-1.5">Total</th>
                  <th className="w-20 border-l text-left p-1.5">Llegada</th>
                  <th className="w-20 border-l text-left p-1.5">Km</th>
                </tr>
              </thead>
              <tbody>
                {romaneo.detalle_clientes.map((c) => (
                  <tr key={c.order_numero} className="border-t">
                    <td className="p-1.5">{c.orden_visita}</td>
                    <td className="p-1.5">{c.customer_nombre}</td>
                    <td className="p-1.5">{c.order_numero}{c.factura_numero ? ` / ${c.factura_numero}` : ""}</td>
                    <td className="p-1.5 uppercase">{c.condicion || "–"}</td>
                    <td className="p-1.5 text-right">{formatKg(c.peso_kg)}</td>
                    <td className="p-1.5 text-right font-semibold">{formatPYG(c.total)}</td>
                    <td className="border-l" />
                    <td className="border-l" />
                  </tr>
                ))}
              </tbody>
            </table>

            {/* 11-18: la declaración que firma el chofer en el sistema anterior */}
            <div className="mt-6 text-xs" style={{ breakInside: "avoid" }}>
              <p>
                Declaro que he recibido todas las mercaderías detalladas en este resumen, previa verificación ítem por ítem, por las cuales
                debo hacer posterior entrega de los documentos y valores recibidos a cambio de las mercaderías entregadas.
              </p>
              <div className="mx-auto mt-14 w-64 border-t border-gray-700 pt-1 text-center">
                Firma del funcionario
                {romaneo.chofer_nombre && <div className="font-medium">{romaneo.chofer_nombre}</div>}
              </div>
            </div>
          </div>
        </div>, document.body)}
    </div>
  )
}
