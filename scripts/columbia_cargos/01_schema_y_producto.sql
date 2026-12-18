-- 01_schema_y_producto.sql
-- Crea cuenta contable 31113, producto SERVICIOS LOGISTICOS Y ADMINISTRATIVOS y tablas aisladas im_cargo_*
-- Compatible con MySQL 5.1+ (latin1)

INSERT INTO plan_de_cuentas (
    IDZ, CODICUENT, CATEGORIA, TIPO, SECTOR, REFERENCIA, CODREF, RUBROS, SUBRUBROS, INACTIVO
)
SELECT
    0, 31113, 'INGRESO', 'OPERATIVOS', 'VENTAS',
    'INGRESOS POR SERVICIOS LOGISTICOS Y ADMINISTRATIVOS',
    '31113', 'INGRESOS', 'SERVICIOS LOGISTICOS', 0
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM plan_de_cuentas WHERE CODICUENT = 31113
);

INSERT INTO productos (
    CODIGO, COD_BARRA, NOMBRE, IMPUESTO, IDIMPUESTO, SERVICIO, CODCTASERVICIO, INACTIVO,
    ID_PROVEEDOR, ID_CATEGORIA, ID_LINEA,
    CANT_CAJA, PRECIOPROMEDIO, PRECIOCOSTO, FECHA, FECMOD
)
SELECT
    'SLA001',
    '000000',
    'SERVICIOS LOGISTICOS Y ADMINISTRATIVOS',
    10,
    2,
    1,
    31113,
    0,
    198,
    113,
    204,
    1,
    0,
    0,
    CURDATE(),
    NOW()
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM productos WHERE NOMBRE = 'SERVICIOS LOGISTICOS Y ADMINISTRATIVOS'
);

-- Alinear CODIGO = IDPRODUCTO (Resumen.Exe y Columbia unen ITEM_PEDIDOS_CLIENTES.IDPRODUCTO = PRODUCTOS.CODIGO)
UPDATE productos
   SET CODIGO = CAST(IDPRODUCTO AS CHAR(9)),
       COD_BARRA = CAST(IDPRODUCTO AS CHAR(20)),
       CODCTASERVICIO = 31113,
       ID_PROVEEDOR = COALESCE(NULLIF(ID_PROVEEDOR, 0), 198),
       ID_CATEGORIA = COALESCE(NULLIF(ID_CATEGORIA, 0), 113),
       ID_LINEA = COALESCE(NULLIF(ID_LINEA, 0), 204),
       CANT_CAJA = 1
 WHERE NOMBRE = 'SERVICIOS LOGISTICOS Y ADMINISTRATIVOS';

CREATE TABLE IF NOT EXISTS im_cargo_config (
    id INT NOT NULL PRIMARY KEY,
    activo TINYINT(1) NOT NULL DEFAULT 0,
    id_producto INT NOT NULL,
    porcentaje_default DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    updated_at DATETIME NULL,
    updated_by VARCHAR(100) NULL
) ENGINE=InnoDB DEFAULT CHARSET=latin1;

INSERT INTO im_cargo_config (id, activo, id_producto, porcentaje_default, updated_at, updated_by)
SELECT
    1,
    0,
    (SELECT IDPRODUCTO FROM productos WHERE NOMBRE = 'SERVICIOS LOGISTICOS Y ADMINISTRATIVOS' LIMIT 1),
    0.00,
    NOW(),
    'system_init'
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM im_cargo_config WHERE id = 1);

CREATE TABLE IF NOT EXISTS im_cargo_reglas (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    nombre VARCHAR(120) NOT NULL,
    prioridad INT NOT NULL DEFAULT 100,
    id_cliente VARCHAR(15) NULL,
    grupo_cliente INT NULL,
    id_tipo_venta INT NULL COMMENT '1=Contado, 2=Credito',
    id_deposito INT NULL,
    canal VARCHAR(20) NOT NULL DEFAULT 'ALL' COMMENT 'ALL, PREVENTA, SALON',
    zona_ruta VARCHAR(60) NULL,
    monto_min DECIMAL(18,2) NULL,
    monto_max DECIMAL(18,2) NULL,
    porcentaje DECIMAL(5,2) NOT NULL,
    activo TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NULL,
    updated_at DATETIME NULL,
    KEY idx_im_reglas_prio (activo, prioridad, id)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;

CREATE TABLE IF NOT EXISTS im_cargo_log (
    id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    canal VARCHAR(20) NOT NULL,
    id_pedido INT NULL,
    id_venta INT NULL,
    numfac VARCHAR(30) NULL,
    id_cliente VARCHAR(15) NULL,
    regla_id INT NULL,
    porcentaje_aplicado DECIMAL(5,2) NOT NULL DEFAULT 0.00,
    base_calculo DECIMAL(18,2) NOT NULL DEFAULT 0.00,
    monto_cargo DECIMAL(18,2) NOT NULL DEFAULT 0.00,
    estado VARCHAR(30) NOT NULL,
    mensaje VARCHAR(255) NULL,
    created_at DATETIME NOT NULL,
    KEY idx_im_log_fecha (created_at),
    KEY idx_im_log_pedido (id_pedido),
    KEY idx_im_log_venta (id_venta)
) ENGINE=InnoDB DEFAULT CHARSET=latin1;
