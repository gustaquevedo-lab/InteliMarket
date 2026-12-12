import React from "react"

export interface ResponsiveColumn<T> {
  key: string
  header: string
  render: (row: T) => React.ReactNode
  align?: "left" | "right" | "center"
  className?: string
  mobileHidden?: boolean
  mobilePrimary?: boolean
}

interface ResponsiveTableProps<T> {
  data: T[]
  columns: ResponsiveColumn<T>[]
  keyExtractor: (row: T, index: number) => string
  onRowClick?: (row: T) => void
  emptyMessage?: string
  ariaLabel?: string
}

/** Tabla semántica en escritorio (>= md) y tarjetas apiladas táctiles en móvil (< md). */
export function ResponsiveTable<T>({
  data,
  columns,
  keyExtractor,
  onRowClick,
  emptyMessage = "Sin registros para mostrar.",
  ariaLabel = "Tabla de datos",
}: ResponsiveTableProps<T>) {
  if (data.length === 0) {
    return (
      <div className="card p-8 text-center text-sm text-gray-500 dark:text-gray-400">
        {emptyMessage}
      </div>
    )
  }

  const primaryCol = columns.find((c) => c.mobilePrimary) || columns[0]
  const detailCols = columns.filter((c) => c !== primaryCol && !c.mobileHidden)

  return (
    <>
      {/* Escritorio: tabla semántica con scroll horizontal seguro */}
      <div
        role="region"
        aria-label={ariaLabel}
        tabIndex={0}
        className="hidden md:block table-responsive-wrap"
      >
        <table className="w-full text-sm text-left border-collapse">
          <thead>
            <tr className="border-b border-gray-200 dark:border-gray-700 text-[11px] font-bold uppercase tracking-wider text-gray-500 dark:text-gray-400">
              {columns.map((col) => (
                <th
                  key={col.key}
                  className={`py-3 px-3 whitespace-nowrap ${
                    col.align === "right" ? "text-right" : col.align === "center" ? "text-center" : "text-left"
                  }`}
                >
                  {col.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
            {data.map((row, idx) => (
              <tr
                key={keyExtractor(row, idx)}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                className={
                  onRowClick
                    ? "hover:bg-gray-50 dark:hover:bg-slate-800/60 cursor-pointer transition-colors"
                    : "hover:bg-gray-50/50 dark:hover:bg-slate-800/30"
                }
              >
                {columns.map((col) => (
                  <td
                    key={col.key}
                    className={`py-3 px-3 ${
                      col.align === "right" ? "text-right" : col.align === "center" ? "text-center" : "text-left"
                    } ${col.className || ""}`}
                  >
                    {col.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Móvil: tarjetas apiladas */}
      <div className="md:hidden space-y-2.5" role="list" aria-label={ariaLabel}>
        {data.map((row, idx) => (
          <div
            key={keyExtractor(row, idx)}
            role="listitem"
            onClick={onRowClick ? () => onRowClick(row) : undefined}
            className={`card p-3.5 space-y-2 text-left ${
              onRowClick ? "active:scale-[0.99] cursor-pointer" : ""
            }`}
          >
            <div className="font-semibold text-sm text-gray-900 dark:text-white border-b border-gray-100 dark:border-gray-700/60 pb-2">
              {primaryCol.render(row)}
            </div>
            <div className="grid grid-cols-2 gap-x-3 gap-y-1.5 text-xs">
              {detailCols.map((col) => (
                <div key={col.key} className="min-w-0">
                  <span className="block text-[10px] font-bold uppercase tracking-wider text-gray-400 dark:text-gray-500">
                    {col.header}
                  </span>
                  <div className="text-gray-800 dark:text-gray-200 truncate">{col.render(row)}</div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </>
  )
}
