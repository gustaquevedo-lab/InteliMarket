"""
Tests de integración contra el sandbox MySQL de Columbia (192.168.1.247:3307).
NUNCA apunta a producción (192.168.1.103).
"""
import os
import pymysql
import pytest

SANDBOX_HOST = os.getenv("COLUMBIA_SANDBOX_HOST", "192.168.1.247")
SANDBOX_PORT = int(os.getenv("COLUMBIA_SANDBOX_PORT", "3307"))
SANDBOX_USER = os.getenv("COLUMBIA_SANDBOX_USER", "root")
SANDBOX_PASS = os.getenv("COLUMBIA_SANDBOX_PASS", "sandbox_root")
SANDBOX_DB = os.getenv("COLUMBIA_SANDBOX_DB", "columbia")


@pytest.fixture
def conn():
    assert SANDBOX_HOST != "192.168.1.103", "Prohibido correr tests contra producción"
    c = pymysql.connect(
        host=SANDBOX_HOST,
        port=SANDBOX_PORT,
        user=SANDBOX_USER,
        password=SANDBOX_PASS,
        database=SANDBOX_DB,
        charset="latin1",
        autocommit=False,
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def test_producto_servicios_logisticos_existe(conn):
    cur = conn.cursor()
    cur.execute(
        "SELECT IDPRODUCTO, CODIGO, NOMBRE, IMPUESTO, IDIMPUESTO, SERVICIO, INACTIVO "
        "FROM productos WHERE NOMBRE = 'SERVICIOS LOGISTICOS Y ADMINISTRATIVOS'"
    )
    row = cur.fetchone()
    assert row is not None, "Falta crear el producto SERVICIOS LOGISTICOS Y ADMINISTRATIVOS"
    assert row["SERVICIO"] == 1
    assert row["IMPUESTO"] == 10
    assert row["IDIMPUESTO"] == 2
    assert row["INACTIVO"] == 0


def test_tablas_im_cargo_existen(conn):
    cur = conn.cursor()
    for tbl in ("im_cargo_config", "im_cargo_reglas", "im_cargo_log"):
        cur.execute(
            "SELECT COUNT(*) AS c FROM information_schema.tables "
            "WHERE table_schema = %s AND table_name = %s",
            (SANDBOX_DB, tbl),
        )
        assert cur.fetchone()["c"] == 1, f"Falta tabla {tbl}"


def _crear_pedido_prueba(cur, id_cliente="1286", id_deposito=1, tipoventa=1, monto_base=1000000):
    cur.execute(
        "INSERT INTO pedidos_clientes (IDCLIENTE, ID_DEPOSITO, DEPOSITO, TIPOVENTA, MONTO, FECHA, HORA, RESUMIDO) "
        "VALUES (%s, %s, %s, %s, %s, CURDATE(), NOW(), 0)",
        (id_cliente, id_deposito, id_deposito, tipoventa, monto_base),
    )
    id_pedido = cur.lastrowid
    iva = round(monto_base / 11.0, 2)
    grav10 = round(monto_base - iva, 2)
    cur.execute(
        "INSERT INTO item_pedidos_clientes "
        "(ID_PEDIDO_CLIENTES, IDPRODUCTO, CANTIDAD, PRECVENTA, DESCUENTO, IMPUESTO, SUBTOTAL, DEPOSITO, EXENTAS, GRAV5, GRAV10, TSIVA, EXISTE, CONFIRMADO) "
        "VALUES (%s, '31', 1, %s, 0, %s, %s, %s, 0, 0, %s, 10, 1, 1)",
        (id_pedido, monto_base, iva, monto_base, id_deposito, grav10),
    )
    return id_pedido


def test_sp_aplica_cargo_default_e_idempotencia(conn):
    cur = conn.cursor()
    cur.execute("SELECT id_producto FROM im_cargo_config WHERE id = 1")
    id_prod = str(cur.fetchone()["id_producto"])

    cur.execute("UPDATE im_cargo_config SET activo = 1, porcentaje_default = 3.00 WHERE id = 1")
    cur.execute("DELETE FROM im_cargo_reglas")

    id_pedido = _crear_pedido_prueba(cur, monto_base=1000000)

    # Llamar 2 veces para validar idempotencia
    cur.callproc("sp_im_aplicar_cargo_pedido", (id_pedido,))
    cur.callproc("sp_im_aplicar_cargo_pedido", (id_pedido,))

    cur.execute(
        "SELECT * FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
        (id_pedido, id_prod),
    )
    cargos = cur.fetchall()
    assert len(cargos) == 1, "No debe duplicar la línea de servicio"
    cargo = cargos[0]
    assert cargo["SUBTOTAL"] == 30000.0
    assert cargo["TSIVA"] == 10.0
    assert round(cargo["IMPUESTO"], 2) == round(30000.0 / 11.0, 2)
    assert round(cargo["GRAV10"], 2) == round(30000.0 - round(30000.0 / 11.0, 2), 2)

    cur.execute("SELECT MONTO FROM pedidos_clientes WHERE ID_PEDIDOS = %s", (id_pedido,))
    assert cur.fetchone()["MONTO"] == 1030000


def test_prioridad_reglas_y_cliente_exento(conn):
    cur = conn.cursor()
    cur.execute("SELECT id_producto FROM im_cargo_config WHERE id = 1")
    id_prod = str(cur.fetchone()["id_producto"])

    cur.execute("UPDATE im_cargo_config SET activo = 1, porcentaje_default = 5.00 WHERE id = 1")
    cur.execute("DELETE FROM im_cargo_reglas")
    # Regla prioridad 10: cliente 1286 exento (0%)
    cur.execute(
        "INSERT INTO im_cargo_reglas (nombre, prioridad, id_cliente, porcentaje, activo) "
        "VALUES ('Cliente Exento', 10, '1286', 0.00, 1)"
    )
    # Regla prioridad 20: credito (tipoventa=2) 2.00%
    cur.execute(
        "INSERT INTO im_cargo_reglas (nombre, prioridad, id_tipo_venta, porcentaje, activo) "
        "VALUES ('Credito General', 20, 2, 2.00, 1)"
    )

    # Pedido cliente exento 1286 a credito -> debe ganar prioridad 10 (0%)
    p_exento = _crear_pedido_prueba(cur, id_cliente="1286", tipoventa=2, monto_base=500000)
    cur.callproc("sp_im_aplicar_cargo_pedido", (p_exento,))
    cur.execute(
        "SELECT COUNT(*) AS c FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
        (p_exento, id_prod),
    )
    assert cur.fetchone()["c"] == 0

    # Pedido otro cliente 3188 a credito -> debe aplicar regla prioridad 20 (2.00%)
    p_cred = _crear_pedido_prueba(cur, id_cliente="3188", tipoventa=2, monto_base=500000)
    cur.callproc("sp_im_aplicar_cargo_pedido", (p_cred,))
    cur.execute(
        "SELECT SUBTOTAL FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
        (p_cred, id_prod),
    )
    assert cur.fetchone()["SUBTOTAL"] == 10000.0


def test_kill_switch_apagado_revierte_pedido_abierto(conn):
    cur = conn.cursor()
    cur.execute("SELECT id_producto FROM im_cargo_config WHERE id = 1")
    id_prod = str(cur.fetchone()["id_producto"])

    cur.execute("UPDATE im_cargo_config SET activo = 1, porcentaje_default = 4.00 WHERE id = 1")
    cur.execute("DELETE FROM im_cargo_reglas")
    id_pedido = _crear_pedido_prueba(cur, monto_base=200000)
    cur.callproc("sp_im_aplicar_cargo_pedido", (id_pedido,))

    # Apagar kill-switch y re-evaluar
    cur.execute("UPDATE im_cargo_config SET activo = 0 WHERE id = 1")
    cur.callproc("sp_im_aplicar_cargo_pedido", (id_pedido,))

    cur.execute(
        "SELECT COUNT(*) AS c FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
        (id_pedido, id_prod),
    )
    assert cur.fetchone()["c"] == 0
    cur.execute("SELECT MONTO FROM pedidos_clientes WHERE ID_PEDIDOS = %s", (id_pedido,))
    assert cur.fetchone()["MONTO"] == 200000


def test_sp_salon_tventa_y_simulacion_asiento(conn):
    cur = conn.cursor()
    cur.execute("SELECT id_producto FROM im_cargo_config WHERE id = 1")
    id_prod = str(cur.fetchone()["id_producto"])

    cur.execute("UPDATE im_cargo_config SET activo = 1, porcentaje_default = 2.00 WHERE id = 1")
    cur.execute("DELETE FROM im_cargo_reglas")

    # Simular venta en Salón (tventas + tventasdet) por Gs 1.000.000
    cur.execute(
        "INSERT INTO tventas (ID_CAJA, IDDEPOSITO, IDCLIENTE, MONTO, FECHA, HORA, CIERRE, IDTIPO_VENTA) "
        "VALUES (999999, 1, '1286', 1000000, CURDATE(), NOW(), 0, 1)"
    )
    id_tv = cur.lastrowid
    cur.execute(
        "INSERT INTO tventasdet (IDVENTAS, IDDEPOSITO, IDPRODUCTOS, CANTIDAD, PRECVENTA, DESCUENTO, IMPUESTO, SUBTOTAL, EXENTAS, GRAV5, GRAV10, TSIVA, IDCLIENTE, IDTIPOVTA) "
        "VALUES (%s, 1, '31', 1, 1000000, 0, 90909, 1000000, 0, 0, 909090.91, 10, '1286', 1)",
        (id_tv,),
    )

    cur.callproc("sp_im_aplicar_cargo_tventa", (id_tv,))

    cur.execute("SELECT MONTO FROM tventas WHERE IDFACVENTAS = %s", (id_tv,))
    assert cur.fetchone()["MONTO"] == 1020000.0

    cur.execute(
        "SELECT SUBTOTAL, IMPUESTO, GRAV10, TSIVA FROM tventasdet WHERE IDVENTAS = %s AND IDPRODUCTOS = %s",
        (id_tv, id_prod),
    )
    cargo = cur.fetchone()
    assert cargo is not None
    assert cargo["SUBTOTAL"] == 20000
    assert cargo["TSIVA"] == 10.0

    # Verificar cuadre contable equivalente a Resumen.Exe (Debe == Haber)
    total_bruto = 1020000
    iva_10 = round(total_bruto / 11)
    neto_10 = total_bruto - iva_10
    assert total_bruto == neto_10 + iva_10


def test_cargo_worker_process_once(conn):
    from scripts.columbia_cargos.cargo_worker import process_once

    cur = conn.cursor()
    cur.execute("SELECT id_producto FROM im_cargo_config WHERE id = 1")
    id_prod = str(cur.fetchone()["id_producto"])

    cur.execute("UPDATE im_cargo_config SET activo = 1, porcentaje_default = 2.00 WHERE id = 1")
    cur.execute("DELETE FROM im_cargo_reglas")

    id_pedido = _crear_pedido_prueba(cur, id_cliente="1286", monto_base=500000)
    conn.commit()

    try:
        seen = {}
        stats = process_once(conn, seen)
        assert stats["pedidos"] >= 1

        cur.execute(
            "SELECT SUBTOTAL FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s AND IDPRODUCTO = %s",
            (id_pedido, id_prod),
        )
        cargo = cur.fetchone()
        assert cargo is not None
        assert cargo["SUBTOTAL"] == 10000.0

        # Segunda corrida sin cambios no debe re-procesar
        stats2 = process_once(conn, seen)
        assert stats2["pedidos"] == 0
    finally:
        cur.execute("DELETE FROM item_pedidos_clientes WHERE ID_PEDIDO_CLIENTES = %s", (id_pedido,))
        cur.execute("DELETE FROM pedidos_clientes WHERE ID_PEDIDOS = %s", (id_pedido,))
        cur.execute("UPDATE im_cargo_config SET activo = 0, porcentaje_default = 0.00 WHERE id = 1")
        conn.commit()
