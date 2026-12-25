import { Fragment, useState, useEffect, useCallback, useRef } from "react"
import { GoogleMap, useJsApiLoader, PolylineF, MarkerF, InfoWindowF } from "@react-google-maps/api"
import { api, MapRouteData, MapCustomerData, MapWaypoint } from "../../api"
import { useAuth } from "../../context/AuthContext"
import {
  MapPin, Navigation, Users, RefreshCw, Eye, EyeOff,
  BatteryFull, BatteryMedium, BatteryWarning, AlertTriangle,
  Crosshair, Maximize2, Building2,
} from "lucide-react"

const GMAPS_KEY = import.meta.env.VITE_GOOGLE_MAPS_KEY as string | undefined
const POLL_INTERVAL_MS = 15_000

// Pedro Juan Caballero, Amambay — Depósito Casa Gonzalito S.R.L. (coordenadas exactas SueldOK)
const DEPOT = { lat: -22.570189, lng: -55.735402 }
const MAP_CENTER = { lat: -22.555, lng: -55.734 }
const DEFAULT_ZOOM = 13

const ROUTE_COLORS = [
  "#ef4444", "#f97316", "#eab308", "#22c55e", "#14b8a6",
  "#3b82f6", "#8b5cf6", "#ec4899", "#64748b", "#0ea5e9",
]

const VISIT_STATUS_COLORS: Record<string, string> = {
  completed: "#22c55e",
  in_progress: "#3b82f6",
  pending: "#94a3b8",
  missed: "#ef4444",
  cancelled: "#6b7280",
  rescheduled: "#f97316",
}

const VISIT_STATUS_LABELS: Record<string, string> = {
  completed: "Completada",
  in_progress: "En progreso",
  pending: "Pendiente",
  missed: "No visitado",
  cancelled: "Cancelada",
  rescheduled: "Reprogramada",
}

const SELLER_STATUS_COLORS: Record<string, string> = {
  online: "#22c55e",
  busy: "#f59e0b",
  idle: "#6b7280",
  offline: "#9ca3af",
}

const SELLER_STATUS_LABELS: Record<string, string> = {
  online: "En línea",
  busy: "Ocupado",
  idle: "Inactivo",
  offline: "Desconectado",
}

function visitStatusLabel(status?: string | null): string {
  if (!status) return "Pendiente"
  return VISIT_STATUS_LABELS[status] ?? status
}

function sellerStatusLabel(status?: string | null): string {
  if (!status) return "Desconectado"
  return SELLER_STATUS_LABELS[status] ?? status
}

function toCoord(lat: unknown, lng: unknown): { lat: number; lng: number } | null {
  if (lat == null || lng == null || lat === "" || lng === "") return null
  const nLat = Number(lat)
  const nLng = Number(lng)
  if (!Number.isFinite(nLat) || !Number.isFinite(nLng)) return null
  if (nLat === 0 && nLng === 0) return null
  return { lat: nLat, lng: nLng }
}

function visitStatusIcon(status: string): string {
  const c = VISIT_STATUS_COLORS[status] ?? "#94a3b8"
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">
      <circle cx="14" cy="14" r="11" fill="${c}" stroke="white" stroke-width="2.5"/>
    </svg>`
  )}`
}

