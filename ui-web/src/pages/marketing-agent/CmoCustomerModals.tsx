import { useEffect, useMemo, useState } from "react"
import {
  CheckSquare, Eye, Loader2, MessageCircle, Receipt, Search, Send,
  Sparkles, Square, Tag, X, Zap,
} from "lucide-react"
import { api, type Product } from "../../api"
import { useToast } from "../../context/ToastContext"
import { formatPYG } from "../../utils/format"

interface CmoCustomer360ModalProps {
  customerId: string
  customerName: string
  onClose: () => void
  onOpenCreateOffer: (opts: {
    customerId: string
    customerName: string
    telefono?: string
    preselectProduct?: { id: string; producto: string }
  }) => void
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
  const recentSales: any[] = Array.isArray(profile?.recent_sales) ? profile.recent_sales : []
  const ba = profile?.basket_analysis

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
                  <p className="text-[10px] font-bold uppercase text-slate-400">Ticket Promedio</p>
                  <p className="text-sm font-black text-emerald-600 dark:text-emerald-400 mt-1 whitespace-nowrap">
                    {formatPYG(ba?.avg_ticket || 0)}
                  </p>
                  {(ba?.preferred_day || ba?.preferred_hour != null) && (
                    <p className="text-[10px] text-slate-400 truncate">
                      {ba?.preferred_day || ""} {ba?.preferred_hour != null ? `~${ba.preferred_hour}h` : ""}
                    </p>
                  )}
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Límite Crédito</p>
                  <p className="text-sm font-black text-slate-900 dark:text-white mt-1 whitespace-nowrap">
                    {formatPYG(cust?.limite_credito || cust?.credito_limite || 0)}
                  </p>
                </div>
                <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/70 dark:border-slate-700">
                  <p className="text-[10px] font-bold uppercase text-slate-400">Ofertas 1x1</p>
                  <p className="text-sm font-black text-purple-600 dark:text-purple-400 mt-1">
                    {offers.filter((o) => o.is_active || !o.usado).length} activas
                  </p>
                </div>
              </div>

