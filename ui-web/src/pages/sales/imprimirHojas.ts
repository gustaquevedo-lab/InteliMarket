/** Imprime las hojas ya dibujadas en un marco aislado, con los estilos de la aplicación. Vuelve cuando se cierra el diálogo. */
export async function imprimirHojas(contenedor: HTMLElement, titulo: string, modo: "a4" | "ticket" = "a4"): Promise<void> {
  document.getElementById("factura-print-iframe")?.remove()
  const iframe = document.createElement("iframe")
  iframe.id = "factura-print-iframe"
  Object.assign(iframe.style, { position: "fixed", right: "0", bottom: "0", width: "0", height: "0", border: "0", opacity: "0", pointerEvents: "none" })
  document.body.appendChild(iframe)
  const doc = iframe.contentWindow!.document
  const estilos = Array.from(document.querySelectorAll("link[rel='stylesheet'], style")).map((el) => el.outerHTML).join("\n")
  const listo = new Promise<void>((r) => { iframe.onload = () => r(); setTimeout(r, 4000) })
  doc.open()
  doc.write(`<!DOCTYPE html>
      <html lang="es">
        <head>
          <meta charset="utf-8">
          <title>${titulo.replace(/[<>&]/g, "")}</title>
          ${estilos}
          <style>
            @page {
              size: ${modo === "ticket" ? "80mm auto" : "A4 portrait"};
              margin: 0;
            }
            * {
              box-sizing: border-box !important;
              -webkit-print-color-adjust: exact !important;
              print-color-adjust: exact !important;
              color-adjust: exact !important;
            }
            html, body {
              margin: 0 !important;
              padding: 0 !important;
              background: #fff !important;
              color: #000 !important;
              font-family: 'Plus Jakarta Sans', 'Inter', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif !important;
              -webkit-font-smoothing: antialiased !important;
            }
            .font-mono {
              font-family: 'JetBrains Mono', 'IBM Plex Mono', monospace !important;
              font-variant-numeric: tabular-nums !important;
            }
            #facturas-print-container {
              display: block !important;
              width: 100% !important;
              margin: 0 !important;
              padding: 0 !important;
            }
            .factura-a4-page {
              width: 210mm !important;
              height: 297mm !important;
              max-height: 297mm !important;
              min-height: 297mm !important;
              page-break-before: auto !important;
              page-break-after: always !important;
              break-after: page !important;
              page-break-inside: avoid !important;
              break-inside: avoid !important;
              display: flex !important;
              flex-direction: column !important;
              justify-content: space-between !important;
              padding: 6mm 8mm 6mm 8mm !important;
              margin: 0 auto !important;
              box-sizing: border-box !important;
              overflow: hidden !important;
              background: #ffffff !important;
              border: none !important;
              box-shadow: none !important;
            }
            .factura-a4-page:last-child {
              page-break-after: auto !important;
              break-after: auto !important;
            }
            table {
              border-collapse: collapse !important;
              width: 100% !important;
            }
            .no-print {
              display: none !important;
            }
          </style>
        </head>
        <body>
          <div id="facturas-print-container">
            ${contenedor.innerHTML}
          </div>
        </body>
      </html>`)
  doc.close()
  await listo
  await new Promise((r) => setTimeout(r, 400))
  const w = iframe.contentWindow!
  w.focus()
  w.print() // en Chrome y Edge no sigue hasta que se cierra el diálogo
}
