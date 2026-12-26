import { useState, useEffect } from "react"
import {
  BookOpen, GraduationCap, Users, BarChart3, CheckCircle2, Clock,
  AlertTriangle, FileText, Play, HelpCircle, Award, Loader2, RefreshCcw,
  ChevronRight, Search, Filter, Plus, X, Sparkles, ShieldCheck, CheckCircle
} from "lucide-react"
import { api } from "../../api/index"

const COMPANY_ID = "00000000-0000-0000-0000-000000000010"

export default function CapacitacionPage() {
  const [tab, setTab] = useState("dashboard")

  return (
    <div className="space-y-6">
      {/* ── COMMAND DECK HERO HEADER ── */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950/90 text-white p-7 border border-indigo-500/20 shadow-2xl shadow-indigo-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-indigo-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-violet-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-indigo-600 to-violet-500 border border-indigo-400/30 text-white flex items-center justify-center shadow-lg shadow-indigo-500/25">
                  <GraduationCap className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-emerald-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-indigo-400 uppercase bg-indigo-500/10 px-2.5 py-0.5 rounded-md border border-indigo-500/20">
                    GESTIÓN DE TALENTO & CERTIFICACIONES
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Capacitación, Onboarding & Certificaciones
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Inducción de cajeros, manipulación bromatológica INAN/HACCP, calibración de balanzas y prevención de pérdidas
                </p>
              </div>
            </div>

          </div>
        </div>
      </div>

      {/* ── TABS NAVIGATION ── */}
      <div className="bg-slate-100 dark:bg-slate-800/80 backdrop-blur-md p-1.5 rounded-2xl border border-slate-200 dark:border-slate-700/80 flex flex-wrap gap-1.5 shadow-sm">
        {[
          { key: "dashboard", label: "Dashboard Ejecutivo", icon: BarChart3 },
          { key: "courses", label: "Catálogo de Cursos & Módulos", icon: BookOpen },
          { key: "assignments", label: "Asignaciones & Avance", icon: Users },
          { key: "certificates", label: "Certificados & Carnets INAN", icon: Award },
        ].map((t) => {
          const Icon = t.icon
          const isActive = tab === t.key
          return (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={`flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold transition-all duration-200 active:scale-95 ${
                isActive
                  ? "bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-md shadow-indigo-600/30 font-black"
                  : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-white hover:bg-white/50 dark:hover:bg-slate-700/50"
              }`}
            >
              <Icon className={`w-4 h-4 ${isActive ? "text-white" : "text-slate-400"}`} />
              {t.label}
            </button>
          )
        })}
      </div>

      {tab === "dashboard" && <DashboardTab />}
      {tab === "courses" && <CoursesTab />}
      {tab === "assignments" && <AssignmentsTab />}
      {tab === "certificates" && <CertificatesTab />}
    </div>
  )
}

function Spinner() { return <Loader2 className="w-5 h-5 animate-spin text-indigo-500" /> }

function KpiCard({ icon: Icon, label, value, sub, color = "indigo" }: any) {
  const colors: Record<string, { bg: string; text: string; ring: string }> = {
    blue: { bg: "bg-blue-500/10", text: "text-blue-600 dark:text-blue-400", ring: "border-blue-500/20" },
    indigo: { bg: "bg-indigo-500/10", text: "text-indigo-600 dark:text-indigo-400", ring: "border-indigo-500/20" },
    green: { bg: "bg-emerald-500/10", text: "text-emerald-600 dark:text-emerald-400", ring: "border-emerald-500/20" },
    yellow: { bg: "bg-amber-500/10", text: "text-amber-600 dark:text-amber-400", ring: "border-amber-500/20" },
    purple: { bg: "bg-purple-500/10", text: "text-purple-600 dark:text-purple-400", ring: "border-purple-500/20" },
  }
  const theme = colors[color] || colors.indigo

  return (
    <div className="bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-800 p-5 shadow-lg relative overflow-hidden group hover:border-indigo-500/40 transition">
      <div className="flex items-center gap-4">
        <div className={`p-3 rounded-2xl ${theme.bg} ${theme.text} border ${theme.ring} shadow-sm group-hover:scale-105 transition-transform`}>
          <Icon className="w-6 h-6" />
        </div>
        <div>
          <p className="text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">{label}</p>
          <p className="text-xl font-black font-mono text-slate-900 dark:text-white mt-0.5">{value ?? "—"}</p>
          {sub && <p className="text-xs font-semibold text-slate-500 dark:text-slate-400 mt-0.5">{sub}</p>}
        </div>
      </div>
    </div>
  )
}

// ===== DASHBOARD =====

function DashboardTab() {
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.capacitacion.getDashboard(COMPANY_ID).then(setData).catch(() => {}).finally(() => setLoading(false))
  }, [])

  if (loading) return <div className="flex justify-center py-16"><Spinner /></div>

  const complianceData: any[] = data?.compliance_by_area || []
  const mostAssigned: any[] = data?.most_assigned_courses || []

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard icon={BookOpen} label="Cursos Activos" value={data?.total_courses ?? "-"} color="blue" />
        <KpiCard icon={Users} label="Asignaciones Activas" value={data?.total_assignments ?? "-"} color="indigo" />
        <KpiCard icon={GraduationCap} label="Colaboradores Certificados" value={data?.certified_employees ?? "-"} color="green" />
        <KpiCard icon={Clock} label="En Curso / Pendientes" value={data?.pending_employees ?? "-"} sub={data?.avg_progress_pct != null ? `${data.avg_progress_pct}% avance` : undefined} color="yellow" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 p-6 shadow-xl space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
            <h3 className="text-sm font-black text-slate-900 dark:text-white uppercase tracking-wider flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-500" />
              Cumplimiento por sección
            </h3>
          </div>
          <div className="space-y-4">
            {complianceData.length === 0 && <p className="text-xs text-gray-400">Sin datos de cumplimiento.</p>}
            {complianceData.map((a: any, i: number) => (
              <div key={i} className="space-y-1.5">
                <div className="flex justify-between text-xs font-bold">
                  <span className="text-slate-700 dark:text-slate-300 capitalize">{a.area}</span>
                  <span className="font-mono text-indigo-600 dark:text-indigo-400">{a.completed}/{a.total} ({a.pct}%)</span>
                </div>
                <div className="h-2.5 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden p-0.5 border border-slate-200/50 dark:border-slate-700/50">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      a.pct >= 90 ? "bg-gradient-to-r from-emerald-500 to-teal-400" :
                      a.pct >= 75 ? "bg-gradient-to-r from-indigo-500 to-blue-500" :
                      "bg-gradient-to-r from-amber-500 to-orange-500"
                    }`}
                    style={{ width: `${a.pct}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 p-6 shadow-xl space-y-4">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3">
            <h3 className="text-sm font-black text-slate-900 dark:text-white uppercase tracking-wider flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-amber-500" />
              Cursos Críticos de Operación
            </h3>
            <span className="text-xs font-mono text-slate-400">Asignaciones</span>
          </div>
          <div className="space-y-3">
            {mostAssigned.length === 0 && <p className="text-xs text-gray-400">Sin asignaciones.</p>}
            {mostAssigned.map((c: any, i: number) => (
              <div key={i} className="flex items-center justify-between p-3 rounded-2xl bg-slate-50 dark:bg-slate-800/60 border border-slate-200/60 dark:border-slate-700/60 text-xs">
                <div className="flex items-center gap-2.5">
                  <div className="w-6 h-6 rounded-lg bg-indigo-500/10 text-indigo-500 flex items-center justify-center font-bold font-mono text-[11px]">
                    {i + 1}
                  </div>
                  <span className="font-bold text-slate-800 dark:text-slate-200">{c.title}</span>
                </div>
                <span className="px-2.5 py-1 rounded-full text-xs font-black font-mono bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300">
                  {c.count} pers.
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>

    </div>
  )
}

// ===== COURSES =====

function CoursesTab() {
  const [courses, setCourses] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.capacitacion.listCourses(COMPANY_ID).then(setCourses).catch(() => {}).finally(() => setLoading(false))
  }, [])


  if (loading) return <div className="flex justify-center py-16"><Spinner /></div>

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
      {courses.length === 0 && <p className="text-xs text-gray-400">No hay cursos cargados.</p>}
      {courses.map((c: any) => (
        <div key={c.id} className="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 p-6 shadow-xl hover:border-indigo-500/40 hover:shadow-2xl transition flex flex-col justify-between group">
          <div>
            <div className="flex items-start justify-between gap-3 mb-3">
              <h3 className="text-sm font-black text-slate-900 dark:text-white group-hover:text-indigo-600 dark:group-hover:text-indigo-400 transition leading-snug">
                {c.title}
              </h3>
              {c.is_mandatory && (
                <span className="text-[10px] bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20 px-2 py-0.5 rounded-full font-black flex-shrink-0">
                  OBLIGATORIO
                </span>
              )}
            </div>
            {c.description && (
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-4 line-clamp-3 leading-relaxed">
                {c.description}
              </p>
            )}
            <div className="flex flex-wrap gap-1.5 mb-4">
              {c.category && (
                <span className="text-[10px] font-bold bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 px-2.5 py-0.5 rounded-lg">
                  {c.category}
                </span>
              )}
              {c.area && (
                <span className="text-[10px] font-bold bg-indigo-50 dark:bg-indigo-950/60 text-indigo-600 dark:text-indigo-300 border border-indigo-200 dark:border-indigo-800 px-2.5 py-0.5 rounded-lg capitalize">
                  {c.area}
                </span>
              )}
              {c.position && (
                <span className="text-[10px] font-bold bg-violet-50 dark:bg-violet-950/60 text-violet-600 dark:text-violet-300 border border-violet-200 dark:border-violet-800 px-2.5 py-0.5 rounded-lg capitalize">
                  {c.position}
                </span>
              )}
            </div>
          </div>
          <div className="flex items-center justify-between text-xs text-slate-400 pt-4 border-t border-slate-100 dark:border-slate-800 font-mono">
            <span className="flex items-center gap-1 font-semibold text-slate-600 dark:text-slate-400">
              <Clock className="w-3.5 h-3.5 text-indigo-500" />
              {c.estimated_minutes} min
            </span>
            <span className="flex items-center gap-1 font-semibold text-slate-600 dark:text-slate-400">
              <BookOpen className="w-3.5 h-3.5 text-indigo-500" />
              {c.module_count || 0} módulos
            </span>
          </div>
        </div>
      ))}
    </div>
  )
}

