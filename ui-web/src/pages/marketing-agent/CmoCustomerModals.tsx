import { useEffect, useState } from "react"
import { Eye, Loader2, Search, ShieldAlert, Sparkles, Tag, X, Zap } from "lucide-react"
import { api, type Product } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"

interface CmoCustomer360ModalProps {
  customerId: string
  customerName: string
  onClose: () => void
  onOpenCreateOffer: (opts: { customerId: string; customerName: string; preselectProduct?: { id: string; nombre: string } }) => void
}

export function CmoCustomer360Modal({
  customerId,
  customerName,
  onClose,
  onOpenCreateOffer,
}: CmoCustomer360ModalProps) {
  const [profile, setProfile] = useState<any>(null)
  const [offers, setOffers] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let active = true
    setLoading(true)
    Promise.allSettled([
      api.customer360.getProfile(customerId),
      api.customer360.getCustomerOffers(customerId),
    ])
      .then(([pRes, oRes]) => {
        if (!active) return
        if (pRes.status === "fulfilled") setProfile(pRes.value)
        if (oRes.status === "fulfilled") setOffers(Array.isArray(oRes.value) ? oRes.value : [])
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [customerId])

  const cust = profile?.customer
  const basket: any[] = Array.isArray(profile?.frequent_basket) ? profile.frequent_basket : []

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4">
      <div className="w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
        {/* Cabecera fija */}
        <div className="shrink-0 flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <Eye className="w-4 h-4 text-cyan-600 shrink-0" />
              <h3 className="text-base font-black text-slate-900 dark:text-white truncate">
                {cust?.razon_social || customerName}
              </h3>
              {cust?.arquetipo && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-black bg-purple-100 text-purple-800 dark:bg-purple-950/70 dark:text-purple-200">
                  {cust.arquetipo}
                </span>
              )}
            </div>
            <p className="text-xs text-slate-500 mt-0.5 font-mono">
              {cust?.ruc ? `RUC: ${cust.ruc}` : cust?.ci ? `CI: ${cust.ci}` : ""}
              {cust?.telefono ? ` · Tel: ${cust.telefono}` : ""}
              {cust?.ciudad ? ` · ${cust.ciudad}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-700 hover:bg-slate-200/60 dark:hover:bg-slate-800"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Cuerpo scrolleable */}
        <div className="flex-1 overflow-y-auto p-6 space-y-5">
          {loading ? (
            <div className="py-12 text-center text-xs text-slate-400">
              <Loader2 className="w-6 h-6 animate-spin mx-auto mb-2 text-cyan-600" />
              Cargando perfil Customer 360°...
            </div>
          ) : !profile ? (
            <p className="text-xs text-rose-500 text-center py-8">No se pudo cargar el perfil 360° de este cliente.</p>
          ) : (
            <>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">ExtraClub</p>
                  <p className="text-sm font-black text-amber-600 dark:text-amber-400 mt-1">
                    {(profile?.loyalty?.total_points || 0).toLocaleString("es-PY")} pts
                  </p>
                  <p className="text-[10px] text-slate-400 whitespace-nowrap">
                    Valor: {formatPYG(profile?.loyalty?.redeemable_value_pyg || 0)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Límite Crédito</p>
                  <p className="text-sm font-black text-emerald-600 dark:text-emerald-400 mt-1 whitespace-nowrap">
                    {formatPYG(cust?.limite_credito || cust?.credito_limite || 0)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Canasta Top</p>
                  <p className="text-sm font-black text-slate-900 dark:text-white mt-1">
                    {basket.length} productos
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Ofertas 1x1</p>
                  <p className="text-sm font-black text-purple-600 dark:text-purple-400 mt-1">
                    {offers.filter((o) => !o.usado).length} activas
                  </p>
                </div>
              </div>

              {/* Canasta frecuente */}
              <section className="space-y-2">
                <h4 className="text-xs font-black uppercase tracking-wider text-slate-700 dark:text-slate-200">
                  Canasta Frecuente (Clic para ofertar)
                </h4>
                {basket.length === 0 ? (
                  <p className="text-xs text-slate-400 italic">Sin productos frecuentes calculados aún.</p>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {basket.slice(0, 6).map((b: any) => (
                      <div
                        key={b.product_id}
                        className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <p className="text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                            {b.product_name || b.nombre || "Producto"}
                          </p>
                          <p className="text-[10px] text-slate-500">
                            {b.purchase_count || b.veces || 0} compras
                            {b.total_spent ? ` · ${formatPYG(b.total_spent)}` : ""}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            onOpenCreateOffer({
                              customerId,
                              customerName: cust?.razon_social || customerName,
                              preselectProduct: {
                                id: b.product_id,
                                nombre: b.product_name || b.nombre || "Producto",
                              },
                            })
                          }
                          className="px-2 py-1 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-[10px] font-bold shrink-0 flex items-center gap-1"
                        >
                          <Zap className="w-3 h-3" /> Ofertar
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Ofertas 1x1 existentes */}
              <section className="space-y-2">
                <h4 className="text-xs font-black uppercase tracking-wider text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
                  <Tag className="w-3.5 h-3.5 text-purple-500" /> Ofertas 1-a-1 del Cliente
                </h4>
                {offers.length === 0 ? (
                  <p className="text-xs text-slate-400 italic">No tiene ofertas personalizadas registradas.</p>
                ) : (
                  <div className="space-y-1.5">
                    {offers.slice(0, 6).map((o: any) => (
                      <div
                        key={o.id}
                        className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <p className="font-bold text-slate-800 dark:text-slate-100 truncate">{o.titulo}</p>
                          <p className="text-[10px] text-slate-400 truncate">{o.producto_nombre || o.descripcion}</p>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="font-mono font-black text-emerald-600 dark:text-emerald-400 whitespace-nowrap">
                            {formatPYG(o.valor || 0)}
                          </span>
                          <span
                            className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              o.usado
                                ? "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                                : "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                            }`}
                          >
                            {o.usado ? "Canjeada" : "Vigente"}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </>
          )}
        </div>

        {/* Pie fijo */}
        <div className="shrink-0 flex items-center justify-between px-6 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          <button
            type="button"
            onClick={() =>
              onOpenCreateOffer({
                customerId,
                customerName: cust?.razon_social || customerName,
              })
            }
            className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-bold flex items-center gap-1.5"
          >
            <Zap className="w-3.5 h-3.5" /> Crear Promo 1x1
          </button>
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            Cerrar
          </button>
        </div>
      </div>
    </div>
  )
}

