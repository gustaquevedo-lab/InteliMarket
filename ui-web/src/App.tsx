import { lazy, Suspense, useEffect } from "react"
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom"
import { ThemeProvider } from "./context/ThemeContext"
import { AuthProvider, useAuth } from "./context/AuthContext"
import { FeatureProvider, useFeatures } from "./context/FeatureContext"
import { PermissionsProvider, usePermissions } from "./context/PermissionsContext"
import { OfflineProvider } from "./context/OfflineContext"
import { PWAUpdatePrompt } from "./components/PWAUpdatePrompt"
import Layout from "./components/Layout"
import ErrorBoundary from "./components/ErrorBoundary"

const Login = lazy(() => import("./pages/Login"))
const Dashboard = lazy(() => import("./pages/Dashboard"))
const DepositoDashboard = lazy(() => import("./pages/RoleDashboards").then(m => ({ default: m.DepositoDashboard })))
const AtencionClienteDashboard = lazy(() => import("./pages/RoleDashboards").then(m => ({ default: m.AtencionClienteDashboard })))
const SalonDashboard = lazy(() => import("./pages/RoleDashboards").then(m => ({ default: m.SalonDashboard })))
const MarketingPage = lazy(() => import("./pages/marketing/MarketingPage"))
const SifenPage = lazy(() => import("./pages/sifen/SifenPage"))
const InteliFactPage = lazy(() => import("./pages/sifen/InteliFactPage"))
const ProductsPage = lazy(() => import("./pages/products/ProductsPage"))
const InventoryPage = lazy(() => import("./pages/inventory/InventoryPage"))
const CustomersPage = lazy(() => import("./pages/customers/CustomersPage"))
const SalesPage = lazy(() => import("./pages/sales/SalesPage"))
const PurchasesPage = lazy(() => import("./pages/purchases/PurchasesPage"))
const ReportsPage = lazy(() => import("./pages/reports/ReportsPage"))
const ExecutiveReportPage = lazy(() => import("./pages/gerencial/ExecutiveReportPage"))
const SettingsPage = lazy(() => import("./pages/settings/SettingsPage"))
const AppsMovilesPage = lazy(() => import("./pages/apps/AppsMovilesPage"))
const POSPage = lazy(() => import("./pages/pos/POSPage"))
const SupervisorPage = lazy(() => import("./pages/pos/SupervisorPage"))
const CajaPage = lazy(() => import("./pages/caja/CajaPage"))
const AdminPage = lazy(() => import("./pages/admin/AdminPage"))
const VerticalsPage = lazy(() => import("./pages/admin/VerticalsPage"))
const SaludSistemaPage = lazy(() => import("./pages/salud/SaludSistemaPage"))
const PlataformaPage = lazy(() => import("./pages/plataforma/PlataformaPage"))
// const PagoparPage = lazy(() => import("./pages/pagopar/PagoparPage"))  // DESACTIVADO: sin credenciales reales, ver auditoria 2026-09-02
// const KuapayPage = lazy(() => import("./pages/kuapay/KuapayPage"))  // DESACTIVADO: sin credenciales reales, ver auditoria 2026-09-02
const SpiPage = lazy(() => import("./pages/spi/SpiPage"))
const BranchesPage = lazy(() => import("./pages/branches/BranchesPage"))
const CreditAccountsPage = lazy(() => import("./pages/credit-accounts/CreditAccountsPage"))
const LogisticsPage = lazy(() => import("./pages/logistics/LogisticsPage"))
const RiskAgentPage = lazy(() => import("./pages/risk-agent/RiskAgentPage"))
const SueldokPage = lazy(() => import("./pages/sueldok/SueldokPage"))
const ScalesPage = lazy(() => import("./pages/scales/ScalesPage"))
const PedidosCotizacionesPage = lazy(() => import("./pages/sales-orders/PedidosCotizacionesPage"))
const ReturnsPage = lazy(() => import("./pages/returns/ReturnsPage"))
const DiscountsPage = lazy(() => import("./pages/discounts/DiscountsPage"))
const CommissionsPage = lazy(() => import("./pages/commissions/CommissionsPage"))
const AccountsReceivablePage = lazy(() => import("./pages/accounts-receivable/AccountsReceivablePage"))
const FinanceAgentPage = lazy(() => import("./pages/finance-agent/FinanceAgentPage"))
const SalesAgentPage = lazy(() => import("./pages/sales-agent/SalesAgentPage"))
const MarketingAgentPage = lazy(() => import("./pages/marketing-agent/MarketingAgentPage"))
const RbacPage = lazy(() => import("./pages/rbac/RbacPage"))
const UsuariosPage = lazy(() => import("./pages/usuarios/UsuariosPage"))
const CrmPage = lazy(() => import("./pages/crm/CrmPage"))
const WhatsAppPage = lazy(() => import("./pages/whatsapp/WhatsAppPage"))
const NotificationsPage = lazy(() => import("./pages/notifications/NotificationsPage"))
const InteliEntregasPage = lazy(() => import("./pages/intelientregas/InteliEntregasPage"))
const DriverAppPage = lazy(() => import("./pages/driverapp/DriverAppPage"))
const ServiciosPage = lazy(() => import("./pages/servicios/ServiciosPage"))
const InteliContPage = lazy(() => import("./pages/intelicont/InteliContPage"))
const IntegrationsPage = lazy(() => import("./pages/integrations/IntegrationsPage"))
const GondolaPage = lazy(() => import("./pages/gondola/GondolaPage"))
const LabelsPage = lazy(() => import("./pages/labels/LabelsPage"))
const PromotionsPage = lazy(() => import("./pages/marketing/PromocionesPage"))
const CapturaCuponesPage = lazy(() => import("./pages/cupones/CapturaCuponesPage"))
const IntelliZappPage = lazy(() => import("./pages/intellizapp/IntelliZappPage"))
const ExpensesPage = lazy(() => import("./pages/expenses/ExpensesPage"))
const FinancialPage = lazy(() => import("./pages/financial/FinancialPage"))
const PayrollDossierPage = lazy(() => import("./pages/financial/PayrollDossierPage"))
const MonthlyClosingPage = lazy(() => import("./pages/financial/MonthlyClosingPage"))
const BancosPage = lazy(() => import("./pages/bancos/BancosPage"))
const SupplierContractsPage = lazy(() => import("./pages/supplier-contracts/SupplierContractsPage"))
const ChequesPage = lazy(() => import("./pages/cheques/ChequesPage"))
const PaymentsPage = lazy(() => import("./pages/payments/PaymentsPage"))
const SupplierLogin = lazy(() => import("./pages/supplier-portal/SupplierLogin"))
const SupplierDashboard = lazy(() => import("./pages/supplier-portal/SupplierDashboard"))
const CustomerAgreementsPage = lazy(() => import("./pages/customer-agreements/CustomerAgreementsPage"))
const CarniceriaDespostePage = lazy(() => import("./pages/operations/CarniceriaDespostePage"))
const VerduleriaFrescosPage = lazy(() => import("./pages/operations/VerduleriaFrescosPage"))
const PanaderiaRotiseriaPage = lazy(() => import("./pages/operations/PanaderiaRotiseriaPage"))
const HaccpPage = lazy(() => import("./pages/operations/HaccpPage"))
const EquipmentPage = lazy(() => import("./pages/operations/EquipmentPage"))
const SalonOperacionesPwaPage = lazy(() => import("./pages/operations/SalonOperacionesPwaPage"))
const ConteoVencimientosPage = lazy(() => import("./pages/inventory-count/ConteoVencimientosPage"))
const DepositoRecepcionPage = lazy(() => import("./pages/operations/DepositoRecepcionPage"))
const CarniceriaTvDigitalPage = lazy(() => import("./pages/kiosk/CarniceriaTvDigitalPage"))
const DsdPage = lazy(() => import("./pages/operations/DsdPage"))
const EslPage = lazy(() => import("./pages/operations/EslPage"))
const PriceCheckerKioskPage = lazy(() => import("./pages/kiosk/PriceCheckerKioskPage"))
const SelfCheckoutPage = lazy(() => import("./pages/pos/SelfCheckoutPage"))
const TransferenciasPage = lazy(() => import("./pages/inventory/TransferenciasPage"))
const BovedaPage = lazy(() => import("./pages/caja/BovedaPage"))
const VouchersPage = lazy(() => import("./pages/vouchers/VouchersPage"))
const EdgeAgentPage = lazy(() => import("./pages/pos/EdgeAgentPage"))
const SellersPage = lazy(() => import("./pages/sellers/SellersPage"))
const MapaPage = lazy(() => import("./pages/mapa-tiempo-real/MapaPage"))
const RutasPage = lazy(() => import("./pages/rutas/RutasPage"))
const VisitasPage = lazy(() => import("./pages/visitas/VisitasPage"))
const GeocercasPage = lazy(() => import("./pages/geocercas/GeocercasPage"))
const InventoryAdvancedPage = lazy(() => import("./pages/inventory/InventoryAdvancedPage"))
const IntegratedFinancePage = lazy(() => import("./pages/integrated-finance/IntegratedFinancePage"))
const DemandForecastPage = lazy(() => import("./pages/demand-forecast/DemandForecastPage"))
const AutoReplenishPage = lazy(() => import("./pages/inventory/AutoReplenishPage"))
const IntelligentRoutingPage = lazy(() => import("./pages/intelligent-routing/IntelligentRoutingPage"))
const OportunidadesPage = lazy(() => import("./pages/comerciales/OportunidadesPage"))
const ColdChainPage = lazy(() => import("./pages/cold-chain/ColdChainPage"))
const AsistenteVirtualPage = lazy(() => import("./pages/asistente-virtual/AsistenteVirtualPage"))
const ClientesPage = lazy(() => import("./pages/clientes/ClientesPage"))
const ScanAndGoPage = lazy(() => import("./pages/scanandgo/ScanAndGoPage"))
const Customer360Page = lazy(() => import("./pages/customer360/Customer360Page"))
const SchedulePage = lazy(() => import("./pages/schedule/SchedulePage"))
const ProductividadPage = lazy(() => import("./pages/productividad/ProductividadPage"))
const CapacitacionPage = lazy(() => import("./pages/capacitacion/CapacitacionPage"))
const PyGDiarioPage = lazy(() => import("./pages/pyg-diario/PyGDiarioPage"))
const ShrinkagePage = lazy(() => import("./pages/shrinkage/ShrinkagePage"))
const ForecastAvanzadoPage = lazy(() => import("./pages/forecast-avanzado/ForecastAvanzadoPage"))
const BenchmarkingPage = lazy(() => import("./pages/benchmarking/BenchmarkingPage"))
const EcommerceSmPage = lazy(() => import("./pages/ecommerce-sm/EcommerceSmPage"))
const SuscripcionesPage = lazy(() => import("./pages/suscripciones/SuscripcionesPage"))
const RetailPage = lazy(() => import("./pages/retail/RetailPage"))
const EcommerceLogin = lazy(() => import("./pages/ecommerce/EcommerceLogin"))
const EcommerceRegister = lazy(() => import("./pages/ecommerce/EcommerceRegister"))
const EcommerceCatalog = lazy(() => import("./pages/ecommerce/EcommerceCatalog"))
const EcommerceProductDetail = lazy(() => import("./pages/ecommerce/EcommerceProductDetail"))
const EcommerceCart = lazy(() => import("./pages/ecommerce/EcommerceCart"))
const EcommerceCheckout = lazy(() => import("./pages/ecommerce/EcommerceCheckout"))
const EcommerceOrders = lazy(() => import("./pages/ecommerce/EcommerceOrders"))
const EcommerceOrderDetail = lazy(() => import("./pages/ecommerce/EcommerceOrderDetail"))
const VerificarReciboPage = lazy(() => import("./pages/public/VerificarReciboPage"))
// === BEGIN E-PIX EXPERIMENT (REMOVER BLOQUE COMPLETO) ===
const EpixValidatorPage = lazy(() => import("./pages/epix/EpixValidatorPage"))
// === END E-PIX EXPERIMENT ===

