import { getEmpresa } from "../utils/company"

/** Lineas del membrete con los datos de la empresa; lo que falta se omite. */
export default function DatosEmisor({ sep = " · " }: { sep?: string }) {
  const e = getEmpresa()
  const lineas = [
    [e.ruc && `RUC: ${e.ruc}`, e.timbrado && `Timbrado: ${e.timbrado}`].filter(Boolean).join(sep),
    [e.direccion, e.ciudad].filter(Boolean).join(" — "),
    [e.telefono && `Tel: ${e.telefono}`, e.email && `Email: ${e.email}`].filter(Boolean).join(sep),
  ]
  return <>{lineas.filter(Boolean).map((l) => <div key={l}>{l}</div>)}</>
}
