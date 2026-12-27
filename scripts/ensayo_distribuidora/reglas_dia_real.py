"""Traduce los controles del dia real a los procesos del panel.  uso: reglas_dia_real.py res_cargas.json res_cajas.json commit salida.json
igual = todo coincide con el legacy; parcial = coincide pero falta algo dicho aca; falla = falta un control, no termino o aparecio una diferencia nueva."""
import json, sys
from datetime import datetime
from zoneinfo import ZoneInfo

# diferencias ya estudiadas: control -> (cuantas como maximo, por que). Una mas y el proceso falla.
CONOCIDAS = {
    "precio lista 0": (1, "1 precio 1 % menor, cambiado a mano en una linea (las otras 8 de esa factura van a precio de lista)"),
    "monto firmado de factura a credito": (2, "2 firmadas con nota de crédito hecha en otra caja"),
}
CARGA = ["pedidos por carga", "pedido creado", "pedido aprobado", "viaje creado", "pedidos en la carga", "monto de la carga", "peso de la carga", "productos de la carga", "cantidad por producto"]
HOJA = ["orden de carga responde", "productos de la carga", "cantidad por producto", "cajas y unidades por producto", "cortes por sector"]
CIERRE = ["cierre global", "cajas del grupo", "efectivo del grupo", "cheques del grupo", "depositado del grupo", "deposito registrado", "total por concepto del grupo", "una caja no entra en dos cierres", "con caja abierta con movimientos no cierra"]
ASIENTO = ["asiento de la caja por cuenta", "asiento de la caja: costo y mercaderia"]
REGLAS = {  # proceso: (parte, controles, lo que esta prueba no puede ver)
    "01-02": ("cargas", ["reserva sube lo pedido y el stock no se mueve", "facturar baja el stock y libera la reserva"], ""),  # el disponible contra el legacy lo compara a diario comparar_valores.py (26-dic: 87.596, 0 difs)
    "01-03": ("cargas", ["precio lista 0", "precio lista 1", "precio lista 2", "precio lista 3", "precio lista 5", "precio especial por cliente"], ""),
    "01-05": ("cargas", ["precio especial por cliente"], ""),  # mas lineas de jun-dic: comparar_especiales.py
    "01-18": ("cargas", ["pedido creado", "pedido plazo", "plazo mayor al del cliente pide autorizacion", "total del pedido"], ""),
    "03-01": ("cargas", CARGA, ""),
    "03-04": ("cargas", HOJA, "Que una persona imprima la hoja y la compare con la del legacy."),
    "03-05": ("cargas", ["carga facturada", "total facturado por carga", "total de cada factura", "IVA de cada factura", "repetir no duplica", "una sola factura por pedido"], ""),
    "04-01": ("cargas", CARGA, ""),
    "04-02": ("cargas", HOJA + ["peso de la carga", "carga facturada"], "Que una persona imprima el consolidado y lo compare; la numeración fiscal se prueba al salir en vivo."),
    "04-04": ("cajas", ["camion acepta la carga", "salida registrada", "llegada registrada", "camion, chofer, ayudante y km", "un registro de camion por caja"], ""),
    "04-08": ("cajas", ["caja cerrada", "diferencia de caja", "importe por concepto en cada caja", "rendicion autorizada", "autorizacion previa"], ""),
    "04-15": ("cajas", CIERRE, ""),
    "05-03": ("cajas", ["lista de clientes que firman", "firmada aceptada", "firmada con su factura", "monto firmado de factura contado", "monto firmado de factura a credito", "vencimiento de la firmada al plazo del cliente, factura contado", "vencimiento de la firmada al plazo pactado, factura a credito"], ""),
    "05-04": ("cajas", ["cobro registrado", "saldo de la cuenta despues del cobro", "importe por concepto en cada caja"], ""),
    "05-22": ("cajas", CIERRE, ""),
    "09-03": ("cajas", ["caja sin asientos pendientes"] + ASIENTO, ""),
    "09-04": ("cajas", ["rendicion autorizada", "caja sin asientos pendientes"] + ASIENTO, ""),
    "09-06": ("cajas", ["nota con su factura", "nota de credito creada", "nota de credito aprobada", "total de la nota de credito", "caja sin asientos pendientes"] + ASIENTO, ""),
    "09-08": ("cajas", ["caja sin asientos pendientes", "asiento de la caja por cuenta"], ""),
}


def evaluar(partes):
    out = {}
    for regla, (parte, controles, falta) in REGLAS.items():
        res, C = "igual", partes[parte]["controles"]; det, faltas = [], []
        if partes[parte]["error"]: res = "falla"; faltas.append("La prueba no terminó: " + partes[parte]["error"][:120])
        for c in controles:
            x, r = C.get(c, {"n": 0, "mal": 0}), C.get(c + " (con redondeo)", {"n": 0, "mal": 0})
            n, mal = x["n"] + r["n"], x["mal"] + r["mal"]; det.append(f"{c} {n - mal} de {n}")
            if not n: res = "falla"; faltas.append(f"No se pudo comprobar: {c}.")
            elif mal:
                tope, motivo = CONOCIDAS.get(c, (0, ""))
                if mal > tope: res = "falla"; faltas.append(f"Diferencia nueva en {c}: {mal} de {n}.")
                else: res = "parcial" if res == "igual" else res; faltas.append(motivo[0].upper() + motivo[1:] + ".")
        if falta: res = "parcial" if res == "igual" else res; faltas.append(falta)
        out[regla] = {"resultado": res, "detalle": "; ".join(det), "falta": " ".join(faltas)}
    return out


def _probarse():
    bien = {"error": None, "controles": {c: {"n": 5, "mal": 0} for _, cs, _ in REGLAS.values() for c in cs}}
    r = evaluar({"cargas": bien, "cajas": bien}); assert r["04-15"]["resultado"] == "igual" and r["03-04"]["resultado"] == "parcial"
    roto = json.loads(json.dumps(bien)); roto["controles"]["diferencia de caja"]["mal"] = 1; del roto["controles"]["salida registrada"]
    r = evaluar({"cargas": bien, "cajas": roto}); assert r["04-08"]["resultado"] == r["04-04"]["resultado"] == "falla" and r["05-04"]["resultado"] == "igual"
    r = evaluar({"cargas": {**bien, "error": "x"}, "cajas": bien}); assert r["03-01"]["resultado"] == "falla"


if __name__ == "__main__":
    _probarse(); a, b, commit, salida = sys.argv[1:]
    reglas = evaluar({"cargas": json.load(open(a)), "cajas": json.load(open(b))})
    json.dump({"prueba": "dia_real", "corrida": datetime.now(ZoneInfo("America/Asuncion")).strftime("%Y-%m-%dT%H:%M"), "commit": commit, "reglas": reglas,
               "como": "Repite el 23-dic-2026 en una copia: 46 cargas y las 74 cajas del grupo 6583, y compara cada cifra con el legacy."}, open(salida, "w"), ensure_ascii=False, indent=1)
    for k, v in reglas.items(): print(k, v["resultado"], "·", v["falta"])