const VariantsPage = lazy(() => import("./pages/variants/VariantsPage"))
const KitsPage = lazy(() => import("./pages/kits/KitsPage"))
const PriceListsPage = lazy(() => import("./pages/price-lists/PriceListsPage"))
const ImportsPage = lazy(() => import("./pages/imports/ImportsPage"))
const EmailPage = lazy(() => import("./pages/email/EmailPage"))
const BancardPage = lazy(() => import("./pages/bancard/BancardPage"))
// const DinelcoPage = lazy(() => import("./pages/dinelco/DinelcoPage"))  // DESACTIVADO: checkout viejo apuntando a un host fantasma -- el terminal fisico real de Dinelco va por electron/dinelco-client.cjs, no toca esta pagina. Ver auditoria 2026-09-02
const LoyaltyPage = lazy(() => import("./pages/loyalty/LoyaltyPage"))
const PortalPage = lazy(() => import("./pages/portal/PortalPage"))
const SifenAvanzadoPage = lazy(() => import("./pages/sifen-avanzado/SifenAvanzadoPage"))
const SupplierPortalHubPage = lazy(() => import("./pages/supplier-portal/SupplierPortalHubPage"))
const ManualPage = lazy(() => import("./pages/manual/ManualPage"))

function PageLoader() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-body-light dark:bg-body-dark">
      <div className="flex flex-col items-center gap-3">
        <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin" />
        <p className="text-sm text-gray-400 animate-pulse">Cargando...</p>
      </div>
    </div>
  )
}

