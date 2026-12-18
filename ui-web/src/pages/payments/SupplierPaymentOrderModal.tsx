import React, { useState, useEffect, useMemo } from "react"
import {
  X, Check, AlertTriangle, Plus, Trash2, CreditCard,
  Building2, Wallet, FileText, Calendar, CheckCircle2,
  DollarSign, ShieldAlert, ArrowRight, Loader2, ReceiptText, Sparkles,
  Search, CheckSquare, Square, RefreshCw, ChevronDown, ChevronUp, FileCheck2,
  Printer
} from "lucide-react"
import { api, SupplierPaymentOrder } from "../../api"
import { formatPYG, formatDate, getTodayAsuncion } from "../../utils/format"
import CurrencyInput from "../../components/CurrencyInput"
import { useToast } from "../../context/ToastContext"
import { useCotizaciones } from "../../hooks/useCotizaciones"
import ImprimirChequeContinentalModal from "../cheques/ImprimirChequeContinentalModal"


interface InvoiceToPay {
  id: string
  numero_factura: string
  timbrado?: string
  fecha_emision?: string
  fecha_vencimiento?: string
  total: number
  total_pyg?: number
  saldo_pendiente: number
  supplier_id: string
  supplier_nombre?: string
  purchase_order_id?: string
  purchase_order_numero?: string
  oc_numero?: string
  tipo_comprobante?: string
  notas_credito?: any[]
  total_nc_aplicadas?: number
}

interface LegalInvoiceFormItem {
  id: string
  numero_factura: string
  timbrado: string
  fecha_emision: string
  monto: number
}

interface DisbursementRow {
  forma_pago: "boveda" | "fondo_fijo" | "transferencia" | "cheque" | "nota_credito"
  monto: number
  moneda?: string
  tipo_cambio?: number
  cheque_id?: string
  monto_total_cheque?: number
  is_shared_cheque?: boolean
  is_master_cheque?: boolean
  bank_account_id?: string
  referencia_transferencia?: string
  numero_cheque?: string
  banco_cheque?: string
  fecha_cheque_emision?: string
  fecha_cheque_vencimiento?: string
  es_cheque_diferido?: boolean
  titular_cheque?: string
  petty_cash_fund_id?: string
  credit_note_id?: string
  observaciones?: string
}

interface Props {
  supplier: { id: string; razon_social: string; ruc?: string }
  initialInvoices: InvoiceToPay[]
  availableInvoices?: InvoiceToPay[]
  existingOrder?: SupplierPaymentOrder | null
  onClose: () => void
  onSuccess: (order: any) => void
}