// ===== ASSIGNMENTS =====

function AssignmentsTab() {
  const [assignments, setAssignments] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.capacitacion.listAssignments(COMPANY_ID, { limit: 100 }).then(setAssignments).catch(() => {}).finally(() => setLoading(false))
  }, [])

  function StatusBadge({ status }: { status: string }) {
    const styles: Record<string, string> = {
      assigned: "bg-blue-100 text-blue-800 dark:bg-blue-950 dark:text-blue-300 border border-blue-300 dark:border-blue-700",
      in_progress: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300 border border-amber-300 dark:border-amber-700",
      completed: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700",
      expired: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300 border border-rose-300 dark:border-rose-700",
    }
    return (
      <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase ${styles[status] || "bg-slate-100 text-slate-600"}`}>
        {status.replace("_", " ")}
      </span>
    )
  }


  if (loading) return <div className="flex justify-center py-16"><Spinner /></div>

  return (
    <div className="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 p-6 shadow-xl space-y-4">
      {assignments.length === 0 && <p className="text-xs text-gray-400">No hay asignaciones.</p>}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-100 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 uppercase text-[10px] font-black tracking-wider">
            <tr>
              <th className="p-3.5">Colaborador</th>
              <th className="p-3.5">Curso / Taller</th>
              <th className="p-3.5 text-center">Estado</th>
              <th className="p-3.5">Progreso</th>
              <th className="p-3.5">Fecha Asignación</th>
              <th className="p-3.5">Fecha Límite</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
            {assignments.map((a: any, i: number) => (
              <tr key={i} className="hover:bg-slate-50 dark:hover:bg-slate-850/50 transition">
                <td className="p-3.5 font-bold text-slate-900 dark:text-white">{a.employee_name}</td>
                <td className="p-3.5 text-slate-600 dark:text-slate-300 font-medium">{a.course_title}</td>
                <td className="p-3.5 text-center"><StatusBadge status={a.status} /></td>
                <td className="p-3.5">
                  <div className="flex items-center gap-2.5">
                    <div className="h-2 w-20 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden border border-slate-200/50 dark:border-slate-700/50">
                      <div className="h-full bg-gradient-to-r from-indigo-500 to-violet-500 rounded-full" style={{ width: `${a.progress_pct}%` }} />
                    </div>
                    <span className="font-mono font-bold text-slate-700 dark:text-slate-300 text-[11px]">{a.progress_pct}%</span>
                  </div>
                </td>
                <td className="p-3.5 text-slate-500 font-mono">{a.assigned_at?.slice(0, 10)}</td>
                <td className="p-3.5 text-slate-500 font-mono">{a.due_date || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ===== CERTIFICATES =====

function CertificatesTab() {
  const [certs, setCerts] = useState<any[]>([])
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.capacitacion.listCertificates(COMPANY_ID).then(setCerts).catch(() => {}).finally(() => setLoading(false))
  }, [])


  if (loading) return <div className="flex justify-center py-16"><Spinner /></div>

  return (
    <div className="bg-white dark:bg-slate-900 rounded-3xl border border-slate-200 dark:border-slate-800 p-6 shadow-xl space-y-4">
      {certs.length === 0 && <p className="text-xs text-gray-400">No hay certificados emitidos.</p>}
      <div className="overflow-x-auto rounded-2xl border border-slate-200 dark:border-slate-800">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-100 dark:bg-slate-800/80 text-slate-600 dark:text-slate-300 uppercase text-[10px] font-black tracking-wider">
            <tr>
              <th className="p-3.5">Colaborador</th>
              <th className="p-3.5">Curso / Especialidad</th>
              <th className="p-3.5 text-center">Nota</th>
              <th className="p-3.5">Emitido</th>
              <th className="p-3.5">Vencimiento</th>
              <th className="p-3.5 text-center">Estado</th>
              <th className="p-3.5">Recertificado</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 dark:divide-slate-800/80">
            {certs.map((c: any, i: number) => (
              <tr key={i} className="hover:bg-slate-50 dark:hover:bg-slate-850/50 transition">
                <td className="p-3.5 font-bold text-slate-900 dark:text-white">{c.employee_name}</td>
                <td className="p-3.5 text-slate-600 dark:text-slate-300 font-medium">{c.course_title || "—"}</td>
                <td className="p-3.5 text-center font-mono font-bold text-emerald-600 dark:text-emerald-400">{c.score ?? "—"} pts</td>
                <td className="p-3.5 text-slate-500 font-mono">{c.issued_at?.slice(0, 10)}</td>
                <td className="p-3.5 text-slate-500 font-mono">{c.expires_at || "—"}</td>
                <td className="p-3.5 text-center">
                  {c.is_valid ? (
                    <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border border-emerald-300 dark:border-emerald-700">
                      VÁLIDO
                    </span>
                  ) : (
                    <span className="px-2.5 py-0.5 rounded-full text-[10px] font-black bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300 border border-rose-300 dark:border-rose-700">
                      VENCIDO
                    </span>
                  )}
                </td>
                <td className="p-3.5 text-slate-500 font-mono">{c.recertified_at?.slice(0, 10) || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
