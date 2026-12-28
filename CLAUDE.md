# InteliMarket — reglas canónicas

## Montos en guaraníes (obligatorio)

- Gs. no tiene decimales. Todo precio, costo, total, cuota, comisión o conversión se redondea **hacia arriba**
  al entero **en el momento del cálculo** y se guarda el entero (no es formato de pantalla): 1567,7 → 1568;
  10 unidades = 15680, nunca 15677.
- Única excepción, el **IVA: al más próximo** (DNIT). 10% = total/11, 5% = total/21; base = total − IVA.
- Usar siempre `api/src/common/money.py` (`gs`, `iva_incluido`, `iva_sobre_neto`) en el backend y
  `ui-web/src/utils/money.ts` (`gs`, `ivaIncluido`) en el frontend. No redondear montos por cuenta propia:
  `api/tests/test_money.py` falla si aparece `ROUND_CEILING` o un IVA `/11` `/21` fuera de esos módulos.
- Las listas de precio guardan el **precio final con IVA, entero** (el que se cobra). La factura imprime el IVA
  guardado en la venta, no lo recalcula.
- Proveedores con decimales: las líneas de compra van enteras y la diferencia con la factura del proveedor
  queda en `purchase_orders.ajuste_redondeo` (el total registrado es el del proveedor).

## Plan vigente de Casa Gonzalito

**Centro de control:** `PANEL_CASA_GONZALITO.html` (raíz, no se sube a GitHub): hoja de ruta, avance, prompt de cada proceso y
bitácora. Se maneja con `python3 docs/legacy-gonzalito/tablero/centro.py` (`--help` para todo):

- `siguiente` da la próxima tarea con su prompt completo; `tarea 04-15`, la de un proceso.
- `empezar 04-15 "quién"` antes de tocar nada; `cerrar 04-15 ESTADO --quien --que --como --evidencia --falta --commit` al terminar,
  también si empeoró. Trabajo que no cambia estados: `nota`.
- «probado» exige comparación con datos reales del legacy; «ensayado», haber corrido en la copia. Que haya código o pasen las
  pruebas con simulaciones es solo «programado». Si el proceso tiene prueba automática, el estado lo pone ella.
- Fases y decisiones están en `estado.json`. No editar el HTML ni `bitacora.jsonl` a mano.

- `cola` lista todo lo que falta en orden; `espera`, lo que depende de una persona. El orden y las anotaciones por tarea están en
  `docs/legacy-gonzalito/tablero/guias.md` (se edita a mano): anotar ahí lo aprendido.

Antes de trabajar en Distribuidora, leer `PLAN_CASA_GONZALITO.md` (raíz del repo: objetivo, reglas, decisiones, hoja de ruta) y
`docs/legacy-gonzalito/GUIA_DE_TRABAJO.md` (accesos, pruebas, copia, migraciones, despliegue y trampas).