export default function SupplierPaymentOrderModal({
  supplier,
  initialInvoices,
  availableInvoices = [],
  existingOrder = null,
  onClose,
  onSuccess,
}: Props) {
  const toast = useToast()
  const cotizacion = useCotizaciones()
  const [step, setStep] = useState<"step1_facturas" | "step2_desembolso">(
    existingOrder ? "step2_desembolso" : "step1_facturas"
  )
  const [submitting, setSubmitting] = useState(false)

  // Facturas y amortizaciones seleccionadas
  const [selectedInvoicesMap, setSelectedInvoicesMap] = useState<Record<string, {
    inv: InvoiceToPay
    monto_aplicado: number
    monto_retencion: number
  }>>({})

  // Datos de cabecera
  const [fechaEmision, setFechaEmision] = useState(getTodayAsuncion())
  const [fechaPago, setFechaPago] = useState(getTodayAsuncion())
  const [reciboProveedor, setReciboProveedor] = useState(existingOrder?.recibo_proveedor || "")
  const [observaciones, setObservaciones] = useState(existingOrder?.observaciones || "")

  // Facturas disponibles en el sistema para este proveedor
  const [supplierInvoices, setSupplierInvoices] = useState<InvoiceToPay[]>(availableInvoices || [])
  const [loadingInvoices, setLoadingInvoices] = useState(false)
  const [searchInvoice, setSearchInvoice] = useState("")

  // Notas de Crédito seleccionadas para compensar (estiradas automáticamente a Step 2)
  const [selectedCreditNoteIds, setSelectedCreditNoteIds] = useState<string[]>([])
  const [showAllocatedInvoices, setShowAllocatedInvoices] = useState(true)

  // Auxiliares de tesorería y bancos
  const [bankAccounts, setBankAccounts] = useState<any[]>([])
  const [pettyCashFunds, setPettyCashFunds] = useState<any[]>([])
  const [creditNotes, setCreditNotes] = useState<any[]>([])
  const [vaultBalance, setVaultBalance] = useState<number>(0)
  const [vaultBalanceBRL, setVaultBalanceBRL] = useState<number>(0)
  const [vaultBalanceUSD, setVaultBalanceUSD] = useState<number>(0)
  const [availableCheques, setAvailableCheques] = useState<any[]>([])
  const [loadingAux, setLoadingAux] = useState(true)

  // Desembolsos / medios de pago
  const [disbursements, setDisbursements] = useState<DisbursementRow[]>([])

  // Modal Impresión Cheque Banco Continental (Epson LX-300+ ESC/P)
  const [showPrintModal, setShowPrintModal] = useState(false)
  const [chequeAImprimir, setChequeAImprimir] = useState<any | null>(null)

  // Facturas comerciales legales de respaldo (para justificar tickets provisorios/sin factura)
  const [legalInvoices, setLegalInvoices] = useState<LegalInvoiceFormItem[]>([])

  // Ajuste por redondeo de centavos/decimales (tolerancia máx. ± ₲ 20.000)
  const [ajusteSigno, setAjusteSigno] = useState<"+" | "-">("+")
  const [ajusteMonto, setAjusteMonto] = useState<number>(0)

  const ajusteRedondeo = useMemo(() => {
    return (ajusteSigno === "+" ? 1 : -1) * (Number(ajusteMonto) || 0)
  }, [ajusteSigno, ajusteMonto])

  // Sincronizar availableInvoices cuando cambie la prop
  useEffect(() => {
    if (availableInvoices && availableInvoices.length > 0) {
      setSupplierInvoices(availableInvoices)
    }
  }, [availableInvoices])

  // Inicializar facturas
  useEffect(() => {
    if (existingOrder) {
      // Si estamos liquidando una orden existente registrada
      const map: Record<string, any> = {}
      if (existingOrder.allocations && Array.isArray(existingOrder.allocations)) {
        existingOrder.allocations.forEach((a: any) => {
        const rawAplicado = Number(a.monto_aplicado) || 0
        const saldoAnt = Number(a.saldo_anterior) || 0
        const sumNc = (a.notas_credito && Array.isArray(a.notas_credito))
          ? a.notas_credito.reduce((acc: number, nc: any) => acc + (Number(nc.monto_aplicado) || 0), 0)
          : Number(a.total_nc_aplicadas || 0)
        const mFacturaOriginal = a.monto_factura_original != null && Number(a.monto_factura_original) > 0
          ? Number(a.monto_factura_original)
          : (saldoAnt > 0 ? saldoAnt + sumNc : rawAplicado + sumNc)
        
        // Si la orden aún no está pagada y la factura tiene NCs aplicadas, el monto neto exigible
        // a liquidar nunca puede superar el saldo nominal original menos las NCs.
        const saldoExigible = Math.max(0, mFacturaOriginal - sumNc)
        const numAplicado = existingOrder.estado === "pagado"
          ? rawAplicado
          : Math.min(rawAplicado, saldoExigible)

        map[a.invoice_id] = {
          inv: {
            id: a.invoice_id,
            numero_factura: a.numero_factura || "Factura",
            timbrado: a.timbrado,
            fecha_emision: a.fecha_emision,
            fecha_vencimiento: a.fecha_vencimiento,
            total: mFacturaOriginal,
            saldo_pendiente: existingOrder.estado === "pagado" ? (saldoAnt > 0 ? saldoAnt : numAplicado) : saldoExigible,
            notas_credito: a.notas_credito || [],
            total_nc_aplicadas: sumNc,
            supplier_id: supplier.id,
            supplier_nombre: supplier.razon_social,
            tipo_comprobante: (a.numero_factura || "").startsWith("AUTO-REC-") ? "remito" : "factura",
          },
          monto_aplicado: numAplicado,
          monto_retencion: Number(a.monto_retencion) || 0,
        }
      })
      }
      if (existingOrder.diferencia_cambio) {
        const diff = Number(existingOrder.diferencia_cambio) || 0
        setAjusteSigno(diff < 0 ? "-" : "+")
        setAjusteMonto(Math.abs(diff))
      }
      if (existingOrder.disbursements && existingOrder.disbursements.length > 0) {
        setDisbursements(
          existingOrder.disbursements.map((d: any) => ({
            forma_pago: d.forma_pago,
            monto: Number(d.monto || 0),
            moneda: d.moneda || "PYG",
            tipo_cambio: Number(d.tipo_cambio || 1),
            credit_note_id: d.credit_note_id,
            bank_account_id: d.bank_account_id,
            referencia_transferencia: d.referencia_transferencia,
            cheque_id: d.cheque_id,
            numero_cheque: d.numero_cheque,
            banco_cheque: d.banco_cheque,
            fecha_cheque_emision: d.fecha_cheque_emision,
            fecha_cheque_vencimiento: d.fecha_cheque_vencimiento,
            es_cheque_diferido: d.es_cheque_diferido,
            titular_cheque: d.titular_cheque,
            petty_cash_fund_id: d.petty_cash_fund_id,
            observaciones: d.observaciones,
          }))
        )
      }
      setSelectedInvoicesMap(map)
      setStep("step2_desembolso")
    } else {
      const map: Record<string, any> = {}
      initialInvoices.forEach(inv => {
        map[inv.id] = {
          inv,
          monto_aplicado: inv.saldo_pendiente,
          monto_retencion: 0,
        }
      })
      setSelectedInvoicesMap(map)
    }
  }, [initialInvoices, existingOrder, supplier])

  // Cargar datos de tesorería, bancos, fondos fijos, notas de crédito y cheques disponibles
  useEffect(() => {
    let mounted = true
    async function loadAuxData() {
      try {
        const promises: Promise<any>[] = [
          api.financial.banks.list(),
          api.expenses.funds.list({ activo: true }),
          api.financial.creditNotes.list({ supplier_id: supplier.id }),
          api.vault.dashboard(),
          api.financial.paymentOrders.getChequesDisponibles(),
        ]

        const shouldFetchInvoices = (!availableInvoices || availableInvoices.length === 0) && !!supplier.id
        if (shouldFetchInvoices) {
          setLoadingInvoices(true)
          promises.push(api.financial.invoices.list({ supplier_id: supplier.id, estado: "pendiente,aprobada,parcial" }))
        }

        const results = await Promise.allSettled(promises)
        const banksRes = results[0]
        const fundsRes = results[1]
        const cnRes = results[2]
        const vaultRes = results[3]
        const chequesRes = results[4]
        const invsRes = shouldFetchInvoices ? results[5] : null

        if (!mounted) return
        if (banksRes.status === "fulfilled" && Array.isArray(banksRes.value)) {
          setBankAccounts(banksRes.value)
        }
        if (fundsRes.status === "fulfilled" && Array.isArray(fundsRes.value)) {
          setPettyCashFunds(fundsRes.value)
        }
        if (cnRes.status === "fulfilled" && Array.isArray(cnRes.value)) {
          const validNCs = cnRes.value.filter((n: any) => {
            const saldoDisp = Math.max(0, Number(n.saldo_disponible !== undefined && n.saldo_disponible !== null ? n.saldo_disponible : (n.monto || 0)))
            return saldoDisp > 0
          })
          setCreditNotes(validNCs)
          // Preseleccionar NCs: si existingOrder ya tenía, seleccionar esas; sino solo las libres que no pertenezcan a las facturas iniciales
          const existingNcIds = (existingOrder?.disbursements || [])
            .map((d: any) => d.credit_note_id)
            .filter(Boolean)
          if (existingNcIds.length > 0) {
            setSelectedCreditNoteIds(existingNcIds)
          } else {
            const assignedNums = new Set<string>()
            initialInvoices.forEach(inv => {
              if (inv.notas_credito && Array.isArray(inv.notas_credito)) {
                inv.notas_credito.forEach((nc: any) => {
                  if (nc.numero) assignedNums.add(String(nc.numero).trim().toLowerCase())
                })
              }
            })
            const freeValid = validNCs.filter((n: any) => {
              const numStr = String(n.numero || "").trim().toLowerCase()
              return !assignedNums.has(numStr)
            })
            setSelectedCreditNoteIds(freeValid.map((n: any) => n.id))
          }
        }
        if (vaultRes.status === "fulfilled" && vaultRes.value) {
          setVaultBalance(Number(vaultRes.value.saldo_en_boveda_pyg || 0))
          setVaultBalanceBRL(Number(vaultRes.value.saldo_en_boveda_brl || 0))
          setVaultBalanceUSD(Number(vaultRes.value.saldo_en_boveda_usd || 0))
        }
        if (chequesRes.status === "fulfilled" && Array.isArray(chequesRes.value)) {
          setAvailableCheques(chequesRes.value)
        }
        if (invsRes && invsRes.status === "fulfilled" && Array.isArray(invsRes.value)) {
          const mappedInvs: InvoiceToPay[] = invsRes.value
            .filter((inv: any) => Number(inv.saldo_pendiente ?? inv.saldo ?? inv.total ?? 0) > 0)
            .map((inv: any) => ({
              id: inv.id,
              numero_factura: inv.numero_factura || "Factura",
              timbrado: inv.timbrado,
              fecha_emision: inv.fecha_emision,
              fecha_vencimiento: inv.fecha_vencimiento,
              total: Number(inv.total || inv.total_pyg || 0),
              saldo_pendiente: Number(inv.saldo_pendiente ?? inv.saldo ?? inv.total ?? 0),
              notas_credito: inv.notas_credito || [],
              total_nc_aplicadas: inv.total_nc_aplicadas || 0,
              supplier_id: inv.supplier_id || supplier.id,
              supplier_nombre: inv.supplier_nombre || supplier.razon_social,
              purchase_order_id: inv.purchase_order_id,
              purchase_order_numero: inv.purchase_order_numero,
              oc_numero: inv.oc_numero,
              tipo_comprobante: inv.tipo_comprobante || "factura",
            }))
          setSupplierInvoices(mappedInvs)
        }
      } catch (err) {
        console.error("Error al cargar datos auxiliares de tesorería", err)
      } finally {
        if (mounted) {
          setLoadingAux(false)
          setLoadingInvoices(false)
        }
      }
    }
    loadAuxData()
    return () => { mounted = false }
  }, [supplier.id, availableInvoices, existingOrder])

  // Si se cargan supplierInvoices o availableInvoices, sincronizar total facial y notas_credito
  useEffect(() => {
    const list = (supplierInvoices && supplierInvoices.length > 0) ? supplierInvoices : availableInvoices
    if (list && list.length > 0) {
      setSelectedInvoicesMap(prev => {
        let changed = false
        const next = { ...prev }
        Object.keys(next).forEach(invId => {
          const matched = list.find((si: any) => si.id === invId)
          if (matched) {
            const currentInv = next[invId].inv
            const matchedTotal = Number(matched.total || matched.total_pyg || 0)
            const matchedNCs = matched.notas_credito || []
            const matchedTotalNC = Number(matched.total_nc_aplicadas || 0)

            const hasBetterTotal = matchedTotal > (currentInv.total || 0)
            const hasBetterNCs = (!currentInv.notas_credito || currentInv.notas_credito.length === 0) && matchedNCs.length > 0

            if (hasBetterTotal || hasBetterNCs) {
              changed = true
              next[invId] = {
                ...next[invId],
                inv: {
                  ...currentInv,
                  total: hasBetterTotal ? matchedTotal : currentInv.total,
                  notas_credito: hasBetterNCs ? matchedNCs : currentInv.notas_credito,
                  total_nc_aplicadas: hasBetterNCs ? matchedTotalNC : currentInv.total_nc_aplicadas,
                }
              }
            }
          }
        })
        return changed ? next : prev
      })
    }
  }, [supplierInvoices, availableInvoices])

  // Totales calculados de facturas o de la orden existente (RH / Nómina / Convenios)
  const summaryFacturas = useMemo(() => {
    let subtotal = 0
    let retenciones = 0
    const hasAllocations = Object.keys(selectedInvoicesMap).length > 0
    if (hasAllocations) {
      Object.values(selectedInvoicesMap).forEach(item => {
        subtotal += Number(item.monto_aplicado || 0)
        retenciones += Number(item.monto_retencion || 0)
      })
      const neto = Math.max(0, subtotal - retenciones + ajusteRedondeo)
      return { subtotal, retenciones, neto, ajusteRedondeo }
    }

    if (existingOrder) {
      const orderNeto = Number(existingOrder.monto_neto !== undefined && existingOrder.monto_neto !== null ? existingOrder.monto_neto : (existingOrder.monto_total || 0))
      const orderRetenciones = Number(existingOrder.monto_retenido || 0)
      const orderTotal = Number(existingOrder.monto_total || orderNeto)
      const neto = Math.max(0, orderNeto + ajusteRedondeo)
      return { subtotal: orderTotal, retenciones: orderRetenciones, neto, ajusteRedondeo }
    }

    return { subtotal: 0, retenciones: 0, neto: 0, ajusteRedondeo }
  }, [selectedInvoicesMap, ajusteRedondeo, existingOrder])

  const allocatedInvoicesList = useMemo(() => {
    return Object.values(selectedInvoicesMap)
  }, [selectedInvoicesMap])

  const totalNCDisbursements = useMemo(() => {
    return disbursements
      .filter(d => d.forma_pago === "nota_credito")
      .reduce((sum, d) => sum + (Number(d.monto) || 0), 0)
  }, [disbursements])

  // Detección de tickets o remitos provisorios sin factura fiscal (ej. AUTO-REC o remitos)
  const hasUnbilledTickets = useMemo(() => {
    return Object.values(selectedInvoicesMap).some(
      item => (item.inv.numero_factura || "").startsWith("AUTO-REC-") ||
              item.inv.tipo_comprobante === "remito" ||
              item.inv.tipo_comprobante === "ticket"
    )
  }, [selectedInvoicesMap])

  // Total acumulado en facturas legales ingresadas
  const totalLegalInvoices = useMemo(() => {
    return legalInvoices.reduce((sum, item) => sum + (Number(item.monto) || 0), 0)
  }, [legalInvoices])

  const addLegalInvoiceRow = () => {
    const currentSum = legalInvoices.reduce((s, i) => s + (Number(i.monto) || 0), 0)
    const remaining = Math.max(0, summaryFacturas.neto - currentSum)
    setLegalInvoices(prev => [
      ...prev,
      {
        id: Math.random().toString(36).substring(2, 9),
        numero_factura: "",
        timbrado: "",
        fecha_emision: fechaEmision,
        monto: remaining > 0 ? remaining : 0,
      }
    ])
  }

  const removeLegalInvoiceRow = (id: string) => {
    setLegalInvoices(prev => prev.filter(i => i.id !== id))
  }

  const updateLegalInvoiceRow = (id: string, patch: Partial<LegalInvoiceFormItem>) => {
    setLegalInvoices(prev => prev.map(i => i.id === id ? { ...i, ...patch } : i))
  }

  const getSanitizedLegalInvoices = () => {
    // Solo considerar activas las filas que el usuario efectivamente empezó a completar (número o timbrado)
    const active = legalInvoices.filter(i => i.numero_factura.trim() || i.timbrado.trim())
    for (const leg of active) {
      if (!leg.numero_factura.trim()) {
        toast.error("N° de Factura legal requerido", "Debe indicar el número de la factura legal de respaldo.")
        return null
      }
      if (!leg.timbrado.trim()) {
        toast.error("Timbrado legal requerido", `Debe indicar el timbrado de la factura legal ${leg.numero_factura}.`)
        return null
      }
      if (leg.monto <= 0) {
        toast.error("Monto inválido", `El monto de la factura legal ${leg.numero_factura} debe ser mayor a 0.`)
        return null
      }
    }
    return active.map(i => ({
      numero_factura: i.numero_factura.trim(),
      timbrado: i.timbrado.trim(),
      fecha_emision: i.fecha_emision || fechaEmision,
      monto: i.monto,
    }))
  }

  // Cotización sugerida para BRL (desde facturas o Configuración)
  const defaultExchangeRateBRL = useMemo(() => {
    for (const item of Object.values(selectedInvoicesMap)) {
      if ((item.inv as any).moneda === "BRL" && Number((item.inv as any).tipo_cambio) > 1) {
        return Number((item.inv as any).tipo_cambio)
      }
    }
    return cotizacion.BRL
  }, [selectedInvoicesMap, cotizacion])

  // Cotización sugerida para USD (desde facturas o Configuración)
  const defaultExchangeRateUSD = useMemo(() => {
    for (const item of Object.values(selectedInvoicesMap)) {
      if ((item.inv as any).moneda === "USD" && Number((item.inv as any).tipo_cambio) > 1) {
        return Number((item.inv as any).tipo_cambio)
      }
    }
    return cotizacion.USD
  }, [selectedInvoicesMap, cotizacion])

  // Detección de proveedor BR o facturas con Reales
  const isSupplierBR = useMemo(() => {
    const s = supplier as any
    return s.tipo_proveedor === "brasilero" || s.tipo_proveedor === "br" || s.moneda_default === "BRL" ||
      Object.values(selectedInvoicesMap).some(it => (it.inv as any).moneda === "BRL" || Number((it.inv as any).total_brl || 0) > 0)
  }, [supplier, selectedInvoicesMap])

  // Totales calculados de desembolsos (convirtiendo BRL y USD a PYG si corresponde)
  const summaryDesembolsos = useMemo(() => {
    let total = 0
    disbursements.forEach(d => {
      if (d.forma_pago === "boveda" && d.moneda === "BRL") {
        const tc = Number(d.tipo_cambio ?? 0)
        total += Math.round(Number(d.monto || 0) * tc)
      } else if (d.forma_pago === "boveda" && d.moneda === "USD") {
        const tc = Number(d.tipo_cambio ?? 0)
        total += Math.round(Number(d.monto || 0) * tc)
      } else {
        total += Number(d.monto || 0)
      }
    })
    const diferencia = summaryFacturas.neto - total
    const cuadra = Math.abs(diferencia) <= 50 && total > 0
    return { total, diferencia, cuadra }
  }, [disbursements, summaryFacturas.neto, defaultExchangeRateBRL, defaultExchangeRateUSD])

  const validateInvoiceAllocations = (): boolean => {
    if (disbursements.some(d => (d.moneda === "BRL" || d.moneda === "USD") && !(Number(d.tipo_cambio) > 1))) {
      toast.error("Falta la cotización", "Cargala en Configuración o escribila en la casilla antes de continuar.")
      return false
    }
    for (const item of Object.values(selectedInvoicesMap)) {
      const aplicado = Number(item.monto_aplicado || 0)
      const retencion = Number(item.monto_retencion || 0)
      const saldo = Number(item.inv.saldo_pendiente || 0)

      if (aplicado <= 0) {
        toast.error("Monto inválido", `El monto a amortizar de la factura ${item.inv.numero_factura} debe ser mayor a 0.`)
        return false
      }
      if (aplicado > saldo) {
        const diff = Math.round(aplicado - saldo)
        if (diff > 20000) {
          toast.error(
            "Monto excede saldo",
            `El monto a amortizar (${formatPYG(aplicado)}) supera el saldo pendiente (${formatPYG(saldo)}) de la factura ${item.inv.numero_factura}.`
          )
          return false
        }
      }
      if (retencion < 0) {
        toast.error("Retención inválida", `La retención no puede ser negativa en la factura ${item.inv.numero_factura}.`)
        return false
      }
      if (retencion > aplicado) {
        toast.error(
          "Retención inválida",
          `La retención (${formatPYG(retencion)}) no puede superar el monto amortizado (${formatPYG(aplicado)}) en la factura ${item.inv.numero_factura}.`
        )
        return false
      }
    }
    return true
  }

  // Inicializar un renglón de desembolso por defecto si pasa a step 2
  const handleGoToStep2 = () => {
    if (Object.keys(selectedInvoicesMap).length === 0 && !existingOrder) {
      toast.error("Seleccione al menos una factura", "Debe amortizar al menos una factura.")
      return
    }

    let hasAutoAdjusted = false
    let autoAdjustDiff = 0
    const newMap = { ...selectedInvoicesMap }

    for (const [id, item] of Object.entries(selectedInvoicesMap)) {
      const aplicado = Number(item.monto_aplicado || 0)
      const retencion = Number(item.monto_retencion || 0)
      const saldo = Number(item.inv.saldo_pendiente || 0)

      if (aplicado <= 0) {
        toast.error("Monto inválido", `El monto a amortizar de la factura ${item.inv.numero_factura} debe ser mayor a 0.`)
        return
      }
      if (aplicado > saldo) {
        const diff = Math.round(aplicado - saldo)
        if (diff <= 20000) {
          // Exceso dentro de la tolerancia de redondeo (centavos / decimales)
          newMap[id] = { ...item, monto_aplicado: saldo }
          hasAutoAdjusted = true
          autoAdjustDiff += diff
        } else {
          toast.error(
            "Monto excede saldo",
            `El monto a amortizar (${formatPYG(aplicado)}) supera el saldo pendiente (${formatPYG(saldo)}) de la factura ${item.inv.numero_factura}.`
          )
          return
        }
      }
      if (retencion < 0) {
        toast.error("Retención inválida", `La retención no puede ser negativa en la factura ${item.inv.numero_factura}.`)
        return
      }
      if (retencion > aplicado) {
        toast.error(
          "Retención inválida",
          `La retención (${formatPYG(retencion)}) no puede superar el monto amortizado (${formatPYG(aplicado)}) en la factura ${item.inv.numero_factura}.`
        )
        return
      }
    }

    let finalNeto = summaryFacturas.neto
    if (hasAutoAdjusted) {
      setSelectedInvoicesMap(newMap)
      const newAjuste = (ajusteSigno === "+" ? ajusteMonto : 0) + autoAdjustDiff
      setAjusteSigno("+")
      setAjusteMonto(newAjuste)
      toast.info(
        "Ajuste por Redondeo Automático",
        `Se amortizó el saldo total de la factura (${formatPYG(selectedInvoicesMap[Object.keys(selectedInvoicesMap)[0]]?.inv.saldo_pendiente || 0)}) y los ${formatPYG(autoAdjustDiff)} excedentes se asignaron a Ajuste por Redondeo (+) para completar los medios de pago.`
      )
      // Recalcular neto con los valores ajustados
      let sub = 0
      let ret = 0
      Object.values(newMap).forEach(it => {
        sub += Number(it.monto_aplicado || 0)
        ret += Number(it.monto_retencion || 0)
      })
      finalNeto = Math.max(0, sub - ret + newAjuste)
    }

    if (finalNeto <= 0) {
      toast.error("Monto inválido", "El monto neto a pagar debe ser mayor a 0.")
      return
    }

    // Armar desembolsos considerando las Notas de Crédito seleccionadas en Step 1
    const ncsToApply = creditNotes.filter(nc => selectedCreditNoteIds.includes(nc.id))
    let totalNcApplied = 0
    const ncRows: DisbursementRow[] = []
    let remNeto = finalNeto

    for (const nc of ncsToApply) {
      const saldoDisp = Math.max(0, Number(nc.saldo_disponible !== undefined && nc.saldo_disponible !== null ? nc.saldo_disponible : (nc.numero_factura_origen ? 0 : nc.monto || 0)))
      if (saldoDisp <= 0) continue
      const montoAAplicar = remNeto > 0 ? Math.min(saldoDisp, remNeto) : saldoDisp
      ncRows.push({
        forma_pago: "nota_credito",
        moneda: "PYG",
        monto: montoAAplicar,
        credit_note_id: nc.id,
        observaciones: `Compensación NC ${nc.numero}`,
      })
      totalNcApplied += montoAAplicar
      if (remNeto > 0) {
        remNeto = Math.max(0, remNeto - montoAAplicar)
      }
    }

    // Filtrar los medios de pago actuales que NO son NC
    const nonNcDisbursements = disbursements.filter(d => d.forma_pago !== "nota_credito")

    if (remNeto > 0) {
      if (nonNcDisbursements.length > 0) {
        // Ajustar el primer medio de pago existente para que la suma cuadre exactamente con el saldo remanente
        const currentSumNonNc = nonNcDisbursements.reduce((acc, d) => acc + (d.moneda === "BRL" ? Number(d.monto || 0) * Number(d.tipo_cambio || 1) : Number(d.monto || 0)), 0)
        if (nonNcDisbursements.length === 1 || Math.abs(currentSumNonNc - remNeto) > 0) {
          const first = nonNcDisbursements[0]
          let adjustedMonto = remNeto
          if (first.moneda === "BRL") {
            const tc = Number(first.tipo_cambio || defaultExchangeRateBRL || 1)
            adjustedMonto = Math.round((remNeto / tc) * 100) / 100
          }
          const updatedFirst = { ...first, monto: adjustedMonto }
          setDisbursements([...ncRows, updatedFirst, ...nonNcDisbursements.slice(1)])
        } else {
          setDisbursements([...ncRows, ...nonNcDisbursements])
        }
      } else {
        // Crear el medio de pago estándar por el saldo remanente
        if (isSupplierBR) {
          const tc = defaultExchangeRateBRL
          const montoReales = Math.round((remNeto / tc) * 100) / 100
          setDisbursements([
            ...ncRows,
            {
              forma_pago: "boveda",
              moneda: "BRL",
              monto: montoReales,
              tipo_cambio: tc,
              titular_cheque: supplier.razon_social,
              fecha_cheque_emision: fechaPago,
              fecha_cheque_vencimiento: fechaPago,
              es_cheque_diferido: false,
            }
          ])
        } else {
          const defaultBank = bankAccounts[0]?.id
          setDisbursements([
            ...ncRows,
            {
              forma_pago: defaultBank ? "transferencia" : "boveda",
              moneda: "PYG",
              monto: remNeto,
              bank_account_id: defaultBank || undefined,
              titular_cheque: supplier.razon_social,
              fecha_cheque_emision: fechaPago,
              fecha_cheque_vencimiento: fechaPago,
              es_cheque_diferido: false,
            }
          ])
        }
      }
    } else {
      // Las NCs seleccionadas cubren todo el monto
      setDisbursements(ncRows)
    }

    setStep("step2_desembolso")
  }

  // Agregar renglón de desembolso
  const addDisbursementRow = () => {
    const restante = Math.max(0, summaryDesembolsos.diferencia)
    setDisbursements(prev => [
      ...prev,
      {
        forma_pago: "transferencia",
        monto: restante,
        bank_account_id: bankAccounts[0]?.id || undefined,
        titular_cheque: supplier.razon_social,
        fecha_cheque_emision: fechaPago,
        fecha_cheque_vencimiento: fechaPago,
        es_cheque_diferido: false,
      }
    ])
  }

  const removeDisbursementRow = (index: number) => {
    setDisbursements(prev => prev.filter((_, i) => i !== index))
  }

  const updateDisbursementRow = (index: number, patch: Partial<DisbursementRow>) => {
    setDisbursements(prev => prev.map((d, i) => i === index ? { ...d, ...patch } : d))
  }

  // Aplicar Nota de Crédito individual a los desembolsos
  const applyCreditNote = (nc: any) => {
    if (disbursements.some(d => d.credit_note_id === nc.id)) {
      toast.info("Ya incluida", `La NC N° ${nc.numero} ya está agregada como desembolso.`)
      return
    }
    const saldoDisp = Number(nc.saldo_disponible ?? nc.monto ?? 0)
    const restante = Math.max(0, summaryDesembolsos.diferencia)
    const montoAAplicar = restante > 0 ? Math.min(saldoDisp, restante) : saldoDisp
    setDisbursements(prev => [
      ...prev,
      {
        forma_pago: "nota_credito",
        moneda: "PYG",
        monto: montoAAplicar,
        credit_note_id: nc.id,
        observaciones: `Compensación NC ${nc.numero}`,
      }
    ])
    toast.success("Nota de Crédito agregada", `NC ${nc.numero} agregada por ${formatPYG(montoAAplicar)}.`)
  }

  // Aplicar todas las Notas de Crédito disponibles de una sola vez
  const applyAllCreditNotes = () => {
    const yaAgregadas = new Set(disbursements.map(d => d.credit_note_id).filter(Boolean))
    const disponibles = creditNotes.filter(nc => !yaAgregadas.has(nc.id))
    if (disponibles.length === 0) {
      toast.info("Sin NCs pendientes", "Todas las Notas de Crédito disponibles ya están agregadas.")
      return
    }
    const nuevas: DisbursementRow[] = []
    let restanteActual = Math.max(0, summaryDesembolsos.diferencia)

    for (const nc of disponibles) {
      const saldoDisp = Number(nc.saldo_disponible ?? nc.monto ?? 0)
      if (saldoDisp <= 0) continue
      const montoAAplicar = restanteActual > 0 ? Math.min(saldoDisp, restanteActual) : saldoDisp
      nuevas.push({
        forma_pago: "nota_credito",
        moneda: "PYG",
        monto: montoAAplicar,
        credit_note_id: nc.id,
        observaciones: `Compensación NC ${nc.numero}`,
      })
      if (restanteActual > 0) {
        restanteActual = Math.max(0, restanteActual - montoAAplicar)
      }
    }

    if (nuevas.length > 0) {
      setDisbursements(prev => [...prev, ...nuevas])
      toast.success("Notas de Crédito aplicadas", `Se aplicaron ${nuevas.length} Nota(s) de Crédito para compensación.`)
    }
  }

  // Guardar Paso 1: Sólo Registrar Orden de Pago (sin mover fondos)
  const handleSaveOnlyRegister = async () => {
    if (Object.keys(selectedInvoicesMap).length === 0) {
      toast.error("Seleccione al menos una factura", "")
      return
    }

    if (!validateInvoiceAllocations()) {
      return
    }

    const validLegalInvoices = getSanitizedLegalInvoices()
    if (validLegalInvoices === null) {
      return
    }

    setSubmitting(true)
    try {
      const allocations = Object.values(selectedInvoicesMap).map(item => ({
        invoice_id: item.inv.id,
        monto_aplicado: item.monto_aplicado,
        monto_retencion: item.monto_retencion,
      }))

      const res = await api.financial.paymentOrders.create({
        supplier_id: supplier.id,
        fecha_emision: fechaEmision,
        recibo_proveedor: reciboProveedor || undefined,
        observaciones: observaciones || undefined,
        allocations,
        legal_invoices: validLegalInvoices.length > 0 ? validLegalInvoices : undefined,
        diferencia_redondeo: ajusteRedondeo || 0,
      })

      toast.success("Orden de Pago Registrada", `Se creó la orden ${res.numero_orden} en estado 'registrado'. Lista para su posterior asignación de medios de pago.`)
      onSuccess(res)
    } catch (err: any) {
      toast.error("Error al registrar orden", err.message || String(err))
    } finally {
      setSubmitting(false)
    }
  }

  // Guardar Paso 2: Liquidar y desembolsar fondos
  const handleDisburseAndPay = async (e: React.FormEvent) => {
    e.preventDefault()

    if (!summaryDesembolsos.cuadra) {
      toast.error(
        "Diferencia en medios de pago",
        `El total asignado (${formatPYG(summaryDesembolsos.total)}) no coincide con el total neto (${formatPYG(summaryFacturas.neto)}). Diferencia: ${formatPYG(summaryDesembolsos.diferencia)}`
      )
      return
    }

    const validLegalInvoices = getSanitizedLegalInvoices()
    if (validLegalInvoices === null) {
      return
    }

    for (const d of disbursements) {
      if (d.forma_pago === "boveda") {
        if (d.moneda === "BRL") {
          const tc = Number(d.tipo_cambio || 0)
          if (tc < 500 || tc > 3000) {
            toast.error(
              "Cotización R$ Fuera de Rango",
              `La cotización ingresada (${formatPYG(tc)}) está fuera del rango permitido para Reales (500 a 3.000 ₲). Verifique para evitar errores de tipeo.`
            )
            return
          }
        }
        if (d.moneda === "USD") {
          const tc = Number(d.tipo_cambio || 0)
          if (tc < 4000 || tc > 12000) {
            toast.error(
              "Cotización US$ Fuera de Rango",
              `La cotización ingresada (${formatPYG(tc)}) está fuera del rango permitido para Dólares (4.000 a 12.000 ₲). Verifique para evitar errores de tipeo.`
            )
            return
          }
        }
        if (d.moneda === "USD" && Number(d.monto || 0) > vaultBalanceUSD) {
          toast.error("Saldo insuficiente en Bóveda (US$)", `Disponible: US$ ${vaultBalanceUSD.toLocaleString("es-PY", { minimumFractionDigits: 2 })} | Solicitado: US$ ${Number(d.monto || 0).toLocaleString("es-PY", { minimumFractionDigits: 2 })}`)
          return
        }
        if (d.moneda === "BRL" && Number(d.monto || 0) > vaultBalanceBRL) {
          toast.error("Saldo insuficiente en Bóveda (R$)", `Disponible: R$ ${vaultBalanceBRL.toLocaleString("pt-BR", { minimumFractionDigits: 2 })} | Solicitado: R$ ${Number(d.monto || 0).toLocaleString("pt-BR", { minimumFractionDigits: 2 })}`)
          return
        }
        if ((!d.moneda || d.moneda === "PYG") && Number(d.monto || 0) > vaultBalance) {
          toast.error("Saldo insuficiente en Bóveda (₲)", `Disponible: ${formatPYG(vaultBalance)} | Solicitado: ${formatPYG(Number(d.monto || 0))}`)
          return
        }
      }
    }

    setSubmitting(true)
    try {
      const sanitizedDisbursements = disbursements.map(d => ({
        forma_pago: d.forma_pago,
        monto: d.monto,
        moneda: d.moneda || "PYG",
        tipo_cambio: d.tipo_cambio || 1,
        bank_account_id: d.bank_account_id || undefined,
        referencia_transferencia: d.referencia_transferencia || undefined,
        cheque_id: d.is_shared_cheque ? d.cheque_id : undefined,
        monto_total_cheque: d.is_master_cheque ? d.monto_total_cheque : undefined,
        numero_cheque: d.numero_cheque || undefined,
        banco_cheque: d.banco_cheque || undefined,
        fecha_cheque_emision: d.fecha_cheque_emision || undefined,
        fecha_cheque_vencimiento: d.fecha_cheque_vencimiento || undefined,
        es_cheque_diferido: d.es_cheque_diferido,
        titular_cheque: d.titular_cheque || undefined,
        petty_cash_fund_id: d.petty_cash_fund_id || undefined,
        credit_note_id: d.credit_note_id || undefined,
        observaciones: d.observaciones || undefined,
      }))

      if (existingOrder) {
        // Liquidar orden existente (incluyendo posibles ajustes de facturas seleccionadas en Paso 1)
        const allocations = Object.values(selectedInvoicesMap).map(item => ({
          invoice_id: item.inv.id,
          monto_aplicado: item.monto_aplicado,
          monto_retencion: item.monto_retencion,
        }))

        const res = await api.financial.paymentOrders.disburse(existingOrder.id, {
          fecha_pago: fechaPago,
          recibo_proveedor: reciboProveedor || undefined,
          observaciones: observaciones || undefined,
          allocations: allocations.length > 0 ? allocations : undefined,
          disbursements: sanitizedDisbursements,
          legal_invoices: validLegalInvoices && validLegalInvoices.length > 0 ? validLegalInvoices : undefined,
          diferencia_redondeo: ajusteRedondeo || 0,
        })
        toast.success("Orden de Pago Liquidada", `Se desembolsó exitosamente la orden ${res.numero_orden}. Fondos y saldos actualizados.`)
        onSuccess(res)
      } else {
        // Crear y liquidar de inmediato
        if (!validateInvoiceAllocations()) {
          return
        }

        const allocations = Object.values(selectedInvoicesMap).map(item => ({
          invoice_id: item.inv.id,
          monto_aplicado: item.monto_aplicado,
          monto_retencion: item.monto_retencion,
        }))

        const res = await api.financial.paymentOrders.create({
          supplier_id: supplier.id,
          fecha_emision: fechaEmision,
          recibo_proveedor: reciboProveedor || undefined,
          observaciones: observaciones || undefined,
          allocations,
          disbursements: sanitizedDisbursements,
          legal_invoices: validLegalInvoices.length > 0 ? validLegalInvoices : undefined,
          diferencia_redondeo: ajusteRedondeo || 0,
        })
        toast.success("Pago Liquidado con Éxito", `Se emitió y liquidó la orden ${res.numero_orden} por ${formatPYG(summaryFacturas.neto)}.`)
        onSuccess(res)
      }
    } catch (err: any) {
      toast.error("Error al liquidar pago", err.message || String(err))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-3 sm:p-5 overflow-y-auto">
      <div className="bg-white dark:bg-slate-900 rounded-3xl shadow-2xl w-full max-w-4xl border border-slate-200 dark:border-slate-800 overflow-hidden flex flex-col max-h-[92vh] animate-in fade-in zoom-in-95 duration-150">
        
        {/* CABECERA */}
        <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-rose-500 to-orange-500 flex items-center justify-center shadow-md shadow-rose-500/20 text-white font-extrabold">
              <CreditCard className="w-6 h-6" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20 uppercase tracking-wider">
                  {existingOrder ? `Liquidación ${existingOrder.numero_orden}` : "Nueva Orden de Pago (AP)"}
                </span>
                <span className="text-xs font-mono text-slate-400">RUC: {supplier.ruc || "N/A"}</span>
              </div>
              <h2 className="text-base sm:text-lg font-black text-slate-900 dark:text-white tracking-tight">
                {supplier.razon_social}
              </h2>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-600 dark:hover:text-white hover:bg-slate-200 dark:hover:bg-slate-800 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* STEPPER BAR */}
        <div className="px-5 py-2.5 bg-slate-100 dark:bg-slate-850/80 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs">
          <div className="flex items-center gap-4">
            <button
              onClick={() => setStep("step1_facturas")}
              className={`flex items-center gap-1.5 font-bold transition cursor-pointer ${
                step === "step1_facturas"
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
              }`}
            >
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-black ${
                step === "step1_facturas" ? "bg-rose-600 text-white" : "bg-slate-300 dark:bg-slate-700 text-slate-700 dark:text-slate-300"
              }`}>1</span>
              <span>Facturas a Amortizar ({Object.keys(selectedInvoicesMap).length})</span>
            </button>

            <span className="text-slate-300 dark:text-slate-700 font-bold">→</span>

            <button
              onClick={handleGoToStep2}
              className={`flex items-center gap-1.5 font-bold transition ${
                step === "step2_desembolso"
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
              }`}
            >
              <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-black ${
                step === "step2_desembolso" ? "bg-rose-600 text-white" : "bg-slate-300 dark:bg-slate-700 text-slate-700 dark:text-slate-300"
              }`}>2</span>
              <span>Asignación de Medios de Pago</span>
            </button>
          </div>

          <div className="text-right">
            <span className="text-[11px] text-slate-500 font-medium">Neto a Liquidar: </span>
            <span className="font-mono font-black text-sm text-rose-600 dark:text-rose-400">
              {formatPYG(summaryFacturas.neto)}
            </span>
          </div>
        </div>

        {/* CONTENIDO SCROLLABLE */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-5 space-y-5">
          
          {/* PASO 1: SELECCIÓN Y AMORTIZACIÓN DE FACTURAS */}
          {step === "step1_facturas" && (
            <div className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                    Facturas Comerciales a Amortizar
                  </h3>
                  <p className="text-xs text-slate-400">
                    Podés realizar amortizaciones parciales o totales ajustando el monto por cada factura.
                  </p>
                </div>
                <div className="text-xs font-mono font-bold text-slate-500 bg-slate-100 dark:bg-slate-800 px-3 py-1.5 rounded-xl border border-slate-200 dark:border-slate-700">
                  {Object.keys(selectedInvoicesMap).length} seleccionadas
                </div>
              </div>

              {/* TABLA FACTURAS AMORTIZADAS */}
              <div className="rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden">
                <table className="w-full text-xs text-left">
                  <thead className="bg-slate-50 dark:bg-slate-850 text-slate-500 uppercase text-[10px] font-extrabold border-b border-slate-200 dark:border-slate-800">
                    <tr>
                      <th className="p-3">Factura N°</th>
                      <th className="p-3">Timbrado / Vto</th>
                      <th className="p-3 text-right">Monto Factura</th>
                      <th className="p-3 text-right">Saldo Pagable</th>
                      <th className="p-3 text-right w-36">Monto a Pagar</th>
                      <th className="p-3 text-right w-28">Retención</th>
                      <th className="p-3 text-right">Saldo Restante</th>
                      <th className="p-3 text-center w-12">Acción</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {Object.values(selectedInvoicesMap).map(({ inv, monto_aplicado, monto_retencion }) => {
                      const numAplicado = Number(monto_aplicado || 0)
                      const numRetencion = Number(monto_retencion || 0)
                      const saldo = Number(inv.saldo_pendiente || 0)
                      const totalFac = Number(inv.total || saldo)
                      const deduccionNC = Math.max(0, totalFac - saldo)
                      const restante = Math.max(0, saldo - numAplicado)
                      const isExceeded = numAplicado > saldo
                      const isRetencionExceeded = numRetencion > numAplicado

                      return (
                        <tr key={inv.id} className="hover:bg-slate-50/50 dark:hover:bg-slate-800/40">
                          <td className="p-3 font-mono font-bold text-slate-900 dark:text-white">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span>{inv.numero_factura}</span>
                              <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded border ${
                                inv.tipo_comprobante === "gasto" || inv.tipo_comprobante === "insumo_gasto"
                                  ? "bg-amber-100 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 border-amber-300 dark:border-amber-800"
                                  : "bg-blue-100 dark:bg-blue-950/60 text-blue-800 dark:text-blue-300 border-blue-300 dark:border-blue-800"
                              }`}>
                                {inv.tipo_comprobante === "gasto" || inv.tipo_comprobante === "insumo_gasto" ? "INSUMO/GASTO" : "MERCADERÍA"}
                              </span>
                            </div>
                          </td>
                          <td className="p-3 text-slate-500">
                            <p>{inv.timbrado || "S/T"}</p>
                            <p className="text-[10px] text-slate-400">Vto: {formatDate(inv.fecha_vencimiento)}</p>
                          </td>
                          <td className="p-3 text-right font-mono text-slate-600 dark:text-slate-400">
                            <span className="block font-bold text-slate-800 dark:text-slate-200">{formatPYG(totalFac)}</span>
                            {inv.notas_credito && inv.notas_credito.length > 0 ? (
                              <div className="space-y-0.5 mt-0.5">
                                {inv.notas_credito.map((nc: any, idx: number) => (
                                  <span key={idx} className="block text-[9px] font-bold text-amber-600 dark:text-amber-400">
                                    NC {nc.numero}: -{formatPYG(nc.monto_aplicado)}
                                  </span>
                                ))}
                              </div>
                            ) : deduccionNC > 0 ? (
                              <span className="text-[10px] font-bold text-amber-600 dark:text-amber-400 block" title="Deducción de NCs vinculadas">
                                -{formatPYG(deduccionNC)} (NC)
                              </span>
                            ) : null}
                          </td>
                          <td className="p-3 text-right font-mono font-bold text-emerald-700 dark:text-emerald-400">
                            {formatPYG(saldo)}
                          </td>
                          <td className="p-2 text-right">
                            <CurrencyInput
                              currency="PYG"
                              value={monto_aplicado}
                              onChangeValue={(val) => {
                                setSelectedInvoicesMap(prev => ({
                                  ...prev,
                                  [inv.id]: { ...prev[inv.id], monto_aplicado: val }
                                }))
                              }}
                              className={`w-full text-right p-1.5 font-mono font-bold text-xs bg-white dark:bg-slate-900 border rounded-lg focus:ring-1 ${
                                isExceeded
                                  ? "border-rose-500 text-rose-600 focus:ring-rose-500"
                                  : "border-slate-300 dark:border-slate-700 focus:ring-rose-500"
                              }`}
                            />
                            {isExceeded && (
                              <div className="flex flex-col items-end gap-0.5 mt-0.5">
                                <span className="text-[9px] font-bold text-rose-500 block text-right">
                                  Supera saldo por {formatPYG(numAplicado - saldo)}
                                </span>
                                {numAplicado - saldo <= 20000 && (
                                  <button
                                    type="button"
                                    onClick={() => {
                                      const diff = Math.round(numAplicado - saldo)
                                      setSelectedInvoicesMap(prev => ({
                                        ...prev,
                                        [inv.id]: { ...prev[inv.id], monto_aplicado: saldo }
                                      }))
                                      setAjusteSigno("+")
                                      setAjusteMonto(prev => (ajusteSigno === "+" ? prev : 0) + diff)
                                      toast.info(
                                        "Ajuste aplicado",
                                        `Se fijó la amortización en ${formatPYG(saldo)} y se asignaron ${formatPYG(diff)} como Ajuste por Redondeo (+).`
                                      )
                                    }}
                                    className="text-[9px] text-blue-600 dark:text-blue-400 font-bold underline hover:text-blue-800 cursor-pointer"
                                  >
                                    Pasar exceso ({formatPYG(numAplicado - saldo)}) a Redondeo
                                  </button>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="p-2 text-right">
                            <CurrencyInput
                              currency="PYG"
                              value={monto_retencion}
                              onChangeValue={(val) => {
                                setSelectedInvoicesMap(prev => ({
                                  ...prev,
                                  [inv.id]: { ...prev[inv.id], monto_retencion: val }
                                }))
                              }}
                              className={`w-full text-right p-1.5 font-mono text-xs bg-white dark:bg-slate-900 border rounded-lg ${
                                isRetencionExceeded
                                  ? "border-rose-500 text-rose-600"
                                  : "border-slate-300 dark:border-slate-700"
                              }`}
                            />
                            {isRetencionExceeded && (
                              <span className="text-[9px] font-bold text-rose-500 block text-right mt-0.5">
                                Supera amort.
                              </span>
                            )}
                          </td>
                          <td className={`p-3 text-right font-mono font-bold ${
                            isExceeded ? "text-rose-500" : "text-slate-500"
                          }`}>
                            {formatPYG(restante)}
                          </td>
                          <td className="p-3 text-center">
                            <button
                              onClick={() => {
                                setSelectedInvoicesMap(prev => {
                                  const c = { ...prev }
                                  delete c[inv.id]
                                  return c
                                })
                              }}
                              className="p-1 rounded-lg hover:bg-red-50 text-slate-400 hover:text-red-500 transition"
                              title="Remover factura de esta orden"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>

              {/* PANEL DE TOTALES Y AJUSTE POR REDONDEO */}
              <div className="bg-slate-50 dark:bg-slate-850 p-4 rounded-2xl border border-slate-200 dark:border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-4">
                <div className="flex-1 space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
                      Ajuste por Redondeo / Decimales (Centavos)
                    </span>
                    <span className="text-[10px] bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 px-2 py-0.5 rounded-full font-mono font-semibold">
                      {ajusteSigno === "-" ? "A favor (Sin límite)" : "Máx +₲ 20.000"}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500">
                    Ajuste contable para compensar diferencias a favor o centavos de factura física impresa.
                  </p>
                  <div className="flex items-center gap-2 pt-1 max-w-sm">
                    <select
                      value={ajusteSigno}
                      onChange={e => setAjusteSigno(e.target.value as "+" | "-")}
                      className="text-xs font-bold bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl px-2.5 py-1.5 text-slate-700 dark:text-slate-300"
                    >
                      <option value="+">+ Ajuste a Pagar (+)</option>
                      <option value="-">- Descuento a Favor (-)</option>
                    </select>
                    <div className="flex-1">
                      <CurrencyInput
                        value={ajusteMonto}
                        onChangeValue={val => setAjusteMonto(ajusteSigno === "-" ? Math.max(0, val) : Math.min(20000, Math.max(0, val)))}
                        placeholder="0"
                        className="w-full text-xs p-1.5 font-mono text-right bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                      />
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-3 text-right bg-white dark:bg-slate-900/80 p-3.5 rounded-xl border border-slate-200/80 dark:border-slate-800 shrink-0">
                  <div>
                    <span className="text-[10px] uppercase font-bold text-slate-400 block">Amortizaciones</span>
                    <span className="text-xs font-mono font-bold text-slate-700 dark:text-slate-300">
                      {formatPYG(summaryFacturas.subtotal)}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase font-bold text-amber-500 block">Retenciones</span>
                    <span className="text-xs font-mono font-bold text-amber-600 dark:text-amber-400">
                      {summaryFacturas.retenciones > 0 ? `-${formatPYG(summaryFacturas.retenciones)}` : "₲ 0"}
                    </span>
                  </div>
                  <div>
                    <span className="text-[10px] uppercase font-bold text-rose-500 block">Neto a Desembolsar</span>
                    <span className="text-sm font-mono font-black text-rose-600 dark:text-rose-400">
                      {formatPYG(summaryFacturas.neto)}
                    </span>
                  </div>
                </div>
              </div>

              {/* NOTAS DE CRÉDITO A FAVOR DEL PROVEEDOR (SELECCIÓN PARA COMPENSACIÓN) */}
              {creditNotes.length > 0 && (
                <div className="p-4 rounded-2xl border border-purple-200 dark:border-purple-900/60 bg-gradient-to-br from-purple-50/80 via-white to-purple-50/40 dark:from-purple-950/30 dark:via-slate-900 dark:to-purple-950/20 space-y-3 shadow-sm">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-xl bg-purple-500/10 text-purple-600 dark:text-purple-400 flex items-center justify-center shrink-0">
                        <ReceiptText className="w-4 h-4" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <h4 className="text-xs font-black text-slate-800 dark:text-slate-100 uppercase tracking-wider">
                            Notas de Crédito a Favor del Proveedor ({creditNotes.length})
                          </h4>
                          <span className="text-[10px] bg-purple-100 dark:bg-purple-900/60 text-purple-700 dark:text-purple-300 px-2 py-0.5 rounded-full font-mono font-bold">
                            Total Disp: {formatPYG(creditNotes.reduce((acc: number, n: any) => acc + Number(n.saldo_disponible ?? n.monto ?? 0), 0))}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          Seleccioná las Notas de Crédito que querés estirar automáticamente a medios de pago para compensar la deuda.
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2 self-start sm:self-auto">
                      <button
                        type="button"
                        onClick={() => setSelectedCreditNoteIds(creditNotes.map((n: any) => n.id))}
                        className="px-2.5 py-1 rounded-lg bg-purple-100 dark:bg-purple-900/40 text-purple-700 dark:text-purple-300 hover:bg-purple-200 text-xs font-bold transition cursor-pointer"
                      >
                        Marcar Todas
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedCreditNoteIds([])}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 hover:bg-slate-200 text-xs font-bold transition cursor-pointer"
                      >
                        Desmarcar
                      </button>
                    </div>
                  </div>

                  {/* LISTA DE NOTAS DE CRÉDITO */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 pt-1 max-h-48 overflow-y-auto">
                    {creditNotes.map((nc: any) => {
                      const isSelected = selectedCreditNoteIds.includes(nc.id)
                      const saldoDisp = Number(nc.saldo_disponible ?? nc.monto ?? 0)
                      return (
                        <div
                          key={nc.id}
                          onClick={() => {
                            setSelectedCreditNoteIds(prev =>
                              prev.includes(nc.id)
                                ? prev.filter(id => id !== nc.id)
                                : [...prev, nc.id]
                            )
                          }}
                          className={`p-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 cursor-pointer transition select-none ${
                            isSelected
                              ? "bg-purple-50 dark:bg-purple-950/40 border-purple-400 dark:border-purple-600 shadow-sm shadow-purple-500/10"
                              : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-slate-300 opacity-70"
                          }`}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <input
                              type="checkbox"
                              checked={isSelected}
                              onChange={() => {}} // controlado por onClick del contenedor
                              className="rounded border-purple-400 text-purple-600 focus:ring-purple-500 w-4 h-4 cursor-pointer"
                            />
                            <div className="min-w-0">
                              <span className="font-bold text-slate-800 dark:text-slate-200 block truncate">
                                NC {nc.numero}
                              </span>
                              <span className="text-[10px] font-mono text-purple-600 dark:text-purple-400 font-bold block">
                                Disp: {formatPYG(saldoDisp)}
                              </span>
                            </div>
                          </div>
                          {isSelected && (
                            <span className="text-[9px] font-extrabold px-1.5 py-0.5 rounded bg-purple-500 text-white shrink-0">
                              Compensa
                            </span>
                          )}
                        </div>
                      )
                    })}
                  </div>

                  {selectedCreditNoteIds.length > 0 && (
                    <div className="bg-purple-100/70 dark:bg-purple-900/30 text-purple-800 dark:text-purple-300 px-3 py-1.5 rounded-xl text-xs flex items-center justify-between font-bold">
                      <span className="flex items-center gap-1.5">
                        <Sparkles className="w-3.5 h-3.5 text-purple-600 dark:text-purple-400" />
                        {selectedCreditNoteIds.length} Nota(s) de Crédito seleccionada(s) para compensar
                      </span>
                      <span className="font-mono">
                        {formatPYG(creditNotes.filter(n => selectedCreditNoteIds.includes(n.id)).reduce((acc, n) => acc + Number(n.saldo_disponible ?? n.monto ?? 0), 0))}
                      </span>
                    </div>
                  )}
                </div>
              )}

              {/* FACTURAS PENDIENTES DISPONIBLES DEL PROVEEDOR */}
              <div className="p-4 rounded-2xl bg-slate-50 dark:bg-slate-850/60 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <h4 className="text-xs font-black text-slate-800 dark:text-slate-100 uppercase tracking-wider">
                      Facturas Pendientes Disponibles del Proveedor ({supplierInvoices.filter(i => !selectedInvoicesMap[i.id]).length})
                    </h4>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      Podés incluir facturas comerciales pendientes o buscar por número de factura o timbrado.
                    </p>
                  </div>

                  {/* Buscador de facturas */}
                  <div className="flex items-center gap-2">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
                      <input
                        type="text"
                        value={searchInvoice}
                        onChange={e => setSearchInvoice(e.target.value)}
                        placeholder="Buscar factura o timbrado..."
                        className="pl-8 pr-3 py-1.5 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl focus:ring-1 focus:ring-rose-500 w-48 sm:w-60 font-mono"
                      />
                      {searchInvoice && (
                        <button
                          type="button"
                          onClick={() => setSearchInvoice("")}
                          className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 text-xs"
                        >
                          ✕
                        </button>
                      )}
                    </div>

                    {supplierInvoices.filter(i => !selectedInvoicesMap[i.id] && (!searchInvoice || (i.numero_factura || "").toLowerCase().includes(searchInvoice.toLowerCase()) || (i.timbrado || "").includes(searchInvoice))).length > 1 && (
                      <button
                        type="button"
                        onClick={() => {
                          const toAdd = supplierInvoices.filter(i => !selectedInvoicesMap[i.id] && (!searchInvoice || (i.numero_factura || "").toLowerCase().includes(searchInvoice.toLowerCase()) || (i.timbrado || "").includes(searchInvoice)))
                          setSelectedInvoicesMap(prev => {
                            const next = { ...prev }
                            toAdd.forEach(inv => {
                              const sPend = Number(inv.saldo_pendiente ?? inv.total ?? 0)
                              const totalFac = Number(inv.total ?? sPend)
                              const sumNC = (inv.notas_credito && Array.isArray(inv.notas_credito))
                                ? inv.notas_credito.reduce((acc: number, nc: any) => acc + Number(nc.monto_aplicado || 0), 0)
                                : Number(inv.total_nc_aplicadas || 0)
                              const netoPendiente = (sPend >= totalFac && sumNC > 0)
                                ? Math.max(0, sPend - sumNC)
                                : sPend
                              next[inv.id] = {
                                inv,
                                monto_aplicado: netoPendiente,
                                monto_retencion: 0,
                              }
                            })
                            return next
                          })
                        }}
                        className="px-2.5 py-1.5 bg-rose-50 hover:bg-rose-100 dark:bg-rose-950/40 text-rose-700 dark:text-rose-300 rounded-xl text-xs font-bold transition whitespace-nowrap cursor-pointer border border-rose-200 dark:border-rose-900"
                      >
                        + Agregar Todas
                      </button>
                    )}
                  </div>
                </div>

                {loadingInvoices ? (
                  <div className="py-6 text-center text-slate-400 flex items-center justify-center gap-2 text-xs">
                    <Loader2 className="w-4 h-4 animate-spin text-rose-500" />
                    <span>Cargando facturas pendientes...</span>
                  </div>
                ) : (
                  <div className="flex gap-2 flex-wrap max-h-52 overflow-y-auto p-1">
                    {supplierInvoices
                      .filter(i => !selectedInvoicesMap[i.id] && (!searchInvoice || (i.numero_factura || "").toLowerCase().includes(searchInvoice.toLowerCase()) || (i.timbrado || "").includes(searchInvoice)))
                      .map(inv => {
                        const isGasto = inv.tipo_comprobante === "gasto" || inv.tipo_comprobante === "insumo_gasto"
                        const sPend = Number(inv.saldo_pendiente ?? inv.total ?? 0)
                        const totalFac = Number(inv.total ?? sPend)
                        const sumNC = (inv.notas_credito && Array.isArray(inv.notas_credito))
                          ? inv.notas_credito.reduce((acc: number, nc: any) => acc + Number(nc.monto_aplicado || 0), 0)
                          : Number(inv.total_nc_aplicadas || 0)
                        const netoPendiente = (sPend >= totalFac && sumNC > 0)
                          ? Math.max(0, sPend - sumNC)
                          : sPend
                        return (
                          <button
                            key={inv.id}
                            type="button"
                            onClick={() => {
                              setSelectedInvoicesMap(prev => ({
                                ...prev,
                                [inv.id]: {
                                  inv,
                                  monto_aplicado: netoPendiente,
                                  monto_retencion: 0,
                                }
                              }))
                            }}
                            className={`px-3 py-2 rounded-xl border text-xs font-mono flex items-center gap-2 transition cursor-pointer ${
                              isGasto
                                ? "bg-amber-50 dark:bg-amber-950/30 border-amber-300 dark:border-amber-800 text-amber-900 dark:text-amber-200 hover:border-amber-500 shadow-sm"
                                : "bg-white dark:bg-slate-800 border-slate-300 dark:border-slate-700 text-slate-800 dark:text-slate-200 hover:border-rose-500 shadow-sm"
                            }`}
                            title={`Agregar comprobante a esta Orden`}
                          >
                            <Plus className="w-3.5 h-3.5 text-rose-500" />
                            <span className="font-bold">{inv.numero_factura}</span>
                            {(inv.purchase_order_numero || inv.oc_numero) && (
                              <span className="text-[9px] font-black bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300 px-1 rounded">
                                OC: {(inv.purchase_order_numero || inv.oc_numero)?.replace(/^OC-/, "")}
                              </span>
                            )}
                            <span className="text-[11px] text-slate-500 dark:text-slate-400 font-semibold">({formatPYG(inv.saldo_pendiente)})</span>
                            <span className={`text-[8px] font-extrabold px-1.5 py-0.5 rounded ${
                              isGasto
                                ? "bg-amber-200 dark:bg-amber-900 text-amber-800 dark:text-amber-200"
                                : "bg-blue-100 dark:bg-blue-900 text-blue-800 dark:text-blue-200"
                            }`}>
                              {isGasto ? "GASTO" : "MERC"}
                            </span>
                          </button>
                        )
                      })}
                    {supplierInvoices.filter(i => !selectedInvoicesMap[i.id] && (!searchInvoice || (i.numero_factura || "").toLowerCase().includes(searchInvoice.toLowerCase()) || (i.timbrado || "").includes(searchInvoice))).length === 0 && (
                      <p className="text-xs text-slate-400 py-2 italic">
                        {searchInvoice
                          ? `No se encontraron facturas pendientes que coincidan con "${searchInvoice}".`
                          : "Todas las facturas pendientes de este proveedor ya están agregadas a la orden."}
                      </p>
                    )}
                  </div>
                )}
              </div>

              {/* FACTURAS LEGALES DE RESPALDO (VINCULACIÓN DE TICKETS PROVISORIOS) */}
              <div className={`p-4 rounded-2xl border transition-all ${
                hasUnbilledTickets
                  ? "bg-amber-50/70 dark:bg-amber-950/20 border-amber-300 dark:border-amber-800/80 shadow-sm"
                  : "bg-slate-50 dark:bg-slate-850/60 border-slate-200 dark:border-slate-800"
              }`}>
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-3">
                  <div className="flex items-center gap-2.5">
                    <div className={`w-8 h-8 rounded-xl flex items-center justify-center font-bold ${
                      hasUnbilledTickets
                        ? "bg-amber-500/20 text-amber-700 dark:text-amber-400 border border-amber-500/30"
                        : "bg-slate-200 dark:bg-slate-800 text-slate-600 dark:text-slate-300"
                    }`}>
                      <FileText className="w-4 h-4" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <h4 className="text-xs font-bold uppercase tracking-wider text-slate-900 dark:text-slate-100">
                          Facturas Fiscales de Respaldo
                        </h4>
                        {hasUnbilledTickets && (
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30">
                            Tickets sin factura
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400">
                        Asigná una o más facturas comerciales legales del proveedor para justificar y respaldar estos comprobantes.
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={addLegalInvoiceRow}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-200 border border-slate-300 dark:border-slate-700 shadow-sm transition self-start sm:self-auto"
                  >
                    <Plus className="w-3.5 h-3.5 text-rose-500" />
                    <span>Asignar Factura Legal</span>
                  </button>
                </div>

                {legalInvoices.length === 0 ? (
                  <div className="p-3.5 rounded-xl border border-dashed border-slate-300 dark:border-slate-700/80 bg-white/50 dark:bg-slate-900/40 text-center">
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      No se han asignado facturas legales adicionales. Si los comprobantes seleccionados son remitos provisorios y tenés la factura fiscal con timbrado, podés vincularla con <span className="font-semibold text-slate-700 dark:text-slate-200">"Asignar Factura Legal"</span>. De lo contrario, podés continuar directamente.
                    </p>
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="space-y-2.5">
                      {legalInvoices.map((leg, idx) => (
                        <div
                          key={leg.id}
                          className="p-3 rounded-xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm grid grid-cols-1 sm:grid-cols-12 gap-2.5 items-center text-xs"
                        >
                          <div className="sm:col-span-1 text-[11px] font-mono font-bold text-slate-400">
                            #{idx + 1}
                          </div>
                          <div className="sm:col-span-4">
                            <label className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block mb-0.5">
                              N° Factura Legal *
                            </label>
                            <input
                              type="text"
                              placeholder="001-001-0001234"
                              value={leg.numero_factura}
                              onChange={e => updateLegalInvoiceRow(leg.id, { numero_factura: e.target.value })}
                              className="w-full p-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-lg font-mono font-bold text-xs"
                            />
                          </div>
                          <div className="sm:col-span-2">
                            <label className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block mb-0.5">
                              Timbrado *
                            </label>
                            <input
                              type="text"
                              maxLength={8}
                              placeholder="8 dígitos"
                              value={leg.timbrado}
                              onChange={e => updateLegalInvoiceRow(leg.id, { timbrado: e.target.value.replace(/\D/g, "") })}
                              className="w-full p-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-lg font-mono text-xs"
                            />
                          </div>
                          <div className="sm:col-span-2">
                            <label className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block mb-0.5">
                              Fecha Emisión
                            </label>
                            <input
                              type="date"
                              value={leg.fecha_emision}
                              onChange={e => updateLegalInvoiceRow(leg.id, { fecha_emision: e.target.value })}
                              className="w-full p-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-lg text-xs"
                            />
                          </div>
                          <div className="sm:col-span-2">
                            <label className="text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider block mb-0.5">
                              Monto Factura *
                            </label>
                            <CurrencyInput
                              currency="PYG"
                              value={leg.monto}
                              onChangeValue={val => updateLegalInvoiceRow(leg.id, { monto: val })}
                              className="w-full p-2 bg-slate-50 dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded-lg font-mono font-bold text-right text-xs"
                            />
                          </div>
                          <div className="sm:col-span-1 flex justify-center pt-2 sm:pt-0">
                            <button
                              type="button"
                              onClick={() => removeLegalInvoiceRow(leg.id)}
                              className="p-1.5 rounded-lg text-slate-400 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-950/30 transition"
                              title="Quitar esta factura legal"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>

                    <div className="flex flex-col sm:flex-row items-center justify-between gap-2 pt-2 border-t border-slate-200 dark:border-slate-800 text-xs">
                      <div className="flex items-center gap-2">
                        <span className="text-slate-500">Total Facturas Legales:</span>
                        <span className="font-mono font-bold text-slate-900 dark:text-white">
                          {formatPYG(totalLegalInvoices)}
                        </span>
                        {Math.abs(totalLegalInvoices - summaryFacturas.neto) <= 50 && totalLegalInvoices > 0 ? (
                          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-emerald-600 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-950/30 px-2 py-0.5 rounded-full border border-emerald-500/20">
                            <Check className="w-3 h-3" /> Coincide con tickets amortizados
                          </span>
                        ) : totalLegalInvoices > 0 ? (
                          <span className="inline-flex items-center gap-1 text-[11px] font-bold text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-950/30 px-2 py-0.5 rounded-full border border-amber-500/20">
                            Diferencia: {formatPYG(Math.abs(totalLegalInvoices - summaryFacturas.neto))}
                          </span>
                        ) : null}
                      </div>
                      <button
                        type="button"
                        onClick={addLegalInvoiceRow}
                        className="text-xs font-semibold text-rose-600 dark:text-rose-400 hover:underline flex items-center gap-1"
                      >
                        <Plus className="w-3.5 h-3.5" /> Agregar otra factura legal
                      </button>
                    </div>
                  </div>
                )}
              </div>

              {/* CAMPOS DE METADATOS */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
                <div>
                  <label className="text-[11px] font-bold text-slate-500 uppercase tracking-wider block mb-1">
                    Fecha Emisión OP *
                  </label>
                  <input
                    type="date"
                    required
                    value={fechaEmision}
                    onChange={e => setFechaEmision(e.target.value)}
                    className="w-full text-xs p-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-500 uppercase tracking-wider block mb-1">
                    N° Recibo Oficial del Proveedor
                  </label>
                  <input
                    type="text"
                    value={reciboProveedor}
                    onChange={e => setReciboProveedor(e.target.value)}
                    placeholder="Ej: REC-001-002-0004512"
                    className="w-full text-xs p-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-mono"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-bold text-slate-500 uppercase tracking-wider block mb-1">
                    Observaciones / Referencia
                  </label>
                  <input
                    type="text"
                    value={observaciones}
                    onChange={e => setObservaciones(e.target.value)}
                    placeholder="Concepto o notas para tesorería"
                    className="w-full text-xs p-2 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                  />
                </div>
              </div>
            </div>
          )}

          {/* PASO 2: ASIGNACIÓN DE MEDIOS DE PAGO Y DESEMBOLSO */}
          {step === "step2_desembolso" && (
            <div className="space-y-4">
              {/* COMPOSICIÓN DEL PAGO — FACTURAS A AMORTIZAR */}
              {allocatedInvoicesList.length > 0 && (
                <div className="rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm transition">
                  <div className="p-3.5 bg-slate-50 dark:bg-slate-850 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shrink-0 border border-emerald-500/20">
                        <FileCheck2 className="w-4 h-4" />
                      </div>
                      <div>
                        <div className="flex items-center gap-2 flex-wrap">
                          <h4 className="text-xs font-black text-slate-900 dark:text-white uppercase tracking-wider">
                            Facturas a Amortizar & Composición ({allocatedInvoicesList.length})
                          </h4>
                          <span className="text-[10px] bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/60 px-2 py-0.5 rounded-full font-mono font-bold">
                            Total Facturas: {formatPYG(summaryFacturas.subtotal)}
                          </span>
                          {summaryFacturas.retenciones > 0 && (
                            <span className="text-[10px] bg-amber-50 dark:bg-amber-950/60 text-amber-700 dark:text-amber-300 border border-amber-200 dark:border-amber-800/60 px-2 py-0.5 rounded-full font-mono font-bold">
                              Retención: -{formatPYG(summaryFacturas.retenciones)}
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          Detalle de las facturas comerciales seleccionadas que serán amortizadas por esta Orden de Pago.
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setStep("step1_facturas")}
                        className="px-2.5 py-1 rounded-lg bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white text-[11px] font-bold transition flex items-center gap-1 border border-slate-300 dark:border-slate-700 shadow-2xs cursor-pointer"
                        title="Modificar facturas o montos amortizados en el Paso 1"
                      >
                        <FileText className="w-3 h-3 text-rose-500" />
                        <span>Modificar Facturas</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowAllocatedInvoices(!showAllocatedInvoices)}
                        className="p-1.5 rounded-lg bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 text-xs transition border border-slate-300 dark:border-slate-700 cursor-pointer"
                        title={showAllocatedInvoices ? "Ocultar detalle de facturas" : "Ver detalle de facturas"}
                      >
                        {showAllocatedInvoices ? <ChevronUp className="w-4 h-4" /> : <ChevronDown className="w-4 h-4" />}
                      </button>
                    </div>
                  </div>

                  {showAllocatedInvoices && (
                    <div className="divide-y divide-slate-100 dark:divide-slate-800/80">
                      <div className="overflow-x-auto">
                        <table className="w-full text-xs text-left">
                          <thead className="bg-slate-50/70 dark:bg-slate-950/60 text-slate-500 uppercase text-[10px] font-extrabold border-b border-slate-200 dark:border-slate-800">
                            <tr>
                              <th className="p-3">Factura N°</th>
                              <th className="p-3">Timbrado / Vto</th>
                              <th className="p-3 text-right">Monto Factura (Impreso)</th>
                              <th className="p-3 text-right">Monto Amortizado</th>
                              <th className="p-3 text-right">Retención</th>
                              <th className="p-3 text-right">Neto Factura</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60 font-mono">
                            {allocatedInvoicesList.map(({ inv, monto_aplicado, monto_retencion }) => {
                              const numAplicado = Number(monto_aplicado || 0)
                              const numRetencion = Number(monto_retencion || 0)
                              const saldoPend = Number(inv.saldo_pendiente || 0)
                              const totalFac = Number(inv.total || saldoPend || numAplicado)
                              const totalNCs = (inv.notas_credito && Array.isArray(inv.notas_credito))
                                ? inv.notas_credito.reduce((acc: number, nc: any) => acc + Number(nc.monto_aplicado || 0), 0)
                                : Number(inv.total_nc_aplicadas || 0)
                              const deduccionNC = totalNCs > 0 ? totalNCs : Math.max(0, totalFac - (saldoPend > 0 ? saldoPend : numAplicado))
                              const netoFactura = Math.max(0, numAplicado - numRetencion)

                              return (
                                <tr key={inv.id} className="hover:bg-slate-50/60 dark:hover:bg-slate-850/40 transition">
                                  <td className="p-3">
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span className="font-bold text-slate-900 dark:text-white font-mono">{inv.numero_factura}</span>
                                      {(inv.purchase_order_numero || inv.oc_numero) && (
                                        <span className="text-[9px] font-black bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300 px-1.5 py-0.5 rounded border border-indigo-200 dark:border-indigo-800">
                                          📋 OC: {(inv.purchase_order_numero || inv.oc_numero)?.replace(/^OC-/, "")}
                                        </span>
                                      )}
                                      <span className={`text-[9px] font-bold px-1.5 py-0.5 rounded border ${
                                        inv.tipo_comprobante === "gasto" || inv.tipo_comprobante === "insumo_gasto"
                                          ? "bg-amber-100 dark:bg-amber-950/60 text-amber-800 dark:text-amber-300 border-amber-300 dark:border-amber-800"
                                          : "bg-blue-100 dark:bg-blue-950/60 text-blue-800 dark:text-blue-300 border-blue-300 dark:border-blue-800"
                                      }`}>
                                        {inv.tipo_comprobante === "gasto" || inv.tipo_comprobante === "insumo_gasto" ? "INSUMO/GASTO" : "MERCADERÍA"}
                                      </span>
                                    </div>
                                    {inv.notas_credito && inv.notas_credito.length > 0 ? (
                                      <div className="space-y-0.5 mt-1 pl-2 border-l-2 border-amber-400">
                                        {inv.notas_credito.map((nc: any, idx: number) => (
                                          <div key={idx} className="flex items-center gap-1 text-[10px] font-mono font-bold text-amber-600 dark:text-amber-400">
                                            <span className="text-amber-500">↳ NC {nc.numero}:</span>
                                            <span>-{formatPYG(nc.monto_aplicado)}</span>
                                          </div>
                                        ))}
                                      </div>
                                    ) : deduccionNC > 0 ? (
                                      <div className="mt-1 pl-2 border-l-2 border-amber-400 text-[10px] font-mono font-bold text-amber-600 dark:text-amber-400">
                                        ↳ NC Deducida: -{formatPYG(deduccionNC)}
                                      </div>
                                    ) : null}
                                  </td>
                                  <td className="p-3 text-slate-500 font-sans">
                                    <p className="font-mono text-[11px] text-slate-700 dark:text-slate-300">{inv.timbrado || "S/T"}</p>
                                    <p className="text-[10px] text-slate-400">
                                      Vto: {inv.fecha_vencimiento ? formatDate(inv.fecha_vencimiento) : "S/F"}
                                    </p>
                                  </td>
                                  <td className="p-3 text-right">
                                    <span className="block font-bold text-slate-900 dark:text-white font-mono text-xs">
                                      {formatPYG(totalFac)}
                                    </span>
                                    {inv.notas_credito && inv.notas_credito.length > 0 ? (
                                      <div className="space-y-0.5 mt-0.5 font-mono">
                                        {inv.notas_credito.map((nc: any, idx: number) => (
                                          <span key={idx} className="block text-[10px] font-bold text-amber-600 dark:text-amber-400">
                                            -{formatPYG(nc.monto_aplicado)} (NC)
                                          </span>
                                        ))}
                                      </div>
                                    ) : deduccionNC > 0 ? (
                                      <span className="block text-[10px] font-bold text-amber-600 dark:text-amber-400 font-mono">
                                        -{formatPYG(deduccionNC)} (NC)
                                      </span>
                                    ) : null}
                                  </td>
                                  <td className="p-3 text-right text-emerald-600 dark:text-emerald-400 font-bold font-mono">
                                    {formatPYG(numAplicado)}
                                  </td>
                                  <td className="p-3 text-right text-amber-600 dark:text-amber-400 font-mono">
                                    {numRetencion > 0 ? `-${formatPYG(numRetencion)}` : "-"}
                                  </td>
                                  <td className="p-3 text-right text-slate-900 dark:text-white font-bold font-mono">
                                    {formatPYG(netoFactura)}
                                  </td>
                                </tr>
                              )
                            })}
                          </tbody>
                        </table>
                      </div>

                      {/* RESUMEN DE COMPOSICIÓN DEL PAGO */}
                      <div className="p-3.5 bg-slate-50/50 dark:bg-slate-950/50 flex flex-wrap items-center justify-between gap-3 text-xs">
                        <div className="flex items-center gap-4 flex-wrap">
                          <div>
                            <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase font-bold block">Subtotal Amortizado</span>
                            <span className="font-mono font-bold text-slate-800 dark:text-slate-200">{formatPYG(summaryFacturas.subtotal)}</span>
                          </div>
                          {summaryFacturas.retenciones > 0 && (
                            <div>
                              <span className="text-[10px] text-amber-600 dark:text-amber-400 uppercase font-bold block">Retenciones Deducidas</span>
                              <span className="font-mono font-bold text-amber-600 dark:text-amber-400">-{formatPYG(summaryFacturas.retenciones)}</span>
                            </div>
                          )}
                          {summaryFacturas.ajusteRedondeo !== 0 && (
                            <div>
                              <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase font-bold block">Ajuste por Redondeo</span>
                              <span className={`font-mono font-bold ${summaryFacturas.ajusteRedondeo > 0 ? "text-emerald-600 dark:text-emerald-400" : "text-rose-600 dark:text-rose-400"}`}>
                                {summaryFacturas.ajusteRedondeo > 0 ? `+${formatPYG(summaryFacturas.ajusteRedondeo)}` : formatPYG(summaryFacturas.ajusteRedondeo)}
                              </span>
                            </div>
                          )}
                          {totalNCDisbursements > 0 && (
                            <div>
                              <span className="text-[10px] text-purple-600 dark:text-purple-400 uppercase font-bold block">Compensación con NCs</span>
                              <span className="font-mono font-bold text-purple-600 dark:text-purple-400">-{formatPYG(totalNCDisbursements)}</span>
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-850 border border-slate-200 dark:border-slate-750 px-3 py-1.5 rounded-xl">
                          <span className="text-[11px] text-slate-600 dark:text-slate-400 font-bold uppercase">
                            {totalNCDisbursements > 0 ? "Saldo Neto Bancos / Efectivo:" : "Total Neto a Liquidar:"}
                          </span>
                          <span className="font-mono font-black text-rose-600 dark:text-rose-400 text-sm">
                            {formatPYG(Math.max(0, summaryFacturas.neto - totalNCDisbursements))}
                          </span>
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}

              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-extrabold text-slate-900 dark:text-white uppercase tracking-wider">
                    Medios de Pago & Desembolsos Físicos / Bancarios
                  </h3>
                  <p className="text-xs text-slate-400">
                    Soporta pago multimedio: Bóveda Central, Fondo Fijo (Caja Chica), Transferencias SIPAP, Cheques Diferidos y Notas de Crédito.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={addDisbursementRow}
                  className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-750 text-white text-xs font-bold flex items-center gap-1.5 transition shadow-sm"
                >
                  <Plus className="w-3.5 h-3.5 text-rose-400" /> Agregar Medio
                </button>
              </div>

              {/* BARRA DE DISPONIBILIDAD DE FONDOS */}
              <div className="grid grid-cols-2 sm:grid-cols-6 gap-2.5 p-3 rounded-2xl bg-slate-900 text-white text-xs border border-slate-800">
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Bóveda (₲)</span>
                  <span className="font-mono font-bold text-emerald-400">{formatPYG(vaultBalance)}</span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Bóveda (R$)</span>
                  <span className="font-mono font-bold text-teal-400">R$ {vaultBalanceBRL.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Bóveda (US$)</span>
                  <span className="font-mono font-bold text-amber-400">US$ {vaultBalanceUSD.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Cuentas Bancarias</span>
                  <span className="font-mono font-bold text-blue-400">{bankAccounts.length} disponibles</span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Fondos Fijos</span>
                  <span className="font-mono font-bold text-amber-400">{pettyCashFunds.length} activos</span>
                </div>
                <div>
                  <span className="text-[10px] text-slate-400 uppercase font-bold block">Notas Crédito Disp.</span>
                  <span className="font-mono font-bold text-purple-400">{creditNotes.length} comprobantes</span>
                </div>
              </div>

              {/* AJUSTE POR REDONDEO EN PASO 2 */}
              <div className="bg-slate-50 dark:bg-slate-850/60 p-3.5 rounded-2xl border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-bold text-slate-800 dark:text-slate-200">
                    Ajuste por Redondeo / Decimales:
                  </span>
                  <span className="text-[10px] bg-slate-200 dark:bg-slate-750 text-slate-600 dark:text-slate-300 px-2 py-0.5 rounded-full font-mono font-semibold">
                    {ajusteSigno === "-" ? "A favor (Sin límite)" : "Máx +₲ 20.000"}
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <select
                    value={ajusteSigno}
                    onChange={e => setAjusteSigno(e.target.value as "+" | "-")}
                    className="text-xs font-bold bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl px-2.5 py-1 text-slate-700 dark:text-slate-300"
                  >
                    <option value="+">+ Recargo / Sobrecosto (+)</option>
                    <option value="-">- Descuento por Redondeo (-)</option>
                  </select>
                  <div className="w-32">
                    <CurrencyInput
                      value={ajusteMonto}
                      onChangeValue={val => setAjusteMonto(ajusteSigno === "-" ? Math.max(0, val) : Math.min(20000, Math.max(0, val)))}
                      placeholder="0"
                      className="w-full text-xs p-1 font-mono text-right bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                    />
                  </div>
                  {ajusteRedondeo !== 0 && (
                    <span className="text-xs font-mono font-bold text-rose-500">
                      ({ajusteRedondeo > 0 ? `+${formatPYG(ajusteRedondeo)}` : formatPYG(ajusteRedondeo)})
                    </span>
                  )}
                </div>
              </div>

              {/* NOTAS DE CRÉDITO DISPONIBLES PARA COMPENSACIÓN */}
              {creditNotes.length > 0 && (
                <div className="p-4 rounded-2xl border border-purple-200 dark:border-purple-900/50 bg-gradient-to-br from-purple-50/70 via-white to-purple-50/40 dark:from-purple-950/20 dark:via-slate-900 dark:to-purple-950/10 space-y-3">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div className="flex items-center gap-2.5">
                      <div className="w-8 h-8 rounded-xl bg-purple-500/10 text-purple-600 dark:text-purple-400 flex items-center justify-center shrink-0">
                        <ReceiptText className="w-4 h-4" />
                      </div>
                      <div>
                        <h4 className="text-xs font-black text-slate-800 dark:text-slate-100 flex items-center gap-2">
                          Notas de Crédito Disponibles del Proveedor ({creditNotes.length})
                          <span className="text-[10px] bg-purple-100 dark:bg-purple-900/50 text-purple-700 dark:text-purple-300 px-2 py-0.5 rounded-full font-mono font-bold">
                            Total Disp: {formatPYG(creditNotes.reduce((acc: number, n: any) => acc + Number(n.saldo_disponible ?? n.monto ?? 0), 0))}
                          </span>
                        </h4>
                        <p className="text-[11px] text-slate-500 dark:text-slate-400">
                          Compensa saldos a favor con un clic para no desembolsar fondos innecesarios en efectivo o bancos.
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={applyAllCreditNotes}
                      className="px-3.5 py-1.5 rounded-xl bg-purple-600 hover:bg-purple-700 active:scale-95 text-white font-bold text-xs shadow-sm shadow-purple-500/20 flex items-center gap-1.5 transition self-start sm:self-auto cursor-pointer"
                    >
                      <Sparkles className="w-3.5 h-3.5 text-amber-300" />
                      Aplicar Todas ({creditNotes.length})
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 pt-1 max-h-48 overflow-y-auto">
                    {creditNotes.map((nc: any) => {
                      const isApplied = disbursements.some(d => d.credit_note_id === nc.id)
                      const saldoDisp = Number(nc.saldo_disponible ?? nc.monto ?? 0)
                      return (
                        <div
                          key={nc.id}
                          className={`p-2.5 rounded-xl border text-xs flex items-center justify-between gap-2 transition ${
                            isApplied
                              ? "bg-purple-100/40 dark:bg-purple-950/30 border-purple-200 dark:border-purple-800/50 opacity-75"
                              : "bg-white dark:bg-slate-900 border-slate-200 dark:border-slate-800 hover:border-purple-400 dark:hover:border-purple-700 shadow-sm"
                          }`}
                        >
                          <div className="min-w-0">
                            <div className="font-bold text-slate-800 dark:text-slate-200 truncate flex items-center gap-1.5">
                              <span>NC {nc.numero}</span>
                              {isApplied && (
                                <span className="text-[9px] px-1.5 py-0.5 rounded bg-purple-500 text-white font-bold">Aplicada</span>
                              )}
                            </div>
                            <div className="text-[10px] font-mono text-purple-600 dark:text-purple-400 font-bold">
                              Saldo: {formatPYG(saldoDisp)}
                            </div>
                          </div>
                          {!isApplied && (
                            <button
                              type="button"
                              onClick={() => applyCreditNote(nc)}
                              className="px-2.5 py-1 rounded-lg bg-purple-50 hover:bg-purple-100 dark:bg-purple-900/30 dark:hover:bg-purple-900/60 text-purple-700 dark:text-purple-300 font-bold text-[11px] border border-purple-200 dark:border-purple-800 transition shrink-0 cursor-pointer"
                            >
                              + Aplicar
                            </button>
                          )}
                        </div>
                      )
                    })}
                  </div>
                </div>
              )}

              {/* LISTA DE RENGLONES DE DESEMBOLSO */}
              <div className="space-y-3">
                {disbursements.length === 0 && (
                  <div className="p-6 rounded-2xl border-2 border-dashed border-slate-300 dark:border-slate-750 text-center space-y-3 bg-slate-50/50 dark:bg-slate-900/50">
                    <div className="w-12 h-12 rounded-2xl bg-slate-200 dark:bg-slate-800 text-slate-500 mx-auto flex items-center justify-center">
                      <Wallet className="w-6 h-6" />
                    </div>
                    <div>
                      <h4 className="text-sm font-bold text-slate-700 dark:text-slate-300">No hay medios de pago asignados aún</h4>
                      <p className="text-xs text-slate-500 max-w-md mx-auto mt-0.5">
                        Puede aplicar las Notas de Crédito disponibles arriba para compensación o agregar una forma de pago en efectivo, banco o cheque.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={addDisbursementRow}
                      className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 dark:bg-slate-700 dark:hover:bg-slate-600 text-white font-bold text-xs inline-flex items-center gap-2 transition cursor-pointer"
                    >
                      <Plus className="w-4 h-4" /> Agregar Medio de Pago
                    </button>
                  </div>
                )}
                {disbursements.map((d, index) => (
                  <div
                    key={index}
                    className="p-4 rounded-2xl border border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-850/70 space-y-3 relative group"
                  >
                    <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-700/60 pb-2.5">
                      <span className="text-xs font-black uppercase text-rose-600 dark:text-rose-400 flex items-center gap-1.5">
                        <Wallet className="w-4 h-4" /> Medio de Pago #{index + 1}
                      </span>
                      {disbursements.length > 1 && (
                        <button
                          type="button"
                          onClick={() => removeDisbursementRow(index)}
                          className="text-slate-400 hover:text-red-500 p-1 rounded-lg transition"
                          title="Eliminar este renglón"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      )}
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                      {/* TIPO DE MEDIO DE PAGO */}
                      <div>
                        <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Forma de Pago *</label>
                        <select
                          value={d.forma_pago}
                          onChange={e => {
                            const newFp = e.target.value as any
                            const isBr = isSupplierBR && newFp === "boveda"
                            updateDisbursementRow(index, {
                              forma_pago: newFp,
                              moneda: isBr ? "BRL" : "PYG",
                              tipo_cambio: isBr ? defaultExchangeRateBRL : 1,
                            })
                          }}
                          className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                        >
                          <option value="transferencia">🏦 Banco - Transferencia SIPAP</option>
                          <option value="cheque">📜 Banco - Cheque Emitido (Al día o Diferido)</option>
                          <option value="boveda">🔒 Efectivo Bóveda Central (₲ / R$ / US$)</option>
                          <option value="fondo_fijo">💼 Efectivo Fondo Fijo (Caja Chica)</option>
                          <option value="nota_credito">📄 Nota de Crédito (Saldo a Favor)</option>
                        </select>
                      </div>

                      {/* MONEDA Y MONTO SEGÚN FORMA DE PAGO */}
                      {d.forma_pago === "boveda" ? (
                        <>
                          <div>
                            <div className="flex items-center justify-between mb-1">
                              <label className="text-[10px] font-bold text-slate-500 uppercase">Moneda & Monto Bóveda *</label>
                              <div className="flex gap-1 bg-slate-200 dark:bg-slate-800 p-0.5 rounded-lg">
                                <button
                                  type="button"
                                  onClick={() => updateDisbursementRow(index, { moneda: "PYG", tipo_cambio: 1 })}
                                  className={`px-2 py-0.5 text-[9px] font-bold rounded transition ${d.moneda !== "BRL" && d.moneda !== "USD" ? "bg-white dark:bg-slate-700 text-rose-600 dark:text-white shadow-xs" : "text-slate-500"}`}
                                >
                                  ₲ PYG
                                </button>
                                <button
                                  type="button"
                                  onClick={() => updateDisbursementRow(index, {
                                    moneda: "BRL",
                                    tipo_cambio: d.moneda === "BRL" ? (d.tipo_cambio || defaultExchangeRateBRL) : defaultExchangeRateBRL,
                                  })}
                                  className={`px-2 py-0.5 text-[9px] font-bold rounded transition ${d.moneda === "BRL" ? "bg-emerald-600 text-white shadow-xs" : "text-slate-500"}`}
                                >
                                  R$ BRL
                                </button>
                                <button
                                  type="button"
                                  onClick={() => updateDisbursementRow(index, {
                                    moneda: "USD",
                                    tipo_cambio: d.moneda === "USD" ? (d.tipo_cambio || defaultExchangeRateUSD) : defaultExchangeRateUSD,
                                  })}
                                  className={`px-2 py-0.5 text-[9px] font-bold rounded transition ${d.moneda === "USD" ? "bg-amber-600 text-white shadow-xs" : "text-slate-500"}`}
                                >
                                  💵 US$ USD
                                </button>
                              </div>
                            </div>

                            {d.moneda === "USD" ? (
                              <div className="space-y-1.5">
                                <CurrencyInput
                                  required
                                  currency="USD"
                                  allowDecimals
                                  value={d.monto}
                                  onChangeValue={(num) => updateDisbursementRow(index, { monto: num })}
                                  placeholder="0.00"
                                  className="w-full p-2 text-xs font-mono font-black text-amber-600 dark:text-amber-400 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-right"
                                />
                                <div className="flex items-center justify-between text-[10px] text-slate-500 px-1">
                                  <span>Cotiz: 1 US$ =</span>
                                  <div className="w-24">
                                    <CurrencyInput
                                      currency="PYG"
                                      value={d.tipo_cambio === 0 ? "" : (d.tipo_cambio ?? defaultExchangeRateUSD)}
                                      onChangeValue={(num) => updateDisbursementRow(index, { tipo_cambio: num })}
                                      className="w-full p-1 text-[10px] font-mono font-bold text-right bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded"
                                    />
                                  </div>
                                  <span className="font-bold text-slate-700 dark:text-slate-300">₲</span>
                                </div>
                                {(() => {
                                  const tcUsd = Number(d.tipo_cambio ?? 0)
                                  return (tcUsd < 4000 || tcUsd > 12000) ? (
                                    <p className="text-[10px] font-bold text-red-600 dark:text-red-400 px-1">
                                      Cotización fuera de rango (4.000 - 12.000 ₲)
                                    </p>
                                  ) : null
                                })()}
                              </div>
                            ) : d.moneda === "BRL" ? (
                              <div className="space-y-1.5">
                                <CurrencyInput
                                  required
                                  currency="BRL"
                                  allowDecimals
                                  value={d.monto}
                                  onChangeValue={(num) => updateDisbursementRow(index, { monto: num })}
                                  placeholder="0.00"
                                  className="w-full p-2 text-xs font-mono font-black text-emerald-600 dark:text-emerald-400 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-right"
                                />
                                <div className="flex items-center justify-between text-[10px] text-slate-500 px-1">
                                  <span>Cotiz: 1 R$ =</span>
                                  <div className="w-20">
                                    <CurrencyInput
                                      currency="PYG"
                                      value={d.tipo_cambio === 0 ? "" : (d.tipo_cambio ?? defaultExchangeRateBRL)}
                                      onChangeValue={(num) => updateDisbursementRow(index, { tipo_cambio: num })}
                                      className="w-full p-1 text-[10px] font-mono font-bold text-right bg-white dark:bg-slate-800 border border-slate-300 dark:border-slate-700 rounded"
                                    />
                                  </div>
                                  <span className="font-bold text-slate-700 dark:text-slate-300">₲</span>
                                </div>
                                {(() => {
                                  const tcBrl = Number(d.tipo_cambio ?? 0)
                                  return (tcBrl < 500 || tcBrl > 3000) ? (
                                    <p className="text-[10px] font-bold text-red-600 dark:text-red-400 px-1">
                                      Cotización fuera de rango (500 - 3.000 ₲)
                                    </p>
                                  ) : null
                                })()}
                              </div>
                            ) : (
                              <CurrencyInput
                                required
                                currency="PYG"
                                value={d.monto}
                                onChangeValue={(num) => updateDisbursementRow(index, { monto: num })}
                                placeholder="0"
                                className="w-full p-2 text-xs font-mono font-black text-rose-600 dark:text-rose-400 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-right"
                              />
                            )}
                          </div>

                          <div>
                            <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">
                              {d.moneda === "USD" ? "Validación Bóveda US$ & Equivalente" : d.moneda === "BRL" ? "Validación Bóveda R$ & Equivalente" : "Validación Bóveda ₲"}
                            </label>
                            {d.moneda === "USD" ? (
                              <div className="space-y-1">
                                <div className={`p-2 rounded-xl text-xs font-mono font-bold ${
                                  vaultBalanceUSD >= Number(d.monto || 0) ? "bg-amber-500/10 text-amber-600" : "bg-red-500/10 text-red-500"
                                }`}>
                                  Disponible US$: {vaultBalanceUSD.toLocaleString("es-PY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                </div>
                                <div className="text-[10px] font-mono text-slate-500 px-1">
                                  Amortiza a la Factura: <strong className="text-slate-800 dark:text-slate-200">{formatPYG(Math.round(Number(d.monto || 0) * Number(d.tipo_cambio ?? 0)))}</strong>
                                </div>
                              </div>
                            ) : d.moneda === "BRL" ? (
                              <div className="space-y-1">
                                <div className={`p-2 rounded-xl text-xs font-mono font-bold ${
                                  vaultBalanceBRL >= Number(d.monto || 0) ? "bg-emerald-500/10 text-emerald-600" : "bg-red-500/10 text-red-500"
                                }`}>
                                  Disponible R$: {vaultBalanceBRL.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                                </div>
                                <div className="text-[10px] font-mono text-slate-500 px-1">
                                  Amortiza a la Factura: <strong className="text-slate-800 dark:text-slate-200">{formatPYG(Math.round(Number(d.monto || 0) * Number(d.tipo_cambio ?? 0)))}</strong>
                                </div>
                              </div>
                            ) : (
                              <div className={`p-2 rounded-xl text-xs font-mono font-bold ${
                                vaultBalance >= d.monto ? "bg-emerald-500/10 text-emerald-600" : "bg-red-500/10 text-red-500"
                              }`}>
                                Disponible ₲: {formatPYG(vaultBalance)}
                              </div>
                            )}
                          </div>
                        </>
                      ) : (
                        <>
                          {/* IMPORTE PYG */}
                          <div>
                            <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Importe en Guaraníes (₲) *</label>
                            <CurrencyInput
                              required
                              currency="PYG"
                              value={d.monto}
                              onChangeValue={(num) => updateDisbursementRow(index, { monto: num })}
                              placeholder="0"
                              className="w-full p-2 text-xs font-mono font-black text-rose-600 dark:text-rose-400 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl text-right"
                            />
                          </div>

                          {/* DETALLES DINÁMICOS SEGÚN MEDIO DE PAGO */}
                          {d.forma_pago === "transferencia" && (
                            <div>
                              <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Cuenta Bancaria de Débito *</label>
                              <select
                                value={d.bank_account_id || ""}
                                onChange={e => updateDisbursementRow(index, { bank_account_id: e.target.value })}
                                className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                              >
                                <option value="">Seleccione cuenta...</option>
                                {bankAccounts.map((b: any) => (
                                  <option key={b.id} value={b.id}>
                                    {b.alias ? `[${b.alias}] ` : ""}{b.banco} ({b.numero_cuenta})
                                  </option>
                                ))}
                              </select>
                            </div>
                          )}

                      {d.forma_pago === "fondo_fijo" && (
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fondo Fijo (Caja Chica) *</label>
                          <select
                            value={d.petty_cash_fund_id || ""}
                            onChange={e => updateDisbursementRow(index, { petty_cash_fund_id: e.target.value })}
                            className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                          >
                            <option value="">Seleccione fondo...</option>
                            {pettyCashFunds.map((f: any) => (
                              <option key={f.id} value={f.id}>
                                {f.nombre} (Saldo: {formatPYG(f.saldo_actual)})
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {d.forma_pago === "nota_credito" && (
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Nota de Crédito a Aplicar *</label>
                          <select
                            value={d.credit_note_id || ""}
                            onChange={e => updateDisbursementRow(index, { credit_note_id: e.target.value })}
                            className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                          >
                            <option value="">Seleccione NC...</option>
                            {creditNotes.map((nc: any) => (
                              <option key={nc.id} value={nc.id}>
                                NC N° {nc.numero} — Disp: {formatPYG(nc.saldo_disponible ?? nc.monto)}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}

                      {/* CAMPOS PARA CHEQUES (OPCIÓN A: EMITIR O VINCULAR CHEQUE COMPARTIDO) */}
                      {d.forma_pago === "cheque" && (
                        <div className="sm:col-span-3 space-y-3 bg-slate-50 dark:bg-slate-900/60 p-3.5 rounded-2xl border border-slate-200 dark:border-slate-800">
                          {/* CONMUTADOR DE MODO: EMITIR O VINCULAR */}
                          <div className="flex flex-wrap items-center gap-4 pb-2 border-b border-slate-200 dark:border-slate-800">
                            <label className="flex items-center gap-2 cursor-pointer text-xs font-bold">
                              <input
                                type="radio"
                                checked={!d.is_shared_cheque}
                                onChange={() => updateDisbursementRow(index, {
                                  is_shared_cheque: false,
                                  cheque_id: undefined,
                                })}
                              />
                              <span>Emitir Cheque Nuevo</span>
                            </label>
                            <label className="flex items-center gap-2 cursor-pointer text-xs font-bold text-rose-600 dark:text-rose-400">
                              <input
                                type="radio"
                                checked={!!d.is_shared_cheque}
                                onChange={() => updateDisbursementRow(index, {
                                  is_shared_cheque: true,
                                })}
                              />
                              <span>Vincular a Cheque Compartido con Saldo ({availableCheques.length} disponibles)</span>
                            </label>
                          </div>

                          {d.is_shared_cheque ? (
                            <div>
                              <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">
                                Seleccionar Cheque Emitido con Saldo Remanente *
                              </label>
                              {availableCheques.length === 0 ? (
                                <p className="text-xs text-amber-500 p-2 bg-amber-50 dark:bg-amber-950/30 rounded-lg">
                                  No hay cheques emitidos con saldo disponible actualmente. Seleccioná "Emitir Cheque Nuevo".
                                </p>
                              ) : (
                                <select
                                  value={d.cheque_id || ""}
                                  onChange={e => {
                                    const chId = e.target.value
                                    const ch = availableCheques.find((c: any) => c.id === chId)
                                    if (ch) {
                                      updateDisbursementRow(index, {
                                        cheque_id: ch.id,
                                        numero_cheque: ch.numero,
                                        banco_cheque: ch.banco_emisor,
                                        bank_account_id: ch.bank_account_id,
                                        titular_cheque: ch.beneficiario,
                                        fecha_cheque_vencimiento: ch.fecha_pago,
                                        es_cheque_diferido: ch.diferido,
                                      })
                                    } else {
                                      updateDisbursementRow(index, { cheque_id: undefined })
                                    }
                                  }}
                                  className="w-full p-2.5 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-bold"
                                  required
                                >
                                  <option value="">Seleccione cheque emitido...</option>
                                  {availableCheques.map((c: any) => (
                                    <option key={c.id} value={c.id}>
                                      Cheque N° {c.numero} ({c.banco_emisor}) — Titular: {c.beneficiario} | Disp: {formatPYG(c.saldo_disponible)} (Total: {formatPYG(c.monto_total)}) - Venc: {formatDate(c.fecha_pago)}
                                    </option>
                                  ))}
                                </select>
                              )}
                              {d.cheque_id && (
                                <div className="mt-2 p-2 bg-emerald-50 dark:bg-emerald-950/40 border border-emerald-200 dark:border-emerald-800 rounded-xl text-[11px] text-emerald-800 dark:text-emerald-300 flex items-center justify-between">
                                  <span>Cheque N° <strong>{d.numero_cheque}</strong> ({d.banco_cheque}) asignado a esta orden.</span>
                                  <span>{d.es_cheque_diferido ? `Diferido al ${formatDate(d.fecha_cheque_vencimiento)}` : "Al Día"}</span>
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                              <div>
                                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">N° de Cheque *</label>
                                <input
                                  type="text"
                                  required
                                  placeholder="Ej: 0048192"
                                  value={d.numero_cheque || ""}
                                  onChange={e => updateDisbursementRow(index, { numero_cheque: e.target.value })}
                                  className="w-full p-2 text-xs font-mono font-bold bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                                />
                              </div>
                              <div>
                                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Banco Emisor / Cuenta</label>
                                <select
                                  value={d.bank_account_id || ""}
                                  onChange={e => {
                                    const acc = bankAccounts.find((b: any) => b.id === e.target.value)
                                    updateDisbursementRow(index, {
                                      bank_account_id: e.target.value,
                                      banco_cheque: acc ? acc.banco : undefined
                                    })
                                  }}
                                  className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                                >
                                  <option value="">Seleccionar banco...</option>
                                  {bankAccounts.map((b: any) => (
                                    <option key={b.id} value={b.id}>
                                      {b.banco} — Cuenta: {b.numero_cuenta}
                                    </option>
                                  ))}
                                </select>
                              </div>
                              <div>
                                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Modalidad de Cheque</label>
                                <div className="flex items-center gap-3 pt-1">
                                  <label className="flex items-center gap-1.5 cursor-pointer">
                                    <input
                                      type="radio"
                                      checked={!d.es_cheque_diferido}
                                      onChange={() => updateDisbursementRow(index, {
                                        es_cheque_diferido: false,
                                        fecha_cheque_vencimiento: d.fecha_cheque_emision || fechaPago
                                      })}
                                    />
                                    <span className="text-xs font-bold">Al Día</span>
                                  </label>
                                  <label className="flex items-center gap-1.5 cursor-pointer">
                                    <input
                                      type="radio"
                                      checked={d.es_cheque_diferido}
                                      onChange={() => updateDisbursementRow(index, { es_cheque_diferido: true })}
                                    />
                                    <span className="text-xs font-bold text-rose-500">Diferido</span>
                                  </label>
                                </div>
                              </div>
                              {d.es_cheque_diferido && (
                                <div>
                                  <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Fecha Cobro / Vencimiento *</label>
                                  <input
                                    type="date"
                                    required
                                    value={d.fecha_cheque_vencimiento || ""}
                                    onChange={e => updateDisbursementRow(index, { fecha_cheque_vencimiento: e.target.value })}
                                    className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl font-mono font-bold"
                                  />
                                </div>
                              )}
                              <div>
                                <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">Beneficiario / Titular</label>
                                <input
                                  type="text"
                                  value={d.titular_cheque || ""}
                                  onChange={e => updateDisbursementRow(index, { titular_cheque: e.target.value })}
                                  className="w-full p-2 text-xs bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                                />
                              </div>

                              {/* BOTÓN IMPRIMIR CHEQUE EN EPSON LX-300+ */}
                              <div className="sm:col-span-3 pt-2 flex items-center justify-between border-t border-slate-100 dark:border-slate-800">
                                <span className="text-[11px] text-slate-500">
                                  ¿Confeccionar e imprimir cheque físico ahora?
                                </span>
                                <button
                                  type="button"
                                  onClick={() => {
                                    setChequeAImprimir({
                                      numero: d.numero_cheque,
                                      monto: d.monto || summaryFacturas.neto,
                                      beneficiario: d.titular_cheque || supplier?.razon_social || "",
                                      esDiferido: d.es_cheque_diferido,
                                      fechaEmision: d.fecha_cheque_emision || getTodayAsuncion(),
                                      fechaPago: d.fecha_cheque_vencimiento || getTodayAsuncion(),
                                      cruzado: true,
                                      noALaOrden: true,
                                      concepto: `OP: ${supplier?.razon_social || ""}`,
                                    })
                                    setShowPrintModal(true)
                                  }}
                                  className="px-3 py-1.5 rounded-lg text-xs font-black bg-emerald-600 hover:bg-emerald-500 text-white flex items-center gap-1.5 shadow-sm transition"
                                >
                                  <Printer className="w-3.5 h-3.5" />
                                  <span>Imprimir Cheque en Epson LX-300+</span>
                                </button>
                              </div>

                              {/* OPCIÓN CHEQUE MATRIZ COMPARTIDO */}
                              <div className="sm:col-span-3 pt-2 border-t border-slate-100 dark:border-slate-800">
                                <label className="flex items-center gap-2 cursor-pointer text-xs font-bold text-slate-700 dark:text-slate-300">
                                  <input
                                    type="checkbox"
                                    checked={!!d.is_master_cheque}
                                    onChange={e => {
                                      const checked = e.target.checked
                                      updateDisbursementRow(index, {
                                        is_master_cheque: checked,
                                        monto_total_cheque: checked ? (d.monto_total_cheque || d.monto) : undefined,
                                      })
                                    }}
                                  />
                                  <span>¿Es un Cheque Matriz Compartido? (El cheque físico tiene un monto mayor para compartir con otras órdenes)</span>
                                </label>

                                {d.is_master_cheque && (
                                  <div className="mt-2 grid grid-cols-1 sm:grid-cols-2 gap-3 p-3 bg-amber-50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/40 rounded-xl">
                                    <div>
                                      <label className="text-[10px] font-bold text-amber-800 dark:text-amber-300 uppercase block mb-1">
                                        Monto Nominal Total del Cheque Físico (₲) *
                                      </label>
                                      <CurrencyInput
                                        currency="PYG"
                                        value={d.monto_total_cheque || d.monto}
                                        onChangeValue={(num) => updateDisbursementRow(index, { monto_total_cheque: num || d.monto })}
                                        className="w-full p-2 text-xs font-mono font-black text-amber-700 dark:text-amber-400 bg-white dark:bg-slate-900 border border-amber-300 dark:border-amber-700 rounded-xl text-right"
                                      />
                                    </div>
                                    <div className="flex items-center text-[11px] text-amber-700 dark:text-amber-400 font-medium">
                                      Esta OP consumirá <strong>{formatPYG(d.monto)}</strong>. El remanente de <strong>{formatPYG(Math.max(0, (d.monto_total_cheque || d.monto) - d.monto))}</strong> quedará disponible para vincular a otras OPs.
                                    </div>
                                  </div>
                                )}
                              </div>
                            </div>
                          )}
                        </div>
                      )}

                      {d.forma_pago === "transferencia" && (
                        <div>
                          <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">N° Comprobante / Ref. SIPAP</label>
                          <input
                            type="text"
                            placeholder="Ref. bancaria"
                            value={d.referencia_transferencia || ""}
                            onChange={e => updateDisbursementRow(index, { referencia_transferencia: e.target.value })}
                            className="w-full p-2 text-xs font-mono bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl"
                          />
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>

              {/* RESUMEN DE CUADRE EN VIVO */}
              <div className={`p-4 rounded-2xl border transition-all flex flex-col sm:flex-row items-center justify-between gap-3 ${
                summaryDesembolsos.cuadra
                  ? "bg-emerald-50 dark:bg-emerald-950/30 border-emerald-300 dark:border-emerald-800"
                  : "bg-amber-50 dark:bg-amber-950/30 border-amber-300 dark:border-amber-800"
              }`}>
                <div className="flex items-center gap-2.5">
                  {summaryDesembolsos.cuadra ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  ) : (
                    <AlertTriangle className="w-5 h-5 text-amber-600 dark:text-amber-400 shrink-0" />
                  )}
                  <div>
                    <p className="text-xs font-extrabold text-slate-900 dark:text-white">
                      {summaryDesembolsos.cuadra
                        ? "Cuadre Financiero Exacto (100% Cubierto)"
                        : summaryDesembolsos.diferencia > 0
                          ? `Falta asignar fondos: ${formatPYG(summaryDesembolsos.diferencia)}`
                          : `Monto asignado excede el neto por: ${formatPYG(Math.abs(summaryDesembolsos.diferencia))}`}
                    </p>
                    <p className="text-[11px] text-slate-500">
                      Total Neto Requerido: <b>{formatPYG(summaryFacturas.neto)}</b>
                      {ajusteRedondeo !== 0 && (
                        <span className="text-slate-400 font-medium ml-1">
                          (incluye {ajusteRedondeo > 0 ? `+${formatPYG(ajusteRedondeo)}` : formatPYG(ajusteRedondeo)} de redondeo)
                        </span>
                      )}
                      {" · "}Total Desembolsos: <b>{formatPYG(summaryDesembolsos.total)}</b>
                    </p>
                  </div>
                </div>

                {!summaryDesembolsos.cuadra && summaryDesembolsos.diferencia > 0 && (
                  <button
                    type="button"
                    onClick={addDisbursementRow}
                    className="text-xs font-bold px-3 py-1.5 bg-amber-600 text-white rounded-xl hover:bg-amber-700 transition shrink-0"
                  >
                    Cubrir Restante ({formatPYG(summaryDesembolsos.diferencia)})
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        {/* PIE DE ACCIONES */}
        <div className="p-4 sm:p-5 border-t border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/60 flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs text-slate-500">
            {step === "step1_facturas" ? (
              <span>Paso 1: Podés guardar sólo el registro o continuar a liquidar.</span>
            ) : (
              <button
                type="button"
                onClick={() => setStep("step1_facturas")}
                className="text-slate-600 dark:text-slate-400 hover:text-rose-500 font-bold transition flex items-center gap-1 cursor-pointer"
              >
                ← Volver a Facturas
              </button>
            )}
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-200 dark:hover:bg-slate-800 transition"
            >
              Cancelar
            </button>

            {step === "step1_facturas" && (
              <>
                {!existingOrder && (
                  <button
                    type="button"
                    onClick={handleSaveOnlyRegister}
                    disabled={submitting}
                    className="px-4 py-2 rounded-xl text-xs font-bold bg-slate-200 dark:bg-slate-800 text-slate-800 dark:text-slate-200 hover:bg-slate-300 dark:hover:bg-slate-700 transition"
                    title="Crea la Orden de Pago en estado 'registrado' sin mover fondos todavía"
                  >
                    {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin inline mr-1" /> : null}
                    Guardar como Registrado (Paso 1)
                  </button>
                )}

                <button
                  type="button"
                  onClick={handleGoToStep2}
                  className="px-5 py-2 rounded-xl text-xs font-extrabold bg-gradient-to-r from-rose-600 to-orange-600 hover:from-rose-500 hover:to-orange-500 text-white shadow-md shadow-rose-500/20 transition flex items-center gap-1.5 cursor-pointer"
                >
                  <span>Continuar a Medios de Pago</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
              </>
            )}

            {step === "step2_desembolso" && (
              <button
                type="button"
                onClick={handleDisburseAndPay}
                disabled={submitting || !summaryDesembolsos.cuadra}
                className={`px-6 py-2.5 rounded-xl text-xs font-extrabold transition flex items-center gap-1.5 shadow-lg ${
                  summaryDesembolsos.cuadra && !submitting
                    ? "bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white shadow-emerald-500/25 cursor-pointer"
                    : "bg-slate-300 dark:bg-slate-800 text-slate-400 cursor-not-allowed"
                }`}
              >
                {submitting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Check className="w-4 h-4" />
                )}
                <span>Liquidar Pago ({formatPYG(summaryFacturas.neto)})</span>
              </button>
            )}
          </div>
        </div>

      </div>

      {/* MODAL IMPRESIÓN CHEQUE BANCO CONTINENTAL (EPSON LX-300+ ESC/P) */}
      <ImprimirChequeContinentalModal
        isOpen={showPrintModal}
        onClose={() => {
          setShowPrintModal(false)
          setChequeAImprimir(null)
        }}
        chequeData={chequeAImprimir}
      />
    </div>
  )
}