function depotIcon(): string {
  return `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 36 36">
      <polygon points="18,2 34,34 2,34" fill="#0f172a" stroke="white" stroke-width="2.5"/>
    </svg>`
  )}`
}

interface SelectedWaypoint {
  route: MapRouteData
  waypoint: MapWaypoint
  position: { lat: number; lng: number }
}

export default function MapaPage() {
  const { user } = useAuth()
  const companyId = (user as any)?.company_id ?? "00000000-0000-0000-0000-000000000010"

  const { isLoaded, loadError } = useJsApiLoader({
    googleMapsApiKey: GMAPS_KEY ?? "",
    id: "google-map-script",
    language: "es",
    region: "PY",
  })

  const [routes, setRoutes] = useState<MapRouteData[]>([])
  const [customers, setCustomers] = useState<MapCustomerData[]>([])
  const [liveData, setLiveData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [lastUpdate, setLastUpdate] = useState("")

  const [layerRoutes, setLayerRoutes] = useState(true)
  const [layerCustomers, setLayerCustomers] = useState(true)
  const [layerSellers, setLayerSellers] = useState(true)

  const [selectedWaypoint, setSelectedWaypoint] = useState<SelectedWaypoint | null>(null)
  const [selectedCustomer, setSelectedCustomer] = useState<MapCustomerData | null>(null)
  const [selectedSeller, setSelectedSeller] = useState<any | null>(null)
  const [selectedDepot, setSelectedDepot] = useState(false)

  const mapRef = useRef<google.maps.Map | null>(null)

  const clearSelection = useCallback(() => {
    setSelectedWaypoint(null)
    setSelectedCustomer(null)
    setSelectedSeller(null)
    setSelectedDepot(false)
  }, [])

  const loadStaticLayers = useCallback(async () => {
    const [routesRes, customersRes] = await Promise.allSettled([
      api.distribuidora.tracking.map.routes(companyId),
      api.distribuidora.tracking.map.customers(companyId),
    ])

    const errors: string[] = []
    if (routesRes.status === "fulfilled" && Array.isArray(routesRes.value)) {
      setRoutes(routesRes.value)
    } else if (routesRes.status === "rejected") {
      console.error("Error cargando rutas del mapa:", routesRes.reason)
      errors.push("rutas")
    }

    if (customersRes.status === "fulfilled" && Array.isArray(customersRes.value)) {
      setCustomers(customersRes.value)
    } else if (customersRes.status === "rejected") {
      console.error("Error cargando clientes del mapa:", customersRes.reason)
      errors.push("clientes")
    }

    if (errors.length > 0) {
      setErrorMsg(`No se pudieron cargar las capas de ${errors.join(" y ")}.`)
    } else {
      setErrorMsg(null)
    }
  }, [companyId])

  const loadLive = useCallback(async () => {
    try {
      const d = await api.distribuidora.tracking.liveMap(companyId)
      setLiveData(d)
      setLastUpdate(new Date().toLocaleTimeString("es-PY"))
    } catch (e) {
      console.error("Error cargando vendedores en vivo:", e)
    } finally {
      setLoading(false)
    }
  }, [companyId])

  useEffect(() => {
    loadStaticLayers()
    loadLive()
    const iv = setInterval(loadLive, POLL_INTERVAL_MS)
    return () => clearInterval(iv)
  }, [loadStaticLayers, loadLive])

  const sellers: any[] = Array.isArray(liveData?.sellers) ? liveData.sellers : []
  const sellersWithCoords = sellers.filter(s => toCoord(s.lat, s.lng) !== null)
  const customersWithCoords = customers.filter(c => toCoord(c.lat, c.lng) !== null)

  const centerOnPJC = useCallback(() => {
    if (!mapRef.current) return
    mapRef.current.panTo(MAP_CENTER)
    mapRef.current.setZoom(DEFAULT_ZOOM)
  }, [])

  const fitAllPoints = useCallback(() => {
    if (!mapRef.current || typeof google === "undefined") return
    const bounds = new google.maps.LatLngBounds()
    let count = 0

    if (layerRoutes) {
      bounds.extend(DEPOT)
      count++
      for (const route of routes) {
        for (const wp of route.waypoints) {
          const pt = toCoord(wp.lat, wp.lng)
          if (pt) {
            bounds.extend(pt)
            count++
          }
        }
      }
    }

    if (layerCustomers) {
      for (const c of customersWithCoords) {
        const pt = toCoord(c.lat, c.lng)
        if (pt) {
          bounds.extend(pt)
          count++
        }
      }
    }

    if (layerSellers) {
      for (const s of sellersWithCoords) {
        const pt = toCoord(s.lat, s.lng)
        if (pt) {
          bounds.extend(pt)
          count++
        }
      }
    }

    if (count > 1) {
      mapRef.current.fitBounds(bounds, 60)
    } else {
      centerOnPJC()
    }
  }, [layerRoutes, layerCustomers, layerSellers, routes, customersWithCoords, sellersWithCoords, centerOnPJC])

  if (!GMAPS_KEY) {
    return (
      <div className="flex flex-col items-center justify-center h-[calc(100vh-8rem)] min-h-[480px] gap-4 text-center p-8">
        <AlertTriangle className="w-12 h-12 text-yellow-500" />
        <h2 className="text-xl font-semibold text-gray-900 dark:text-white">Clave de Google Maps no configurada</h2>
        <p className="text-sm text-gray-500 dark:text-slate-400 max-w-sm">
          Agrega <code className="bg-gray-100 dark:bg-slate-800 px-1 rounded">VITE_GOOGLE_MAPS_KEY=&lt;tu_clave&gt;</code> en{" "}
          <code className="bg-gray-100 dark:bg-slate-800 px-1 rounded">ui-web/.env.local</code> y reinicia el servidor.
        </p>
      </div>
    )
  }

  if (loadError) {
    return (
      <div className="flex flex-col items-center justify-center h-[calc(100vh-8rem)] min-h-[480px] gap-4 p-8">
        <AlertTriangle className="w-12 h-12 text-red-500" />
        <p className="text-sm text-red-600 dark:text-red-400">Error al cargar Google Maps: {loadError.message}</p>
      </div>
    )
  }

  const totalVisiblePOIs =
    (layerRoutes ? routes.reduce((acc, r) => acc + r.waypoints.filter(w => toCoord(w.lat, w.lng) !== null).length, 0) : 0) +
    (layerCustomers ? customersWithCoords.length : 0) +
    (layerSellers ? sellersWithCoords.length : 0)

  return (
    <div className="flex flex-col h-[calc(100vh-7.5rem)] min-h-[560px] rounded-2xl overflow-hidden border border-gray-200 dark:border-slate-800 bg-white dark:bg-slate-900 shadow-sm">
      {/* Barra superior */}
      <div className="flex items-center gap-2.5 px-4 py-2.5 bg-white dark:bg-slate-900 border-b border-gray-200 dark:border-slate-800 flex-wrap">
        <div className="flex items-center gap-2 mr-2">
          <h1 className="text-base font-semibold text-gray-900 dark:text-white">Mapa en tiempo real</h1>
          <span className="text-xs px-2 py-0.5 rounded-full bg-teal-50 dark:bg-teal-950/60 text-teal-700 dark:text-teal-300 border border-teal-200 dark:border-teal-800 font-medium">
            Pedro Juan Caballero
          </span>
        </div>

        {/* Selectores de capas */}
        <LayerToggle
          active={layerRoutes}
          onClick={() => setLayerRoutes(v => !v)}
          icon={<Navigation className="w-3.5 h-3.5" />}
          label={`Rutas (${routes.length})`}
        />
        <LayerToggle
          active={layerCustomers}
          onClick={() => setLayerCustomers(v => !v)}
          icon={<MapPin className="w-3.5 h-3.5" />}
          label={`Clientes (${customersWithCoords.length})`}
        />
        <LayerToggle
          active={layerSellers}
          onClick={() => setLayerSellers(v => !v)}
          icon={<Users className="w-3.5 h-3.5" />}
          label={`Vendedores (${sellersWithCoords.length})`}
        />

        <div className="ml-auto flex items-center gap-1.5 text-xs text-gray-500 dark:text-slate-400">
          <button
            onClick={centerOnPJC}
            className="flex items-center gap-1 px-2.5 py-1 rounded-lg border border-gray-200 dark:border-slate-700 hover:bg-gray-100 dark:hover:bg-slate-800 text-gray-700 dark:text-slate-200 transition-colors"
            title="Centrar en Pedro Juan Caballero"
          >
            <Crosshair className="w-3.5 h-3.5" />
            <span>Centrar PJC</span>
          </button>
          {totalVisiblePOIs > 0 && (
            <button
              onClick={fitAllPoints}
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg border border-gray-200 dark:border-slate-700 hover:bg-gray-100 dark:hover:bg-slate-800 text-gray-700 dark:text-slate-200 transition-colors"
              title="Ajustar vista a todos los puntos"
            >
              <Maximize2 className="w-3.5 h-3.5" />
              <span>Ver todos</span>
            </button>
          )}
          {lastUpdate && <span className="hidden sm:inline ml-1">{lastUpdate}</span>}
          <button
            onClick={() => {
              setLoading(true)
              loadStaticLayers()
              loadLive()
            }}
            className="p-1.5 hover:bg-gray-100 dark:hover:bg-slate-800 rounded-lg transition-colors"
            title="Actualizar mapa"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? "animate-spin" : ""}`} />
          </button>
        </div>
      </div>

      {/* Aviso de error parcial */}
      {errorMsg && (
        <div className="px-4 py-2 bg-amber-50 dark:bg-amber-950/40 border-b border-amber-200 dark:border-amber-800 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 flex-shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Contenedor del mapa */}
      <div className="flex-1 relative">
        {isLoaded ? (
          <GoogleMap
            mapContainerStyle={{ width: "100%", height: "100%" }}
            center={MAP_CENTER}
            zoom={DEFAULT_ZOOM}
            options={{
              mapTypeControl: true,
              streetViewControl: false,
              fullscreenControl: true,
              zoomControl: true,
              clickableIcons: true,
            }}
            onLoad={m => {
              mapRef.current = m
            }}
            onClick={clearSelection}
          >
            {/* CAPA 1: Rutas y paradas */}
            {layerRoutes &&
              routes.map(route => {
                const validWps = route.waypoints
                  .map(wp => ({ wp, pt: toCoord(wp.lat, wp.lng) }))
                  .filter((item): item is { wp: MapWaypoint; pt: { lat: number; lng: number } } => item.pt !== null)

                const depotPt = toCoord(route.depot_lat, route.depot_lng) ?? DEPOT
                const color = route.color || ROUTE_COLORS[route.color_index % ROUTE_COLORS.length] || "#3b82f6"
                const allPoints = [depotPt, ...validWps.map(item => item.pt), depotPt]

                return (
                  <Fragment key={route.route_id}>
                    {validWps.length > 0 && (
                      <PolylineF
                        path={allPoints}
                        options={{ strokeColor: color, strokeWeight: 3.5, strokeOpacity: 0.85, geodesic: true }}
                      />
                    )}
                    {validWps.map(({ wp, pt }, i) => (
                      <MarkerF
                        key={`wp-${route.route_id}-${wp.customer_id}-${i}`}
                        position={pt}
                        icon={{
                          url: visitStatusIcon(wp.visit_status),
                          scaledSize: new google.maps.Size(24, 24),
                          anchor: new google.maps.Point(12, 12),
                        }}
                        label={{
                          text: String(wp.orden_visita + 1),
                          color: "white",
                          fontSize: "10px",
                          fontWeight: "bold",
                        }}
                        title={`${wp.razon_social} — ${route.route_name}`}
                        onClick={() => {
                          clearSelection()
                          setSelectedWaypoint({ route, waypoint: wp, position: pt })
                        }}
                      />
                    ))}
                  </Fragment>
                )
              })}

            {/* Marcador del Depósito */}
            {layerRoutes && (
              <MarkerF
                position={DEPOT}
                icon={{
                  url: depotIcon(),
                  scaledSize: new google.maps.Size(34, 34),
                  anchor: new google.maps.Point(17, 17),
                }}
                title="Depósito Casa Gonzalito — Pedro Juan Caballero"
                onClick={() => {
                  clearSelection()
                  setSelectedDepot(true)
                }}
              />
            )}

            {/* CAPA 2: Clientes geocodificados */}
            {layerCustomers &&
              customersWithCoords.map(c => {
                const pt = toCoord(c.lat, c.lng)!
                return (
                  <MarkerF
                    key={c.customer_id}
                    position={pt}
                    icon={{
                      url: visitStatusIcon(c.visit_status),
                      scaledSize: new google.maps.Size(20, 20),
                      anchor: new google.maps.Point(10, 10),
                    }}
                    title={c.razon_social}
                    onClick={() => {
                      clearSelection()
                      setSelectedCustomer(c)
                    }}
                  />
                )
              })}

            {/* CAPA 3: Vendedores en tiempo real */}
            {layerSellers &&
              sellersWithCoords.map((s: any) => {
                const pt = toCoord(s.lat, s.lng)!
                const color = SELLER_STATUS_COLORS[s.status] ?? "#9ca3af"
                const initial = (s.nombre ?? "?").charAt(0).toUpperCase()
                const svgIcon = `data:image/svg+xml;charset=UTF-8,${encodeURIComponent(
                  `<svg xmlns="http://www.w3.org/2000/svg" width="44" height="44" viewBox="0 0 44 44">
                    <circle cx="22" cy="22" r="18" fill="${color}" stroke="white" stroke-width="3" opacity="0.95"/>
                    <text x="22" y="28" text-anchor="middle" fill="white" font-size="18" font-weight="bold" font-family="system-ui, sans-serif">${initial}</text>
                  </svg>`
                )}`
                return (
                  <MarkerF
                    key={s.seller_id}
                    position={pt}
                    icon={{
                      url: svgIcon,
                      scaledSize: new google.maps.Size(40, 40),
                      anchor: new google.maps.Point(20, 20),
                    }}
                    title={`${s.nombre} (${sellerStatusLabel(s.status)})`}
                    onClick={() => {
                      clearSelection()
                      setSelectedSeller(s)
                    }}
                  />
                )
              })}

            {/* Ventana de información: Depósito */}
            {selectedDepot && (
              <InfoWindowF position={DEPOT} onCloseClick={() => setSelectedDepot(false)}>
                <div className="text-sm text-slate-800 max-w-xs">
                  <div className="font-semibold flex items-center gap-1.5">
                    <Building2 className="w-4 h-4 text-slate-700" />
                    <span>Depósito Casa Gonzalito</span>
                  </div>
                  <div className="text-slate-500 text-xs mt-0.5">Pedro Juan Caballero, Amambay</div>
                </div>
              </InfoWindowF>
            )}

            {/* Ventana de información: Parada de ruta */}
            {selectedWaypoint && (
              <InfoWindowF
                position={selectedWaypoint.position}
                onCloseClick={() => setSelectedWaypoint(null)}
              >
                <div className="text-sm text-slate-800 max-w-xs">
                  <div className="font-semibold">
                    Parada #{selectedWaypoint.waypoint.orden_visita + 1} · {selectedWaypoint.waypoint.razon_social}
                  </div>
                  <div className="text-slate-500 text-xs mt-0.5">
                    {selectedWaypoint.route.route_name}
                    {selectedWaypoint.route.seller_name ? ` — ${selectedWaypoint.route.seller_name}` : ""}
                  </div>
                  <div className="flex items-center gap-1.5 mt-1.5">
                    <span
                      className="w-2.5 h-2.5 rounded-full inline-block"
                      style={{ background: VISIT_STATUS_COLORS[selectedWaypoint.waypoint.visit_status] ?? "#94a3b8" }}
                    />
                    <span className="text-xs font-medium">{visitStatusLabel(selectedWaypoint.waypoint.visit_status)}</span>
                  </div>
                  <div className="flex items-center gap-1.5 mt-1 text-xs text-slate-500">
                    <span
                      className="w-2.5 h-2.5 rounded-full inline-block"
                      style={{
                        background:
                          selectedWaypoint.route.color ||
                          ROUTE_COLORS[selectedWaypoint.route.color_index % ROUTE_COLORS.length],
                      }}
                    />
                    <span>
                      Ruta {selectedWaypoint.route.color_index + 1} ({selectedWaypoint.route.waypoints.length} paradas)
                    </span>
                  </div>
                </div>
              </InfoWindowF>
            )}

            {/* Ventana de información: Cliente */}
            {selectedCustomer && toCoord(selectedCustomer.lat, selectedCustomer.lng) && (
              <InfoWindowF
                position={toCoord(selectedCustomer.lat, selectedCustomer.lng)!}
                onCloseClick={() => setSelectedCustomer(null)}
              >
                <div className="text-sm text-slate-800 max-w-xs">
                  <div className="font-semibold">{selectedCustomer.razon_social}</div>
                  {selectedCustomer.direccion && (
                    <div className="text-slate-500 text-xs mt-0.5">{selectedCustomer.direccion}</div>
                  )}
                  {selectedCustomer.ciudad && (
                    <div className="text-slate-400 text-xs">{selectedCustomer.ciudad}</div>
                  )}
                  <div className="flex items-center gap-1.5 mt-1.5">
                    <span
                      className="w-2.5 h-2.5 rounded-full inline-block"
                      style={{ background: VISIT_STATUS_COLORS[selectedCustomer.visit_status] ?? "#94a3b8" }}
                    />
                    <span className="text-xs font-medium">{visitStatusLabel(selectedCustomer.visit_status)}</span>
                  </div>
                </div>
              </InfoWindowF>
            )}

            {/* Ventana de información: Vendedor */}
            {selectedSeller && toCoord(selectedSeller.lat, selectedSeller.lng) && (
              <InfoWindowF
                position={toCoord(selectedSeller.lat, selectedSeller.lng)!}
                onCloseClick={() => setSelectedSeller(null)}
              >
                <div className="text-sm text-slate-800">
                  <div className="font-semibold">{selectedSeller.nombre}</div>
                  <div className="flex items-center gap-1.5 mt-1">
                    <span
                      className="w-2.5 h-2.5 rounded-full inline-block"
                      style={{ background: SELLER_STATUS_COLORS[selectedSeller.status] ?? "#9ca3af" }}
                    />
                    <span className="text-xs font-medium">{sellerStatusLabel(selectedSeller.status)}</span>
                  </div>
                  {selectedSeller.battery_level != null && (
                    <div className="flex items-center gap-1 mt-1 text-slate-600">
                      {selectedSeller.battery_level <= 20 ? (
                        <BatteryWarning className="w-3.5 h-3.5 text-red-500" />
                      ) : selectedSeller.battery_level <= 50 ? (
                        <BatteryMedium className="w-3.5 h-3.5 text-yellow-500" />
                      ) : (
                        <BatteryFull className="w-3.5 h-3.5 text-green-500" />
                      )}
                      <span className="text-xs">Batería: {selectedSeller.battery_level}%</span>
                    </div>
                  )}
                </div>
              </InfoWindowF>
            )}
          </GoogleMap>
        ) : (
          <div className="flex items-center justify-center h-full">
            <RefreshCw className="w-8 h-8 animate-spin text-gray-400" />
          </div>
        )}

        {/* Leyenda en español */}
        <div className="absolute bottom-4 left-4 bg-white/95 dark:bg-slate-900/95 backdrop-blur rounded-xl shadow-md border border-gray-200 dark:border-slate-700 p-3 text-xs text-gray-700 dark:text-slate-200 space-y-1.5">
          <div className="font-semibold text-[11px] uppercase tracking-wider text-gray-500 dark:text-slate-400 mb-1">
            Estado de visita
          </div>
          {Object.entries(VISIT_STATUS_COLORS).map(([status, color]) => (
            <div key={status} className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full inline-block flex-shrink-0" style={{ background: color }} />
              <span>{visitStatusLabel(status)}</span>
            </div>
          ))}
        </div>

        {/* Aviso si no hay puntos geocodificados */}
        {!loading && totalVisiblePOIs === 0 && !errorMsg && (
          <div className="absolute top-4 left-1/2 -translate-x-1/2 bg-white/95 dark:bg-slate-900/95 backdrop-blur rounded-xl shadow-md border border-gray-200 dark:border-slate-700 px-3.5 py-2 text-xs text-gray-600 dark:text-slate-300 flex items-center gap-2">
            <MapPin className="w-4 h-4 text-teal-600 flex-shrink-0" />
            <span>Sin clientes geocodificados ni vendedores con ubicación activa en este momento.</span>
          </div>
        )}

        {/* Contador de vendedores en línea */}
        {layerSellers && sellers.length > 0 && (
          <div className="absolute top-14 right-3 bg-white/95 dark:bg-slate-900/95 backdrop-blur rounded-xl shadow-md border border-gray-200 dark:border-slate-700 px-3 py-2 text-xs text-gray-700 dark:text-slate-200 flex items-center gap-2">
            <Users className="w-4 h-4 text-blue-500" />
            <span>{sellers.filter((s: any) => s.status === "online").length} en línea</span>
          </div>
        )}
      </div>
    </div>
  )
}

function LayerToggle({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean
  onClick: () => void
  icon: React.ReactNode
  label: string
}) {
  return (
    <button
      onClick={onClick}
      className={`flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
        active
          ? "bg-blue-50 dark:bg-blue-950/60 border-blue-300 dark:border-blue-700 text-blue-700 dark:text-blue-300"
          : "bg-gray-50 dark:bg-slate-800 border-gray-200 dark:border-slate-700 text-gray-400 dark:text-slate-500"
      }`}
    >
      {active ? <Eye className="w-3.5 h-3.5" /> : <EyeOff className="w-3.5 h-3.5" />}
      {icon}
      {label}
    </button>
  )
}
