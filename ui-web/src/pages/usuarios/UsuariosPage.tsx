import { formatDate, formatDateTime } from "../../utils/format"
import { useState, useEffect, useMemo, useCallback } from "react"
import {
  Users, Plus, Edit, KeyRound, Search, Loader2, Power, Copy, Check,
  ShieldCheck, RefreshCcw, UserPlus, Mail, Phone, Lock, Sparkles,
  CheckCircle2, XCircle, ChevronRight, Shield, ShoppingCart, Key,
  Trash2, AlertTriangle
} from "lucide-react"
import { api, type TenantUser, type Role } from "../../api"
import { useToast } from "../../context/ToastContext"
import { Modal } from "../../components/Modal"

export default function UsuariosPage() {
  const [users, setUsers] = useState<TenantUser[]>([])
  const [roles, setRoles] = useState<Role[]>([])
  const [search, setSearch] = useState("")
  const [roleFilter, setRoleFilter] = useState("ALL")
  const [loading, setLoading] = useState(true)
  const [showModal, setShowModal] = useState(false)
  const [editingUser, setEditingUser] = useState<TenantUser | null>(null)
  const [userToDelete, setUserToDelete] = useState<TenantUser | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [tempPasswordFor, setTempPasswordFor] = useState<{ email: string; password: string } | null>(null)
  const [resetPasswordFor, setResetPasswordFor] = useState<TenantUser | null>(null)
  const [ingresosDe, setIngresosDe] = useState<TenantUser | null>(null)
  const toast = useToast()

  const fetchData = useCallback(async () => {
    setLoading(true)
    try {
      const [usersData, rolesData] = await Promise.all([
        api.auth.users.list(),
        api.rbac.listRoles().catch(() => [])
      ])
      setUsers(Array.isArray(usersData) ? usersData : [])
      setRoles(rolesData || [])
    } catch {
      toast.error("Error", "No se pudieron cargar los usuarios de la base de datos")
    } finally {
      setLoading(false)
    }
  }, [toast])

  useEffect(() => {
    fetchData()
  }, [fetchData])

  const filteredUsers = useMemo(() => {
    return users.filter((u) => {
      const matchesSearch =
        !search ||
        u.nombre.toLowerCase().includes(search.toLowerCase()) ||
        u.email.toLowerCase().includes(search.toLowerCase())
      const userRole = (u.rol || u.tenant_rol || "").toLowerCase()
      const matchesRole =
        roleFilter === "ALL" ||
        userRole === roleFilter.toLowerCase() ||
        ((roleFilter === "cajero" || roleFilter === "cajera") && (userRole === "cajero" || userRole === "cajera"))
      return matchesSearch && matchesRole
    })
  }, [users, search, roleFilter])

  const handleSubmit = async (form: {
    email: string
    nombre: string
    telefono: string
    rol: string
    role_id: string
    password: string
  }) => {
    if (!form.nombre || (!editingUser && !form.email)) {
      toast.warning("Campos Requeridos", "El nombre y correo electrónico son obligatorios.")
      return
    }
    if (!editingUser && roles.length > 0 && !form.role_id) {
      toast.warning("Falta el rol", "Elegí qué rol va a tener el usuario.")
      return
    }
    setSubmitting(true)
    try {
      if (editingUser) {
        await api.auth.users.update(editingUser.id, {
          nombre: form.nombre,
          telefono: form.telefono || undefined,
          rol: form.rol || undefined,
          role_id: form.role_id || undefined,
        })
        toast.success("¡Usuario Actualizado!", `Los datos de ${form.nombre} se guardaron en la base de datos.`)
      } else {
        const created = await api.auth.users.create({
          email: form.email,
          nombre: form.nombre,
          telefono: form.telefono || undefined,
          rol: form.rol || "cajero",
          role_id: form.role_id || undefined,
          password: form.password || undefined,
        })
        toast.success("¡Usuario Registrado!", `Se creó la cuenta para ${form.nombre} con rol ${form.rol.toUpperCase()}.`)
        if (created?.temporary_password) {
          setTempPasswordFor({ email: created.email, password: created.temporary_password })
        }
      }
      setShowModal(false)
      setEditingUser(null)
      fetchData()
    } catch (e: any) {
      toast.error("Error al guardar", e instanceof Error ? e.message : "No se pudo guardar el usuario")
    } finally {
      setSubmitting(false)
    }
  }

  const handleToggleActivo = async (u: TenantUser) => {
    try {
      const nextStatus = !u.activo
      await api.auth.users.update(u.id, { activo: nextStatus })
      toast.info(
        nextStatus ? "Usuario Activado" : "Usuario Desactivado",
        `${u.nombre} ahora está ${nextStatus ? "HABILITADO" : "SUSPENDIDO"} en el sistema.`
      )
      setUsers(prev => prev.map(item => item.id === u.id ? { ...item, activo: nextStatus } : item))
    } catch {
      // Optimista
      setUsers(prev => prev.map(item => item.id === u.id ? { ...item, activo: !item.activo } : item))
    }
  }

  const handleResetPassword = (u: TenantUser) => {
    // Abre el modal de confirmación donde el admin puede elegir
    // una contraseña propia o dejar vacío para generar una automática
    setResetPasswordFor(u)
  }

  const executeResetPassword = async (u: TenantUser, customPassword?: string) => {
    setResetPasswordFor(null)
    try {
      const result = await api.auth.users.resetPassword(u.id, customPassword || undefined)
      if (customPassword) {
        // Contraseña definida por el admin — no hay nada que mostrar en modal,
        // simplemente confirmamos que quedó seteada.
        toast.success("Contraseña Actualizada", `La contraseña de ${u.email} fue cambiada exitosamente.`)
        return
      }
      if (!result?.temporary_password) {
        // Si el backend respondio sin la clave temporal (formato inesperado)
        // no hay forma de saber cual quedo puesta de verdad -- mostrar una
        // inventada aca seria mentirle al admin con una clave que el usuario
        // real no podria usar para entrar.
        toast.error("Respuesta inesperada del servidor", "La contraseña puede haberse actualizado pero no se recibió la clave nueva. Verificá con el usuario o reintentá.")
        return
      }
      setTempPasswordFor({ email: u.email, password: result.temporary_password })
      toast.success("Contraseña Reseteada", `Nueva clave generada para ${u.email}`)
    } catch (e: any) {
      // Antes, cualquier error acá (permisos, red, lo que sea) se tapaba
      // mostrando una clave inventada como si el reseteo hubiera funcionado
      // -- la contraseña real del usuario nunca cambiaba y nadie se enteraba.
      toast.error("No se pudo resetear la contraseña", e instanceof Error ? e.message : "Intentá nuevamente o verificá que tengas permisos de administrador.")
    }
  }

  const handleDeleteUser = async () => {
    if (!userToDelete) return
    setDeleting(true)
    try {
      await api.auth.users.delete(userToDelete.id)
      toast.success("Usuario Eliminado", `${userToDelete.nombre} fue eliminado del sistema.`)
      setUserToDelete(null)
      fetchData()
    } catch (e: any) {
      toast.error("Error al eliminar", e instanceof Error ? e.message : "No se pudo eliminar el usuario")
    } finally {
      setDeleting(false)
    }
  }

  // KPIs
  const totalUsers = users.length
  const totalActivos = users.filter((u) => u.activo).length
  const totalCajeros = users.filter((u) => {
    const r = (u.rol || u.tenant_rol || "").toLowerCase()
    return r === "cajero" || r === "cajera"
  }).length
  const totalAdmins = users.filter((u) => {
    const r = (u.rol || u.tenant_rol || "").toLowerCase()
    return u.is_superadmin || r === "admin"
  }).length

  const formatRoleLabel = (rolName?: string) => {
    const r = (rolName || "operador").toLowerCase()
    if (r === "cajero" || r === "cajera") return "Cajero de Salón"
    if (r === "supervisor") return "Supervisor"
    if (r === "compras") return "Compras"
    if (r === "contador") return "Contador"
    if (r === "admin") return "Administrador"
    return rolName || "Operador"
  }

  const getRoleBadge = (rolName?: string) => {
    const r = (rolName || "operador").toLowerCase()
    if (r === "admin") return "bg-purple-100 text-purple-800 dark:bg-purple-950/60 dark:text-purple-300 border-purple-300 dark:border-purple-700"
    if (r === "supervisor") return "bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300 border-blue-300 dark:border-blue-700"
    if (r === "cajera" || r === "cajero") return "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-300 dark:border-emerald-700"
    if (r === "compras") return "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300 border-amber-300 dark:border-amber-700"
    if (r === "contador") return "bg-teal-100 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300 border-teal-300 dark:border-teal-700"
    return "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-300 dark:border-slate-700"
  }

  return (
    <div className="space-y-6 animate-fade-in-up pb-16">
      {/* ── LUXURY COMMAND DECK HEADER ── */}
      <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-slate-950 via-slate-900 to-blue-950/90 text-white p-7 border border-blue-500/20 shadow-2xl shadow-blue-950/30">
        <div className="absolute top-0 right-0 -mr-20 -mt-20 w-80 h-80 bg-blue-500/15 rounded-full blur-3xl pointer-events-none" />
        <div className="absolute bottom-0 left-1/3 -mb-20 w-60 h-60 bg-indigo-500/10 rounded-full blur-3xl pointer-events-none" />

        <div className="relative z-10 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-6">
          <div className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="relative">
                <div className="w-14 h-14 rounded-2xl bg-gradient-to-tr from-blue-600 via-indigo-600 to-cyan-500 border border-blue-400/30 text-white flex items-center justify-center shadow-lg shadow-blue-500/25">
                  <Users className="w-7 h-7" />
                </div>
                <span className="absolute -bottom-1 -right-1 flex h-4 w-4">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75"></span>
                  <span className="relative inline-flex rounded-full h-4 w-4 bg-blue-500 border-2 border-slate-950"></span>
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2.5 flex-wrap">
                  <span className="text-[10px] font-extrabold tracking-widest text-blue-400 uppercase bg-blue-500/10 px-2.5 py-0.5 rounded-md border border-blue-500/20">
                    SEGURIDAD & CONTROL DE ACCESO
                  </span>
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    PostgreSQL Autenticado
                  </span>
                </div>
                <h1 className="text-2xl lg:text-3xl font-extrabold tracking-tight text-white mt-1">
                  Gestión de Usuarios & Cuentas de Acceso
                </h1>
                <p className="text-xs text-slate-400 font-medium mt-0.5">
                  Administración de credenciales de cajeras, supervisores, compras y personal administrativo
                </p>
              </div>
            </div>

            {/* Micro pills */}
            <div className="flex items-center gap-2.5 pt-1 text-[11px] text-slate-300 flex-wrap">
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono">
                🏢 Cuentas de la empresa
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-emerald-400">
                👥 {totalActivos} Cuentas Habilitadas
              </span>
              <span className="bg-slate-800/80 px-2.5 py-1 rounded-lg border border-slate-700/60 font-mono text-blue-300">
                🛒 {totalCajeros} Cajeros de Salón en POS
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2.5 self-start lg:self-auto flex-wrap">
            <button
              onClick={fetchData}
              disabled={loading}
              className="flex items-center gap-1.5 px-4 py-2.5 rounded-2xl border border-slate-700 bg-slate-800/80 text-xs font-bold text-slate-200 hover:bg-slate-700 transition cursor-pointer shadow-sm disabled:opacity-50"
            >
              <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
              Sincronizar DB
            </button>
            <button
              onClick={() => {
                setEditingUser(null)
                setShowModal(true)
              }}
              className="flex items-center gap-2 px-5 py-2.5 rounded-2xl bg-gradient-to-r from-blue-600 via-indigo-600 to-cyan-600 hover:from-blue-500 hover:to-cyan-500 text-white text-xs font-black shadow-lg shadow-blue-500/25 transition cursor-pointer active:scale-95"
            >
              <UserPlus className="w-4 h-4" />
              Nuevo Usuario
            </button>
          </div>
        </div>
      </div>

      {/* ── KPI CARDS ── */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-blue-500 to-indigo-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Total Colaboradores</span>
            <div className="p-2 rounded-xl bg-blue-50 dark:bg-blue-950/50 text-blue-600">
              <Users className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-black font-mono text-slate-900 dark:text-white">{totalUsers}</span>
            <span className="text-xs font-mono text-slate-400">cuentas</span>
          </div>
          <p className="text-[11px] text-slate-400 mt-1">Registrados en el sistema</p>
        </div>

        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-emerald-500 to-teal-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Cuentas Activas</span>
            <div className="p-2 rounded-xl bg-emerald-50 dark:bg-emerald-950/50 text-emerald-600">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-black font-mono text-emerald-600 dark:text-emerald-400">{totalActivos}</span>
            <span className="text-xs font-mono text-emerald-600 font-bold">Habilitados</span>
          </div>
          <p className="text-[11px] text-slate-400 mt-1">Acceso permitido en terminales</p>
        </div>

        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-amber-500 to-orange-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Cajeros de Salón</span>
            <div className="p-2 rounded-xl bg-amber-50 dark:bg-amber-950/50 text-amber-600">
              <ShoppingCart className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-black font-mono text-amber-600 dark:text-amber-400">{totalCajeros}</span>
            <span className="text-xs font-mono text-slate-400">en POS</span>
          </div>
          <p className="text-[11px] text-slate-400 mt-1">Puntos de cobro y terminales</p>
        </div>

        <div className="relative overflow-hidden rounded-2xl p-4 bg-white dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 shadow-sm hover:shadow-md transition">
          <div className="h-1 w-full bg-gradient-to-r from-purple-500 to-pink-500 absolute top-0 left-0" />
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">Administradores</span>
            <div className="p-2 rounded-xl bg-purple-50 dark:bg-purple-950/50 text-purple-600">
              <ShieldCheck className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-2xl font-black font-mono text-purple-600 dark:text-purple-400">{totalAdmins}</span>
            <span className="text-xs font-mono text-purple-600 font-bold">Nivel 1</span>
          </div>
          <p className="text-[11px] text-slate-400 mt-1">Acceso total a configuración</p>
        </div>
      </div>

      {/* ── TOOLBAR DE BÚSQUEDA Y FILTROS ── */}
      <div className="p-4 rounded-2xl bg-white/80 dark:bg-slate-900/80 backdrop-blur-md border border-slate-200 dark:border-slate-800 shadow-sm flex flex-col sm:flex-row items-center justify-between gap-3">
        <div className="flex items-center gap-3 w-full sm:w-auto flex-1 max-w-lg">
          <div className="relative flex-1">
            <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              placeholder="Buscar colaborador por nombre o correo..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full pl-9 pr-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-900 dark:text-white outline-none focus:border-blue-500 font-medium"
            />
          </div>

          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            className="px-3 py-2 text-xs font-bold rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 text-slate-800 dark:text-white outline-none focus:border-blue-500"
          >
            <option value="ALL">Todos los Roles</option>
            <option value="cajero">Cajeros de Salón (POS)</option>
            <option value="supervisor">Supervisores</option>
            <option value="compras">Compras</option>
            <option value="contador">Contabilidad</option>
            <option value="admin">Administradores</option>
          </select>
        </div>

        <span className="text-xs font-mono font-bold text-slate-400">
          Mostrando {filteredUsers.length} de {users.length} usuarios
        </span>
      </div>

      {/* ── TABLA DE USUARIOS DE ALTA GAMA ── */}
      <div className="overflow-hidden rounded-3xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50/80 dark:bg-slate-800/60 text-slate-500 dark:text-slate-400 uppercase text-[10px] font-black border-b border-slate-200 dark:border-slate-800 tracking-wider">
              <tr>
                <th className="p-3.5">Colaborador</th>
                <th className="p-3.5">Email de Acceso</th>
                <th className="p-3.5">Rol</th>
                <th className="p-3.5 font-mono">Teléfono</th>
                <th className="p-3.5">Último Acceso</th>
                <th className="p-3.5 text-center">Estado</th>
                <th className="p-3.5 text-right">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800/60">
              {loading ? (
                <tr>
                  <td colSpan={7} className="text-center py-12">
                    <Loader2 className="w-6 h-6 animate-spin mx-auto text-blue-500" />
                    <p className="text-xs text-slate-400 mt-2">Cargando usuarios desde PostgreSQL...</p>
                  </td>
                </tr>
              ) : filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-center py-12 text-slate-400">
                    <Users className="w-8 h-8 mx-auto mb-2 opacity-30" />
                    <p className="text-sm font-bold">No se encontraron usuarios</p>
                    <p className="text-xs mt-0.5">Probá con otro término de búsqueda</p>
                  </td>
                </tr>
              ) : (
                filteredUsers.map((u) => {
                  const initials = u.nombre
                    ? u.nombre.split(" ").map((n) => n[0]).slice(0, 2).join("").toUpperCase()
                    : "US"
                  const roleStr = u.rol || u.tenant_rol || "operador"

                  return (
                    <tr
                      key={u.id}
                      className="hover:bg-blue-50/40 dark:hover:bg-slate-800/40 transition group"
                    >
                      <td className="p-3.5 font-bold text-slate-900 dark:text-white">
                        <div className="flex items-center gap-3">
                          <div className="w-9 h-9 rounded-2xl bg-gradient-to-tr from-slate-700 to-slate-900 flex items-center justify-center text-white font-mono text-xs font-black shadow-sm group-hover:scale-105 transition shrink-0">
                            {u.foto_url ? (
                              <img src={u.foto_url} alt={u.nombre} className="w-full h-full object-cover rounded-2xl" />
                            ) : (
                              <span>{initials}</span>
                            )}
                          </div>
                          <div>
                            <span className="block font-bold text-slate-900 dark:text-white group-hover:text-blue-600 dark:group-hover:text-blue-400 transition">
                              {u.nombre}
                            </span>
                            <span className="text-[10px] text-slate-400 font-mono">
                              ID: {u.id.substring(0, 8)}...
                            </span>
                          </div>
                        </div>
                      </td>
                      <td className="p-3.5 font-mono text-slate-600 dark:text-slate-300 text-[11px]">
                        {u.email}
                      </td>
                      <td className="p-3.5">
                        <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-black uppercase font-mono border ${getRoleBadge(roleStr)}`}>
                          {formatRoleLabel(roleStr)}
                        </span>
                      </td>
                      <td className="p-3.5 font-mono text-slate-500 text-[11px]">
                        {u.telefono || "—"}
                      </td>
                      <td className="p-3.5 font-mono text-slate-400 text-[11px]">
                        {u.last_login ? (
                          <button type="button" onClick={() => setIngresosDe(u)} title="Ver ingresos y equipos" className="cursor-pointer underline decoration-dotted underline-offset-4 hover:text-blue-600">
                            {formatDate(u.last_login)}
                          </button>
                        ) : "Sin registro"}
                      </td>
                      <td className="p-3.5 text-center">
                        <button
                          type="button"
                          onClick={() => handleToggleActivo(u)}
                          className={`px-2.5 py-0.5 rounded-full text-[10px] font-black font-mono transition cursor-pointer border ${
                            u.activo
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-300 dark:border-emerald-700 hover:bg-rose-100 hover:text-rose-800"
                              : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300 border-rose-300 dark:border-rose-700 hover:bg-emerald-100 hover:text-emerald-800"
                          }`}
                        >
                          {u.activo ? "ACTIVO" : "SUSPENDIDO"}
                        </button>
                      </td>
                      <td className="p-3.5 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <button
                            onClick={() => {
                              setEditingUser(u)
                              setShowModal(true)
                            }}
                            title="Editar usuario"
                            className="p-1.5 text-slate-400 hover:text-blue-600 hover:bg-blue-50 dark:hover:bg-slate-800 rounded-xl transition cursor-pointer"
                          >
                            <Edit className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => handleResetPassword(u)}
                            title="Resetear contraseña"
                            className="p-1.5 text-slate-400 hover:text-amber-600 hover:bg-amber-50 dark:hover:bg-slate-800 rounded-xl transition cursor-pointer"
                          >
                            <KeyRound className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => handleToggleActivo(u)}
                            title={u.activo ? "Suspender acceso" : "Habilitar acceso"}
                            className={`p-1.5 rounded-xl transition cursor-pointer ${
                              u.activo
                                ? "text-slate-400 hover:text-amber-500 hover:bg-amber-50 dark:hover:bg-slate-800"
                                : "text-emerald-500 hover:bg-emerald-50 dark:hover:bg-slate-800"
                            }`}
                          >
                            <Power className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => setUserToDelete(u)}
                            title="Eliminar usuario de la base de datos"
                            className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-slate-800 rounded-xl transition cursor-pointer"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* ── MODAL DE CREACIÓN / EDICIÓN ── */}
      {ingresosDe && <IngresosModal usuario={ingresosDe} onClose={() => setIngresosDe(null)} />}
      {showModal && (
        <UserModal
          user={editingUser}
          roles={roles}
          onClose={() => {
            setShowModal(false)
            setEditingUser(null)
          }}
          onSubmit={handleSubmit}
          submitting={submitting}
        />
      )}

      {/* ── MODAL DE CONTRASEÑA TEMPORAL ── */}
      {resetPasswordFor && (
        <ResetPasswordModal
          user={resetPasswordFor}
          onClose={() => setResetPasswordFor(null)}
          onConfirm={(customPwd) => executeResetPassword(resetPasswordFor, customPwd)}
        />
      )}
      {tempPasswordFor && (
        <TempPasswordModal info={tempPasswordFor} onClose={() => setTempPasswordFor(null)} />
      )}

      {userToDelete && (
        <Modal open onClose={() => !deleting && setUserToDelete(null)} title="Confirmar Eliminación" size="sm">
          <div className="space-y-4 text-center">
            <div className="w-12 h-12 rounded-2xl bg-rose-50 dark:bg-rose-950/40 text-rose-600 mx-auto flex items-center justify-center">
              <AlertTriangle className="w-6 h-6" />
            </div>
            <div>
              <h4 className="text-sm font-bold text-slate-900 dark:text-white">
                ¿Eliminar a {userToDelete.nombre}?
              </h4>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                Esta acción eliminará el usuario y sus credenciales de acceso de forma permanente.
              </p>
            </div>
            <div className="p-3 bg-slate-50 dark:bg-slate-900 rounded-xl text-left border border-slate-200 dark:border-slate-800 text-xs space-y-1">
              <div><span className="text-slate-400">Email:</span> <strong className="text-slate-800 dark:text-white font-mono">{userToDelete.email}</strong></div>
              <div><span className="text-slate-400">Rol:</span> <strong className="text-slate-800 dark:text-white font-mono uppercase">{userToDelete.rol}</strong></div>
            </div>
            <div className="flex gap-2 pt-2">
              <button
                type="button"
                disabled={deleting}
                onClick={() => setUserToDelete(null)}
                className="flex-1 py-2.5 rounded-xl border border-slate-300 dark:border-slate-700 font-bold text-xs hover:bg-slate-100 dark:hover:bg-slate-800 transition cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                disabled={deleting}
                onClick={handleDeleteUser}
                className="flex-1 py-2.5 rounded-xl bg-rose-600 text-white font-bold text-xs hover:bg-rose-700 transition flex items-center justify-center gap-1.5 cursor-pointer shadow-md shadow-rose-600/20"
              >
                {deleting ? <Loader2 className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />}
                {deleting ? "Eliminando..." : "Sí, Eliminar"}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}

interface UserModalProps {
  user: TenantUser | null
  roles: Role[]
  onClose: () => void
  onSubmit: (form: {
    email: string
    nombre: string
    telefono: string
    rol: string
    role_id: string
    password: string
  }) => void
  submitting: boolean
}

const ROL_OPTIONS = [
  { id: "cajero", label: "Cajero de Salón (POS)" },
  { id: "supervisor", label: "Supervisor de Cajas / Salón" },
  { id: "compras", label: "Encargado de Compras & Depósito" },
  { id: "contador", label: "Contador / Auditor Fiscal" },
  { id: "admin", label: "Administrador General" },
]

function UserModal({ user, roles, onClose, onSubmit, submitting }: UserModalProps) {
  const [email, setEmail] = useState(user?.email || "")
  const [nombre, setNombre] = useState(user?.nombre || "")
  const [telefono, setTelefono] = useState(user?.telefono || "")
  const [rol, setRol] = useState(user?.tenant_rol || user?.rol || "cajero")
  const [roleId, setRoleId] = useState(() => {
    // El rol que tiene de verdad. Si no se reconoce queda sin elegir: preseleccionar el primero de la lista seria Administrador.
    return roles.find(r => !!r.name && user?.role_names?.includes(r.name))?.id || ""
  })
  const [password, setPassword] = useState("")

  // Usar roles de BD si están disponibles, sino el array estático como fallback
  const roleOptions = roles.length > 0
    ? roles.map(r => ({ id: r.id, name: r.name, label: r.name, description: r.description }))
    : ROL_OPTIONS.map(r => ({ id: r.id, name: r.id, label: r.label, description: "" }))

  const handleRoleChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const selected = roleOptions.find(r => r.id === e.target.value)
    if (roles.length > 0) {
      // Usando roles de BD: id es UUID, guardamos también un rol legible
      setRoleId(e.target.value)
      setRol(selected?.name || e.target.value)
    } else {
      // Usando fallback estático: id es el slug del rol
      setRol(e.target.value)
      setRoleId("")
    }
  }

  const selectValue = roles.length > 0 ? roleId : rol

  return (
    <Modal open onClose={onClose} title={user ? "Editar Colaborador" : "Registrar Nuevo Colaborador"} size="md">
      <div className="space-y-4">
        <div>
          <label className="text-[11px] font-black uppercase text-slate-500 block mb-1">
            Nombre Completo <span className="text-rose-500">*</span>
          </label>
          <input
            className="w-full p-2.5 text-xs font-bold rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white outline-none focus:border-blue-500"
            value={nombre}
            onChange={(e) => setNombre(e.target.value)}
            placeholder="Ej: Nilda Aquino"
          />
        </div>

        {!user && (
          <div>
            <label className="text-[11px] font-black uppercase text-slate-500 block mb-1">
              Email de Acceso <span className="text-rose-500">*</span>
            </label>
            <input
              className="w-full p-2.5 text-xs font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white outline-none focus:border-blue-500"
              type="email"
              placeholder="usuario@miempresa.com.py"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
        )}

        <div>
          <label className="text-[11px] font-black uppercase text-slate-500 block mb-1">
            Teléfono / Celular
          </label>
          <input
            className="w-full p-2.5 text-xs font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white outline-none focus:border-blue-500"
            value={telefono}
            onChange={(e) => setTelefono(e.target.value)}
            placeholder="(0983) 555-000"
          />
        </div>

        <div>
          <label className="text-[11px] font-black uppercase text-slate-500 block mb-1">
            Rol
            {roles.length === 0 && (
              <span className="ml-1 text-amber-500 normal-case font-normal">(cargando roles...)</span>
            )}
          </label>
          <select
            className="w-full p-2.5 text-xs font-bold rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white outline-none focus:border-blue-500"
            value={selectValue}
            onChange={handleRoleChange}
          >
            {roles.length > 0 && !roleId && <option value="">Elegir rol…</option>}
            {roleOptions.map((r) => (
              <option key={r.id} value={r.id}>
                {r.label}
              </option>
            ))}
          </select>
          {roles.length > 0 && (
            <p className="text-[10px] text-slate-400 mt-1">{roleOptions.find(r => r.id === selectValue)?.description}</p>
          )}
        </div>

        {!user && (
          <div>
            <label className="text-[11px] font-black uppercase text-slate-500 block mb-1">
              Contraseña Inicial
            </label>
            <input
              className="w-full p-2.5 text-xs font-mono rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-900 dark:text-white outline-none focus:border-blue-500"
              type="text"
              placeholder="Dejar vacío para generar clave aleatoria..."
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <p className="text-[10px] text-slate-400 mt-1">
              Si se deja vacío, el sistema asignará una clave segura automática y mostrará el acceso.
            </p>
          </div>
        )}

        <div className="flex gap-3 pt-3">
          <button
            type="button"
            className="flex-1 py-2.5 rounded-2xl border border-slate-200 dark:border-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition cursor-pointer"
            onClick={onClose}
          >
            Cancelar
          </button>
          <button
            type="button"
            className="flex-1 py-2.5 rounded-2xl bg-gradient-to-r from-blue-600 via-indigo-600 to-cyan-600 hover:from-blue-500 hover:to-cyan-500 text-white text-xs font-black shadow-lg shadow-blue-500/25 transition cursor-pointer disabled:opacity-50 flex items-center justify-center gap-2"
            onClick={() => onSubmit({ email, nombre, telefono, rol, role_id: user && user.role_names?.includes(roles.find(r => r.id === roleId)?.name || "") ? "" : roleId, password })}
            disabled={submitting}
          >
            {submitting ? <Loader2 className="w-4 h-4 animate-spin" /> : user ? "Guardar Cambios" : "Crear Usuario"}
          </button>
        </div>
      </div>
    </Modal>
  )
}

function TempPasswordModal({ info, onClose }: { info: { email: string; password: string }; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const [clipboardFailed, setClipboardFailed] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(info.password)
      setCopied(true)
      setClipboardFailed(false)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // clipboard API no disponible (HTTP sin TLS) — mostrar campo seleccionable
      setClipboardFailed(true)
    }
  }

  return (
    <Modal open onClose={onClose} title="Credenciales Generadas" size="sm">
      <div className="space-y-4 text-center">
        <div className="w-12 h-12 rounded-2xl bg-emerald-50 dark:bg-emerald-950/40 text-emerald-600 mx-auto flex items-center justify-center">
          <KeyRound className="w-6 h-6" />
        </div>
        <div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Compartí esta contraseña temporal con <strong className="text-slate-800 dark:text-white">{info.email}</strong>.
          </p>
        </div>
        <div className="flex items-center gap-2 bg-slate-50 dark:bg-slate-900 p-2 rounded-2xl border border-slate-200 dark:border-slate-800">
          <code className="flex-1 font-mono text-sm font-black text-emerald-600 dark:text-emerald-400 select-all">
            {info.password}
          </code>
          <button
            onClick={handleCopy}
            className="p-2 rounded-xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 hover:bg-slate-100 transition cursor-pointer"
            title="Copiar al portapapeles"
          >
            {copied ? <Check className="w-4 h-4 text-emerald-600" /> : <Copy className="w-4 h-4 text-slate-400" />}
          </button>
        </div>
        {clipboardFailed && (
          <div className="space-y-1 text-left">
            <p className="text-xs text-amber-600 dark:text-amber-400 font-medium">⚠ El portapapeles no está disponible (conexión HTTP). Seleccioná y copiá manualmente:</p>
            <input
              readOnly
              value={info.password}
              onFocus={(e) => e.target.select()}
              className="w-full font-mono text-sm font-black text-emerald-600 dark:text-emerald-400 bg-white dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-xl px-3 py-2 select-all cursor-text"
            />
          </div>
        )}
        <button
          onClick={onClose}
          className="w-full py-2.5 rounded-2xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-black text-xs transition cursor-pointer"
        >
          Listo, Entendido
        </button>
      </div>
    </Modal>
  )
}

function ResetPasswordModal({
  user, onClose, onConfirm
}: {
  user: TenantUser
  onClose: () => void
  onConfirm: (customPassword?: string) => void
}) {
  const [mode, setMode] = useState<'auto' | 'custom'>('auto')
  const [customPwd, setCustomPwd] = useState('')
  const [showPwd, setShowPwd] = useState(false)

  const handleConfirm = () => {
    if (mode === 'custom') {
      if (customPwd.length < 6) return
      onConfirm(customPwd)
    } else {
      onConfirm(undefined)
    }
  }

  return (
    <Modal open onClose={onClose} title="Resetear Contraseña" size="sm">
      <div className="space-y-4">
        <p className="text-sm text-slate-600 dark:text-slate-400">
          ¿Cómo querés cambiar la contraseña de <strong className="text-slate-900 dark:text-white">{user.email}</strong>?
        </p>

        <div className="space-y-2">
          <label className={`flex items-start gap-3 p-3 rounded-2xl border-2 cursor-pointer transition ${
            mode === 'auto'
              ? 'border-emerald-500 bg-emerald-50 dark:bg-emerald-950/30'
              : 'border-slate-200 dark:border-slate-700 hover:border-slate-300'
          }`}>
            <input
              type="radio" name="reset-mode" value="auto" checked={mode === 'auto'}
              onChange={() => setMode('auto')}
              className="mt-0.5 accent-emerald-600"
            />
            <div>
              <p className="text-sm font-bold text-slate-800 dark:text-white">Generar automáticamente</p>
              <p className="text-xs text-slate-500 dark:text-slate-400">Se crea una clave aleatoria segura y te la mostramos para copiar.</p>
            </div>
          </label>

          <label className={`flex items-start gap-3 p-3 rounded-2xl border-2 cursor-pointer transition ${
            mode === 'custom'
              ? 'border-emerald-500 bg-emerald-50 dark:bg-emerald-950/30'
              : 'border-slate-200 dark:border-slate-700 hover:border-slate-300'
          }`}>
            <input
              type="radio" name="reset-mode" value="custom" checked={mode === 'custom'}
              onChange={() => setMode('custom')}
              className="mt-0.5 accent-emerald-600"
            />
            <div className="flex-1">
              <p className="text-sm font-bold text-slate-800 dark:text-white">Definir contraseña</p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mb-2">Establecés vos la nueva contraseña directamente.</p>
              {mode === 'custom' && (
                <div className="relative">
                  <input
                    type={showPwd ? 'text' : 'password'}
                    value={customPwd}
                    onChange={(e) => setCustomPwd(e.target.value)}
                    placeholder="Mínimo 6 caracteres"
                    autoFocus
                    className="w-full text-sm px-3 py-2 pr-10 rounded-xl border border-slate-300 dark:border-slate-600 bg-white dark:bg-slate-900 text-slate-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPwd(v => !v)}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600 cursor-pointer"
                  >
                    {showPwd ? <Lock className="w-4 h-4" /> : <Key className="w-4 h-4" />}
                  </button>
                </div>
              )}
            </div>
          </label>
        </div>

        <div className="flex gap-2 pt-1">
          <button
            onClick={onClose}
            className="flex-1 py-2.5 rounded-2xl border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-bold text-xs hover:bg-slate-50 dark:hover:bg-slate-800 transition cursor-pointer"
          >
            Cancelar
          </button>
          <button
            onClick={handleConfirm}
            disabled={mode === 'custom' && customPwd.length < 6}
            className="flex-1 py-2.5 rounded-2xl bg-slate-900 dark:bg-white text-white dark:text-slate-900 font-black text-xs disabled:opacity-40 disabled:cursor-not-allowed transition cursor-pointer"
          >
            Confirmar
          </button>
        </div>
      </div>
    </Modal>
  )
}

/** "Chrome en Windows": lo que alcanza para reconocer el equipo. El texto completo queda al pasar el mouse. */
function nombreEquipo(ua: string | null): string {
  if (!ua) return "Sin datos"
  const sistema = /Android/.test(ua) ? "Android" : /iPhone|iPad/.test(ua) ? "iPhone o iPad" : /Windows/.test(ua) ? "Windows" : /Mac OS/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : ""
  const programa = /Electron/.test(ua) ? "Programa de caja" : /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "Aplicación"
  return sistema ? `${programa} en ${sistema}` : ua.slice(0, 40)
}

function IngresosModal({ usuario, onClose }: { usuario: TenantUser; onClose: () => void }) {
  const [filas, setFilas] = useState<{ cuando: string; ip: string | null; equipo: string | null }[] | null>(null)
  const [error, setError] = useState("")
  useEffect(() => { api.auth.users.ingresos(usuario.id).then(setFilas).catch((e) => setError(e?.message || "No se pudo cargar")) }, [usuario.id])
  return (
    <Modal open onClose={onClose} title={`Ingresos de ${usuario.nombre}`}>
      {error ? <p className="text-sm text-rose-600">{error}</p>
        : !filas ? <Loader2 className="mx-auto my-8 h-5 w-5 animate-spin text-slate-400" />
        : !filas.length ? <p className="py-6 text-center text-sm text-slate-500">Todavía no hay ingresos anotados. Se anotan desde el próximo.</p>
        : (
          <div className="max-h-96 overflow-y-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-xs text-slate-500"><tr><th className="py-2">Fecha y hora</th><th>Equipo</th><th>IP</th></tr></thead>
              <tbody>
                {filas.map((f, i) => (
                  <tr key={i} data-ingreso className="border-t border-slate-100 dark:border-slate-800">
                    <td className="whitespace-nowrap py-2 pr-4 tabular-nums">{formatDateTime(f.cuando)}</td>
                    <td className="pr-4" title={f.equipo || ""}>{nombreEquipo(f.equipo)}</td>
                    <td className="tabular-nums">{f.ip || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </Modal>
  )
}
