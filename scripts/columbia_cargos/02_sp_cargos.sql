-- 02_sp_cargos.sql
-- Stored Procedures idempotentes para evaluar reglas y aplicar el cargo
-- Compatible con MySQL 5.1+ (latin1)

DROP PROCEDURE IF EXISTS sp_im_aplicar_cargo_pedido;
DELIMITER $$

CREATE PROCEDURE sp_im_aplicar_cargo_pedido(IN p_id_pedido INT)
proc_main: BEGIN
    DECLARE v_activo TINYINT(1) DEFAULT 0;
    DECLARE v_id_producto INT DEFAULT NULL;
    DECLARE v_prod_str VARCHAR(8);
    DECLARE v_pct_default DECIMAL(5,2) DEFAULT 0.00;

    DECLARE v_id_cliente VARCHAR(15) DEFAULT NULL;
    DECLARE v_id_deposito INT DEFAULT 0;
    DECLARE v_tipoventa INT DEFAULT 1;
    DECLARE v_resumido INT DEFAULT 0;

    DECLARE v_grupo_cliente INT DEFAULT NULL;
    DECLARE v_zona_cliente VARCHAR(60) DEFAULT NULL;
    DECLARE v_localidad_cliente VARCHAR(120) DEFAULT NULL;

    DECLARE v_base DECIMAL(18,2) DEFAULT 0.00;
    DECLARE v_regla_id INT DEFAULT NULL;
    DECLARE v_pct DECIMAL(5,2) DEFAULT 0.00;
    DECLARE v_monto_cargo DECIMAL(18,2) DEFAULT 0.00;
    DECLARE v_iva DECIMAL(11,2) DEFAULT 0.00;
    DECLARE v_grav10 DECIMAL(11,2) DEFAULT 0.00;

    SELECT activo, id_producto, porcentaje_default
      INTO v_activo, v_id_producto, v_pct_default
      FROM im_cargo_config
     WHERE id = 1
     LIMIT 1;

    IF v_id_producto IS NULL THEN
        LEAVE proc_main;
    END IF;
    SELECT COALESCE(CODIGO, CAST(v_id_producto AS CHAR(8)))
      INTO v_prod_str
      FROM productos
     WHERE IDPRODUCTO = v_id_producto
     LIMIT 1;

    SELECT IDCLIENTE, COALESCE(ID_DEPOSITO, 0), COALESCE(TIPOVENTA, 1), COALESCE(RESUMIDO, 0)
      INTO v_id_cliente, v_id_deposito, v_tipoventa, v_resumido
      FROM pedidos_clientes
     WHERE ID_PEDIDOS = p_id_pedido
     LIMIT 1;

    IF v_id_cliente IS NULL OR v_resumido <> 0 THEN
        LEAVE proc_main;
    END IF;

    SELECT COALESCE(SUM(SUBTOTAL), 0)
      INTO v_base
      FROM item_pedidos_clientes
     WHERE ID_PEDIDO_CLIENTES = p_id_pedido
       AND IDPRODUCTO <> v_prod_str;

    IF v_activo = 0 OR v_base <= 0 THEN
        DELETE FROM item_pedidos_clientes
         WHERE ID_PEDIDO_CLIENTES = p_id_pedido
           AND IDPRODUCTO = v_prod_str;

        UPDATE pedidos_clientes
           SET MONTO = ROUND(v_base, 0)
         WHERE ID_PEDIDOS = p_id_pedido;

        INSERT INTO im_cargo_log (canal, id_pedido, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
        VALUES ('PREVENTA', p_id_pedido, v_id_cliente, NULL, 0.00, v_base, 0.00, 'OMITIDO_OFF', 'Configuracion apagada o base 0', NOW());
        LEAVE proc_main;
    END IF;

    SELECT LISTA, ZONA, TRIM(COALESCE(LOCALIDAD, ''))
      INTO v_grupo_cliente, v_zona_cliente, v_localidad_cliente
      FROM clientes
     WHERE IDCLIENTES = v_id_cliente
     LIMIT 1;

    SET v_regla_id = NULL;
    SET v_pct = v_pct_default;

    SELECT id, porcentaje
      INTO v_regla_id, v_pct
      FROM im_cargo_reglas
     WHERE activo = 1
       AND canal IN ('ALL', 'PREVENTA')
       AND (id_cliente IS NULL OR id_cliente = '' OR FIND_IN_SET(v_id_cliente, REPLACE(id_cliente, ' ', '')) > 0)
       AND (grupo_cliente IS NULL OR grupo_cliente = v_grupo_cliente)
       AND (id_tipo_venta IS NULL OR id_tipo_venta = v_tipoventa)
       AND (id_deposito IS NULL OR id_deposito = v_id_deposito)
       AND (zona_ruta IS NULL OR zona_ruta = '' OR zona_ruta = v_zona_cliente)
       AND (localidad IS NULL OR localidad = '' OR UPPER(v_localidad_cliente) LIKE CONCAT('%', UPPER(TRIM(localidad)), '%'))
       AND (monto_min IS NULL OR v_base >= monto_min)
       AND (monto_max IS NULL OR v_base <= monto_max)
     ORDER BY prioridad ASC, id ASC
     LIMIT 1;

    SET v_monto_cargo = ROUND(v_base * (v_pct / 100.0), 0);

    DELETE FROM item_pedidos_clientes
     WHERE ID_PEDIDO_CLIENTES = p_id_pedido
       AND IDPRODUCTO = v_prod_str;

    IF v_monto_cargo <= 0 THEN
        UPDATE pedidos_clientes
           SET MONTO = ROUND(v_base, 0)
         WHERE ID_PEDIDOS = p_id_pedido;

        INSERT INTO im_cargo_log (canal, id_pedido, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
        VALUES ('PREVENTA', p_id_pedido, v_id_cliente, v_regla_id, v_pct, v_base, 0.00, 'EXENTO_CERO', 'Porcentaje 0% o monto redondeado a 0', NOW());
        LEAVE proc_main;
    END IF;

    SET v_iva = ROUND(v_monto_cargo / 11.0, 2);
    SET v_grav10 = ROUND(v_monto_cargo - v_iva, 2);

    INSERT INTO item_pedidos_clientes (
        ID_PEDIDO_CLIENTES, IDPRODUCTO, CANTIDAD, PRECVENTA, DESCUENTO,
        IMPUESTO, SUBTOTAL, DEPOSITO, EXENTAS, GRAV5, GRAV10, TSIVA,
        FECHA, HORA, EXISTE, CONFIRMADO, ACT, LA
    ) VALUES (
        p_id_pedido, v_prod_str, 1.00, v_monto_cargo, 0,
        v_iva, v_monto_cargo, v_id_deposito, 0.00, 0.00, v_grav10, 10.00,
        CURDATE(), NOW(), 1, 1, '0', '0'
    );

    UPDATE pedidos_clientes
       SET MONTO = ROUND(v_base + v_monto_cargo, 0)
     WHERE ID_PEDIDOS = p_id_pedido;

    INSERT INTO im_cargo_log (canal, id_pedido, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
    VALUES ('PREVENTA', p_id_pedido, v_id_cliente, v_regla_id, v_pct, v_base, v_monto_cargo, 'APLICADO', 'Cargo aplicado correctamente', NOW());
END$$

DROP PROCEDURE IF EXISTS sp_im_aplicar_cargo_tventa$$

CREATE PROCEDURE sp_im_aplicar_cargo_tventa(IN p_id_facventas INT)
proc_salon: BEGIN
    DECLARE v_activo TINYINT(1) DEFAULT 0;
    DECLARE v_id_producto INT DEFAULT NULL;
    DECLARE v_prod_str VARCHAR(8);
    DECLARE v_pct_default DECIMAL(5,2) DEFAULT 0.00;

    DECLARE v_id_cliente VARCHAR(15) DEFAULT NULL;
    DECLARE v_id_deposito INT DEFAULT 0;
    DECLARE v_tipoventa INT DEFAULT 1;
    DECLARE v_cierre INT DEFAULT 0;
    DECLARE v_numfac DOUBLE(18,0) DEFAULT 0;
    DECLARE v_id_caja INT DEFAULT 0;
    DECLARE v_id_vendedor VARCHAR(7) DEFAULT NULL;
    DECLARE v_ruc VARCHAR(20) DEFAULT NULL;
    DECLARE v_dv VARCHAR(1) DEFAULT NULL;
    DECLARE v_timbrado VARCHAR(20) DEFAULT NULL;
    DECLARE v_timfec VARCHAR(11) DEFAULT NULL;

    DECLARE v_grupo_cliente INT DEFAULT NULL;
    DECLARE v_zona_cliente VARCHAR(60) DEFAULT NULL;
    DECLARE v_localidad_cliente VARCHAR(120) DEFAULT NULL;

    DECLARE v_base DECIMAL(18,2) DEFAULT 0.00;
    DECLARE v_regla_id INT DEFAULT NULL;
    DECLARE v_pct DECIMAL(5,2) DEFAULT 0.00;
    DECLARE v_monto_cargo DECIMAL(18,2) DEFAULT 0.00;
    DECLARE v_iva DECIMAL(11,2) DEFAULT 0.00;
    DECLARE v_grav10 DECIMAL(11,2) DEFAULT 0.00;

    SELECT activo, id_producto, porcentaje_default
      INTO v_activo, v_id_producto, v_pct_default
      FROM im_cargo_config
     WHERE id = 1
     LIMIT 1;

    IF v_id_producto IS NULL THEN
        LEAVE proc_salon;
    END IF;
    SELECT COALESCE(CODIGO, CAST(v_id_producto AS CHAR(8)))
      INTO v_prod_str
      FROM productos
     WHERE IDPRODUCTO = v_id_producto
     LIMIT 1;

    SELECT IDCLIENTE, COALESCE(IDDEPOSITO, 0), COALESCE(IDTIPO_VENTA, 1), COALESCE(CIERRE, 0),
           COALESCE(NUMFAC, 0), COALESCE(ID_CAJA, 0), IDVENDEDOR, RUC, DV, TIMBRADO, TIMFEC
      INTO v_id_cliente, v_id_deposito, v_tipoventa, v_cierre,
           v_numfac, v_id_caja, v_id_vendedor, v_ruc, v_dv, v_timbrado, v_timfec
      FROM tventas
     WHERE IDFACVENTAS = p_id_facventas
     LIMIT 1;

    IF v_id_cliente IS NULL OR v_cierre <> 0 THEN
        LEAVE proc_salon;
    END IF;

    SELECT COALESCE(SUM(SUBTOTAL), 0)
      INTO v_base
      FROM tventasdet
     WHERE IDVENTAS = p_id_facventas
       AND IDPRODUCTOS <> v_prod_str;

    IF v_activo = 0 OR v_base <= 0 THEN
        DELETE FROM tventasdet
         WHERE IDVENTAS = p_id_facventas
           AND IDPRODUCTOS = v_prod_str;

        UPDATE tventas
           SET MONTO = ROUND(v_base, 0)
         WHERE IDFACVENTAS = p_id_facventas;

        INSERT INTO im_cargo_log (canal, id_venta, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
        VALUES ('SALON', p_id_facventas, v_id_cliente, NULL, 0.00, v_base, 0.00, 'OMITIDO_OFF', 'Configuracion apagada o base 0', NOW());
        LEAVE proc_salon;
    END IF;

    SELECT LISTA, ZONA, TRIM(COALESCE(LOCALIDAD, ''))
      INTO v_grupo_cliente, v_zona_cliente, v_localidad_cliente
      FROM clientes
     WHERE IDCLIENTES = v_id_cliente
     LIMIT 1;

    SET v_regla_id = NULL;
    SET v_pct = v_pct_default;

    SELECT id, porcentaje
      INTO v_regla_id, v_pct
      FROM im_cargo_reglas
     WHERE activo = 1
       AND canal IN ('ALL', 'SALON')
       AND (id_cliente IS NULL OR id_cliente = '' OR FIND_IN_SET(v_id_cliente, REPLACE(id_cliente, ' ', '')) > 0)
       AND (grupo_cliente IS NULL OR grupo_cliente = v_grupo_cliente)
       AND (id_tipo_venta IS NULL OR id_tipo_venta = v_tipoventa)
       AND (id_deposito IS NULL OR id_deposito = v_id_deposito)
       AND (zona_ruta IS NULL OR zona_ruta = '' OR zona_ruta = v_zona_cliente)
       AND (localidad IS NULL OR localidad = '' OR UPPER(v_localidad_cliente) LIKE CONCAT('%', UPPER(TRIM(localidad)), '%'))
       AND (monto_min IS NULL OR v_base >= monto_min)
       AND (monto_max IS NULL OR v_base <= monto_max)
     ORDER BY prioridad ASC, id ASC
     LIMIT 1;

    SET v_monto_cargo = ROUND(v_base * (v_pct / 100.0), 0);

    DELETE FROM tventasdet
     WHERE IDVENTAS = p_id_facventas
       AND IDPRODUCTOS = v_prod_str;

    IF v_monto_cargo <= 0 THEN
        UPDATE tventas
           SET MONTO = ROUND(v_base, 0)
         WHERE IDFACVENTAS = p_id_facventas;

        INSERT INTO im_cargo_log (canal, id_venta, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
        VALUES ('SALON', p_id_facventas, v_id_cliente, v_regla_id, v_pct, v_base, 0.00, 'EXENTO_CERO', 'Porcentaje 0% o monto redondeado a 0', NOW());
        LEAVE proc_salon;
    END IF;

    SET v_iva = ROUND(v_monto_cargo / 11.0, 2);
    SET v_grav10 = ROUND(v_monto_cargo - v_iva, 2);

    INSERT INTO tventasdet (
        IDVENTAS, NUMFAC, IDDEPOSITO, IDPRODUCTOS, CANTIDAD, PRECVENTA, DESCUENTO,
        IMPUESTO, SUBTOTAL, EXENTAS, GRAV5, GRAV10, TSIVA,
        IDCLIENTE, IDVENDEDOR, ID_CAJA, IDTIPOVTA, RUC, DV, TIMBRADO, TIMFEC, ACTIV, LA
    ) VALUES (
        p_id_facventas, v_numfac, v_id_deposito, v_prod_str, 1.00, v_monto_cargo, 0,
        ROUND(v_iva, 0), ROUND(v_monto_cargo, 0), 0.00, 0.00, v_grav10, 10.00,
        v_id_cliente, v_id_vendedor, v_id_caja, v_tipoventa, v_ruc, v_dv, v_timbrado, v_timfec, '0', '0'
    );

    UPDATE tventas
       SET MONTO = ROUND(v_base + v_monto_cargo, 0)
     WHERE IDFACVENTAS = p_id_facventas;

    INSERT INTO im_cargo_log (canal, id_venta, id_cliente, regla_id, porcentaje_aplicado, base_calculo, monto_cargo, estado, mensaje, created_at)
    VALUES ('SALON', p_id_facventas, v_id_cliente, v_regla_id, v_pct, v_base, v_monto_cargo, 'APLICADO', 'Cargo aplicado correctamente', NOW());
END$$

DELIMITER ;