// Roles que existen para una sola pantalla. El menu del ERP no filtra por rol
// --solo lo muestra como etiqueta-- asi que sin esto un etiquetador entraria y
// veria todo el sistema. Se lo manda a su estacion y no sale de ahi.
const ROL_A_ESTACION: Record<string, string> = {
  etiquetador: "/etiquetas-gondola",
}

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <PageLoader />
  if (!user) return <Navigate to="/login" replace />
  const estacion = ROL_A_ESTACION[(user as any)?.rol]
  if (estacion && window.location.pathname !== estacion) {
    return <Navigate to={estacion} replace />
  }
  return <>{children}</>
}

function SuperadminRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth()
  if (loading) return <PageLoader />
  if (!user?.is_superadmin) return <Navigate to="/" replace />
  return <>{children}</>
}

function FeatureRoute({ feature, children }: { feature: string; children: React.ReactNode }) {
  const { hasFeature, loading } = useFeatures()
  if (loading) return <PageLoader />
  if (!hasFeature(feature)) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-body-light dark:bg-body-dark">
        <div className="text-center p-8 animate-fade-in">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-gray-100 dark:bg-gray-800 flex items-center justify-center">
            <span className="text-2xl">🔒</span>
          </div>
          <h2 className="text-xl font-bold text-gray-900 dark:text-white mb-2">Módulo no habilitado</h2>
          <p className="text-gray-500 dark:text-gray-400 max-w-xs mx-auto">
            Este módulo no está disponible en tu plan actual.
          </p>
        </div>
      </div>
    )
  }
  return <>{children}</>
}

