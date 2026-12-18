import React, { useState, useEffect, useMemo } from "react"
import {
  X, Check, AlertTriangle, Plus, Trash2, CreditCard,
  Building2, Wallet, FileText, Calendar, CheckCircle2,
  DollarSign, Layers, Loader2, Globe, ArrowRight, Info,
  ArrowRightLeft, Download, Printer
} from "lucide-react"
import { api } from "../../api"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import { useToast } from "../../context/ToastContext"
import { useCotizaciones } from "../../hooks/useCotizaciones"


interface InvoiceItem {
  id: string
  numero_factura: string
  timbrado?: string
  fecha_emision?: string
  fecha_vencimiento?: string
  total: number
  saldo_pendiente: number
  supplier_id: string
  supplier_nombre?: string
  purchase_order_id?: string
  purchase_order_numero?: string
  oc_numero?: string
}

interface SupplierGroup {
  supplier_id: string
  supplier_nombre: string
  moneda: "BRL" | "PYG"
  tipo_cambio: number
  invoices: {
    invoice_id: string
    numero_factura: string
    purchase_order_numero?: string
    oc_numero?: string
    saldo_pendiente: number
    monto_moneda: number
    monto_pyg: number
  }[]
  observaciones?: string
  recibo_proveedor?: string
}

interface Props {
  initialInvoices: InvoiceItem[]
  allPayableInvoices: InvoiceItem[]
  suppliers: any[]
  onClose: () => void
  onSuccess: (result: any) => void
}

