import { useState, useMemo, useEffect } from "react"
import { createPortal } from "react-dom"
import {
  X,
  Pencil,
  Trash2,
  Check,
  Plus,
  Search,
  Loader2,
  Layers,
  Tag,
  Award,
  AlertTriangle,
} from "lucide-react"
import {
  api,
  type Category,
  type ProductSection,
  type ProductBrand,
  type Representative,
} from "../../api"

export type TaxonomyTab = "sections" | "categories" | "brands"

interface TaxonomyManagerModalProps {
  isOpen: boolean
  initialTab?: TaxonomyTab
  sections: ProductSection[]
  categories: Category[]
  brands: ProductBrand[]
  representatives: Representative[]
  onClose: () => void
  onSectionsChange: (next: ProductSection[]) => void
  onCategoriesChange: (next: Category[]) => void
  onBrandsChange: (next: ProductBrand[]) => void
  onItemDeleted?: (type: TaxonomyTab, id: string) => void
}

export function TaxonomyManagerModal({
  isOpen,
  initialTab = "sections",
  sections,
  categories,
  brands,
  representatives,
  onClose,
  onSectionsChange,
  onCategoriesChange,
  onBrandsChange,
  onItemDeleted,
}: TaxonomyManagerModalProps) {
  const [activeTab, setActiveTab] = useState<TaxonomyTab>(initialTab)
  const [search, setSearch] = useState("")

  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab)
      setSearch("")
      setEditingId(null)
      setConfirmDelete(null)
      setDeletingCat(null)
      setErrorMsg(null)
    }
  }, [isOpen, initialTab])

  useEffect(() => {
    if (!isOpen) return
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation()
        onClose()
      }
    }
    window.addEventListener("keydown", handleEsc, true)
    return () => window.removeEventListener("keydown", handleEsc, true)
  }, [isOpen, onClose])
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [savingId, setSavingId] = useState<string | null>(null)

  // Quick create state
  const [newName, setNewName] = useState("")
  const [newSectionId, setNewSectionId] = useState("")
  const [newRepId, setNewRepId] = useState("")
  const [creating, setCreating] = useState(false)

  // Inline edit state
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editName, setEditName] = useState("")
  const [editSectionId, setEditSectionId] = useState("")
  const [editRepId, setEditRepId] = useState("")

  // Category safe delete reassignment state
  const [deletingCat, setDeletingCat] = useState<{
    id: string
    nombre: string
    productCount: number
  } | null>(null)
  const [reassignToId, setReassignToId] = useState("")

  // Simple delete confirmation state for sections/brands or empty categories
  const [confirmDelete, setConfirmDelete] = useState<{
    type: TaxonomyTab
    id: string
    nombre: string
  } | null>(null)

  const filteredSections = useMemo(() => {
    const q = search.trim().toLowerCase()
    return q ? sections.filter((s) => s.nombre.toLowerCase().includes(q)) : sections
  }, [sections, search])

  const filteredCategories = useMemo(() => {
    const q = search.trim().toLowerCase()
    return q ? categories.filter((c) => c.nombre.toLowerCase().includes(q)) : categories
  }, [categories, search])

  const filteredBrands = useMemo(() => {
    const q = search.trim().toLowerCase()
    return q ? brands.filter((b) => b.nombre.toLowerCase().includes(q)) : brands
  }, [brands, search])

  if (!isOpen) return null

  const switchTab = (tab: TaxonomyTab) => {
    setActiveTab(tab)
    setSearch("")
    setEditingId(null)
    setConfirmDelete(null)
    setDeletingCat(null)
    setErrorMsg(null)
    setNewName("")
  }

  const handleCreate = async () => {
    const trimmed = newName.trim()
    if (!trimmed) return
    setCreating(true)
    setErrorMsg(null)
    try {
      if (activeTab === "sections") {
        const created = await api.sections.create({ nombre: trimmed })
        onSectionsChange([...sections, created])
      } else if (activeTab === "categories") {
        const created = await api.categories.create({
          nombre: trimmed,
          section_id: newSectionId || undefined,
        })
        onCategoriesChange([...categories, created])
      } else {
        const created = await api.brands.create({
          nombre: trimmed,
          representative_id: newRepId || undefined,
        })
        onBrandsChange([...brands, created])
      }
      setNewName("")
      setNewSectionId("")
      setNewRepId("")
    } catch (err: any) {
      setErrorMsg(err?.message || "No se pudo crear el registro.")
    } finally {
      setCreating(false)
    }
  }

  const startEdit = (item: any) => {
    setEditingId(item.id)
    setEditName(item.nombre || "")
    setEditSectionId(item.section_id || "")
    setEditRepId(item.representative_id || "")
    setConfirmDelete(null)
    setDeletingCat(null)
    setErrorMsg(null)
  }

  const handleSaveEdit = async (id: string) => {
    const trimmed = editName.trim()
    if (!trimmed) return
    setSavingId(id)
    setErrorMsg(null)
    try {
      if (activeTab === "sections") {
        const updated = await api.sections.update(id, { nombre: trimmed })
        onSectionsChange(sections.map((s) => (s.id === id ? updated : s)))
      } else if (activeTab === "categories") {
        const updated = await api.categories.update(id, {
          nombre: trimmed,
          section_id: editSectionId ? editSectionId : (null as any),
        })
        onCategoriesChange(categories.map((c) => (c.id === id ? updated : c)))
      } else {
        const updated = await api.brands.update(id, {
          nombre: trimmed,
          representative_id: editRepId ? editRepId : (null as any),
        })
        onBrandsChange(brands.map((b) => (b.id === id ? updated : b)))
      }
      setEditingId(null)
    } catch (err: any) {
      setErrorMsg(err?.message || "No se pudo guardar los cambios.")
    } finally {
      setSavingId(null)
    }
  }

  const requestDelete = async (type: TaxonomyTab, id: string, nombre: string) => {
    setErrorMsg(null)
    setEditingId(null)
    setConfirmDelete(null)
    setDeletingCat(null)

    if (type === "categories") {
      setSavingId(id)
      try {
        const res = await api.categories.productCount(id)
        const count = res?.product_count ?? 0
        if (count > 0) {
          const firstOther = categories.find((c) => c.id !== id)
          setReassignToId(firstOther?.id || "")
          setDeletingCat({ id, nombre, productCount: count })
        } else {
          setConfirmDelete({ type, id, nombre })
        }
      } catch (err: any) {
        setErrorMsg(err?.message || "No se pudo verificar los productos de la categoría.")
      } finally {
        setSavingId(null)
      }
      return
    }

    setConfirmDelete({ type, id, nombre })
  }

  const executeConfirmDelete = async () => {
    if (!confirmDelete) return
    const { type, id } = confirmDelete
    setSavingId(id)
    setErrorMsg(null)
    try {
      if (type === "sections") {
        await api.sections.delete(id)
        onSectionsChange(sections.filter((s) => s.id !== id))
        // Sync categories whose section_id was this section
        onCategoriesChange(
          categories.map((c) => (c.section_id === id ? { ...c, section_id: undefined } : c))
        )
      } else if (type === "categories") {
        await api.categories.deleteSafe(id)
        onCategoriesChange(categories.filter((c) => c.id !== id))
      } else {
        await api.brands.delete(id)
        onBrandsChange(brands.filter((b) => b.id !== id))
      }
      onItemDeleted?.(type, id)
      setConfirmDelete(null)
    } catch (err: any) {
      setErrorMsg(err?.message || "No se pudo eliminar el registro.")
    } finally {
      setSavingId(null)
    }
  }

  const executeReassignAndDeleteCategory = async () => {
    if (!deletingCat || !reassignToId) return
    setSavingId(deletingCat.id)
    setErrorMsg(null)
    try {
      await api.categories.deleteSafe(deletingCat.id, reassignToId)
      onCategoriesChange(categories.filter((c) => c.id !== deletingCat.id))
      onItemDeleted?.("categories", deletingCat.id)
      setDeletingCat(null)
      setReassignToId("")
    } catch (err: any) {
      setErrorMsg(err?.message || "No se pudo reasignar y eliminar la categoría.")
    } finally {
      setSavingId(null)
    }
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[10050] flex items-center justify-center bg-black/60 backdrop-blur-xs p-4"
      onClick={(e) => e.stopPropagation()}
    >
      <div className="w-full max-w-3xl max-h-[90vh] flex flex-col overflow-hidden rounded-2xl shadow-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700">
        {/* Cabecera */}
        <div className="shrink-0 px-5 py-4 border-b border-slate-200 dark:border-slate-700 flex items-center justify-between">
          <div>
            <h3 className="text-base font-bold text-slate-900 dark:text-white">
              Gestionar Secciones, Categorías y Marcas
            </h3>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Creá, editá o eliminá la taxonomía comercial de tus productos
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Tabs */}
        <div className="shrink-0 px-5 pt-3 border-b border-slate-200 dark:border-slate-700 flex gap-2 bg-slate-50/70 dark:bg-slate-900/60">
          <button
            type="button"
            onClick={() => switchTab("sections")}
            className={`px-3.5 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 transition-colors ${
              activeTab === "sections"
                ? "border-indigo-600 text-indigo-600 dark:text-indigo-400 bg-white dark:bg-slate-900"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span>Secciones ({sections.length})</span>
          </button>
          <button
            type="button"
            onClick={() => switchTab("categories")}
            className={`px-3.5 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 transition-colors ${
              activeTab === "categories"
                ? "border-indigo-600 text-indigo-600 dark:text-indigo-400 bg-white dark:bg-slate-900"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400"
            }`}
          >
            <Tag className="w-3.5 h-3.5" />
            <span>Categorías / Líneas ({categories.length})</span>
          </button>
          <button
            type="button"
            onClick={() => switchTab("brands")}
            className={`px-3.5 py-2 text-xs font-bold rounded-t-lg border-b-2 flex items-center gap-1.5 transition-colors ${
              activeTab === "brands"
                ? "border-indigo-600 text-indigo-600 dark:text-indigo-400 bg-white dark:bg-slate-900"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400"
            }`}
          >
            <Award className="w-3.5 h-3.5" />
            <span>Marcas ({brands.length})</span>
          </button>
        </div>

        {/* Alertas y Confirmaciones Fijas (siempre visibles sin scrollear) */}
        {(errorMsg || confirmDelete || deletingCat) && (
          <div className="shrink-0 px-5 pt-4 space-y-2">
            {errorMsg && (
              <div className="p-3 rounded-xl bg-rose-50 dark:bg-rose-950/40 border border-rose-200 dark:border-rose-800 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{errorMsg}</span>
              </div>
            )}

            {confirmDelete && (
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 space-y-2">
                <p className="text-xs font-semibold text-amber-900 dark:text-amber-200">
                  ¿Eliminar "{confirmDelete.nombre}"?
                  {confirmDelete.type === "sections" &&
                    " Las categorías asociadas quedarán sin sección asignada."}
                  {confirmDelete.type === "brands" &&
                    " Los productos asociados quedarán sin marca asignada."}
                </p>
                <div className="flex items-center gap-2 justify-end">
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(null)}
                    className="btn-secondary text-xs px-3 py-1"
                  >
                    Cancelar
                  </button>
                  <button
                    type="button"
                    disabled={savingId === confirmDelete.id}
                    onClick={executeConfirmDelete}
                    className="px-3 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold flex items-center gap-1"
                  >
                    {savingId === confirmDelete.id && <Loader2 className="w-3 h-3 animate-spin" />}
                    <span>Confirmar eliminación</span>
                  </button>
                </div>
              </div>
            )}

            {deletingCat && (
              <div className="p-3.5 rounded-xl bg-amber-50 dark:bg-amber-950/40 border border-amber-200 dark:border-amber-800 space-y-2.5">
                <p className="text-xs font-semibold text-amber-900 dark:text-amber-200">
                  La categoría "{deletingCat.nombre}" tiene {deletingCat.productCount} producto(s) asignado(s).
                  Elegí a qué categoría reasignarlos antes de eliminar:
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={reassignToId}
                    onChange={(e) => setReassignToId(e.target.value)}
                    className="input-field flex-1 text-xs py-1.5"
                  >
                    <option value="">Seleccionar categoría destino...</option>
                    {categories
                      .filter((c) => c.id !== deletingCat.id)
                      .map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.nombre}
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => setDeletingCat(null)}
                    className="btn-secondary text-xs px-3 py-1.5"
                  >
                    Cancelar
                  </button>
                  <button
                    type="button"
                    disabled={!reassignToId || savingId === deletingCat.id}
                    onClick={executeReassignAndDeleteCategory}
                    className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1"
                  >
                    {savingId === deletingCat.id && <Loader2 className="w-3 h-3 animate-spin" />}
                    <span>Reasignar y eliminar</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Cuerpo Central Scrolleable */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {/* Barra de creación rápida */}
          <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault()
                  handleCreate()
                }
              }}
              placeholder={
                activeTab === "sections"
                  ? "Nueva sección (ej. Bebidas, Limpieza)..."
                  : activeTab === "categories"
                  ? "Nueva categoría (ej. Gaseosas, Jabones)..."
                  : "Nueva marca (ej. Coca-Cola, Brahma)..."
              }
              className="input-field flex-1 min-w-[200px] text-xs py-1.5"
            />
            {activeTab === "categories" && (
              <select
                value={newSectionId}
                onChange={(e) => setNewSectionId(e.target.value)}
                className="input-field text-xs py-1.5 w-48"
              >
                <option value="">Sin sección asignada</option>
                {sections.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.nombre}
                  </option>
                ))}
              </select>
            )}
            {activeTab === "brands" && (
              <select
                value={newRepId}
                onChange={(e) => setNewRepId(e.target.value)}
                className="input-field text-xs py-1.5 w-48"
              >
                <option value="">Sin representante</option>
                {representatives.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.nombre}
                  </option>
                ))}
              </select>
            )}
            <button
              type="button"
              disabled={!newName.trim() || creating}
              onClick={handleCreate}
              className="btn-primary text-xs px-3 py-1.5 flex items-center gap-1 shrink-0"
            >
              {creating ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
              <span>Agregar</span>
            </button>
          </div>

          {/* Buscador */}
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Buscar por nombre..."
              className="input-field w-full pl-9 text-xs py-1.5"
            />
          </div>

          {/* Listado */}
          <div className="divide-y divide-slate-100 dark:divide-slate-800 border border-slate-200 dark:border-slate-700 rounded-xl overflow-hidden">
            {activeTab === "sections" &&
              (filteredSections.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400">
                  No se encontraron secciones.
                </div>
              ) : (
                filteredSections.map((sec) => (
                  <div
                    key={sec.id}
                    className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/50"
                  >
                    {editingId === sec.id ? (
                      <div className="flex-1 flex items-center gap-2">
                        <input
                          type="text"
                          autoFocus
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter") {
                              e.preventDefault()
                              handleSaveEdit(sec.id)
                            }
                            if (e.key === "Escape") setEditingId(null)
                          }}
                          className="input-field flex-1 text-xs py-1"
                        />
                        <button
                          type="button"
                          disabled={savingId === sec.id || !editName.trim()}
                          onClick={() => handleSaveEdit(sec.id)}
                          className="p-1.5 rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
                          title="Guardar"
                        >
                          {savingId === sec.id ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <Check className="w-3.5 h-3.5" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-700"
                          title="Cancelar"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ) : (
                      <>
                        <div className="min-w-0">
                          <span className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                            {sec.nombre}
                          </span>
                        </div>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            onClick={() => startEdit(sec)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 transition-colors"
                            title="Editar sección"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={savingId === sec.id}
                            onClick={() => requestDelete("sections", sec.id, sec.nombre)}
                            className="p-1.5 rounded-lg text-slate-500 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/50 transition-colors"
                            title="Eliminar sección"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                ))
              ))}

            {activeTab === "categories" &&
              (filteredCategories.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400">
                  No se encontraron categorías.
                </div>
              ) : (
                filteredCategories.map((cat) => {
                  const secName = sections.find((s) => s.id === cat.section_id)?.nombre
                  return (
                    <div
                      key={cat.id}
                      className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/50"
                    >
                      {editingId === cat.id ? (
                        <div className="flex-1 flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            autoFocus
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault()
                                handleSaveEdit(cat.id)
                              }
                              if (e.key === "Escape") setEditingId(null)
                            }}
                            className="input-field flex-1 min-w-[160px] text-xs py-1"
                          />
                          <select
                            value={editSectionId}
                            onChange={(e) => setEditSectionId(e.target.value)}
                            className="input-field text-xs py-1 w-44"
                          >
                            <option value="">Sin sección</option>
                            {sections.map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.nombre}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={savingId === cat.id || !editName.trim()}
                            onClick={() => handleSaveEdit(cat.id)}
                            className="p-1.5 rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
                            title="Guardar"
                          >
                            {savingId === cat.id ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Check className="w-3.5 h-3.5" />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-700"
                            title="Cancelar"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <div className="min-w-0 flex items-center gap-2">
                            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100 truncate">
                              {cat.nombre}
                            </span>
                            {secName && (
                              <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium shrink-0">
                                {secName}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              onClick={() => startEdit(cat)}
                              className="p-1.5 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 transition-colors"
                              title="Editar categoría"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={savingId === cat.id}
                              onClick={() => requestDelete("categories", cat.id, cat.nombre)}
                              className="p-1.5 rounded-lg text-slate-500 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/50 transition-colors"
                              title="Eliminar categoría"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  )
                })
              ))}

            {activeTab === "brands" &&
              (filteredBrands.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400">
                  No se encontraron marcas.
                </div>
              ) : (
                filteredBrands.map((brand) => {
                  const repName = representatives.find((r) => r.id === brand.representative_id)?.nombre
                  return (
                    <div
                      key={brand.id}
                      className="px-4 py-2.5 flex items-center justify-between gap-3 hover:bg-slate-50 dark:hover:bg-slate-800/50"
                    >
                      {editingId === brand.id ? (
                        <div className="flex-1 flex flex-wrap items-center gap-2">
                          <input
                            type="text"
                            autoFocus
                            value={editName}
                            onChange={(e) => setEditName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault()
                                handleSaveEdit(brand.id)
                              }
                              if (e.key === "Escape") setEditingId(null)
                            }}
                            className="input-field flex-1 min-w-[160px] text-xs py-1"
                          />
                          <select
                            value={editRepId}
                            onChange={(e) => setEditRepId(e.target.value)}
                            className="input-field text-xs py-1 w-44"
                          >
                            <option value="">Sin representante</option>
                            {representatives.map((r) => (
                              <option key={r.id} value={r.id}>
                                {r.nombre}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            disabled={savingId === brand.id || !editName.trim()}
                            onClick={() => handleSaveEdit(brand.id)}
                            className="p-1.5 rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
                            title="Guardar"
                          >
                            {savingId === brand.id ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Check className="w-3.5 h-3.5" />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-200 dark:hover:bg-slate-700"
                            title="Cancelar"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <div className="min-w-0 flex items-center gap-2">
                            <span className="text-xs font-semibold text-slate-800 dark:text-slate-100 truncate">
                              {brand.nombre}
                            </span>
                            {repName && (
                              <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 font-medium shrink-0">
                                {repName}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              onClick={() => startEdit(brand)}
                              className="p-1.5 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 dark:hover:bg-indigo-950/50 transition-colors"
                              title="Editar marca"
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              disabled={savingId === brand.id}
                              onClick={() => requestDelete("brands", brand.id, brand.nombre)}
                              className="p-1.5 rounded-lg text-slate-500 hover:text-rose-600 hover:bg-rose-50 dark:hover:bg-rose-950/50 transition-colors"
                              title="Eliminar marca"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </>
                      )}
                    </div>
                  )
                })
              ))}
          </div>
        </div>

        {/* Pie de Acciones */}
        <div className="shrink-0 px-5 py-3 border-t border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 flex justify-end">
          <button type="button" onClick={onClose} className="btn-secondary text-xs px-4 py-1.5">
            Cerrar
          </button>
        </div>
      </div>
    </div>,
    document.body
  )
}
