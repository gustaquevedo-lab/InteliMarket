"""Qué estados cuentan como venta hecha. "confirmado" es el de una venta recién facturada; pasa a "completado" cuando se
termina de cobrar, y todas las migradas del sistema anterior están así: mirar solo "confirmado" las deja afuera."""
VENTA_HECHA = ("confirmado", "completada", "completado", "pagado")