export default function MultiSupplierPaymentModal({
  initialInvoices,
  allPayableInvoices,
  suppliers,
  onClose,
  onSuccess,
}: Props) {
  const toast = useToast()
  const cotizacion = useCotizaciones()
  const [submitting, setSubmitting] = useState(false)
  const [batchSuccessResult, setBatchSuccessResult] = useState<any | null>(null)
  const [downloadingReport, setDownloadingReport] = useState(false)

  // Cotización por defecto para Reales (R$)
  const [globalTipoCambioBRL, setGlobalTipoCambioBRL] = useState<number>(0)

  // Proveedores y sus facturas agrupadas
  const [groups, setGroups] = useState<SupplierGroup[]>([])

  // Datos del instrumento de desembolso único
  const [fechaPago, setFechaPago] = useState(getTodayAsuncion())
  const [formaPago, setFormaPago] = useState<"cheque" | "transferencia" | "boveda">("cheque")
  const [observacionesLote, setObservacionesLote] = useState("Lote Brasil - Liquidación agrupada con cambio de divisas")

  // Cheque
  const [useExistingCheque, setUseExistingCheque] = useState(false)
  const [selectedChequeId, setSelectedChequeId] = useState("")
  const [numeroCheque, setNumeroCheque] = useState("")
  const [bancoChequeId, setBancoChequeId] = useState("")
  const [titularCheque, setTitularCheque] = useState("Cambios Chaco S.A.")
  const [fechaChequeEmision, setFechaChequeEmision] = useState(getTodayAsuncion())
  const [fechaChequeVencimiento, setFechaChequeVencimiento] = useState(getTodayAsuncion())
  const [esChequeDiferido, setEsChequeDiferido] = useState(false)
  const [chequeMode, setChequeMode] = useState<"unico" | "multiple">("unico")
  const [multiCheques, setMultiCheques] = useState<Array<{
    id: string
    numero: string
    banco: string
    titular: string
    fecha_emision: string
    fecha_vencimiento: string
    es_diferido: boolean
    monto: number
  }>>([])

  // Desembolso nominal personalizado y diferencia de cambio
  const [customMontoDesembolso, setCustomMontoDesembolso] = useState<number | null>(null)

  // Transferencia
  const [transferBankAccountId, setTransferBankAccountId] = useState("")
  const [referenciaTransferencia, setReferenciaTransferencia] = useState("")

  // Datos auxiliares
  const [bankAccounts, setBankAccounts] = useState<any[]>([])
  const [availableCheques, setAvailableCheques] = useState<any[]>([])
  const [vaultBalance, setVaultBalance] = useState<number>(0)
  const [vaultBalanceBRL, setVaultBalanceBRL] = useState<number>(0)
  const [monedaBoveda, setMonedaBoveda] = useState<"PYG" | "BRL">("PYG")
  const [loadingAux, setLoadingAux] = useState(true)

  // Modal para agregar facturas de otros proveedores
  const [showAddSupplierModal, setShowAddSupplierModal] = useState(false)
  const [selectedSupplierToAdd, setSelectedSupplierToAdd] = useState("")

  // Inicializar grupos con facturas seleccionadas
  useEffect(() => {
    const map: Record<string, SupplierGroup> = {}

    initialInvoices.forEach(inv => {
      const sId = inv.supplier_id
      const sup = suppliers.find(s => s.id === sId)
      const supName = inv.supplier_nombre || sup?.razon_social || sup?.nombre || "Proveedor"

      if (!map[sId]) {
        map[sId] = {
          supplier_id: sId,
          supplier_nombre: supName,
          moneda: "PYG",
          tipo_cambio: 1,
          invoices: [],
        }
      }

      map[sId].invoices.push({
        invoice_id: inv.id,
        numero_factura: inv.numero_factura,
        purchase_order_numero: inv.purchase_order_numero,
        oc_numero: inv.oc_numero,
        saldo_pendiente: Number(inv.saldo_pendiente || inv.total || 0),
        monto_moneda: Number(inv.saldo_pendiente || inv.total || 0),
        monto_pyg: Number(inv.saldo_pendiente || inv.total || 0),
      })
    })

    setGroups(Object.values(map))
  }, [initialInvoices, suppliers])

  // Cargar cuentas bancarias, cheques con saldo y bóveda
  useEffect(() => {
    let mounted = true
    async function loadAux() {
      try {
        const [banksRes, chequesRes, vaultRes] = await Promise.allSettled([
          api.financial.banks.list(),
          api.financial.paymentOrders.getChequesDisponibles(),
          api.vault.dashboard(),
        ])

        if (!mounted) return
        if (banksRes.status === "fulfilled" && Array.isArray(banksRes.value)) {
          setBankAccounts(banksRes.value)
          if (banksRes.value.length > 0) {
            setBancoChequeId(banksRes.value[0].id)
            setTransferBankAccountId(banksRes.value[0].id)
          }
        }
        if (chequesRes.status === "fulfilled" && Array.isArray(chequesRes.value)) {
          setAvailableCheques(chequesRes.value)
        }
        if (vaultRes.status === "fulfilled" && vaultRes.value) {
          setVaultBalance(Number(vaultRes.value.saldo_en_boveda_pyg || 0))
          setVaultBalanceBRL(Number(vaultRes.value.saldo_en_boveda_brl || 0))
        }
      } catch (e) {
        console.error("Error al cargar auxiliares para Lote Multi-Proveedor", e)
      } finally {
        if (mounted) setLoadingAux(false)
      }
    }
    loadAux()
    return () => { mounted = false }
  }, [])

  // Si cambia el tipo de cambio global de BRL, aplicarlo a proveedores con moneda BRL
  useEffect(() => {
    if (cotizacion.BRL > 0) setGlobalTipoCambioBRL(prev => prev || cotizacion.BRL)
  }, [cotizacion.BRL])

  const handleApplyGlobalTipoCambio = (newTc: number) => {
    setGlobalTipoCambioBRL(newTc)
    setGroups(prev => prev.map(g => {
      if (g.moneda === "BRL") {
        return {
          ...g,
          tipo_cambio: newTc,
          invoices: g.invoices.map(inv => ({
            ...inv,
            monto_pyg: Math.round(inv.monto_moneda * newTc),
          }))
        }
      }
      return g
    }))
  }

  // Modificar moneda de un proveedor
  const handleToggleGroupMoneda = (sId: string, moneda: "BRL" | "PYG") => {
    if (moneda === "BRL" && !(globalTipoCambioBRL > 0 || cotizacion.BRL > 0)) {
      toast.error("Falta la cotización", "Cargala en Configuración o escribila en la casilla antes de continuar.")
      return
    }
    setGroups(prev => prev.map(g => {
      if (g.supplier_id !== sId) return g
      const tc = moneda === "BRL" ? (globalTipoCambioBRL > 0 ? globalTipoCambioBRL : cotizacion.BRL) : 1
      return {
        ...g,
        moneda,
        tipo_cambio: tc,
        invoices: g.invoices.map(inv => {
          // Si pasa a BRL, el saldo original en facturas está en PYG, calcular equivalente en R$
          const montoMoneda = moneda === "BRL" ? Math.round((inv.saldo_pendiente / tc) * 100) / 100 : inv.saldo_pendiente
          const montoPyg = Math.round(montoMoneda * tc)
          return {
            ...inv,
            monto_moneda: montoMoneda,
            monto_pyg: montoPyg,
          }
        })
      }
    }))
  }

  // Modificar monto de una factura
  const handleUpdateInvoiceMonto = (sId: string, invId: string, montoMoneda: number) => {
    setGroups(prev => prev.map(g => {
      if (g.supplier_id !== sId) return g
      return {
        ...g,
        invoices: g.invoices.map(inv => {
          if (inv.invoice_id !== invId) return inv
          const montoPyg = Math.round(montoMoneda * g.tipo_cambio)
          return {
            ...inv,
            monto_moneda: montoMoneda,
            monto_pyg: montoPyg,
          }
        })
      }
    }))
  }

  // Quitar una factura del grupo
  const handleRemoveInvoice = (sId: string, invId: string) => {
    setGroups(prev => {
      return prev
        .map(g => {
          if (g.supplier_id !== sId) return g
          return {
            ...g,
            invoices: g.invoices.filter(i => i.invoice_id !== invId),
          }
        })
        .filter(g => g.invoices.length > 0)
    })
  }

  // Agregar proveedor y sus facturas pendientes
  const handleAddSupplierGroup = (supplierId: string) => {
    if (!supplierId) return
    const sup = suppliers.find(s => s.id === supplierId)
    const supName = sup?.razon_social || sup?.nombre || "Proveedor"
    const pendingInvs = allPayableInvoices.filter(i => i.supplier_id === supplierId)

    if (pendingInvs.length === 0) {
      toast.error("Sin facturas pendientes", `El proveedor ${supName} no tiene facturas pendientes de pago.`)
      return
    }

    setGroups(prev => {
      if (prev.some(g => g.supplier_id === supplierId)) {
        toast.info("Ya agregado", `El proveedor ${supName} ya forma parte del lote.`)
        return prev
      }
      return [
        ...prev,
        {
          supplier_id: supplierId,
          supplier_nombre: supName,
          moneda: "PYG",
          tipo_cambio: 1,
          invoices: pendingInvs.map(inv => ({
            invoice_id: inv.id,
            numero_factura: inv.numero_factura,
            purchase_order_numero: (inv as any).purchase_order_numero,
            oc_numero: (inv as any).oc_numero,
            saldo_pendiente: Number(inv.saldo_pendiente || inv.total || 0),
            monto_moneda: Number(inv.saldo_pendiente || inv.total || 0),
            monto_pyg: Number(inv.saldo_pendiente || inv.total || 0),
          }))
        }
      ]
    })
    setShowAddSupplierModal(false)
    setSelectedSupplierToAdd("")
  }

  // Totales calculados
  const summary = useMemo(() => {
    let totalPyg = 0
    let totalBrl = 0
    let totalFacturas = 0

    groups.forEach(g => {
      g.invoices.forEach(inv => {
        totalPyg += inv.monto_pyg
        totalFacturas++
        if (g.moneda === "BRL") {
          totalBrl += inv.monto_moneda
        }
      })
    })

    return {
      totalPyg,
      totalBrl,
      totalFacturas,
      totalProveedores: groups.length,
    }
  }, [groups])

  // Desembolso efectivo final y cálculo de diferencia de cambio
  const montoDesembolsoFinal = customMontoDesembolso !== null ? customMontoDesembolso : summary.totalPyg
  const diferenciaCambio = montoDesembolsoFinal - summary.totalPyg

  const selectedCheque = useMemo(() => {
    return availableCheques.find(c => c.id === selectedChequeId)
  }, [availableCheques, selectedChequeId])

  // Procesar lote multi-proveedor
  const handleSubmitBatch = async (e: React.FormEvent) => {
    e.preventDefault()

    if (groups.length === 0 || summary.totalFacturas === 0) {
      toast.error("Lote Vacío", "Debe incluir al menos un proveedor con facturas a pagar.")
      return
    }

    if (summary.totalPyg <= 0 || montoDesembolsoFinal <= 0) {
      toast.error("Importe Inválido", "El monto de facturas y desembolso deben ser mayores a 0.")
      return
    }

    // Validación cambiaria anti-dedazo independiente de la forma de pago
    for (const g of groups) {
      if (g.moneda === "BRL") {
        const tc = Number(g.tipo_cambio || 0)
        if (tc < 500 || tc > 3000) {
          toast.error(
            "Cotización R$ Fuera de Rango",
            `El proveedor ${g.supplier_nombre} tiene una cotización de ${formatPYG(tc)}, fuera del rango permitido para Reales (500 a 3.000 ₲). Verifique para evitar errores de tipeo.`
          )
          return
        }
      }
    }

    // Validar cheque si aplica
    let effectiveMontoDesembolso = montoDesembolsoFinal

    // Validar cheque si aplica
    if (formaPago === "cheque") {
      if (chequeMode === "multiple") {
        if (multiCheques.length === 0) {
          toast.error("Cheques Múltiples", "Debe agregar al menos un cheque a la lista.")
          return
        }
        for (let i = 0; i < multiCheques.length; i++) {
          const ch = multiCheques[i]
          if (!ch.numero.trim()) {
            toast.error("Número de Cheque Requerido", `El cheque #${i + 1} no tiene número ingresado.`)
            return
          }
          if (ch.monto <= 0) {
            toast.error("Monto de Cheque Requerido", `El cheque N° ${ch.numero} debe tener un monto mayor a 0.`)
            return
          }
        }
        const totalCheques = multiCheques.reduce((sum, c) => sum + c.monto, 0)
        const diffCheques = Math.abs(totalCheques - effectiveMontoDesembolso)

        // Si la diferencia es menor o igual a 20.000 Gs (típico redondeo de centavos o retenciones de facturas),
        // o si no se había fijado un desembolso manual, calzamos automáticamente el desembolso a la suma de los cheques
        // para que contable y bancariamente sea 100% exacto al papel físico.
        if (diffCheques > 0 && diffCheques <= 20000) {
          effectiveMontoDesembolso = totalCheques
          setCustomMontoDesembolso(totalCheques)
        } else if (diffCheques > 50) {
          toast.error(
            "Descuadre de Cheques",
            `La suma de los cheques (${formatPYG(totalCheques)}) no coincide con el total a desembolsar (${formatPYG(effectiveMontoDesembolso)}). Diferencia: ${formatPYG(totalCheques - effectiveMontoDesembolso)}. Utilice el botón "Ajustar desembolso a cheques" para confirmar la diferencia de cambio/redondeo.`
          )
          return
        }
      } else if (useExistingCheque) {
        if (!selectedChequeId) {
          toast.error("Seleccione Cheque", "Debe seleccionar el cheque emitido a vincular.")
          return
        }
        if (selectedCheque && selectedCheque.saldo_disponible < montoDesembolsoFinal) {
          toast.error(
            "Saldo Insuficiente en Cheque",
            `El cheque N° ${selectedCheque.numero} solo dispone de ${formatPYG(selectedCheque.saldo_disponible)}. Requerido: ${formatPYG(montoDesembolsoFinal)}`
          )
          return
        }
      } else {
        if (!numeroCheque.trim()) {
          toast.error("Número de Cheque", "Debe ingresar el número del cheque a emitir.")
          return
        }
      }
    }

    // Validar transferencia
    if (formaPago === "transferencia" && !transferBankAccountId) {
      toast.error("Cuenta Bancaria", "Debe seleccionar la cuenta bancaria de origen para la transferencia.")
      return
    }

    // Validar bóveda
    if (formaPago === "boveda") {
      if (monedaBoveda === "BRL") {
        if (groups.some(g => g.moneda !== "BRL")) {
          toast.error(
            "Lote Mixto No Permitido en Bóveda R$",
            "Para desembolsar en Reales (R$) desde Bóveda Central, todos los proveedores del lote deben estar configurados en moneda BRL."
          )
          return
        }
        if (summary.totalBrl <= 0) {
          toast.error("Sin Monto en R$", "No hay saldo en Reales en este lote para pagar en BRL desde bóveda.")
          return
        }
        if (vaultBalanceBRL < summary.totalBrl) {
          toast.error(
            "Saldo Bóveda R$ Insuficiente",
            `Bóveda Central solo dispone de R$ ${vaultBalanceBRL.toLocaleString("pt-BR", { minimumFractionDigits: 2 })}. Requerido: R$ ${summary.totalBrl.toLocaleString("pt-BR", { minimumFractionDigits: 2 })}`
          )
          return
        }
        effectiveMontoDesembolso = summary.totalPyg
      } else {
        if (vaultBalance < montoDesembolsoFinal) {
          toast.error("Saldo Bóveda Insuficiente", `Bóveda Central solo dispone de ${formatPYG(vaultBalance)}. Requerido: ${formatPYG(montoDesembolsoFinal)}`)
          return
        }
      }
    }

    setSubmitting(true)
    try {
      const selectedAcc = bankAccounts.find(b => b.id === (formaPago === "transferencia" ? transferBankAccountId : bancoChequeId))
      const effectiveDiferenciaCambio = effectiveMontoDesembolso - summary.totalPyg

      const batchPayload = {
        fecha_pago: fechaPago,
        observaciones: observacionesLote,
        forma_pago: formaPago,
        moneda_desembolso: formaPago === "boveda" ? monedaBoveda : "PYG",
        bank_account_id: formaPago === "transferencia" ? transferBankAccountId : (formaPago === "cheque" ? (useExistingCheque ? undefined : bancoChequeId) : undefined),
        referencia_transferencia: formaPago === "transferencia" ? referenciaTransferencia : undefined,
        // Cheque
        cheque_id: formaPago === "cheque" && chequeMode === "unico" && useExistingCheque ? selectedChequeId : undefined,
        numero_cheque: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? numeroCheque : undefined,
        banco_cheque: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? (selectedAcc?.banco || "Banco") : undefined,
        titular_cheque: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? titularCheque : undefined,
        fecha_cheque_emision: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? fechaChequeEmision : undefined,
        fecha_cheque_vencimiento: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? (esChequeDiferido ? fechaChequeVencimiento : fechaChequeEmision) : undefined,
        es_cheque_diferido: formaPago === "cheque" && chequeMode === "unico" && !useExistingCheque ? esChequeDiferido : false,
        cheques: formaPago === "cheque" && chequeMode === "multiple"
          ? multiCheques.map(c => ({
              numero_cheque: c.numero,
              banco_cheque: c.banco,
              titular_cheque: c.titular || titularCheque,
              fecha_cheque_emision: c.fecha_emision,
              fecha_cheque_vencimiento: c.es_diferido ? c.fecha_vencimiento : c.fecha_emision,
              es_cheque_diferido: c.es_diferido,
              monto: c.monto,
              bank_account_id: bancoChequeId || undefined,
            }))
          : [],
        monto_total_desembolso_pyg: effectiveMontoDesembolso,
        monto_total_desembolso_brl: formaPago === "boveda" && monedaBoveda === "BRL" ? summary.totalBrl : undefined,
        diferencia_cambio_total: effectiveDiferenciaCambio,
        items: groups.map((g, idx) => {
          const groupMontoPyg = g.invoices.reduce((s, i) => s + i.monto_pyg, 0)
          const groupMontoMoneda = g.invoices.reduce((s, i) => s + i.monto_moneda, 0)

          // Prorrateo exacto de la diferencia de cambio por proveedor
          const diffItem = summary.totalPyg > 0
            ? (idx === groups.length - 1
                ? effectiveDiferenciaCambio - groups.slice(0, idx).reduce((acc, prevG) => {
                    const pPyg = prevG.invoices.reduce((s, i) => s + i.monto_pyg, 0)
                    return acc + Math.round((effectiveDiferenciaCambio * pPyg) / summary.totalPyg)
                  }, 0)
                : Math.round((effectiveDiferenciaCambio * groupMontoPyg) / summary.totalPyg))
            : 0

          return {
            supplier_id: g.supplier_id,
            recibo_proveedor: g.recibo_proveedor || undefined,
            observaciones: g.observaciones || undefined,
            moneda: g.moneda,
            tipo_cambio: g.tipo_cambio,
            monto_moneda: groupMontoMoneda,
            monto_pyg: groupMontoPyg,
            diferencia_cambio: diffItem,
            allocations: g.invoices.map(inv => ({
              invoice_id: inv.invoice_id,
              monto_aplicado: inv.monto_pyg,
              monto_retencion: 0,
            })),
          }
        }),
      }

      const res = await api.financial.paymentOrders.createMultiSupplierBatch(batchPayload)

      toast.success(
        "Lote Procesado con Éxito",
        `Se crearon ${res.orders?.length || groups.length} Órdenes de Pago individuales respaldadas por un único instrumento de desembolso.`
      )
      setBatchSuccessResult(res)
      handleDownloadReport(res)
    } catch (err: any) {
      toast.error("Error al procesar lote", err.message || String(err))
    } finally {
      setSubmitting(false)
    }
  }

  const handleDownloadReport = async (resData?: any) => {
    const data = resData || batchSuccessResult
    if (!data) return
    const orderIds = data.order_ids || data.orders?.map((o: any) => o.order_id)
    try {
      setDownloadingReport(true)
      await api.financial.paymentOrders.downloadBatchReportPdf(
        { order_ids: orderIds, cheque_id: data.cheque_id },
        `reporte_lote_${data.numero_cheque ? `cheque_${data.numero_cheque}` : getTodayAsuncion()}.pdf`
      )
    } catch (err: any) {
      toast.error("Error al descargar reporte", err.message || String(err))
    } finally {
      setDownloadingReport(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-3 sm:p-6 bg-slate-950/80 backdrop-blur-md animate-fade-in overflow-y-auto">
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-3xl w-full max-w-5xl shadow-2xl overflow-hidden my-auto max-h-[95vh] flex flex-col">
        {/* CABECERA MODAL */}
        <div className="bg-gradient-to-r from-emerald-700 via-emerald-800 to-teal-900 p-5 sm:p-6 text-white flex items-center justify-between border-b border-emerald-600/30">
          <div className="flex items-center gap-3.5">
            <div className="w-12 h-12 rounded-2xl bg-white/10 backdrop-blur-md flex items-center justify-center text-white border border-white/20 shadow-inner">
              <Globe className="w-6 h-6 text-emerald-300" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-base sm:text-lg font-black tracking-tight">
                  Pago Agrupado Multi-Proveedor / Lote Brasil
                </h3>
                <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black bg-emerald-400/20 text-emerald-200 border border-emerald-300/30">
                  Desembolso Único
                </span>
              </div>
              <p className="text-xs text-emerald-100/80 mt-0.5">
                Liquida facturas de múltiples proveedores (en R$ o Gs.) emitiendo un solo cheque, transferencia o retiro de bóveda.
              </p>
            </div>
          </div>
          <button
            onClick={() => {
              if (batchSuccessResult) {
                onSuccess(batchSuccessResult)
              }
              onClose()
            }}
            className="p-2 text-white/80 hover:text-white rounded-xl hover:bg-white/10 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {batchSuccessResult ? (
          /* PANTALLA DE ÉXITO Y EMISIÓN DE REPORTE INTERNO PDF */
          <div className="p-6 sm:p-8 space-y-6 overflow-y-auto flex-1 text-xs">
            <div className="text-center space-y-2 py-3">
              <div className="w-16 h-16 rounded-3xl bg-emerald-500/10 dark:bg-emerald-500/20 text-emerald-600 dark:text-emerald-400 mx-auto flex items-center justify-center border border-emerald-500/30 shadow-lg shadow-emerald-500/10">
                <CheckCircle2 className="w-9 h-9" />
              </div>
              <h3 className="text-xl font-black text-slate-900 dark:text-white">
                ¡Lote de Pagos Procesado con Éxito!
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 max-w-lg mx-auto">
                Se liquidaron {batchSuccessResult.orders?.length || 0} órdenes de pago asociadas mediante un único instrumento financiero.
              </p>
            </div>

            {/* Voucher resumen del instrumento emitido */}
            <div className="bg-slate-50 dark:bg-slate-850/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 space-y-4 shadow-sm">
              <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-3">
                <div className="flex items-center gap-2.5">
                  <Wallet className="w-5 h-5 text-emerald-600 dark:text-emerald-400" />
                  <span className="font-extrabold text-slate-900 dark:text-white uppercase text-xs tracking-wider">
                    {batchSuccessResult.forma_pago === "cheque"
                      ? `Cheque Girado N° ${batchSuccessResult.numero_cheque || "Generado"}`
                      : batchSuccessResult.forma_pago === "transferencia"
                      ? "Transferencia Bancaria SIPAP"
                      : "Retiro de Bóveda Central"}
                  </span>
                </div>
                <span className="text-base font-black font-mono text-emerald-600 dark:text-emerald-400">
                  ₲ {formatPYG(batchSuccessResult.total_pyg)}
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                <div className="bg-white dark:bg-slate-900 p-3 rounded-xl border border-slate-200/80 dark:border-slate-800">
                  <span className="text-[10px] uppercase font-bold text-slate-400 block">Total Facturas Amortizadas</span>
                  <span className="font-mono font-bold text-slate-700 dark:text-slate-200">
                    ₲ {formatPYG(batchSuccessResult.total_facturas_pyg)}
                  </span>
                </div>
                <div className="bg-white dark:bg-slate-900 p-3 rounded-xl border border-slate-200/80 dark:border-slate-800">
                  <span className="text-[10px] uppercase font-bold text-slate-400 block">Diferencia de Cambio Imputada</span>
                  {(() => {
                    const diff = Number(batchSuccessResult.diferencia_cambio_total || 0)
                    if (diff === 0) {
                      return <span className="font-mono font-bold text-slate-500">₲ 0 (Exacto)</span>
                    }
                    const isGanancia = diff < 0
                    return (
                      <span className={`font-mono font-bold text-xs ${
                        isGanancia ? "text-emerald-600 dark:text-emerald-400" : "text-amber-600 dark:text-amber-400"
                      }`}>
                        ₲ {formatPYG(Math.abs(diff))} {isGanancia ? "(A favor / Ganancia)" : "(En contra / Sobrecosto)"}
                      </span>
                    )
                  })()}
                </div>
                <div className="bg-white dark:bg-slate-900 p-3 rounded-xl border border-slate-200/80 dark:border-slate-800">
                  <span className="text-[10px] uppercase font-bold text-slate-400 block">Proveedores Pagados</span>
                  <span className="font-mono font-bold text-slate-700 dark:text-slate-200">
                    {batchSuccessResult.orders?.length || 0} Proveedores
                  </span>
                </div>
              </div>

              {/* Nómina de Órdenes Generadas */}
              <div className="space-y-2 pt-1">
                <span className="text-[10px] font-extrabold uppercase text-slate-400 tracking-wider block">
                  Órdenes de Pago Generadas en este Lote:
                </span>
                <div className="max-h-44 overflow-y-auto space-y-1.5 pr-1">
                  {batchSuccessResult.orders?.map((o: any, idx: number) => (
                    <div key={idx} className="flex items-center justify-between p-2.5 rounded-xl bg-white dark:bg-slate-900 border border-slate-200/60 dark:border-slate-800 text-xs">
                      <div className="flex items-center gap-2.5">
                        <span className="font-mono font-black text-slate-900 dark:text-white">{o.numero_orden}</span>
                        <span className="text-slate-700 dark:text-slate-300 font-bold truncate max-w-[220px]">{o.supplier_nombre}</span>
                      </div>
                      <div className="flex items-center gap-3 font-mono">
                        {o.moneda && o.moneda !== "PYG" && (
                          <span className="text-[10px] text-slate-400">{o.moneda} {Number(o.monto_moneda || 0).toLocaleString("es-PY", { minimumFractionDigits: 2 })}</span>
                        )}
                        <span className="font-bold text-rose-600 dark:text-rose-400">₲ {formatPYG(o.monto_pyg)}</span>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* Aviso de Reporte Oficial */}
            <div className="bg-emerald-50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-800/40 rounded-2xl p-4 flex items-start gap-3">
              <Info className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
              <div className="text-xs text-slate-700 dark:text-slate-300 space-y-1">
                <p className="font-extrabold text-emerald-900 dark:text-emerald-200">
                  Reporte PDF Premium para Uso Interno Generado
                </p>
                <p className="text-[11px] text-slate-600 dark:text-slate-400 leading-relaxed">
                  El acta interna incluye el membrete institucional de Extra Supermercado Mayorista, la nómina de facturas amortizadas, la tarjeta del cheque/instrumento girado y los espacios para firmas de Tesorería, Auditoría y Gerencia.
                </p>
              </div>
            </div>

            {/* Botones de acción */}
            <div className="flex flex-col sm:flex-row items-center justify-end gap-3 pt-3 border-t border-slate-200 dark:border-slate-800">
              <button
                type="button"
                onClick={() => handleDownloadReport()}
                disabled={downloadingReport}
                className="w-full sm:w-auto px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-black text-xs flex items-center justify-center gap-2 transition shadow-md shadow-emerald-600/20"
              >
                {downloadingReport ? <Loader2 className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
                <span>Descargar Reporte Interno PDF</span>
              </button>

              <button
                type="button"
                onClick={() => {
                  onSuccess(batchSuccessResult)
                  onClose()
                }}
                className="w-full sm:w-auto px-5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-750 dark:bg-slate-700 dark:hover:bg-slate-600 text-white font-bold text-xs flex items-center justify-center gap-2 transition"
              >
                <span>Finalizar y Ver Órdenes de Pago</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        ) : (
          /* CONTENIDO SCROLLABLE FORMULARIO */
          <form onSubmit={handleSubmitBatch} className="p-5 sm:p-6 space-y-6 overflow-y-auto flex-1 text-xs">
          {/* BARRA DE COTIZACIÓN R$ Y ACCIONES RÁPIDAS */}
          <div className="bg-emerald-50 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-800/50 rounded-2xl p-4 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 shadow-sm">
            <div className="flex items-center gap-3">
              <div className="p-2.5 bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 rounded-xl">
                <DollarSign className="w-5 h-5" />
              </div>
              <div>
                <p className="font-extrabold text-slate-800 dark:text-slate-100 text-xs uppercase tracking-wider">
                  Cotización R$ (Cambista / Frontera)
                </p>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  Tipo de cambio para convertir compras de Brasil (1 R$ = ₲)
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3 w-full sm:w-auto">
              <div className="flex items-center bg-white dark:bg-slate-900 border border-emerald-300 dark:border-emerald-700 rounded-xl px-3 py-1 shadow-inner">
                <span className="text-slate-400 font-bold mr-2 text-xs">₲ / R$</span>
                <CurrencyInput
                  currency="PYG"
                  value={globalTipoCambioBRL || ""}
                  onChangeValue={(num) => handleApplyGlobalTipoCambio(num)}
                  className="w-24 font-mono font-black text-emerald-700 dark:text-emerald-400 text-sm bg-transparent outline-none text-right"
                />
              </div>

              <button
                type="button"
                onClick={() => setShowAddSupplierModal(true)}
                className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white font-bold flex items-center gap-1.5 transition shadow-sm"
              >
                <Plus className="w-3.5 h-3.5 text-emerald-400" />
                <span>Agregar Proveedor</span>
              </button>
            </div>
          </div>

          {/* LISTA DE PROVEEDORES Y SUS FACTURAS */}
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h4 className="font-black text-slate-800 dark:text-slate-200 uppercase tracking-wider text-xs flex items-center gap-2">
                <Layers className="w-4 h-4 text-emerald-600" /> Proveedores y Facturas en este Lote ({groups.length})
              </h4>
            </div>

            {groups.length === 0 ? (
              <div className="p-10 text-center border-2 border-dashed border-slate-300 dark:border-slate-800 rounded-2xl text-slate-400">
                <FileText className="w-10 h-10 mx-auto mb-2 opacity-40" />
                <p className="font-bold">No hay proveedores en el lote</p>
                <p className="mt-1">Agregá proveedores con el botón superior.</p>
              </div>
            ) : (
              groups.map((group, gIdx) => {
                const groupTotalPyg = group.invoices.reduce((s, i) => s + i.monto_pyg, 0)
                const groupTotalMoneda = group.invoices.reduce((s, i) => s + i.monto_moneda, 0)
                const difProv = summary.totalPyg > 0
                  ? (gIdx === groups.length - 1
                      ? diferenciaCambio - groups.slice(0, gIdx).reduce((acc, prevG) => {
                          const pPyg = prevG.invoices.reduce((s, i) => s + i.monto_pyg, 0)
                          return acc + Math.round((diferenciaCambio * pPyg) / summary.totalPyg)
                        }, 0)
                      : Math.round((diferenciaCambio * groupTotalPyg) / summary.totalPyg))
                  : 0

                return (
                  <div
                    key={group.supplier_id}
                    className="border border-slate-200 dark:border-slate-800 rounded-2xl bg-white dark:bg-slate-900/80 shadow-xs overflow-hidden"
                  >
                    {/* ENCABEZADO DEL PROVEEDOR */}
                    <div className="p-3.5 bg-slate-50 dark:bg-slate-850 border-b border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <div className="flex items-center gap-2.5">
                        <Building2 className="w-4 h-4 text-slate-500" />
                        <div>
                          <p className="font-extrabold text-slate-900 dark:text-white text-xs">{group.supplier_nombre}</p>
                          <p className="text-[10px] text-slate-400 font-mono">{group.invoices.length} factura(s) amortizada(s)</p>
                        </div>
                      </div>

                      {/* CONMUTADOR DE MONEDA PARA ESTE PROVEEDOR */}
                      <div className="flex items-center gap-3">
                        <div className="flex items-center bg-slate-200 dark:bg-slate-800 p-0.5 rounded-xl text-[11px] font-bold">
                          <button
                            type="button"
                            onClick={() => handleToggleGroupMoneda(group.supplier_id, "PYG")}
                            className={`px-3 py-1 rounded-lg transition ${
                              group.moneda === "PYG" ? "bg-white dark:bg-slate-900 shadow-sm text-slate-900 dark:text-white" : "text-slate-500 hover:text-slate-800"
                            }`}
                          >
                            🇵🇾 Guaraníes (₲)
                          </button>
                          <button
                            type="button"
                            onClick={() => handleToggleGroupMoneda(group.supplier_id, "BRL")}
                            className={`px-3 py-1 rounded-lg transition ${
                              group.moneda === "BRL" ? "bg-emerald-600 text-white shadow-sm" : "text-slate-500 hover:text-slate-800"
                            }`}
                          >
                            🇧🇷 Reales (R$)
                          </button>
                        </div>

                        <div className="text-right pl-2 border-l border-slate-300 dark:border-slate-700">
                          {group.moneda === "BRL" && (
                            <p className="font-bold text-emerald-600 dark:text-emerald-400 text-xs font-mono">
                              R$ {groupTotalMoneda.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                            </p>
                          )}
                          <p className="font-black text-slate-900 dark:text-white text-xs font-mono">
                            {formatPYG(groupTotalPyg)}
                          </p>
                          {diferenciaCambio !== 0 && (
                            <p className={`text-[10px] font-mono font-bold mt-0.5 ${
                              difProv > 0 ? "text-amber-600 dark:text-amber-400" : "text-emerald-600 dark:text-emerald-400"
                            }`}>
                              Dif: {difProv > 0 ? `+${formatPYG(difProv)}` : formatPYG(difProv)}
                            </p>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* TABLA DE FACTURAS DEL PROVEEDOR */}
                    <div className="overflow-x-auto p-2">
                      <table className="w-full text-[11px] text-left">
                        <thead>
                          <tr className="text-slate-400 font-bold uppercase text-[9px] border-b border-slate-100 dark:border-slate-800">
                            <th className="p-2">Factura N°</th>
                            <th className="p-2 text-right">Saldo Original (₲)</th>
                            <th className="p-2 text-right">
                              {group.moneda === "BRL" ? "Monto a Pagar (R$)" : "Monto a Pagar (₲)"}
                            </th>
                            <th className="p-2 text-right">Equivalente ₲</th>
                            <th className="p-2 text-center w-10">Quitar</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800/40">
                          {group.invoices.map((inv) => (
                            <tr key={inv.invoice_id} className="hover:bg-slate-50/60 dark:hover:bg-slate-800/40 transition">
                              <td className="p-2 font-mono font-bold text-slate-700 dark:text-slate-200">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span>{inv.numero_factura}</span>
                                  {(inv.purchase_order_numero || inv.oc_numero) && (
                                    <span className="text-[9px] font-black bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300 px-1.5 py-0.2 rounded border border-indigo-200 dark:border-indigo-800">
                                      OC: {(inv.purchase_order_numero || inv.oc_numero)?.replace(/^OC-/, "")}
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="p-2 text-right font-mono text-slate-500">
                                {formatPYG(inv.saldo_pendiente)}
                              </td>
                              <td className="p-2 text-right">
                                <div className="inline-flex items-center justify-end">
                                  <CurrencyInput
                                    currency={group.moneda === "BRL" ? "BRL" : "PYG"}
                                    allowDecimals={group.moneda === "BRL"}
                                    value={inv.monto_moneda}
                                    onChangeValue={(num) => handleUpdateInvoiceMonto(group.supplier_id, inv.invoice_id, num)}
                                    className="w-28 text-right p-1 font-mono font-bold bg-slate-50 dark:bg-slate-800 border border-slate-200 dark:border-slate-700 rounded-lg text-slate-900 dark:text-white text-xs"
                                  />
                                </div>
                              </td>
                              <td className="p-2 text-right font-mono font-extrabold text-slate-900 dark:text-white">
                                {formatPYG(inv.monto_pyg)}
                              </td>
                              <td className="p-2 text-center">
                                <button
                                  type="button"
                                  onClick={() => handleRemoveInvoice(group.supplier_id, inv.invoice_id)}
                                  className="text-slate-400 hover:text-red-500 p-1 transition"
                                  title="Quitar factura"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                )
              })
            )}
          </div>

          {/* INSTRUMENTO CENTRAL DE DESEMBOLSO ÚNICO */}
          <div className="bg-slate-50 dark:bg-slate-850/90 border border-slate-200 dark:border-slate-800 rounded-2xl p-5 space-y-4 shadow-sm">
            <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-700 pb-3">
              <h4 className="font-black text-slate-900 dark:text-white uppercase tracking-wider text-xs flex items-center gap-2">
                <Wallet className="w-4 h-4 text-emerald-600" /> Instrumento Financiero Único de Desembolso
              </h4>
              <span className="text-[11px] font-bold text-slate-500">
                1 solo cheque, transferencia o egreso respaldará las {groups.length} Órdenes de Pago
              </span>
            </div>

            {/* SELECCIÓN FORMA DE PAGO ÚNICA */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <label className={`p-3 rounded-xl border flex items-center gap-3 cursor-pointer transition ${
                formaPago === "cheque"
                  ? "border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200 font-bold shadow-xs"
                  : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400"
              }`}>
                <input
                  type="radio"
                  name="formaPagoLote"
                  checked={formaPago === "cheque"}
                  onChange={() => setFormaPago("cheque")}
                  className="text-emerald-600 focus:ring-emerald-500"
                />
                <div>
                  <p className="text-xs font-bold">📜 Cheque Bancario</p>
                  <p className="text-[10px] text-slate-400">Emisión única o vinculado</p>
                </div>
              </label>

              <label className={`p-3 rounded-xl border flex items-center gap-3 cursor-pointer transition ${
                formaPago === "transferencia"
                  ? "border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200 font-bold shadow-xs"
                  : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400"
              }`}>
                <input
                  type="radio"
                  name="formaPagoLote"
                  checked={formaPago === "transferencia"}
                  onChange={() => { setFormaPago("transferencia"); setCustomMontoDesembolso(null) }}
                  className="text-emerald-600 focus:ring-emerald-500"
                />
                <div>
                  <p className="text-xs font-bold">🏦 Transferencia SIPAP</p>
                  <p className="text-[10px] text-slate-400">Débito directo bancario</p>
                </div>
              </label>

              <label className={`p-3 rounded-xl border flex items-center gap-3 cursor-pointer transition ${
                formaPago === "boveda"
                  ? "border-emerald-500 bg-emerald-50/60 dark:bg-emerald-950/40 text-emerald-900 dark:text-emerald-200 font-bold shadow-xs"
                  : "border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-600 dark:text-slate-400"
              }`}>
                <input
                  type="radio"
                  name="formaPagoLote"
                  checked={formaPago === "boveda"}
                  onChange={() => { setFormaPago("boveda"); setCustomMontoDesembolso(null) }}
                  className="text-emerald-600 focus:ring-emerald-500"
                />
                <div>
                  <p className="text-xs font-bold">🔒 Efectivo Bóveda Central</p>
                  <p className="text-[10px] text-slate-400">Retiro físico en tesorería</p>
                </div>
              </label>
            </div>

            {/* CAMPOS SEGÚN FORMA DE PAGO */}
            {formaPago === "cheque" && (
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl p-4 space-y-4">
                {/* SELECTOR MODO: 1 CHEQUE MATRIZ VS MÚLTIPLES CHEQUES */}
                <div className="flex items-center justify-between pb-3 border-b border-slate-100 dark:border-slate-800">
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Modo de Cheques:</span>
                    <button
                      type="button"
                      onClick={() => setChequeMode("unico")}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                        chequeMode === "unico"
                          ? "bg-slate-900 text-white dark:bg-white dark:text-slate-900 shadow-xs"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300 hover:bg-slate-200"
                      }`}
                    >
                      1 Cheque Matriz
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setChequeMode("multiple")
                        if (multiCheques.length === 0) {
                          setMultiCheques([
                            {
                              id: Math.random().toString(),
                              numero: numeroCheque || "",
                              banco: (bankAccounts.find(b => b.id === bancoChequeId)?.banco) || "Banco",
                              titular: titularCheque,
                              fecha_emision: fechaChequeEmision,
                              fecha_vencimiento: fechaChequeVencimiento,
                              es_diferido: esChequeDiferido,
                              monto: montoDesembolsoFinal,
                            }
                          ])
                        }
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                        chequeMode === "multiple"
                          ? "bg-emerald-600 text-white shadow-xs"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300 hover:bg-slate-200"
                      }`}
                    >
                      Varios Cheques ({multiCheques.length > 0 ? multiCheques.length : "Múltiples"})
                    </button>
                  </div>
                </div>

                {chequeMode === "unico" && (
                  <div className="space-y-4">
                    {/* SWITCHER VINCULAR O EMITIR */}
                <div className="flex items-center gap-4 border-b border-slate-100 dark:border-slate-800 pb-3">
                  <label className="flex items-center gap-2 cursor-pointer text-xs font-bold">
                    <input
                      type="radio"
                      checked={!useExistingCheque}
                      onChange={() => setUseExistingCheque(false)}
                    />
                    <span>Emitir Nuevo Cheque Matriz</span>
                  </label>
                  <label className="flex items-center gap-2 cursor-pointer text-xs font-bold text-emerald-600 dark:text-emerald-400">
                    <input
                      type="radio"
                      checked={useExistingCheque}
                      onChange={() => setUseExistingCheque(true)}
                    />
                    <span>Vincular a Cheque Compartido con Saldo ({availableCheques.length} disponibles)</span>
                  </label>
                </div>

                {useExistingCheque ? (
                  <div className="space-y-3">
                    <div>
                      <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">
                        Seleccionar Cheque Emitido con Saldo Remanente *
                      </label>
                      {availableCheques.length === 0 ? (
                        <p className="text-xs text-amber-500 p-2 bg-amber-50 dark:bg-amber-950/30 rounded-lg">
                          No hay cheques emitidos con saldo disponible actualmente. Seleccioná "Emitir Nuevo Cheque Matriz".
                        </p>
                      ) : (
                        <select
                          value={selectedChequeId}
                          onChange={e => setSelectedChequeId(e.target.value)}
                          className="w-full p-2.5 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                          required
                        >
                          <option value="">Seleccione cheque...</option>
                          {availableCheques.map(c => (
                            <option key={c.id} value={c.id}>
                              Cheque N° {c.numero} ({c.banco_emisor}) — Titular: {c.beneficiario} | Disponible: {formatPYG(c.saldo_disponible)} (Total: {formatPYG(c.monto_total)}) - Venc: {formatDate(c.fecha_pago)}
                            </option>
                          ))}
                        </select>
                      )}
                    </div>

                    {selectedCheque && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 bg-slate-100/70 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700">
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">
                            Saldo Disponible en Cheque N° {selectedCheque.numero}
                          </label>
                          <div className="p-2 text-xs font-mono font-bold bg-white dark:bg-slate-900 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200">
                            {formatPYG(selectedCheque.saldo_disponible)} <span className="text-[10px] text-slate-400 font-normal">(Total: {formatPYG(selectedCheque.monto_total)})</span>
                          </div>
                        </div>

                        <div>
                          <div className="flex items-center justify-between mb-1">
                            <label className="text-[10px] font-bold text-slate-500 uppercase">
                              Monto a Imputar de este Cheque (₲) *
                            </label>
                            {customMontoDesembolso !== null && (
                              <button
                                type="button"
                                onClick={() => setCustomMontoDesembolso(null)}
                                className="text-[10px] text-emerald-600 dark:text-emerald-400 hover:underline font-bold"
                              >
                                Igualar a Deuda ({formatPYG(summary.totalPyg)})
                              </button>
                            )}
                          </div>
                          <div className="flex items-center gap-2">
                            <CurrencyInput
                              currency="PYG"
                              value={montoDesembolsoFinal}
                              onChangeValue={(val) => setCustomMontoDesembolso(val)}
                              className="flex-1 p-2 text-xs font-mono font-black bg-white dark:bg-slate-900 border border-emerald-300 dark:border-emerald-700 rounded-lg text-slate-900 dark:text-white"
                            />
                            <button
                              type="button"
                              onClick={() => setCustomMontoDesembolso(selectedCheque.saldo_disponible)}
                              className="px-2.5 py-2 text-[10px] font-bold bg-slate-200 dark:bg-slate-700 hover:bg-slate-300 dark:hover:bg-slate-600 rounded-lg transition whitespace-nowrap"
                              title="Aplicar todo el saldo disponible del cheque"
                            >
                              Todo el Saldo
                            </button>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">N° de Cheque *</label>
                        <input
                          type="text"
                          required
                          placeholder="Ej: 0098421"
                          value={numeroCheque}
                          onChange={e => setNumeroCheque(e.target.value)}
                          className="w-full p-2 text-xs font-mono font-bold bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl"
                        />
                      </div>

                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Banco Emisor / Cuenta *</label>
                        <select
                          value={bancoChequeId}
                          onChange={e => setBancoChequeId(e.target.value)}
                          className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl"
                          required
                        >
                          {bankAccounts.map(b => (
                            <option key={b.id} value={b.id}>
                              {b.banco} — Cuenta: {b.numero_cuenta}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Titular / Beneficiario *</label>
                        <input
                          type="text"
                          required
                          placeholder="Ej: Cambios Chaco S.A. o Al Portador"
                          value={titularCheque}
                          onChange={e => setTitularCheque(e.target.value)}
                          className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                        />
                      </div>

                      <div>
                        <div className="flex items-center justify-between mb-1">
                          <label className="text-[10px] font-bold text-slate-500 uppercase">Monto Nominal Cheque (₲) *</label>
                          {customMontoDesembolso !== null && customMontoDesembolso !== summary.totalPyg && (
                            <button
                              type="button"
                              onClick={() => setCustomMontoDesembolso(null)}
                              className="text-[9px] text-emerald-600 dark:text-emerald-400 hover:underline font-bold"
                            >
                              Restablecer
                            </button>
                          )}
                        </div>
                        <CurrencyInput
                          currency="PYG"
                          value={montoDesembolsoFinal}
                          onChangeValue={(val) => setCustomMontoDesembolso(val)}
                          className="w-full p-2 text-xs font-mono font-black bg-slate-50 dark:bg-slate-800 border border-emerald-300 dark:border-emerald-700 rounded-xl text-slate-900 dark:text-white"
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fecha Emisión</label>
                        <input
                          type="date"
                          value={fechaChequeEmision}
                          onChange={e => setFechaChequeEmision(e.target.value)}
                          className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl font-mono"
                        />
                      </div>

                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Modalidad</label>
                        <div className="flex items-center gap-3 pt-1">
                          <label className="flex items-center gap-1 cursor-pointer">
                            <input
                              type="radio"
                              checked={!esChequeDiferido}
                              onChange={() => setEsChequeDiferido(false)}
                            />
                            <span>Al Día</span>
                          </label>
                          <label className="flex items-center gap-1 cursor-pointer">
                            <input
                              type="radio"
                              checked={esChequeDiferido}
                              onChange={() => setEsChequeDiferido(true)}
                            />
                            <span className="text-rose-500 font-bold">Diferido</span>
                          </label>
                        </div>
                      </div>

                      {esChequeDiferido && (
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fecha Vencimiento *</label>
                          <input
                            type="date"
                            required
                            value={fechaChequeVencimiento}
                            onChange={e => setFechaChequeVencimiento(e.target.value)}
                            className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl font-mono font-bold"
                          />
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {chequeMode === "multiple" && (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h4 className="text-xs font-black text-slate-800 dark:text-slate-200 uppercase tracking-wider">
                      Nómina de Cheques Individuales Asignados
                    </h4>
                    <p className="text-[11px] text-slate-500">
                      Asigná dos o más cheques con sus datos particulares para cubrir el total del lote.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const rem = Math.max(0, montoDesembolsoFinal - multiCheques.reduce((a, b) => a + b.monto, 0))
                      setMultiCheques(prev => [
                        ...prev,
                        {
                          id: Math.random().toString(),
                          numero: "",
                          banco: bankAccounts[0]?.banco || "Banco",
                          titular: titularCheque,
                          fecha_emision: fechaPago,
                          fecha_vencimiento: fechaPago,
                          es_diferido: false,
                          monto: rem,
                        }
                      ])
                    }}
                    className="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold rounded-lg flex items-center gap-1 transition shadow-xs"
                  >
                    <Plus className="w-3.5 h-3.5" /> Agregar Cheque
                  </button>
                </div>

                <div className="space-y-3">
                  {multiCheques.map((ch, idx) => (
                    <div key={ch.id} className="p-3 bg-slate-50 dark:bg-slate-800/60 rounded-xl border border-slate-200 dark:border-slate-700/80 space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-black text-emerald-600 dark:text-emerald-400">
                          Cheque #{idx + 1}
                        </span>
                        {multiCheques.length > 1 && (
                          <button
                            type="button"
                            onClick={() => setMultiCheques(prev => prev.filter(c => c.id !== ch.id))}
                            className="text-rose-500 hover:text-rose-700 text-xs font-bold"
                          >
                            Eliminar
                          </button>
                        )}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">N° Cheque *</label>
                          <input
                            type="text"
                            placeholder="000123"
                            value={ch.numero}
                            onChange={e => {
                              const val = e.target.value
                              setMultiCheques(prev => prev.map(c => c.id === ch.id ? { ...c, numero: val } : c))
                            }}
                            className="w-full p-2 text-xs font-mono font-bold bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-lg"
                            required
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Banco Emisor</label>
                          <select
                            value={ch.banco}
                            onChange={e => {
                              const val = e.target.value
                              setMultiCheques(prev => prev.map(c => c.id === ch.id ? { ...c, banco: val } : c))
                            }}
                            className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-lg font-bold"
                          >
                            {bankAccounts.map(b => (
                              <option key={b.id} value={b.banco}>{b.banco} ({b.numero_cuenta})</option>
                            ))}
                            <option value="Banco Continental">Banco Continental</option>
                            <option value="Banco Itaú">Banco Itaú</option>
                            <option value="Banco GNB">Banco GNB</option>
                            <option value="Sudameris">Sudameris</option>
                            <option value="Ueno Bank">Ueno Bank</option>
                            <option value="Banco Basa">Banco Basa</option>
                          </select>
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fecha Cobro / Venc.</label>
                          <input
                            type="date"
                            value={ch.fecha_vencimiento}
                            onChange={e => {
                              const val = e.target.value
                              setMultiCheques(prev => prev.map(c => c.id === ch.id ? { ...c, fecha_vencimiento: val } : c))
                            }}
                            className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-lg font-mono font-bold"
                          />
                        </div>
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Monto (₲) *</label>
                          <CurrencyInput
                            currency="PYG"
                            value={ch.monto}
                            onChangeValue={val => {
                              setMultiCheques(prev => prev.map(c => c.id === ch.id ? { ...c, monto: val } : c))
                            }}
                            className="w-full p-2 text-xs font-mono font-black bg-white dark:bg-slate-900 border border-emerald-300 dark:border-emerald-700 rounded-lg text-slate-900 dark:text-white"
                          />
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                {/* Resumen de Cheques */}
                {(() => {
                  const totalCheques = multiCheques.reduce((a, b) => a + b.monto, 0)
                  const diffCheques = totalCheques - montoDesembolsoFinal
                  const isCuadrado = Math.abs(diffCheques) <= 50

                  return (
                    <div className="p-3 bg-slate-50 dark:bg-slate-800/80 rounded-xl border border-slate-200 dark:border-slate-700 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
                      <div className="space-y-0.5">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="font-bold text-slate-700 dark:text-slate-300">
                            Suma de Cheques: <strong className="text-emerald-700 dark:text-emerald-400 font-mono text-sm">{formatPYG(totalCheques)}</strong>
                          </span>
                          <span className="text-slate-500 text-[11px]">
                            (Total facturas: {formatPYG(summary.totalPyg)})
                          </span>
                        </div>
                        {customMontoDesembolso !== null && customMontoDesembolso !== summary.totalPyg && (
                          <div className="text-[11px] text-amber-700 dark:text-amber-400 font-medium flex items-center gap-1.5 flex-wrap">
                            <span>Ajuste aplicado al desembolso: {formatPYG(customMontoDesembolso - summary.totalPyg)}</span>
                            <button
                              type="button"
                              onClick={() => setCustomMontoDesembolso(null)}
                              className="text-emerald-600 hover:underline font-bold text-[10px]"
                            >
                              (Restablecer al total de facturas)
                            </button>
                          </div>
                        )}
                      </div>

                      {isCuadrado ? (
                        <span className="text-emerald-700 dark:text-emerald-300 font-black flex items-center gap-1 shrink-0">
                          <CheckCircle2 className="w-4 h-4 text-emerald-600" /> Monto Cuadrado Exacto
                        </span>
                      ) : (
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-rose-600 dark:text-rose-400 font-black flex items-center gap-1 shrink-0">
                            <AlertTriangle className="w-4 h-4 shrink-0" /> Diferencia: {formatPYG(diffCheques)}
                          </span>
                          <button
                            type="button"
                            onClick={() => setCustomMontoDesembolso(totalCheques)}
                            className="px-2.5 py-1 text-[11px] font-bold bg-amber-600 hover:bg-amber-500 text-white rounded-lg transition shadow-xs flex items-center gap-1 shrink-0"
                            title="Ajustar el desembolso total a la suma de los cheques ingresados"
                          >
                            Ajustar desembolso a cheques ({formatPYG(totalCheques)})
                          </button>
                        </div>
                      )}
                    </div>
                  )
                })()}
              </div>
            )}
          </div>
        )}

            {formaPago === "transferencia" && (
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl p-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Cuenta Bancaria de Origen *</label>
                  <select
                    value={transferBankAccountId}
                    onChange={e => setTransferBankAccountId(e.target.value)}
                    className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl"
                    required
                  >
                    {bankAccounts.map(b => (
                      <option key={b.id} value={b.id}>
                        {b.banco} ({b.numero_cuenta}) — Saldo: {formatPYG(b.saldo_actual)}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Referencia SIPAP / Transferencia</label>
                  <input
                    type="text"
                    placeholder="Ej: SIPAP-2026-98124"
                    value={referenciaTransferencia}
                    onChange={e => setReferenciaTransferencia(e.target.value)}
                    className="w-full p-2 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl font-mono"
                  />
                </div>
              </div>
            )}

            {formaPago === "boveda" && (
              <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 rounded-xl p-4 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                  <div>
                    <p className="font-bold text-xs text-slate-800 dark:text-slate-200">Disponibilidad y Moneda de Bóveda Central</p>
                    <p className="text-[11px] text-slate-400">Seleccioná si el egreso físico de bóveda se retira en Guaraníes o en Reales brasileños</p>
                  </div>
                  <div className="flex items-center bg-slate-100 dark:bg-slate-800 p-1 rounded-xl gap-1">
                    <button
                      type="button"
                      onClick={() => setMonedaBoveda("PYG")}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                        monedaBoveda === "PYG"
                          ? "bg-white dark:bg-slate-700 shadow-sm text-slate-900 dark:text-white"
                          : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
                      }`}
                    >
                      🇵🇾 En Guaraníes (₲)
                    </button>
                    <button
                      type="button"
                      onClick={() => setMonedaBoveda("BRL")}
                      className={`px-3 py-1.5 rounded-lg text-xs font-bold transition ${
                        monedaBoveda === "BRL"
                          ? "bg-emerald-600 shadow-sm text-white font-extrabold"
                          : "text-slate-500 hover:text-slate-800 dark:hover:text-slate-300"
                      }`}
                    >
                      🇧🇷 En Reales (R$)
                    </button>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1 border-t border-slate-100 dark:border-slate-800">
                  <div className={`p-2.5 rounded-xl font-mono text-xs flex items-center justify-between border ${
                    monedaBoveda === "PYG" ? "border-emerald-500 bg-emerald-50/40 dark:bg-emerald-950/20" : "border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/40 opacity-70"
                  }`}>
                    <span className="font-bold text-slate-600 dark:text-slate-300">Bóveda ₲ (PYG):</span>
                    <span className={`font-black ${vaultBalance >= montoDesembolsoFinal ? "text-emerald-600 dark:text-emerald-400" : "text-rose-500"}`}>
                      {formatPYG(vaultBalance)}
                    </span>
                  </div>

                  <div className={`p-2.5 rounded-xl font-mono text-xs flex items-center justify-between border ${
                    monedaBoveda === "BRL" ? "border-emerald-500 bg-emerald-50/40 dark:bg-emerald-950/20" : "border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-800/40 opacity-70"
                  }`}>
                    <span className="font-bold text-slate-600 dark:text-slate-300">Bóveda R$ (BRL):</span>
                    <span className={`font-black ${vaultBalanceBRL >= summary.totalBrl ? "text-emerald-600 dark:text-emerald-400" : "text-rose-500"}`}>
                      R$ {vaultBalanceBRL.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                    </span>
                  </div>
                </div>

                {monedaBoveda === "BRL" && summary.totalBrl > 0 && (
                  <div className="p-2.5 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800/50 rounded-xl text-[11px] text-emerald-800 dark:text-emerald-300 flex items-center justify-between">
                    <span>Monto a deducir físicamente de Bóveda: <strong>R$ {summary.totalBrl.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong></span>
                    <span className="font-mono text-[10px] opacity-80">(Eq. {formatPYG(montoDesembolsoFinal)})</span>
                  </div>
                )}
              </div>
            )}

            {/* TARJETA DE COTEJO Y DIFERENCIA DE CAMBIO EN VIVO */}
            <div className={`p-4 rounded-2xl border transition-all ${
              diferenciaCambio === 0
                ? "bg-slate-100/60 dark:bg-slate-800/40 border-slate-200 dark:border-slate-700"
                : diferenciaCambio > 0
                ? "bg-amber-500/10 border-amber-500/30 text-amber-900 dark:text-amber-200"
                : "bg-emerald-500/10 border-emerald-500/30 text-emerald-900 dark:text-emerald-200"
            }`}>
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className={`p-2.5 rounded-xl ${
                    diferenciaCambio === 0
                      ? "bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300"
                      : diferenciaCambio > 0
                      ? "bg-amber-500/20 text-amber-600 dark:text-amber-400"
                      : "bg-emerald-500/20 text-emerald-600 dark:text-emerald-400"
                  }`}>
                    <ArrowRightLeft className="w-5 h-5" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <p className="font-extrabold text-xs uppercase tracking-wider">
                        Cotejo de Desembolso vs. Deuda Imputada
                      </p>
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-black uppercase ${
                        diferenciaCambio === 0
                          ? "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                          : diferenciaCambio > 0
                          ? "bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30"
                          : "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30"
                      }`}>
                        {diferenciaCambio === 0
                          ? "Sin Diferencia"
                          : diferenciaCambio > 0
                          ? "Sobrecosto / Pérdida Cambiaria"
                          : "Ganancia Cambiaria Favorable"}
                      </span>
                    </div>
                    <p className="text-[11px] opacity-80 mt-0.5">
                      {diferenciaCambio === 0
                        ? "El importe del desembolso coincide exactamente con las facturas a cancelar."
                        : diferenciaCambio > 0
                        ? `El desembolso supera la deuda por ₲ ${formatPYG(diferenciaCambio)}. Esta diferencia se imputará automáticamente como Diferencia de Cambio a los proveedores.`
                        : `El desembolso es menor a la deuda por ₲ ${formatPYG(Math.abs(diferenciaCambio))}. Se registrará como una ganancia cambiaria favorable prorrateada.`}
                    </p>
                  </div>
                </div>

                <div className="flex items-center gap-3 text-right">
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400 block">Deuda Facturas</span>
                    <span className="font-mono font-bold text-xs">{formatPYG(summary.totalPyg)}</span>
                  </div>
                  <span className="text-slate-400 font-bold text-xs">vs</span>
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400 block">Desembolso Real</span>
                    <span className="font-mono font-black text-xs text-emerald-600 dark:text-emerald-400">
                      {formatPYG(montoDesembolsoFinal)}
                    </span>
                  </div>
                  <div className="pl-3 border-l border-slate-300 dark:border-slate-700">
                    <span className="text-[10px] uppercase font-bold text-slate-400 block">Dif. de Cambio</span>
                    <span className={`font-mono font-black text-sm ${
                      diferenciaCambio === 0
                        ? "text-slate-500"
                        : diferenciaCambio > 0
                        ? "text-amber-600 dark:text-amber-400"
                        : "text-emerald-600 dark:text-emerald-400"
                    }`}>
                      {diferenciaCambio > 0 ? `+${formatPYG(diferenciaCambio)}` : formatPYG(diferenciaCambio)}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            {/* FECHA Y OBSERVACIONES */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
              <div>
                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fecha de Liquidación *</label>
                <input
                  type="date"
                  required
                  value={fechaPago}
                  onChange={e => setFechaPago(e.target.value)}
                  className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-mono font-bold"
                />
              </div>

              <div className="sm:col-span-2">
                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Observaciones / Concepto del Lote</label>
                <input
                  type="text"
                  value={observacionesLote}
                  onChange={e => setObservacionesLote(e.target.value)}
                  className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                  placeholder="Ej: Pago de Reales al cambista X para cancelar proveedores de hortifruti"
                />
              </div>
            </div>
          </div>

          {/* TOTALES CONSOLIDADOS */}
          <div className="bg-slate-900 text-white rounded-2xl p-5 shadow-xl flex flex-col sm:flex-row items-center justify-between gap-4">
            <div className="space-y-1 text-center sm:text-left">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Total Consolidado a Desembolsar</p>
              <div className="flex items-center gap-3">
                <span className="text-2xl font-black font-mono tracking-tight text-emerald-400">
                  {formatPYG(montoDesembolsoFinal)}
                </span>
                {summary.totalBrl > 0 && (
                  <span className="text-xs font-mono font-bold text-emerald-300 bg-emerald-950/60 px-2.5 py-1 rounded-lg border border-emerald-700/50">
                    R$ {summary.totalBrl.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                  </span>
                )}
                {diferenciaCambio !== 0 && (
                  <span className={`text-xs font-mono font-bold px-2.5 py-1 rounded-lg border ${
                    diferenciaCambio > 0
                      ? "bg-amber-950/60 text-amber-300 border-amber-700/50"
                      : "bg-emerald-950/60 text-emerald-300 border-emerald-700/50"
                  }`}>
                    Dif: {diferenciaCambio > 0 ? `+${formatPYG(diferenciaCambio)}` : formatPYG(diferenciaCambio)}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-400">
                Se generarán <strong>{groups.length} Órdenes de Pago individuales</strong> amortizando <strong>{summary.totalFacturas} facturas</strong> por un total de <strong>{formatPYG(summary.totalPyg)}</strong>.
              </p>
            </div>

            <div className="flex items-center gap-3 w-full sm:w-auto">
              <button
                type="button"
                onClick={onClose}
                className="flex-1 sm:flex-none px-4 py-2.5 rounded-xl border border-slate-700 text-slate-300 hover:bg-slate-800 transition font-bold"
              >
                Cancelar
              </button>
              <button
                type="submit"
                disabled={submitting || groups.length === 0}
                className="flex-1 sm:flex-none px-6 py-2.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white font-extrabold shadow-lg shadow-emerald-600/30 transition flex items-center justify-center gap-2 disabled:opacity-50"
              >
                {submitting ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    <span>Procesando Lote...</span>
                  </>
                ) : (
                  <>
                    <CheckCircle2 className="w-4 h-4" />
                    <span>Confirmar y Desembolsar Lote</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </form>
      )}
    </div>

      {/* MODAL SECUNDARIO: AGREGAR OTRO PROVEEDOR */}
      {showAddSupplierModal && (
        <div className="fixed inset-0 z-60 flex items-center justify-center p-4 bg-slate-950/80 backdrop-blur-sm animate-fade-in">
          <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl w-full max-w-md p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
              <h4 className="font-extrabold text-slate-900 dark:text-white text-sm">Agregar Proveedor al Lote</h4>
              <button onClick={() => setShowAddSupplierModal(false)} className="text-slate-400 hover:text-slate-600">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-2">
              <label className="text-xs font-bold text-slate-500">Seleccione Proveedor con Facturas Pendientes</label>
              <select
                value={selectedSupplierToAdd}
                onChange={e => setSelectedSupplierToAdd(e.target.value)}
                className="w-full p-2.5 text-xs bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-xl"
              >
                <option value="">Seleccionar...</option>
                {suppliers.map(s => {
                  const pendingCount = allPayableInvoices.filter(i => i.supplier_id === s.id).length
                  if (pendingCount === 0) return null
                  return (
                    <option key={s.id} value={s.id}>
                      {s.razon_social || s.nombre} ({pendingCount} facturas pendientes)
                    </option>
                  )
                })}
              </select>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddSupplierModal(false)}
                className="px-3 py-1.5 text-xs rounded-xl border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-bold"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={!selectedSupplierToAdd}
                onClick={() => handleAddSupplierGroup(selectedSupplierToAdd)}
                className="px-4 py-1.5 text-xs rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold transition disabled:opacity-50"
              >
                Agregar al Lote
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
