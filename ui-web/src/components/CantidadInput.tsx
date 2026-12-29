import { useEffect, useState } from "react"

interface Props { valor: number; onCambio: (n: number) => void; className?: string; "aria-label"?: string }

/** Cantidad mayor a cero, hasta tres decimales (2,5 kg). Mientras se escribe no corrige; al salir con algo inválido vuelve al último valor válido. */
export default function CantidadInput({ valor, onCambio, ...resto }: Props) {
  const [texto, setTexto] = useState(String(valor))
  useEffect(() => { setTexto((t) => (Number(t) === valor ? t : String(valor))) }, [valor])
  return (
    <input type="number" min={0.001} step="any" value={texto} {...resto} onBlur={() => setTexto(String(valor))}
      onChange={(e) => {
        setTexto(e.target.value)
        const n = Math.round(Number(e.target.value) * 1000) / 1000
        if (n > 0) onCambio(n)
      }} />
  )
}