              {/* Canasta frecuente */}
              <section className="space-y-2">
                <h4 className="text-xs font-black uppercase tracking-wider text-slate-700 dark:text-slate-200">
                  Productos Que Más Compra ({basket.length})
                </h4>
                {basket.length === 0 ? (
                  <p className="text-xs text-slate-400 italic">Sin productos registrados en historial.</p>
                ) : (
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    {basket.slice(0, 8).map((b: any) => (
                      <div
                        key={b.product_id}
                        className="p-2.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-800/40 flex items-center justify-between gap-2"
                      >
                        <div className="min-w-0">
                          <p className="text-xs font-bold text-slate-800 dark:text-slate-100 truncate">
                            {b.producto || "Producto"}
                          </p>
                          <p className="text-[10px] text-slate-500">
                            {b.veces || 0} compras · {formatPYG(b.total || 0)}
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() =>
                            onOpenCreateOffer({
                              customerId,
                              customerName: cust?.razon_social || customerName,
                              telefono: cust?.telefono,
                              preselectProduct: {
                                id: b.product_id,
                                producto: b.producto || "Producto",
                              },
                            })
                          }
                          className="px-2 py-1 rounded-lg bg-purple-600 hover:bg-purple-700 text-white text-[10px] font-bold shrink-0 flex items-center gap-1 cursor-pointer"
                        >
                          <Zap className="w-3 h-3" /> Ofertar
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              {/* Últimas compras */}
              {recentSales.length > 0 && (
                <section className="space-y-2">
                  <h4 className="text-xs font-black uppercase tracking-wider text-slate-700 dark:text-slate-200 flex items-center gap-1.5">
                    <Receipt className="w-3.5 h-3.5 text-emerald-500" /> Últimas Compras
                  </h4>
                  <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden">
                    <table className="w-full text-xs">
                      <thead className="bg-slate-50 dark:bg-slate-800/70 text-[10px] uppercase text-slate-400 font-bold">
                        <tr>
                          <th className="p-2 text-left">Ticket</th>
                          <th className="p-2 text-left">Fecha</th>
                          <th className="p-2 text-center">Ítems</th>
                          <th className="p-2 text-right">Total</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {recentSales.slice(0, 5).map((s: any) => (
                          <tr key={s.id}>
                            <td className="p-2 font-mono font-bold text-slate-700 dark:text-slate-200">{s.numero}</td>
                            <td className="p-2 text-slate-500">
                              {s.fecha ? new Date(s.fecha).toLocaleDateString("es-PY", { timeZone: "America/Asuncion" }) : "—"}
                            </td>
                            <td className="p-2 text-center text-slate-500">{s.items_count ?? "—"}</td>
                            <td className="p-2 text-right font-mono font-bold whitespace-nowrap">{formatPYG(s.total || 0)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </section>
              )}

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
                            {o.tipo === "descuento_porcentaje" ? `${o.valor}% OFF` : formatPYG(o.valor || 0)}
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
                telefono: cust?.telefono,
              })
            }
            className="px-4 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
          >
            <Zap className="w-3.5 h-3.5" /> Crear Oferta "Te Extrañamos"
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
  telefono?: string
  preselectProduct?: { id: string; producto: string } | null
  onClose: () => void
  onCreated?: () => void
}

export function CmoCreateOfferModal({
  customerId,
  customerName,
  telefono: initialPhone,
  preselectProduct = null,
  onClose,
  onCreated,
}: CmoCreateOfferModalProps) {
  const toast = useToast()
  const [loadingProfile, setLoadingProfile] = useState(true)
  const [basket, setBasket] = useState<{ product_id: string; producto: string; veces?: number; total?: number }[]>([])
  const [selectedIds, setSelectedIds] = useState<string[]>(preselectProduct ? [preselectProduct.id] : [])
  const [phone, setPhone] = useState(initialPhone || "")

  // Buscador de producto extra
  const [searchProd, setSearchProd] = useState("")
  const [searchResults, setSearchResults] = useState<Product[]>([])
  const [searching, setSearching] = useState(false)

  // Info de precios y promos vigentes por product_id (checkProductPromo)
  const [promoInfoMap, setPromoInfoMap] = useState<Record<string, any>>({})
  const [loadingPromos, setLoadingPromos] = useState(false)

  // Parámetros estilo Te Extrañamos
  const [discountPct, setDiscountPct] = useState<number>(10)
  const [validityDays, setValidityDays] = useState<number>(7)
  const [lang, setLang] = useState<"es" | "pt">("es")
  const [msgEdited, setMsgEdited] = useState(false)
  const [customMsg, setCustomMsg] = useState("")
  const [submitting, setSubmitting] = useState(false)

  // Cargar precios y detectar si los productos seleccionados ya tienen promoción vigente
  useEffect(() => {
    const missing = selectedIds.filter((id) => !promoInfoMap[id])
    if (missing.length === 0) return
    let active = true
    setLoadingPromos(true)
    Promise.allSettled(missing.map((id) => api.customer360.checkProductPromo(id)))
      .then((results) => {
        if (!active) return
        setPromoInfoMap((prev) => {
          const next = { ...prev }
          results.forEach((r, idx) => {
            if (r.status === "fulfilled" && r.value) {
              next[missing[idx]] = r.value
            }
          })
          return next
        })
      })
      .finally(() => {
        if (active) setLoadingPromos(false)
      })
    return () => {
      active = false
    }
  }, [selectedIds])

  useEffect(() => {
    let active = true
    setLoadingProfile(true)
    api.customer360
      .getProfile(customerId)
      .then((res) => {
        if (!active) return
        const cust = res?.customer
        if (cust?.telefono && !initialPhone) setPhone(cust.telefono)
        if (cust?.idioma === "pt" || cust?.telefono?.startsWith("+55")) setLang("pt")

        const fb: any[] = Array.isArray(res?.frequent_basket) ? res.frequent_basket : []
        const normalized: { product_id: string; producto: string; veces?: number; total?: number }[] = fb.map((b) => ({
          product_id: String(b.product_id),
          producto: b.producto || "Producto",
          veces: b.veces,
          total: b.total,
        }))
        if (preselectProduct && !normalized.some((x) => x.product_id === preselectProduct.id)) {
          normalized.unshift({ product_id: preselectProduct.id, producto: preselectProduct.producto })
        }
        setBasket(normalized)
        if (preselectProduct) {
          setSelectedIds([preselectProduct.id])
        } else if (normalized.length > 0) {
          setSelectedIds([normalized[0].product_id])
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoadingProfile(false)
      })
    return () => {
      active = false
    }
  }, [customerId, preselectProduct?.id])

  useEffect(() => {
    if (!searchProd.trim()) {
      setSearchResults([])
      return
    }
    const t = setTimeout(async () => {
      setSearching(true)
      try {
        const res = await api.products.list({ search: searchProd.trim(), limit: 8 })
        setSearchResults(Array.isArray(res) ? res : [])
      } catch {
        setSearchResults([])
      } finally {
        setSearching(false)
      }
    }, 250)
    return () => clearTimeout(t)
  }, [searchProd])

  const selectedItems = useMemo(
    () => basket.filter((b) => selectedIds.includes(b.product_id)),
    [basket, selectedIds]
  )

  const getOfferPricing = (productId: string) => {
    const info = promoInfoMap[productId]
    if (!info) return null
    const normal = Number(info.precio_regular > info.precio_venta ? info.precio_regular : info.precio_venta || 0)
    if (info.has_active_promo && info.promo_vigente_precio) {
      return {
        hasActivePromo: true,
        promoName: info.promo_vigente_nombre || "Promo vigente",
        normal,
        finalPrice: Number(info.promo_vigente_precio),
      }
    }
    const rawOffer = Math.round(normal * (1 - (discountPct || 10) / 100))
    const floor = Number(info.safety_floor || 0)
    const finalPrice = floor > 0 ? Math.max(floor, rawOffer) : rawOffer
    return {
      hasActivePromo: false,
      promoName: null,
      normal,
      finalPrice: Math.min(normal, finalPrice),
    }
  }

  const autoMessage = useMemo(() => {
    const first = (customerName || "Cliente").split(",")[0].split(" ")[0]
    const prodsTxt = selectedItems
      .map((p) => {
        const pr = getOfferPricing(p.product_id)
        if (pr && pr.normal > 0) {
          if (pr.hasActivePromo) {
            return lang === "pt"
              ? `• *${p.producto}* *(Promo Ativa)*: De ~${formatPYG(pr.normal)}~ → *Por ${formatPYG(pr.finalPrice)}*`
              : `• *${p.producto}* *(Promo Vigente)*: Antes ~${formatPYG(pr.normal)}~ → *Ahora ${formatPYG(pr.finalPrice)}*`
          }
          return lang === "pt"
            ? `• *${p.producto}*: De ~${formatPYG(pr.normal)}~ → *Por ${formatPYG(pr.finalPrice)}*`
            : `• *${p.producto}*: Antes ~${formatPYG(pr.normal)}~ → *Ahora ${formatPYG(pr.finalPrice)}*`
        }
        return `• *${p.producto}* (${discountPct}% OFF)`
      })
      .join("\n")

    if (lang === "pt") {
      return `Olá *${first}*! 👋 Sentimos sua falta no *Extra Supermercado*.\n\nPreparamos preços especiais para você por *${validityDays} dias*:\n${prodsTxt || "• *Produtos selecionados*"}\n\nApresente seu documento no caixa para aproveitar!`
    }
    return `¡Hola *${first}*! 👋 Te extrañamos en *Extra Supermercado*.\n\nPreparamos estos precios especiales para vos por *${validityDays} días*:\n${prodsTxt || "• *Productos selecionados*"}\n\n¡Presentá tu cédula/RUC en caja para aprovecharlos!`
  }, [customerName, selectedItems, discountPct, validityDays, lang, promoInfoMap])

  useEffect(() => {
    if (!msgEdited) setCustomMsg(autoMessage)
  }, [autoMessage, msgEdited])

  const toggleProduct = (pid: string) => {
    setSelectedIds((prev) => (prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid]))
  }

  const addExtraProduct = (p: Product) => {
    if (!basket.some((b) => b.product_id === p.id)) {
      setBasket((prev) => [{ product_id: p.id, producto: p.nombre }, ...prev])
    }
    if (!selectedIds.includes(p.id)) {
      setSelectedIds((prev) => [...prev, p.id])
    }
    setSearchProd("")
    setSearchResults([])
  }

  const activateAndMaybeSend = async (sendWhatsapp: boolean) => {
    if (selectedItems.length === 0) {
      toast.error("Sin productos", "Seleccioná al menos un producto para activar el descuento en caja.")
      return
    }
    setSubmitting(true)
    const first = (customerName || "Cliente").split(",")[0].split(" ")[0]
    const pct = Math.max(2, discountPct || 10)
    const skipped: string[] = []
    let createdCount = 0

    try {
      const toCreate = selectedItems.filter((b) => !promoInfoMap[b.product_id]?.has_active_promo)
      const alreadyInPromoCount = selectedItems.length - toCreate.length

      for (const b of toCreate) {
        try {
          await api.customer360.createOffer({
            customer_id: customerId,
            product_id: b.product_id,
            titulo: lang === "pt" ? `Oferta Especial: ${b.producto}` : `Promo Exclusiva: ${b.producto}`,
            descripcion:
              lang === "pt"
                ? `Desconto exclusivo de ${pct}% OFF para ${first}.`
                : `Descuento exclusivo de ${pct}% OFF para ${first}.`,
            tipo: "descuento_porcentaje",
            valor: pct,
            dias_validez: validityDays || 7,
          })
          createdCount += 1
        } catch (err: any) {
          skipped.push(`${b.producto} (${err?.message || "margen insuficiente"})`)
        }
      }

      if (skipped.length > 0) {
        toast.warning("Omitidos por margen mínimo", skipped.join(" · "))
      }
      if (createdCount === 0 && alreadyInPromoCount === 0) {
        toast.error("Sin descuento aplicable", "Ninguno de los productos seleccionados tiene margen suficiente.")
        return
      }

      if (sendWhatsapp && phone) {
        let sentOfficial = false
        try {
          const metaRes = await api.whatsapp.sendMetaTeExtranamos({
            customer_id: customerId,
            dias_validez: validityDays || 7,
            language: lang === "pt" ? "pt_BR" : "es",
            offer_summary: customMsg || autoMessage,
          })
          if (metaRes.sent > 0) {
            sentOfficial = true
            toast.success(
              `✅ "Te Extrañamos" Oficial enviado (${createdCount} nueva(s))`,
              `Plantilla con botón interactivo enviada a ${phone}. Al tocar "Ver mis precios" recibe el detalle a $0.`
            )
          }
        } catch (metaErr) {
          console.warn("Plantilla oficial te_extranamos_extra aún en revisión o no disponible, usando canal híbrido:", metaErr)
        }
        if (!sentOfficial) {
          await api.whatsapp.sendTestMessage({
            phone,
            message: customMsg || autoMessage,
          })
          toast.success(
            `✅ Mensaje enviado (${createdCount} nueva(s), ${alreadyInPromoCount} ya en promo)`,
            `Enviado con precios vigentes a ${phone}`
          )
        }
      } else {
        toast.success(
          `✅ ${createdCount} oferta(s) activadas en caja`,
          alreadyInPromoCount > 0
            ? `${alreadyInPromoCount} producto(s) ya tenían promo vigente y no se duplicaron.`
            : `Vigentes por ${validityDays} días para ${customerName}`
        )
      }
      onCreated?.()
      onClose()
    } catch (e: any) {
      toast.error("Error al enviar WhatsApp", e?.message || "La oferta se creó en caja pero falló el envío por WhatsApp.")
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4">
      <div className="w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
        {/* Cabecera fija */}
        <div className="shrink-0 flex items-center justify-between px-6 py-4 border-b border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900">
          <div>
            <h3 className="text-base font-black text-slate-900 dark:text-white flex items-center gap-2">
              <Zap className="w-4 h-4 text-purple-600" /> Oferta 1-a-1 "Te Extrañamos"
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Cliente: <b className="text-slate-700 dark:text-slate-200">{customerName}</b>
              {phone ? ` · 📱 ${phone}` : " · Sin teléfono"}
            </p>
          </div>
          <button type="button" onClick={onClose} className="p-2 rounded-xl text-slate-400 hover:text-slate-700">
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Cuerpo scrolleable */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {/* Canasta frecuente con checkboxes */}
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <p className="text-[10px] font-black uppercase text-slate-500">
                1. Productos a Ofertar (Canasta habitual)
              </p>
              <span className="text-[11px] font-bold text-purple-600">{selectedIds.length} seleccionados</span>
            </div>

            {loadingProfile ? (
              <div className="py-4 text-xs text-slate-400 flex items-center gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-purple-500" /> Cargando productos del cliente...
              </div>
            ) : basket.length === 0 ? (
              <p className="text-xs text-slate-400 italic">Sin canasta frecuente aún. Buscá un producto abajo.</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 max-h-40 overflow-y-auto pr-1">
                {basket.map((b) => {
                  const checked = selectedIds.includes(b.product_id)
                  return (
                    <button
                      key={b.product_id}
                      type="button"
                      onClick={() => toggleProduct(b.product_id)}
                      className={`p-2 rounded-xl border text-left text-xs flex items-center gap-2 transition-colors ${
                        checked
                          ? "border-purple-500 bg-purple-50 dark:bg-purple-950/40 text-purple-900 dark:text-purple-100"
                          : "border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-800"
                      }`}
                    >
                      {checked ? (
                        <CheckSquare className="w-4 h-4 text-purple-600 shrink-0" />
                      ) : (
                        <Square className="w-4 h-4 text-slate-400 shrink-0" />
                      )}
                      <div className="min-w-0 flex-1">
                        <p className="font-bold truncate">{b.producto}</p>
                        {b.veces != null && (
                          <p className="text-[10px] text-slate-400">
                            {b.veces}x · {formatPYG(b.total || 0)}
                          </p>
                        )}
                        {checked && promoInfoMap[b.product_id] && (() => {
                          const pr = getOfferPricing(b.product_id)
                          if (!pr || pr.normal <= 0) return null
                          return pr.hasActivePromo ? (
                            <p className="text-[10px] font-bold text-amber-600 dark:text-amber-400 mt-0.5 truncate">
                              🏷️ Ya en promo: {formatPYG(pr.normal)} → {formatPYG(pr.finalPrice)}
                            </p>
                          ) : (
                            <p className="text-[10px] font-bold text-emerald-600 dark:text-emerald-400 mt-0.5 truncate">
                              {formatPYG(pr.normal)} → {formatPYG(pr.finalPrice)}
                            </p>
                          )
                        })()}
                      </div>
                    </button>
                  )
                })}
              </div>
            )}

            {/* Buscador para sumar otro producto */}
            <div className="relative pt-1">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-3.5" />
              <input
                type="text"
                value={searchProd}
                onChange={(e) => setSearchProd(e.target.value)}
                placeholder="Agregar otro producto del catálogo..."
                className="input pl-8 text-xs w-full py-1.5"
              />
              {searching && <Loader2 className="w-3.5 h-3.5 animate-spin text-purple-500 absolute right-3 top-3.5" />}
              {searchResults.length > 0 && (
                <div className="mt-1 max-h-36 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg divide-y divide-slate-100 dark:divide-slate-800">
                  {searchResults.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => addExtraProduct(p)}
                      className="w-full text-left px-3 py-1.5 hover:bg-purple-50 dark:hover:bg-purple-950/30 flex items-center justify-between text-xs"
                    >
                      <span className="font-bold truncate">{p.nombre}</span>
                      <span className="font-mono text-emerald-600 ml-2 shrink-0">{formatPYG(p.precio_venta || 0)}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </section>

          {/* Porcentaje de descuento y validez */}
          <section className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <p className="text-[10px] font-black uppercase text-slate-500 mb-1.5">2. Descuento % (validado vs costo)</p>
              <div className="flex items-center gap-1.5">
                {[5, 10, 15, 20].map((pct) => (
                  <button
                    key={pct}
                    type="button"
                    onClick={() => setDiscountPct(pct)}
                    className={`px-2.5 py-1.5 rounded-lg text-xs font-black transition-colors ${
                      discountPct === pct
                        ? "bg-purple-600 text-white"
                        : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                    }`}
                  >
                    {pct}%
                  </button>
                ))}
                <input
                  type="text"
                  inputMode="numeric"
                  value={discountPct === 0 ? "" : String(discountPct)}
                  onChange={(e) => {
                    const raw = e.target.value.replace(/\D/g, "")
                    setDiscountPct(raw === "" ? 0 : Math.min(50, Number(raw)))
                  }}
                  onBlur={() => setDiscountPct(p => Math.max(2, Math.min(50, p || 10)))}
                  className="input w-16 text-xs font-mono font-bold text-center py-1"
                  placeholder="10"
                />
              </div>
            </div>
            <div>
              <p className="text-[10px] font-black uppercase text-slate-500 mb-1.5">Validez & Idioma WhatsApp</p>
              <div className="flex items-center gap-1.5 flex-wrap">
                {[3, 7, 15, 30].map(d => (
                  <button
                    key={d}
                    type="button"
                    onClick={() => setValidityDays(d)}
                    className={`px-2 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${
                      validityDays === d
                        ? "bg-emerald-600 text-white"
                        : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                    }`}
                  >
                    {d}d
                  </button>
                ))}
                <input
                  type="text"
                  inputMode="numeric"
                  value={validityDays === 0 ? "" : String(validityDays)}
                  onChange={(e) => {
                    const raw = e.target.value.replace(/\D/g, "")
                    setValidityDays(raw === "" ? 0 : Math.min(60, Number(raw)))
                  }}
                  onBlur={() => setValidityDays(d => Math.max(1, Math.min(60, d || 7)))}
                  className="input w-14 text-xs font-mono font-bold text-center py-1"
                  placeholder="7"
                />
                <span className="text-xs text-slate-500">días</span>
                <button
                  type="button"
                  onClick={() => { setLang("es"); setMsgEdited(false) }}
                  className={`px-2 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${lang === "es" ? "bg-emerald-600 text-white" : "bg-slate-100 dark:bg-slate-800"}`}
                >
                  🇵🇾 ES
                </button>
                <button
                  type="button"
                  onClick={() => { setLang("pt"); setMsgEdited(false) }}
                  className={`px-2 py-1 rounded-lg text-[11px] font-bold cursor-pointer ${lang === "pt" ? "bg-emerald-600 text-white" : "bg-slate-100 dark:bg-slate-800"}`}
                >
                  🇧🇷 PT
                </button>
              </div>
            </div>
          </section>

          {/* Vista previa editable de WhatsApp */}
          <section className="space-y-1.5">
            <div className="flex items-center justify-between">
              <p className="text-[10px] font-black uppercase text-slate-500 flex items-center gap-1">
                <MessageCircle className="w-3.5 h-3.5 text-emerald-500" /> 3. Mensaje WhatsApp "Te Extrañamos"
                {loadingPromos && <Loader2 className="w-3 h-3 animate-spin text-purple-500 ml-1" />}
              </p>
              {msgEdited && (
                <button
                  type="button"
                  onClick={() => setMsgEdited(false)}
                  className="text-[10px] font-bold text-purple-600 hover:underline"
                >
                  Restaurar plantilla
                </button>
              )}
            </div>
            <textarea
              rows={5}
              value={customMsg}
              onChange={(e) => {
                setMsgEdited(true)
                setCustomMsg(e.target.value)
              }}
              className="input text-xs w-full resize-none font-sans leading-relaxed"
            />
          </section>
        </div>

        {/* Pie fijo */}
        <div className="shrink-0 flex items-center justify-between gap-2 px-6 py-3 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900 flex-wrap">
          <button
            type="button"
            onClick={onClose}
            className="px-3 py-2 rounded-xl border border-slate-300 dark:border-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200"
          >
            Cancelar
          </button>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={submitting || selectedItems.length === 0}
              onClick={() => activateAndMaybeSend(false)}
              className="px-3.5 py-2 rounded-xl bg-purple-600 hover:bg-purple-700 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
            >
              {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
              Solo Activar en Caja
            </button>
            <button
              type="button"
              disabled={submitting || selectedItems.length === 0 || !phone}
              onClick={() => activateAndMaybeSend(true)}
              title={!phone ? "El cliente no tiene teléfono registrado" : "Activar en caja y enviar por WhatsApp"}
              className="px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-bold flex items-center gap-1.5 cursor-pointer"
            >
              {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              Activar + Enviar WhatsApp
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