function PermissionRoute({ permission, anyPermission, children }: { permission?: string; anyPermission?: string[]; children: React.ReactNode }) {
  const { hasPermission, hasAnyPermission, loading } = usePermissions()
  if (loading) return <PageLoader />
  const allowed = permission ? hasPermission(permission) : anyPermission ? hasAnyPermission(...anyPermission) : true
  if (!allowed) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-body-light dark:bg-body-dark">
        <div className="text-center p-8 animate-fade-in">
          <div className="w-16 h-16 mx-auto mb-4 rounded-2xl bg-gray-100 dark:bg-gray-800 flex items-center justify-center">
            <span className="text-2xl">🔒</span>
          </div>
          <h2 className="text-xl font-bold text-gray-900 dark:text-white mb-2">No tenés acceso a este módulo</h2>
          <p className="text-gray-500 dark:text-gray-400 max-w-xs mx-auto">
            Tu rol no incluye permiso para esta pantalla. Si creés que deberías tenerlo, pedile a un administrador que te lo asigne desde Permisos & Roles.
          </p>
        </div>
      </div>
    )
  }
  return <>{children}</>
}

// Fase 4 del plan de roles: cada rol operativo nuevo aterriza en un panel
// con los KPI de su propio trabajo, en vez del Panel de Control Estrategico
// completo (ventas/margen/caja consolidados) que no es su tarea diaria.
// Administrador y cualquier rol sin match especifico siguen viendo el panel
// completo de siempre -- esto no le saca nada a nadie, solo agrega vistas
// mas utiles para los 3 roles nuevos.
function DashboardRouter() {
  const { isAdministrador, hasPermission, hasAnyPermission, loading } = usePermissions()
  if (loading) return <PageLoader />
  if (!isAdministrador) {
    if (hasPermission("salon:manage")) return <Suspense fallback={<PageLoader />}><SalonDashboard /></Suspense>
    if (hasPermission("inventory:adjust")) return <Suspense fallback={<PageLoader />}><DepositoDashboard /></Suspense>
    if (hasAnyPermission("crm:update", "crm:campaigns")) return <Suspense fallback={<PageLoader />}><AtencionClienteDashboard /></Suspense>
  }
  return <Suspense fallback={<PageLoader />}><Dashboard /></Suspense>
}

function AuditoriaPage() {
  return (
    <div style={{ position: "fixed", inset: 0, width: "100vw", height: "100vh", zIndex: 99999, background: "#020617" }}>
      <iframe
        src="/auditoria/index.html"
        title="Auditor de Precios & Rentabilidad"
        style={{ width: "100%", height: "100%", border: "none" }}
      />
    </div>
  )
}

