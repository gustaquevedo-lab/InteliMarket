"""Fórmula de rendición de una caja de cobrador (una sesión = una caja/salida). Función pura, sin base de datos:
la usan la API (service.py) y el comparador contra el sistema viejo de Casa Gonzalito.

    efectivo y cheques a entregar = facturas de la carga - crédito (lo que quedó por cobrar) + cobros de deudas
                                    + otros ingresos - devoluciones/notas de crédito
                                    - depósitos y transferencias de clientes - gastos autorizados

`credito` es el saldo por cobrar que dejaron esas facturas (ya neto de sus notas de crédito): una factura
a crédito se cobró en el acto si no dejó saldo, y una de contado puede dejar saldo parcial.
"""
from api.src.common.money import gs

CONTROL_1_KEYS = (
    "facturas",
    "cobros",
    "cobros_cheques_plazo",
    "cobros_cheques_devueltos",
    "cobros_pagares",
    "otros_ingresos",
)
CONTROL_0_DOC_KEYS = (
    "credito",
    "devoluciones",
    "depositos",
    "gastos",
    "pagares",
    "cheques_devueltos",
    "pagos_proveedores",
    "anticipos",
)
COMPONENTES = CONTROL_1_KEYS + CONTROL_0_DOC_KEYS


def calcular_rendicion(mov: dict) -> dict:
    c = {k: int(gs(mov.get(k))) for k in COMPONENTES}
    c["control_1"] = sum(c[k] for k in CONTROL_1_KEYS)
    c["control_0_docs"] = sum(c[k] for k in CONTROL_0_DOC_KEYS)
    c["total"] = c["control_1"] - c["control_0_docs"]
    return c