interface CmoCreateOfferModalProps {
  customerId: string
  customerName: string
  favoritos?: string[]
  preselectProduct?: { id: string; nombre: string } | null
  onClose: () => void
  onCreated?: () => void
}

export function CmoCreateOfferModal({
  customerId,
  customerName,
  favoritos = [],
  preselectProduct = null,
  onClose,
  onCreated,
}: CmoCreateOfferModalProps) {
  const toast = useToast()
  const [searchProd, setSearchProd] = useState(preselectProduct?.nombre || favoritos[0] || "")
  const [products, setProducts] = useState<Product[]>([])
  const [searching, setSearching] = useState(false)
  const [selectedProd, setSelectedProd] = useState<{ id: string; nombre: string } | null>(preselectProduct)
  const [promoCheck, setPromoCheck] = useState<any>(null)
  const [checkingPromo, setCheckingPromo] = useState(false)

  const [titulo, setTitulo] = useState("")
  const [descripcion, setDescripcion] = useState("")
  const [valor, setValor] = useState<number>(0)
  const [diasValidez, setDiasValidez] = useState<number>(7)
  const [submitting, setSubmitting] = useState(false)

  useEffect(() => {
    if (!searchProd.trim() || selectedProd?.nombre === searchProd) return
    const t = setTimeout(async () => {
      setSearching(true)
      try {
        const res = await api.products.list({ search: searchProd.trim(), limit: 10 })
        setProducts(Array.isArray(res) ? res : [])
      } catch {
        setProducts([])
      } finally {
        setSearching(false)
      }
    }, 250)
    return () => clearTimeout(t)
  }, [searchProd, selectedProd?.nombre])

  const selectProduct = async (p: { id: string; nombre: string }) => {
    setSelectedProd(p)
    setSearchProd(p.nombre)
    setProducts([])
    setCheckingPromo(true)
    try {
      const chk = await api.customer360.checkProductPromo(p.id)
      setPromoCheck(chk)
      const sug = Math.round(chk?.precio_sugerido || chk?.precio_venta || 0)
      setValor(sug)
      setTitulo(`Oferta 1x1: ${p.nombre.slice(0, 60)}`)
      setDescripcion(`Precio especial exclusivo para ${customerName}`)
    } catch {
      setPromoCheck(null)
    } finally {
      setCheckingPromo(false)
    }
  }

  useEffect(() => {
    if (preselectProduct) {
      selectProduct(preselectProduct)
    }
  }, [preselectProduct?.id])

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedProd || valor <= 0) {
      toast.error("Faltan datos", "Seleccioná un producto y un precio oferta válido")
      return
    }
    setSubmitting(true)
    try {
      await api.customer360.createOffer({
        customer_id: customerId,
        product_id: selectedProd.id,
        titulo: titulo.trim() || `Oferta 1x1: ${selectedProd.nombre}`,
        descripcion: descripcion.trim() || "Oferta personalizada Copiloto CMO",
        tipo: "precio_fijo",
        valor,
        dias_validez: diasValidez || 7,
      })
      toast.success("Promo 1x1 activada en caja", `${selectedProd.nombre} a ${formatPYG(valor)} para ${customerName}`)
      onCreated?.()
      onClose()
    } catch (err: any) {
      toast.error("No se pudo crear la promo", err?.message || "Verificá el margen mínimo")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800"
      >
        {/* Cabecera fija */}
        <div className="shrink-0 flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          <div>
            <h3 className="text-base font-black text-slate-900 dark:text-white flex items-center gap-2">
              <Zap className="w-4 h-4 text-purple-600" /> Crear Promo 1x1 Directa
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">Cliente: <b className="text-slate-700 dark:text-slate-200">{customerName}</b></p>
          </div>
          <button type="button" onClick={onClose} className="p-2 rounded-xl text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Cuerpo scrolleable */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {favoritos.length > 0 && (
            <div>
              <p className="text-[10px] font-bold uppercase text-slate-400 mb-1.5">Favoritos del cliente</p>
              <div className="flex flex-wrap gap-1.5">
                {favoritos.slice(0, 4).map((fav) => (
                  <button
                    key={fav}
                    type="button"
                    onClick={() => {
                      setSelectedProd(null)
                      setSearchProd(fav)
                    }}
                    className="px-2.5 py-1 rounded-full text-[11px] font-bold bg-purple-50 hover:bg-purple-100 text-purple-700 dark:bg-purple-950/60 dark:text-purple-200"
                  >
                    {fav}
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="relative">
            <label className="label-sm">Producto *</label>
            <div className="relative">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={searchProd}
                onChange={(e) => {
                  setSelectedProd(null)
                  setSearchProd(e.target.value)
                }}
                placeholder="Buscar producto por nombre o código..."
                className="input pl-9 text-xs w-full"
              />
              {searching && <Loader2 className="w-4 h-4 animate-spin text-purple-500 absolute right-3 top-1/2 -translate-y-1/2" />}
            </div>
            {products.length > 0 && !selectedProd && (
              <div className="mt-1 max-h-44 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg divide-y divide-slate-100 dark:divide-slate-800">
                {products.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => selectProduct({ id: p.id, nombre: p.nombre })}
                    className="w-full text-left px-3 py-2 hover:bg-purple-50 dark:hover:bg-purple-950/30 flex items-center justify-between text-xs"
                  >
                    <span className="font-bold text-slate-800 dark:text-slate-100 truncate">{p.nombre}</span>
                    <span className="font-mono text-emerald-600 dark:text-emerald-400 shrink-0 ml-2">
                      {formatPYG(p.precio_venta || 0)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {checkingPromo && (
            <div className="text-xs text-purple-600 flex items-center gap-2">
              <Loader2 className="w-3.5 h-3.5 animate-spin" /> Validando costo y margen mínimo...
            </div>
          )}

          {promoCheck && (
            <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200 dark:border-slate-700 text-xs space-y-1">
              <div className="flex justify-between">
                <span className="text-slate-500">Precio venta actual:</span>
                <span className="font-mono font-bold">{formatPYG(promoCheck.precio_venta || 0)}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-500">Piso seguro (+5% margen):</span>
                <span className="font-mono font-bold text-amber-600">{formatPYG(promoCheck.safety_floor || 0)}</span>
              </div>
              {promoCheck.has_active_promo && (
                <p className="text-[11px] text-amber-600 flex items-center gap-1 pt-1">
                  <ShieldAlert className="w-3.5 h-3.5" /> Ya tiene promo activa: {promoCheck.promo_vigente_nombre} ({formatPYG(promoCheck.promo_vigente_precio || 0)})
                </p>
              )}
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="label-sm">Precio Oferta (PYG) *</label>
              <CurrencyInput
                value={valor}
                onChangeValue={(v) => setValor(v || 0)}
                className="input text-xs font-mono font-black w-full"
              />
            </div>
            <div>
              <label className="label-sm">Validez (días)</label>
              <input
                type="number"
                min={1}
                max={60}
                value={diasValidez}
                onChange={(e) => setDiasValidez(parseInt(e.target.value) || 7)}
                className="input text-xs font-mono font-bold w-full"
              />
            </div>
          </div>

          <div>
            <label className="label-sm">Título de la Oferta</label>
            <input
              type="text"
              value={titulo}
              onChange={(e) => setTitulo(e.target.value)}
              className="input text-xs w-full"
              placeholder="Ej: Oferta Especial Pronto Dog"
            />
          </div>

          <div>
            <label className="label-sm">Descripción</label>
            <input
              type="text"
              value={descripcion}
              onChange={(e) => setDescripcion(e.target.value)}
              className="input text-xs w-full"
              placeholder="Detalle visible para caja / WhatsApp"
            />
          </div>
        </div>

        {/* Pie fijo */}
        <div className="shrink-0 flex items-center justify-end gap-2 px-6 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200"
          >
            Cancelar
          </button>
          <button
            type="submit"
            disabled={submitting || !selectedProd || valor <= 0}
            className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5"
          >
            {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
            Activar Promo 1x1 en Caja
          </button>
        </div>
      </form>
    </div>
  )
}
