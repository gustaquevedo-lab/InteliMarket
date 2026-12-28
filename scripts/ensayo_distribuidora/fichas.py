"""11-01, 11-05 y 11-07: cada ficha de cliente, de producto y del personal contra la copia de Columbia, campo por campo. Los nombres de los
catalogos (subramo, presentacion) se leen de sus tablas. Un vacio del legacy puede ser NULL, 0, N o un punto.   fichas.sh"""
import collections, os, sys
from decimal import Decimal
import psycopg, pymysql

pg = psycopg.connect(f"host=127.0.0.1 port=5455 user=intelimarket dbname={sys.argv[1]}"); p = pg.cursor()
my = pymysql.connect(read_default_file=os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf"), database="columbia", charset="utf8", ssl_disabled=True); c = my.cursor()
def t(v): v = str(v if v is not None else "").strip(); return "" if v in ("0", "N", ".") else v
def n(v): return Decimal(str(v or 0)).quantize(Decimal("0.01"))
def si(v): return bool(v)
def compara(que, columnas, sql_legacy, sql_nuestro):
    c.execute(sql_legacy); leg = {str(r[0]).strip(): r for r in c.fetchall()}
    p.execute(sql_nuestro); nos = {str(r[0]).strip(): r for r in p.fetchall()}
    comunes = set(leg) & set(nos); mal = collections.defaultdict(list)
    for k in comunes:
        for i, (campo, f) in enumerate(columnas, 1):
            if f(leg[k][i]) != f(nos[k][i]): mal[campo].append((k, leg[k][i], nos[k][i]))
    print(f"\n{que}: Columbia {len(leg)}, nuestros {len(nos)}, comparados {len(comunes)}, faltan {len(set(leg) - set(nos))}")
    for campo, _ in columnas:
        print("DIFER" if mal[campo] else "OK   ", f"{campo:22}", len(comunes) - len(mal[campo]), "de", len(comunes), *mal[campo][:4])
    print("fichas iguales en todo:", len(comunes) - len({x[0] for v in mal.values() for x in v}))

compara("CLIENTES", [("razon social", t), ("nombre comercial", t), ("documento", t), ("direccion", t), ("localidad", t), ("telefono", t), ("telefono 2", t),
    ("email", t), ("lista", n), ("credito en preventa", si), ("activo", si), ("barrio", t), ("zona", t), ("canal", t), ("categoria", t), ("contribuyente", t),
    ("observacion", t), ("subramo", t), ("nombre del subramo", t), ("cobrador", t), ("paga a credito", si)],
    """SELECT c.IDCLIENTES, c.RAZONSOCIAL, c.NOMBRE, c.NRODOCUMENTO, c.DIRECION, c.LOCALIDAD, c.TELEFONO1, c.TELEFONO2, c.EMAIL, c.LISTA, c.LIMAUT=1, c.INACTIVO=0,
       c.BARRIO, c.ZONA, c.CANAL_DE_VENTA, c.CATEGPRIO, c.CONTRIBUYENTE, c.OBSERVACION, c.CODSUB, s.SUBRAMO, c.CODCOBRADOR, c.DIASCRED>0
       FROM clientes c LEFT JOIN subramo s ON s.CODSUBRAMO=c.CODSUB""",
    """SELECT c.codigo_legacy, c.razon_social, c.nombre_fantasia, c.ci, c.direccion, c.ciudad, c.telefono, c.telefono2, c.email, c.precio_politica, c.credito_preventa_habilitado, c.activo,
       c.barrio, c.zona, c.canal_venta, c.categoria_cliente, c.contribuyente, c.observacion, c.cod_subramo, c.subramo_nombre, e.codigo, c.pago_default='credito'
       FROM customers c LEFT JOIN employees e ON e.user_id=c.cobrador_id WHERE c.codigo_legacy IS NOT NULL""")
compara("PRODUCTOS", [("nombre", t), ("codigo de barra", t), ("activo", si), ("servicio", si), ("iva", n), ("unidades por caja", n), ("cajas por piso", n), ("cajas por pallet", n),
    ("peso neto", n), ("peso bruto", n), ("comision", n), ("codigo proveedor", t), ("referencia", t), ("presentacion", t), ("envase", si), ("cajas unitarias", n), ("linea", t)],
    """SELECT p.CODIGO, LEFT(p.NOMBRE,200), p.COD_BARRA, p.INACTIVO=0, p.SERVICIO=1, p.IMPUESTO, p.CANT_CAJA, p.CANT_PISO, p.CANT_PALETTE, p.PESO_LIQUIDO, p.PESO_BRUTO, p.COMISION,
       p.CODISAP, p.REFUNILEVER, r.NOMBRE, p.ENVASES=1, p.CAJAUNIT, l.NOMBRE
       FROM productos p LEFT JOIN presentacion r ON r.IDPRESENTACION=p.ID_PRESENTACION LEFT JOIN lineas l ON l.IDLINEAS=p.ID_LINEA""",
    """SELECT p.sku, p.nombre, p.codigo_barra, p.activo, p.tipo='servicio', p.iva_tasa, p.unidades_por_caja, p.cajas_por_piso, p.cajas_por_pallet, p.peso_kg, p.peso_bruto_kg, p.comision,
       p.codisap, p.referencia_proveedor, p.presentacion, p.envase_retornable, p.caja_unitaria_factor*p.unidades_por_caja, l.nombre
       FROM products p LEFT JOIN product_lines l ON l.id=p.linea_id""")

def cod(v): v = t(v); return str(int(v)) if v.isdigit() else v
compara("PERSONAL", [("nombre", t), ("cedula", t), ("activo", si), ("cargo", t), ("sucursal", t), ("deposito", t), ("vinculo", t), ("telefono", t), ("ingreso", t)],
    """SELECT IF(f.IDFUNCIONARIO REGEXP '^[0-9]+$', CAST(f.IDFUNCIONARIO AS UNSIGNED), f.IDFUNCIONARIO), TRIM(CONCAT(TRIM(f.NOMBRE),' ',TRIM(f.APELLIDO))), f.CI_NUMERO, f.ACTIVO=1, c.CARGO, s.SUCURSAL,
       d.DESCRIPCION, f.CATEGORIA, f.TELEFONO1, IF(f.FECHAING>'1951-01-01', DATE(f.FECHAING), NULL)
       FROM funcionarios f LEFT JOIN cargo_funcionarios c ON c.IDCARGO=f.IDCARGO LEFT JOIN sucursal s ON s.ID=f.SUCURSAL LEFT JOIN deposito d ON d.ID_DEPOSITO=f.DEPOSITO""",
    """SELECT e.codigo, e.nombre, e.cedula, e.activo, e.cargo, e.sucursal, w.nombre, e.vinculo, e.telefono, e.fecha_ingreso FROM employees e LEFT JOIN warehouses w ON w.id=e.warehouse_id""")

# quienes trabajaron en diciembre: vendieron, cobraron o manejaron
p.execute("SELECT codigo, cargo, sucursal, user_id FROM employees"); emp = {r[0]: r for r in p.fetchall()}
p.execute("SELECT DISTINCT chofer_id FROM trips WHERE fecha BETWEEN '2026-12-01' AND '2026-12-23'"); choferes = {r[0] for r in p.fetchall()}
p.execute("SELECT DISTINCT ayudante_id FROM trips WHERE fecha BETWEEN '2026-12-01' AND '2026-12-23'"); ayudantes = {r[0] for r in p.fetchall()}
for que, sql, enlace in (("vendedores", "SELECT IDVENDEDOR, COUNT(*) FROM fac_ventas WHERE FECHA>='2026-12-01' AND FECHA<'2026-12-24' GROUP BY 1", None),
                         ("cobradores", "SELECT IDCOBRADOR, COUNT(*) FROM cajas WHERE FECHA>='2026-12-01' AND FECHA<'2026-12-24' GROUP BY 1", None),
                         ("choferes", "SELECT IDCHOFER, COUNT(*) FROM rescamion r JOIN cajas c ON c.IDCAJA=r.IDCAJA WHERE c.FECHA>='2026-12-01' AND c.FECHA<'2026-12-24' GROUP BY 1", choferes),
                         ("ayudantes", "SELECT IDADJUDANTE, COUNT(*) FROM rescamion r JOIN cajas c ON c.IDCAJA=r.IDCAJA WHERE c.FECHA>='2026-12-01' AND c.FECHA<'2026-12-24' GROUP BY 1", ayudantes)):
    c.execute(sql); usados = {cod(k): m for k, m in c.fetchall() if cod(k)}
    sin = {k: (m, emp.get(k, ("no esta",))[1:3]) for k, m in usados.items() if k not in emp or not (emp[k][1] and emp[k][2])}
    fuera = {k: m for k, m in usados.items() if enlace is not None and k in emp and emp[k][3] not in enlace}
    print("DIFER" if sin or fuera else "OK   ", f"{que} de diciembre", len(usados), "sin cargo o sucursal:", sin, "sin enlazar al viaje:", fuera)
print("COMPLETO")
