#!/bin/bash
# 03-23: las cajas del 23/12 otra vez, con lo devuelto rechazado por el cliente al recibir (no cargado despues en la oficina). No toca el panel.   rechazos.sh
ENSAYO_RECHAZOS=1 exec bash "$(dirname "$0")/dia_real.sh" cajas