function AppRoutes() {
  const isElectron = typeof window !== "undefined" && !!(window as any).electronAPI
  return (
    <Routes>
      <Route path="/auditoria" element={<AuditoriaPage />} />
      <Route path="/auditoria/index.html" element={<AuditoriaPage />} />
      <Route path="/login" element={<Suspense fallback={<PageLoader />}><Login /></Suspense>} />
      <Route path="/portal/proveedores/login" element={<Suspense fallback={<PageLoader />}><SupplierLogin /></Suspense>} />
      <Route path="/portal/proveedores/dashboard" element={<Suspense fallback={<PageLoader />}><SupplierDashboard /></Suspense>} />
      <Route path="/driver-app" element={<Suspense fallback={<PageLoader />}><DriverAppPage /></Suspense>} />
      <Route path="/tienda" element={<Suspense fallback={<PageLoader />}><EcommerceCatalog /></Suspense>} />
      <Route path="/tienda/login" element={<Suspense fallback={<PageLoader />}><EcommerceLogin /></Suspense>} />
      <Route path="/tienda/registro" element={<Suspense fallback={<PageLoader />}><EcommerceRegister /></Suspense>} />
      <Route path="/tienda/producto/:id" element={<Suspense fallback={<PageLoader />}><EcommerceProductDetail /></Suspense>} />
      <Route path="/tienda/carrito" element={<Suspense fallback={<PageLoader />}><EcommerceCart /></Suspense>} />
      <Route path="/tienda/checkout" element={<Suspense fallback={<PageLoader />}><EcommerceCheckout /></Suspense>} />
      <Route path="/tienda/pedidos" element={<Suspense fallback={<PageLoader />}><EcommerceOrders /></Suspense>} />
      <Route path="/tienda/pedido/:id" element={<Suspense fallback={<PageLoader />}><EcommerceOrderDetail /></Suspense>} />
      <Route path="/tienda/dashboard" element={<Suspense fallback={<PageLoader />}><EcommerceOrders /></Suspense>} />
      <Route path="/verificador" element={<Suspense fallback={<PageLoader />}><PriceCheckerKioskPage /></Suspense>} />
      <Route path="/consulta-precios" element={<Suspense fallback={<PageLoader />}><PriceCheckerKioskPage /></Suspense>} />
      <Route path="/kiosk/verificador-precios" element={<Suspense fallback={<PageLoader />}><PriceCheckerKioskPage /></Suspense>} />
      <Route path="/verificar-recibo" element={<Suspense fallback={<PageLoader />}><VerificarReciboPage /></Suspense>} />
      <Route path="/verificar-recibo/:paymentId" element={<Suspense fallback={<PageLoader />}><VerificarReciboPage /></Suspense>} />
      {/* === BEGIN E-PIX EXPERIMENT (REMOVER BLOQUE COMPLETO) === */}
      <Route path="/epix" element={<Suspense fallback={<PageLoader />}><EpixValidatorPage /></Suspense>} />
      <Route path="/api/v1/plugpay/epix/app/:appKey" element={<Suspense fallback={<PageLoader />}><EpixValidatorPage /></Suspense>} />
      {/* === END E-PIX EXPERIMENT === */}
      <Route path="/tv/carniceria" element={<Suspense fallback={<PageLoader />}><CarniceriaTvDigitalPage /></Suspense>} />
      <Route path="/kiosk/carniceria-tv" element={<Suspense fallback={<PageLoader />}><CarniceriaTvDigitalPage /></Suspense>} />

      <Route path="/operaciones-salon" element={<Suspense fallback={<PageLoader />}><SalonOperacionesPwaPage /></Suspense>} />
      <Route path="/conteo-vencimientos" element={<Suspense fallback={<PageLoader />}><ConteoVencimientosPage /></Suspense>} />
      <Route path="/deposito" element={<Suspense fallback={<PageLoader />}><DepositoRecepcionPage /></Suspense>} />
      <Route path="/dock" element={<Navigate to="/deposito" replace />} />
      <Route path="/pos" element={<ProtectedRoute><Suspense fallback={<PageLoader />}><POSPage /></Suspense></ProtectedRoute>} />
      {/* Estacion dedicada: pantalla completa, sin el menu del ERP */}
      <Route path="/etiquetas-gondola" element={<ProtectedRoute><Suspense fallback={<PageLoader />}><GondolaPage /></Suspense></ProtectedRoute>} />
      <Route path="/supervisor" element={<Suspense fallback={<PageLoader />}><SupervisorPage /></Suspense>} />
      <Route path="/pos/supervisor" element={<Navigate to="/supervisor" replace />} />
      <Route
        path="/"
        element={
          <ProtectedRoute>
            <Layout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to={isElectron ? "/pos" : "/dashboard"} replace />} />
        {[
          ["dashboard", <DashboardRouter />],
          ["self-checkout", <SelfCheckoutPage />],
          ["boveda", <BovedaPage />],
          ["vales", <VouchersPage />],
          ["convenios", <VouchersPage />],
          ["edge-agent", <EdgeAgentPage />],
          ["sales", <SalesPage />],
          ["products", <ProductsPage />],
          ["purchases", <PurchasesPage />],
          ["etiquetas", <LabelsPage />],
          ["customers", <CustomersPage />],
          ["reports", <ReportsPage />],
          ["gerencial", <ExecutiveReportPage />],
          ["settings", <SettingsPage />],
          ["apps-moviles", <AppsMovilesPage />],
          ["apps", <Navigate to="/apps-moviles" replace />],
          ["sifen", <SifenPage />],
          ["facturacion-electronica", <InteliFactPage />],
          ["caja", <CajaPage />],
          ["admin", <AdminPage />],
          ["admin/verticals", <VerticalsPage />],
          ["salud-sistema", <SaludSistemaPage />],
          ["plataforma", <SuperadminRoute><PlataformaPage /></SuperadminRoute>],
          ["audit", <RiskAgentPage />],
          ["quotes", <PedidosCotizacionesPage />],
          ["sales-orders", <PedidosCotizacionesPage />],
          ["returns", <ReturnsPage />],
          ["discounts", <DiscountsPage />],
          ["commissions", <CommissionsPage />],
          ["accounts-receivable", <AccountsReceivablePage />],
          ["finance-agent", <FinanceAgentPage />],
          ["sales-agent", <SalesAgentPage />],
          ["marketing-agent", <MarketingAgentPage />],
          ["notifications", <NotificationsPage />],
          ["intelicont", <InteliContPage />],
          ["integrations", <Navigate to="/reports?tab=medios_pago" replace />],
          ["sueldok", <SueldokPage />],
          ["promociones", <PromotionsPage />],
          ["cupones", <CapturaCuponesPage />],
          ["marketing/cupones", <CapturaCuponesPage />],
          ["intellizapp", <WhatsAppPage />],
          ["whatsapp", <WhatsAppPage />],
          ["gastos", <ExpensesPage />],
          ["expenses", <ExpensesPage />],
          ["financiero", <FinancialPage />],
          ["financiero/cierre-mensual", <MonthlyClosingPage />],
          ["cierre-mensual", <MonthlyClosingPage />],
          ["financiero/expediente-nomina", <PayrollDossierPage />],
          ["financiero/expediente-nomina/:id", <PayrollDossierPage />],
          ["sueldok/expediente-nomina", <PayrollDossierPage />],
          ["sueldok/expediente-nomina/:id", <PayrollDossierPage />],
          ["bancos", <BancosPage />],
          ["cheques", <ChequesPage />],
          ["payments", <PaymentsPage />],
          ["contratos-proveedores", <SupplierContractsPage />],
          ["portal/proveedores", <SupplierPortalHubPage />],
          ["acuerdos-clientes", <CustomerAgreementsPage />],
          ["sellers", <SellersPage />],
          ["mapa-tiempo-real", <MapaPage />],
          ["rutas", <RutasPage />],
          ["visitas", <VisitasPage />],
          ["geocercas", <GeocercasPage />],
        ].map(([path, el]) => (
          <Route key={path as string} path={path as string} element={<Suspense fallback={<PageLoader />}>{el as React.ReactNode}</Suspense>} />
        ))}
        <Route path="inventory" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="inventory:adjust"><InventoryPage /></PermissionRoute></Suspense>} />
        <Route path="transferencias" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="inventory:transfer"><TransferenciasPage /></PermissionRoute></Suspense>} />
        <Route path="crm" element={<Suspense fallback={<PageLoader />}><PermissionRoute anyPermission={["crm:update", "crm:campaigns"]}><CrmPage /></PermissionRoute></Suspense>} />
        {/* <Route path="pagopar" .../> DESACTIVADO: sin credenciales reales, un typo en enabled_features podia exponer un checkout que parece real y no lo es. Ver auditoria 2026-09-02 */}
        {/* <Route path="kuapay" .../> DESACTIVADO: sin credenciales reales. Ver auditoria 2026-09-02 */}
        <Route path="spi" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="spi"><SpiPage /></FeatureRoute></Suspense>} />
        <Route path="branches" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="branches"><BranchesPage /></FeatureRoute></Suspense>} />
        <Route path="credit-accounts" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="credit_accounts"><CreditAccountsPage /></FeatureRoute></Suspense>} />
        <Route path="logistics" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="logistics"><LogisticsPage /></FeatureRoute></Suspense>} />
        <Route path="rbac" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="rbac"><RbacPage /></FeatureRoute></Suspense>} />
        <Route path="usuarios" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="rbac"><UsuariosPage /></FeatureRoute></Suspense>} />
        <Route path="intelientregas" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="intelientregas"><InteliEntregasPage /></FeatureRoute></Suspense>} />
        <Route path="servicios" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="servicios"><ServiciosPage /></FeatureRoute></Suspense>} />
        <Route path="operaciones-salon" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><SalonOperacionesPwaPage /></PermissionRoute></Suspense>} />
        <Route path="conteo-vencimientos" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="inventory:cycle_count"><ConteoVencimientosPage /></PermissionRoute></Suspense>} />
        <Route path="deposito" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="purchases:receive"><DepositoRecepcionPage /></PermissionRoute></Suspense>} />
        <Route path="desposte" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><CarniceriaDespostePage /></PermissionRoute></Suspense>} />
        <Route path="frescos" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><VerduleriaFrescosPage /></PermissionRoute></Suspense>} />
        <Route path="panaderia-rotiseria" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><PanaderiaRotiseriaPage /></PermissionRoute></Suspense>} />
        <Route path="haccp" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><HaccpPage /></PermissionRoute></Suspense>} />
        <Route path="equipos-mantenimiento" element={<Suspense fallback={<PageLoader />}><PermissionRoute permission="salon:manage"><EquipmentPage /></PermissionRoute></Suspense>} />
        <Route path="dsd" element={<Suspense fallback={<PageLoader />}><DsdPage /></Suspense>} />
        <Route path="esl" element={<Suspense fallback={<PageLoader />}><EslPage /></Suspense>} />
        <Route path="escalas" element={<Suspense fallback={<PageLoader />}><ScalesPage /></Suspense>} />
        <Route path="advanced-inventory" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="advanced_inventory"><PermissionRoute permission="inventory:cycle_count"><InventoryAdvancedPage /></PermissionRoute></FeatureRoute></Suspense>} />
        <Route path="integrated-finance" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="integrated_finance"><IntegratedFinancePage /></FeatureRoute></Suspense>} />
        <Route path="smart-pricing" element={<Navigate to="/price-lists" replace />} />
        <Route path="demand-forecast" element={<Suspense fallback={<PageLoader />}><DemandForecastPage /></Suspense>} />
        <Route path="auto-replenish" element={<Suspense fallback={<PageLoader />}><AutoReplenishPage /></Suspense>} />
        <Route path="intelligent-routing" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="intelligent_routing"><IntelligentRoutingPage /></FeatureRoute></Suspense>} />
        <Route path="oportunidades" element={<Suspense fallback={<PageLoader />}><OportunidadesPage /></Suspense>} />
        <Route path="cold-chain" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="cold_chain"><ColdChainPage /></FeatureRoute></Suspense>} />
        <Route path="asistente-virtual" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="asistente_virtual"><AsistenteVirtualPage /></FeatureRoute></Suspense>} />
        <Route path="clientes" element={<Suspense fallback={<PageLoader />}><ClientesPage /></Suspense>} />
        <Route path="scanandgo" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="scanandgo"><ScanAndGoPage /></FeatureRoute></Suspense>} />
        <Route path="customer360" element={<Suspense fallback={<PageLoader />}><Customer360Page /></Suspense>} />
        <Route path="schedule" element={<Suspense fallback={<PageLoader />}><SchedulePage /></Suspense>} />
        <Route path="productividad" element={<Suspense fallback={<PageLoader />}><ProductividadPage /></Suspense>} />
        <Route path="capacitacion" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="capacitacion"><CapacitacionPage /></FeatureRoute></Suspense>} />
        <Route path="pyg-diario" element={<Suspense fallback={<PageLoader />}><PyGDiarioPage /></Suspense>} />
        <Route path="shrinkage" element={<Suspense fallback={<PageLoader />}><ShrinkagePage /></Suspense>} />
        <Route path="forecast-avanzado" element={<Suspense fallback={<PageLoader />}><ForecastAvanzadoPage /></Suspense>} />
        <Route path="benchmarking" element={<Suspense fallback={<PageLoader />}><BenchmarkingPage /></Suspense>} />
        <Route path="ecommerce-sm" element={<Suspense fallback={<PageLoader />}><EcommerceSmPage /></Suspense>} />
        <Route path="suscripciones" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="suscripciones"><SuscripcionesPage /></FeatureRoute></Suspense>} />
        <Route path="retail" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="retail"><RetailPage /></FeatureRoute></Suspense>} />
        <Route path="sifen-avanzado" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="sifen_avanzado"><SifenAvanzadoPage /></FeatureRoute></Suspense>} />
        <Route path="variants" element={<Navigate to="/products?tab=variantes" replace />} />
        <Route path="kits" element={<Suspense fallback={<PageLoader />}><KitsPage /></Suspense>} />
        <Route path="price-lists" element={<Suspense fallback={<PageLoader />}><PriceListsPage /></Suspense>} />
        <Route path="imports" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="imports"><ImportsPage /></FeatureRoute></Suspense>} />
        <Route path="email" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="email"><EmailPage /></FeatureRoute></Suspense>} />
        <Route path="bancard" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="bancard"><BancardPage /></FeatureRoute></Suspense>} />
        {/* <Route path="dinelco" .../> DESACTIVADO: checkout viejo sin credenciales, distinto del terminal fisico real (electron/dinelco-client.cjs). Ver auditoria 2026-09-02 */}
        <Route path="loyalty" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="loyalty"><LoyaltyPage /></FeatureRoute></Suspense>} />
        <Route path="tarjetas-extra-club" element={<Navigate to="/crm?tab=tarjetas" replace />} />
        <Route path="portal" element={<Suspense fallback={<PageLoader />}><FeatureRoute feature="portal"><PortalPage /></FeatureRoute></Suspense>} />
        <Route path="manual" element={<Suspense fallback={<PageLoader />}><ManualPage /></Suspense>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  // Política Canónica Universal: Textos en MAYÚSCULAS en inputs y textareas (ERP y POS)
  useEffect(() => {
    const handleGlobalInput = (e: Event) => {
      const target = e.target as HTMLInputElement | HTMLTextAreaElement;
      if (!target || !(target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement)) return;

      const isPasswordInput =
        target.type === "password" ||
        target.name === "password" ||
        target.name?.toLowerCase().includes("password") ||
        target.name?.toLowerCase().includes("pin") ||
        target.name?.toLowerCase().includes("clave") ||
        target.getAttribute("data-keep-case") === "true" ||
        target.classList.contains("keep-case") ||
        target.getAttribute("autocomplete") === "current-password" ||
        target.getAttribute("autocomplete") === "new-password" ||
        target.placeholder?.toLowerCase().includes("contraseña") ||
        target.placeholder?.toLowerCase().includes("clave") ||
        target.placeholder?.toLowerCase().includes("pin");

      if (
        isPasswordInput ||
        target.type === "email" ||
        target.type === "file" ||
        target.type === "checkbox" ||
        target.type === "radio" ||
        target.type === "range" ||
        target.type === "color" ||
        target.classList.contains("keep-case") ||
        target.getAttribute("data-keep-case") === "true"
      ) {
        return;
      }

      const val = target.value;
      if (typeof val !== "string") return;
      const upper = val.toUpperCase();
      if (val !== upper) {
        const start = target.selectionStart;
        const end = target.selectionEnd;

        const proto = target instanceof HTMLInputElement ? window.HTMLInputElement.prototype : window.HTMLTextAreaElement.prototype;
        const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
        if (setter) {
          setter.call(target, upper);
        } else {
          target.value = upper;
        }
        if (start !== null && end !== null) {
          try {
            target.setSelectionRange(start, end);
          } catch {
            // Algunos tipos de inputs numéricos o especiales no soportan setSelectionRange
          }
        }
      }
    };

    window.addEventListener("input", handleGlobalInput, true);
    return () => window.removeEventListener("input", handleGlobalInput, true);
  }, []);

  return (
    <ThemeProvider>
      <AuthProvider>
        <FeatureProvider>
          <PermissionsProvider>
            <OfflineProvider>
              <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
                <PWAUpdatePrompt />
                <ErrorBoundary>
                  <AppRoutes />
                </ErrorBoundary>
              </BrowserRouter>
            </OfflineProvider>
          </PermissionsProvider>
        </FeatureProvider>
      </AuthProvider>
    </ThemeProvider>
  )
}
