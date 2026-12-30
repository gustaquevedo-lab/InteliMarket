#!/usr/bin/env python3
"""
Sync incremental — Casa Gonzalito (MySQL legacy "columbia", en vivo) -> Intelimarket (PostgreSQL)

A diferencia de etl.py (carga masiva única con COPY, pensada para full-reset), este script
corre repetidamente (cron cada 1h) contra la base MySQL EN VIVO del servidor legacy
(192.168.1.103) y hace upsert incremental. Usa los mismos UUIDs deterministas (uuid5) que
etl.py para que cada fila del legacy siempre mapee al mismo id en Postgres — así el upsert
es idempotente aunque una fila se re-procese.

Estrategia de detección de cambios (varía según si la tabla legacy tiene columna de auditoría):
  - Documentos inmutables una vez creados (ventas, notas de crédito, compras + sus ítems):
    incremental por ID autoincrement > último visto (guardado en sync_watermarks).
  - Entidades mutables CON columna de auditoría (productos.FECMOD, clientes.FECMOD,
    precios_ventas.FECMOD, existencia.FECHAMODIFICADO): incremental por timestamp > última corrida.
  - ctas_a_cobrar: NO tiene columna de auditoría, y CANCELADO/COBRO cambian después de creada
    la fila (cuando se cobra) -> no se puede hacer watermark por ID. Se recalcula el agregado
    completo (customer_accounts.saldo_actual) cada corrida escaneando toda la tabla — barato
    (~270k filas, un SELECT agregado en MySQL de segundos).
  - categoria / deposito / proveedor: sin columna de auditoría y volumen chico (<3k filas
    combinadas) -> resync completo cada corrida.

Uso:
    uv run python sync_incremental.py            # corrida normal
    uv run python sync_incremental.py --dry-run   # solo muestra qué sincronizaría, no escribe
    uv run python sync_incremental.py --once=<entidad>  # sincroniza solo una entidad (debug)

Variables de entorno (mismas que etl.py, MYSQL_HOST default apunta al legacy en vivo):
    MYSQL_HOST=192.168.1.103 MYSQL_USER=im_sync_ro MYSQL_PASSWORD=... MYSQL_DB=columbia
    PG_DSN=postgresql://intelimarket:intelimarket_dev@localhost:5432/intelimarket
"""

import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from zoneinfo import ZoneInfo

import pymysql
import pymysql.cursors
import psycopg

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from api.src.common.cantidad import a_cantidad  # noqa: E402
from api.src.common.money import gs, desglose_iva_incluido  # noqa: E402  (redondeo de Gs. / IVA)
from api.src.distribuidora.pricing_policy import POLICY_TO_BASE_SLUG  # noqa: E402  (regla 11-02)

# ----------------------------------------------------------------------------
# Configuración (default MYSQL_HOST = legacy EN VIVO, no la copia local de dev)
# ----------------------------------------------------------------------------
def _load_sync_env():
    env_path = os.path.expanduser("~/.gonzalito_sync.env")
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_sync_env()

MYSQL = dict(
    host=os.getenv("MYSQL_HOST", "192.168.1.103"),
    port=int(os.getenv("MYSQL_PORT", "3306")),
    user=os.getenv("MYSQL_USER", "im_sync_ro"),
    password=os.getenv("MYSQL_PASSWORD", ""),
    database=os.getenv("MYSQL_DB", "columbia"),
    charset="latin1",
)
PG_DSN = os.getenv(
    "PG_DSN", "postgresql://intelimarket:intelimarket_dev@localhost:5432/intelimarket")

NS = uuid.UUID("c0a5a600-0000-4000-8000-000000000001")
COMPANY_ID = uuid.UUID("00000000-0000-0000-0000-000000000010")
PLACEHOLDER_PROD_ID = uuid.uuid5(NS, "prod:__DESCONOCIDO__")
PLACEHOLDER_SUP_ID = uuid.uuid5(NS, "prov:__DESCONOCIDO__")
DEFAULT_WH_ID = uuid.uuid5(NS, "wh:default")

ASUNCION_TZ = ZoneInfo("America/Asuncion")
PRICE_LEVELS = [("pl1", "Precio 1"), ("pl2", "Precio 2"), ("pl3", "Precio 3"),
                ("pl4", "Precio 4"), ("pl5", "Precio 5"), ("pl6", "Precio 6"),
                ("pl7", "Precio 7")]
PRICE_SUG = ("plsug", "Precio Sugerido")
ALL_PRICE_LISTS = PRICE_LEVELS + [PRICE_SUG]


def plist_id(slug):
    return uuid.uuid5(NS, f"pl:{slug}")


DRY_RUN = "--dry-run" in sys.argv
FULL_RELOAD = "--full" in sys.argv
ONLY = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--once=")), None)


# ----------------------------------------------------------------------------
# Helpers (idénticos a etl.py)
# ----------------------------------------------------------------------------
def txt(v):
    if v is None:
        return None
    s = str(v).strip()
    return None if s in ("", "0") else s


def txt_keep(v, maxlen=None):
    if v is None:
        return None
    s = str(v).strip()
    if s == "":
        return None
    return s[:maxlen] if maxlen else s


def ficha(v, maxlen=None):
    """Texto opcional de una ficha: el legacy rellena lo vacio con 0, N o un punto."""
    s = txt(v)
    return None if s is None or s in ("N", ".") else (s[:maxlen] if maxlen else s)


def money(v):
    if v is None:
        return 0
    try:
        return int(round(float(v)))
    except (ValueError, TypeError, InvalidOperation):
        return 0


def num3(v):
    if v is None:
        return Decimal("0")
    try:
        return Decimal(str(v)).quantize(Decimal("0.001"))
    except (ValueError, TypeError, InvalidOperation):
        return Decimal("0")


def fecha_con_hora(fecha, hora):
    """Dia de la factura (FECHA) con la hora de carga (HORA), en hora local. HORA vacia o de 1899 -> 00:00."""
    d, h = safe_dt(fecha), safe_dt(hora)
    if d is None:
        return None
    if h is None or h.year < 1990:
        return d
    return datetime.combine(d.date(), h.time())


def safe_dt(v):
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day)
    s = str(v).strip()
    if not s or s.startswith("0000"):
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19] if " " in s else s, fmt)
        except ValueError:
            continue
    return None


def valid_venc_date(dt):
    """Descarta fechas de vencimiento con anio corrupto en el legacy (ej.
    '0107-12-01' visto en ctas_a_pagar) — un puñado de filas (11 de 106.815
    en AP, 104 de 272.141 en AR), pero sin este filtro distorsionan el
    bucket "+90 dias" del aging con moras de siglos que no son reales."""
    if dt is None or dt.year < 2000 or dt.year > 2100:
        return None
    return dt


def ruc_dv(ruc, dv):
    r = txt(ruc)
    if not r:
        return None
    d = txt(dv)
    return (f"{r}-{d}" if d else r)[:15]


def iva_tasa(grav10, grav5, exentas):
    # Regla 07-05: usar abs() para no perder la tasa de IVA en lineas negativas (NC / devoluciones)
    if grav10 and abs(float(grav10)) > 0:
        return Decimal("10")
    if grav5 and abs(float(grav5)) > 0:
        return Decimal("5")
    return Decimal("0")


def iva_monto_incluido(total, tasa):
    t = float(tasa)
    return int(round(total * t / (100 + t))) if t else 0


def mysql_conn():
    if not MYSQL.get("password"):
        raise SystemExit("MYSQL_PASSWORD no configurada (definir en entorno o ~/.gonzalito_sync.env)")
    return pymysql.connect(**MYSQL)


def pg_conn():
    # PG_SEARCH_PATH (opcional): para probar en un schema aparte sin tocar public.
    opts = "-c timezone=America/Asuncion"
    if os.getenv("PG_SEARCH_PATH"):
        opts += f" -c search_path={os.getenv('PG_SEARCH_PATH')}"
    return psycopg.connect(PG_DSN, autocommit=False, options=opts)


# ----------------------------------------------------------------------------
# Watermarks
# ----------------------------------------------------------------------------
def ensure_watermark_table(pg):
    with pg.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sync_watermarks (
                entity TEXT PRIMARY KEY,
                last_id BIGINT DEFAULT 0,
                last_synced_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ DEFAULT now()
            )
        """)
    pg.commit()


def get_watermark(pg, entity):
    """Devuelve (last_id, last_synced_at) — last_synced_at siempre naive en hora
    de Paraguay (America/Asuncion), porque se compara contra timestamps naive de MySQL."""
    with pg.cursor() as cur:
        cur.execute("SELECT last_id, last_synced_at FROM sync_watermarks WHERE entity = %s",
                    (entity,))
        row = cur.fetchone()
        if row:
            ts = row[1]
            if ts is not None and ts.tzinfo is not None:
                ts = ts.astimezone(ASUNCION_TZ).replace(tzinfo=None)
            return row[0] or 0, ts
        return 0, None


def set_watermark(pg, entity, last_id=None, last_synced_at=None):
    if DRY_RUN:
        return
    if last_synced_at is not None and last_synced_at.tzinfo is None:
        # Los timestamps de MySQL legacy son hora local de Paraguay (naive).
        last_synced_at = last_synced_at.replace(tzinfo=ASUNCION_TZ)
    with pg.cursor() as cur:
        cur.execute("""
            INSERT INTO sync_watermarks (entity, last_id, last_synced_at, updated_at)
            VALUES (%s, %s, %s, now())
            ON CONFLICT (entity) DO UPDATE SET
                last_id = COALESCE(EXCLUDED.last_id, sync_watermarks.last_id),
                last_synced_at = COALESCE(EXCLUDED.last_synced_at, sync_watermarks.last_synced_at),
                updated_at = now()
        """, (entity, last_id, last_synced_at))
    pg.commit()


def _valid_mod_ts(val):
    dt = safe_dt(val)
    if dt is None or dt.year < 2000 or dt.year > 2100:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(ASUNCION_TZ).replace(tzinfo=None)
    return dt


def _fetch_chunked_by_pk(my, sql_template, pk_col_idx, batch_size=2000, sleep_s=0.1, start_pk=0):
    """Genera lotes paginados por PK entero para no sobrecargar el MySQL productivo legacy."""
    last_pk = start_pk
    while True:
        with my.cursor() as cur:
            cur.execute(sql_template, (last_pk, batch_size))
            batch = cur.fetchall()
        if not batch:
            break
        yield batch
        last_pk = int(batch[-1][pk_col_idx])
        if len(batch) < batch_size:
            break
        if sleep_s > 0:
            time.sleep(sleep_s)


# ----------------------------------------------------------------------------
# Upsert genérico (volúmenes chicos por corrida -> execute() fila por fila está bien)
# ----------------------------------------------------------------------------
def upsert(pg, table, cols, rows, conflict_col="id", update_cols=None):
    """rows: lista de tuplas en el orden de cols. update_cols: default = todas menos conflict_col."""
    rows = list(rows)
    if not rows:
        return 0
    if update_cols is None:
        update_cols = [c for c in cols if c != conflict_col]
    placeholders = ", ".join(["%s"] * len(cols))
    set_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in update_cols)
    sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({placeholders}) "
           f"ON CONFLICT ({conflict_col}) DO UPDATE SET {set_clause}")
    if DRY_RUN:
        return len(rows)
    with pg.cursor() as cur:
        cur.executemany(sql, rows)
    pg.commit()
    return len(rows)


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def legacy_id_set(my, table, id_col):
    """Set completo de IDs válidos de una tabla legacy — barato (una sola columna INT),
    se usa para filtrar huérfanos en las tablas de ítems (cuya cabecera puede haber sido
    cargada en una corrida anterior, no necesariamente en la corrida actual)."""
    with my.cursor() as cur:
        cur.execute(f"SELECT {id_col} FROM {table}")
        return {r[0] for r in cur.fetchall()}


def pg_id_set(pg, table):
    """Set completo de IDs (UUID) ya insertados en una tabla de Postgres —
    a diferencia de legacy_id_set(), esto refleja lo que REALMENTE quedo
    migrado (algunas filas del legacy se saltan por huerfanas, ej. ctas_a_cobrar
    de un cliente que no existe), no todo lo que existe del lado legacy."""
    with pg.cursor() as cur:
        cur.execute(f"SELECT id FROM {table}")
        return {r[0] for r in cur.fetchall()}


# ----------------------------------------------------------------------------
# Maestros chicos (resync completo cada corrida, volumen <3k filas combinadas)
# ----------------------------------------------------------------------------
def sync_categorias(pg, my):
    with my.cursor() as cur:
        cur.execute("SELECT ID_CATEGORIA, NOMBRE, TON_CAJA FROM categoria")
        rows = cur.fetchall()
    out = [(uuid.uuid5(NS, f"cat:{cid}"), COMPANY_ID, (txt(nombre) or f"CAT-{cid}")[:100],
            f"CAT{cid}", True, ton) for (cid, nombre, ton) in rows]
    n = upsert(pg, "product_categories", ["id", "company_id", "nombre", "codigo", "activo", "medida_volumen"], out)
    log(f"  categorias: {n} filas")
    return {str(cid): uuid.uuid5(NS, f"cat:{cid}") for (cid, *_) in rows}


def sync_lineas(pg, my):
    """LINEAS (982 filas) con el sector del depósito que ordena la carga."""
    with my.cursor() as cur:
        cur.execute("SELECT IDLINEAS, NOMBRE, INACTIVO, SECTOR FROM lineas")
        rows = [r for r in cur.fetchall() if txt(r[1])]
    out = [(uuid.uuid5(NS, f"linea:{i}"), COMPANY_ID, str(i), txt(nom)[:150], not bool(ina), txt_keep(sec, 20)) for i, nom, ina, sec in rows]
    n = upsert(pg, "product_lines", ["id", "company_id", "codigo_legacy", "nombre", "activo", "sector"], out)
    log(f"  lineas: {n} filas")
    return {i: uuid.uuid5(NS, f"linea:{i}") for i, *_ in rows}


def sync_depositos(pg, my):
    rows = [(DEFAULT_WH_ID, COMPANY_ID, "PRAL", "Depósito Principal", "principal", True)]
    valid = {DEFAULT_WH_ID}
    with my.cursor() as cur:
        cur.execute("SELECT ID_DEPOSITO, DESCRIPCION FROM deposito")
        for (did, desc) in cur.fetchall():
            if did is None:
                continue
            wid = uuid.uuid5(NS, f"wh:{did}")
            valid.add(wid)
            rows.append((wid, COMPANY_ID, f"D{str(did)[:8]}",
                         (txt(desc) or f"Depósito {did}")[:100], "principal", True))
    n = upsert(pg, "warehouses", ["id", "company_id", "codigo", "nombre", "tipo", "activo"], rows)
    log(f"  depositos: {n} filas")
    return valid


def wh_uuid(id_dep):
    return DEFAULT_WH_ID if id_dep in (None, 0, "0") else uuid.uuid5(NS, f"wh:{id_dep}")


def depositos_cargados(pg):
    with pg.cursor() as cur:
        cur.execute("SELECT id::text FROM warehouses WHERE company_id = %s", (COMPANY_ID,))
        return {r[0] for r in cur.fetchall()}


def deposito_venta(id_dep, cargados):
    """De que deposito salio la factura: ahi vuelve la mercaderia si despues se hace una nota de credito."""
    w = wh_uuid(id_dep)
    return w if str(w) in cargados else None


def sync_proveedores(pg, my):
    code_map = {}
    with my.cursor() as cur:
        cur.execute("SELECT IDPROVEEDOR, CODIGO, NOMBRE, DIRECCION, ID_CIUDAD, "
                     "EMAIL, RUC, DV, INACTIVO, FECHA FROM proveedor")
        legacy_rows = cur.fetchall()
    rows = []
    for (idprov, codigo, nombre, direc, ciudad, email, ruc, dv, inactivo, fecha) in legacy_rows:
        sid = uuid.uuid5(NS, f"prov:{idprov}")
        cod = txt_keep(codigo, 20)
        if cod:
            code_map[cod] = sid
        rows.append((sid, COMPANY_ID, "juridica", ruc_dv(str(ruc) if ruc else None, dv),
                     (txt(nombre) or cod or "PROVEEDOR")[:255], txt(direc),
                     txt_keep(ciudad, 100), None, txt_keep(email, 255), not bool(inactivo)))
    rows.append((PLACEHOLDER_SUP_ID, COMPANY_ID, "juridica", None,
                 "PROVEEDOR SIN DATO (migración)", None, None, None, None, False))
    n = upsert(pg, "suppliers", ["id", "company_id", "tipo_persona", "ruc", "razon_social",
                                  "direccion", "ciudad", "telefono", "email", "activo"], rows)
    log(f"  proveedores: {n} filas")
    return code_map


# ----------------------------------------------------------------------------
# Entidades con FECMOD/FECHAMODIFICADO -> incremental por timestamp
# ----------------------------------------------------------------------------
def sync_productos(pg, my, cat_map, sup_map=None, full=FULL_RELOAD):
    last_id, last_ts = get_watermark(pg, "productos")
    since = last_ts or datetime(2000, 1, 1)
    sup_map = sup_map or {}
    linea_map = sync_lineas(pg, my)
    with my.cursor() as cur:
        # El peso de la carga del legacy (Resumen.exe) es CANTIDAD * PESO_LIQUIDO.
        cur.execute("SHOW COLUMNS FROM productos LIKE 'PESO%'")
        pesos = [r[0] for r in cur.fetchall()]
        cur.execute("SELECT IDPRESENTACION, NOMBRE FROM presentacion")
        presentaciones = {i: ficha(nombre, 100) for i, nombre in cur.fetchall()}
        peso_col_name = "PESO_LIQUIDO" if "PESO_LIQUIDO" in pesos else (pesos[0] if pesos else None)

    peso_expr = peso_col_name if peso_col_name else "NULL as PESO"

    def _process_productos(batch, max_ts, codigos, costos):
        rows = []
        prod_ids = []
        for row in batch:
            if full:
                (_pk, codigo, cod_barra, nombre, id_cat, id_prov, servicio, inactivo, fecha, fecmod,
                 preciocosto, preciopromedio, cant_caja, cajaunit_raw, peso_raw, id_linea, impuesto, cant_palette, piso, bruto, comision, refprov, present, envase) = row
            else:
                (codigo, cod_barra, nombre, id_cat, id_prov, servicio, inactivo, fecha, fecmod,
                 preciocosto, preciopromedio, cant_caja, cajaunit_raw, peso_raw, id_linea, impuesto, cant_palette, piso, bruto, comision, refprov, present, envase) = row
            cod = txt_keep(codigo, 50)
            if not cod:
                continue
            codigos.add(cod)
            cat_id = cat_map.get(str(id_cat)) if id_cat else None
            supplier_id = sup_map.get(txt_keep(id_prov, 20)) if id_prov else None
            costo_ultimo = money(preciocosto) if preciocosto else 0
            # Regla 06-02 / 07-08: PRECIOPROMEDIO (entero hacia arriba) -> costo_promedio; PRECIOCOSTO -> ultimo_costo
            costo_prom = int(gs(preciopromedio)) if (preciopromedio and float(preciopromedio) > 0) else costo_ultimo
            costos[cod] = costo_prom
            peso_kg = num3(peso_raw) if peso_raw is not None else None
            unidades_por_caja = num3(cant_caja) if cant_caja else None
            cu_dec = Decimal(str(cajaunit_raw)) if cajaunit_raw else Decimal("0")
            cc_dec = Decimal(str(cant_caja)) if cant_caja else Decimal("0")
            if cu_dec > 0 and cc_dec > 0:
                caja_unitaria_factor = (cu_dec / cc_dec).quantize(Decimal("0.000001"))
            else:
                caja_unitaria_factor = Decimal("0")  # sin CAJAUNIT el legacy cuenta 0 cajas unitarias
            pid = uuid.uuid5(NS, f"prod:{cod}")
            prod_ids.append(pid)
            # products.costo_promedio/ultimo_costo, peso_kg, unidades_por_caja, supplier_id y caja_unitaria_factor (08-11)
            rows.append((pid, COMPANY_ID, cat_id, supplier_id, cod,
                         txt_keep(cod_barra, 50), (txt(nombre) or cod)[:200],
                         "servicio" if servicio == 1 else "producto",
                         not bool(inactivo), costo_prom, costo_ultimo, peso_kg, unidades_por_caja, caja_unitaria_factor,
                         cat_id, linea_map.get(id_linea), impuesto if impuesto in (0, 5, 10) else 10,
                         cant_palette if (cant_palette or 0) > 0 else None,
                         piso if (piso or 0) > 0 else None, num3(bruto) if (bruto or 0) > 0 else None, comision,
                         ficha(refprov, 255), presentaciones.get(present), envase == 1))
            dt = _valid_mod_ts(fecmod)
            if dt and (max_ts is None or dt > max_ts):
                max_ts = dt
        n = upsert(pg, "products", ["id", "company_id", "category_id", "supplier_id", "sku", "codigo_barra",
                                     "nombre", "tipo", "activo", "costo_promedio", "ultimo_costo",
                                     "peso_kg", "unidades_por_caja", "caja_unitaria_factor",
                                     # el sistema lee categoria_id; category_id queda por las consultas viejas
                                     "categoria_id", "linea_id",
                                     # la tasa cambia en el legacy; antes quedaba la de la carga inicial
                                     "iva_tasa", "cajas_por_pallet",
                                     # 11-05: empaque y codigos de la ficha
                                     "cajas_por_piso", "peso_bruto_kg", "comision", "referencia_proveedor",
                                     "presentacion", "envase_retornable"], rows)
        if not DRY_RUN and prod_ids:
            with pg.cursor() as cur:
                cur.execute(
                    "UPDATE stock s SET costo_unitario = p.costo_promedio, updated_at = now() "
                    "FROM products p "
                    "WHERE s.product_id = p.id AND p.id = ANY(%s) "
                    "AND s.costo_unitario IS DISTINCT FROM p.costo_promedio",
                    (prod_ids,),
                )
            pg.commit()
        return n, max_ts

    codigos, costos, max_ts, total = set(), {}, (None if full else since), 0
    if full:
        sql = (
            f"SELECT IDPRODUCTO, CODIGO, COD_BARRA, NOMBRE, ID_CATEGORIA, ID_PROVEEDOR, SERVICIO, INACTIVO, "
            f"FECHA, FECMOD, PRECIOCOSTO, PRECIOPROMEDIO, CANT_CAJA, CAJAUNIT, {peso_expr}, ID_LINEA, IMPUESTO, CANT_PALETTE, "
            f"CANT_PISO, PESO_BRUTO, COMISION, REFUNILEVER, ID_PRESENTACION, ENVASES "
            f"FROM productos WHERE IDPRODUCTO > %s ORDER BY IDPRODUCTO LIMIT %s"
        )
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0):
            n, max_ts = _process_productos(batch, max_ts, codigos, costos)
            total += n
        log(f"  productos (FULL): {total} filas actualizadas (max FECMOD={max_ts})")
        if max_ts:
            set_watermark(pg, "productos", last_synced_at=max_ts)
        return codigos, costos

    with my.cursor() as cur:
        cur.execute(
            f"SELECT CODIGO, COD_BARRA, NOMBRE, ID_CATEGORIA, ID_PROVEEDOR, SERVICIO, INACTIVO, "
            f"FECHA, FECMOD, PRECIOCOSTO, PRECIOPROMEDIO, CANT_CAJA, CAJAUNIT, {peso_expr}, ID_LINEA, IMPUESTO, CANT_PALETTE, "
            f"CANT_PISO, PESO_BRUTO, COMISION, REFUNILEVER, ID_PRESENTACION, ENVASES "
            f"FROM productos WHERE FECMOD > %s ORDER BY FECMOD",
            (since,),
        )
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log(f"  productos: sin cambios (FECMOD > {since})")
        return set(), {}
    total, max_ts = _process_productos(legacy_rows, max_ts, codigos, costos)
    log(f"  productos: {total} filas actualizadas (FECMOD > {since})")
    set_watermark(pg, "productos", last_synced_at=max_ts)
    return codigos, costos


def sync_actividades(pg, my):
    """Sincroniza actividades de proveedor y sus tramos desde el legacy MySQL (tablas actividad e item_act).
    - Tipos soportados: 2 (escala -> 'escala') y 1 (bonificacion -> 'bonificacion').
    - Se acota por CICLO >= ciclo actual - 1 (configurable con SYNC_ACTIVIDADES_CICLO_MIN).
    - Preserva 'consumido' en Postgres (no se pisa en upsert).
    """
    today = date.today()
    prev_month = today.month - 1 if today.month > 1 else 12
    prev_year = today.year if today.month > 1 else today.year - 1
    default_ciclo = f"{prev_year}{prev_month:02d}"
    ciclo_min = os.getenv("SYNC_ACTIVIDADES_CICLO_MIN", default_ciclo)

    with my.cursor() as cur:
        cur.execute(
            "SELECT ID, IDUNICO, NOMBRE, TIPOACT, FECINI, FECFIN, CICLO, PRESUPUESTO, CODICUENT, ATTRIB, INACTIVO, SUPERADO, REFUNILEVER, PARTICIPACION "
            "FROM actividad WHERE CICLO >= %s ORDER BY ID",
            (ciclo_min,)
        )
        act_rows = cur.fetchall()

    if not act_rows:
        log("  actividades: sin registros para sincronizar")
        return

    # Mapeo de tipos soportados
    # 2 -> escala, 1 -> bonificacion. 3 y 4 se saltean con log.
    valid_acts = []
    idunicos = []
    for r in act_rows:
        aid, idunico, nombre, tipoact, fecini, fecfin, ciclo, presupuesto, codicuent, attrib, inactivo, superado, refprov, participacion = r
        if tipoact == 2:
            tipo = "escala"
        elif tipoact == 1:
            tipo = "bonificacion"
        else:
            log(f"  actividad ID {aid} ({nombre}): tipoact {tipoact} no soportado (se saltea)")
            continue
        valid_acts.append(r)
        if idunico:
            idunicos.append(idunico)

    if not valid_acts or not idunicos:
        log("  actividades: no hay actividades válidas con tramos")
        return

    # Leer item_act en bloques de hasta 500 IDUNICO
    items_by_idunico = {}
    codiprods_needed = set()
    with my.cursor() as cur:
        chunk_size = 500
        for i in range(0, len(idunicos), chunk_size):
            chunk = idunicos[i:i + chunk_size]
            placeholders = ",".join(["%s"] * len(chunk))
            cur.execute(
                f"SELECT ID, IDUNICO, CODIPROD, CANTBONI, CANTVEND, LIMITE, DESCUENTO, DC "
                f"FROM item_act WHERE IDUNICO IN ({placeholders}) ORDER BY ID",
                tuple(chunk)
            )
            for it in cur.fetchall():
                it_idunico = it[1]
                items_by_idunico.setdefault(it_idunico, []).append(it)
                cod = txt_keep(it[2], 50)
                if cod:
                    codiprods_needed.add(cod)

    # Obtener proveedor (ID_PROVEEDOR) de los productos de anclaje
    prod_to_prov = {}
    if codiprods_needed:
        with my.cursor() as cur:
            prod_list = list(codiprods_needed)
            for i in range(0, len(prod_list), 500):
                chunk = prod_list[i:i + 500]
                placeholders = ",".join(["%s"] * len(chunk))
                cur.execute(
                    f"SELECT CODIGO, ID_PROVEEDOR FROM productos WHERE CODIGO IN ({placeholders})",
                    tuple(chunk)
                )
                for c, p in cur.fetchall():
                    cod = txt_keep(c, 50)
                    prov = txt_keep(p, 50)
                    if cod and prov:
                        prod_to_prov[cod] = prov

    # productos.ID_PROVEEDOR es proveedor.CODIGO, no IDPROVEEDOR: tomarlo como id mandaba las actividades de PARESA a otro proveedor
    with my.cursor() as cur:
        cur.execute("SELECT CODIGO, IDPROVEEDOR FROM proveedor ORDER BY IDPROVEEDOR DESC")
        prov_por_codigo = {txt_keep(c, 50): i for c, i in cur.fetchall()}

    # Columbia reparte la bonificación como descuento; la línea regalada se carga a mano. Las que siempre se vendieron así
    # (San Miguel, Sidiet) nacen como línea regalada. Solo al crearla: después manda lo que elija la oficina.
    with pg.cursor() as cur:
        cur.execute("""SELECT a.nombre FROM actividades a JOIN sale_items si ON si.actividad_id = a.id
                       WHERE a.company_id = %s AND a.tipo = 'bonificacion'
                       GROUP BY 1 HAVING bool_and(si.descuento_monto >= si.cantidad * si.precio_unitario)""", (COMPANY_ID,))
        solo_regaladas = {n for (n,) in cur.fetchall()}

    act_rows_to_upsert = []
    tramo_rows_to_upsert = []

    for r in valid_acts:
        aid, idunico, nombre, tipoact, fecini, fecfin, ciclo, presupuesto, codicuent, attrib, inactivo, superado, refprov, participacion = r
        tipo = "escala" if tipoact == 2 else "bonificacion"
        act_uuid = uuid.uuid5(NS, f"actividad:{aid}")

        items = items_by_idunico.get(idunico, [])
        tramos_raw = [it for it in items if it[7] == 1]
        prods_raw = [it for it in items if it[7] == 0]

        if not tramos_raw:
            continue

        if prods_raw:
            prod_cods = [txt_keep(it[2], 50) for it in prods_raw if txt_keep(it[2], 50)]
        else:
            prod_cods = [txt_keep(it[2], 50) for it in tramos_raw if txt_keep(it[2], 50)]

        alcance_ids = [uuid.uuid5(NS, f"prod:{c}") for c in prod_cods]

        anchor_cod = txt_keep(tramos_raw[0][2], 50)
        id_prov = prov_por_codigo.get(prod_to_prov.get(anchor_cod))
        supplier_id = uuid.uuid5(NS, f"prov:{id_prov}") if id_prov else PLACEHOLDER_SUP_ID

        nom = (txt(nombre) or f"Actividad {aid}")[:255]
        ini = fecini if fecini and fecini != date(1, 1, 1) else date(2000, 1, 1)
        fin = fecfin if fecfin and fecfin != date(1, 1, 1) else date(2099, 12, 31)
        activa = bool(inactivo == 0 and superado == 0)
        presup = Decimal(str(presupuesto or 0))

        act_rows_to_upsert.append((
            act_uuid,
            COMPANY_ID,
            aid,
            nom,
            supplier_id,
            str(ciclo or "")[:6],
            ini,
            fin,
            tipo,
            "productos",
            alcance_ids,
            presup,
            "lista" if nom in solo_regaladas else "descuento_repartido",
            txt_keep(codicuent, 50),
            activa,
            txt(refprov) or None,
            Decimal(str(participacion if participacion is not None else 100)),
            int(attrib or 0),
        ))

        for t in tramos_raw:
            t_id = t[0]
            tramo_id = uuid.uuid5(NS, f"actividad_tramo:{t_id}")
            cod_item = txt_keep(t[2], 50)
            cant_boni = Decimal(str(t[3] or 0))
            cant_vend = Decimal(str(t[4] or 0))
            limite_raw = t[5]
            tope = Decimal(str(limite_raw)) if limite_raw and limite_raw < 10000000 else None

            if tipo == "escala":
                desde = cant_vend
                pct = cant_boni
                cada = None
                bonifica = None
                prod_boni = None
            else:
                desde = cant_vend
                pct = None
                cada = cant_vend
                bonifica = cant_boni
                prod_boni = uuid.uuid5(NS, f"prod:{cod_item}") if cod_item else None

            tramo_rows_to_upsert.append((
                tramo_id,
                act_uuid,
                desde,
                pct,
                cada,
                bonifica,
                prod_boni,
                tope,
            ))

    n_act = upsert(
        pg,
        "actividades",
        [
            "id", "company_id", "legacy_id", "nombre", "supplier_id", "ciclo",
            "vigente_desde", "vigente_hasta", "tipo", "alcance", "alcance_ids",
            "presupuesto", "valoriza_bonificacion", "cuenta_contable", "activa",
            "referencia_proveedor", "participacion", "attrib"
        ],
        act_rows_to_upsert,
        conflict_col="id",
        update_cols=[
            "company_id", "legacy_id", "nombre", "supplier_id", "ciclo",
            "vigente_desde", "vigente_hasta", "tipo", "alcance", "alcance_ids",
            "presupuesto", "cuenta_contable", "activa",
            "referencia_proveedor", "participacion", "attrib"
        ],
    )

    n_tramos = upsert(
        pg,
        "actividad_tramos",
        [
            "id", "actividad_id", "desde_cantidad", "porcentaje", "cada",
            "bonifica", "producto_bonificado_id", "tope"
        ],
        tramo_rows_to_upsert,
        conflict_col="id",
        update_cols=[
            "actividad_id", "desde_cantidad", "porcentaje", "cada",
            "bonifica", "producto_bonificado_id", "tope"
        ],
    )

    log(f"  actividades: {n_act} actividades y {n_tramos} tramos sincronizados (CICLO >= {ciclo_min})")


def sync_clientes(pg, my, full=FULL_RELOAD):
    last_id, last_ts = get_watermark(pg, "clientes")
    since = last_ts or datetime(2000, 1, 1)

    def _process_clientes(batch, max_ts, ids):
        rows = []
        for row in batch:
            if full:
                (_pk, idcli, razon, nombre, apellido, nrodoc, ruc, dv, direc, localidad, tel, email,
                 limaut, diascred, inactivo, lista, fecmod, *datos) = row
            else:
                (idcli, razon, nombre, apellido, nrodoc, ruc, dv, direc, localidad, tel, email,
                 limaut, diascred, inactivo, lista, fecmod, *datos) = row
            idc = txt_keep(idcli, 15)
            if not idc:
                continue
            ids.add(idc)
            razon_social = txt(razon) or " ".join(p for p in (txt(nombre), txt(apellido)) if p) or idc
            # Regla 11-02: LISTA es una politica de precios (no "Precio N").
            try:
                lista_code = int(lista) if lista is not None else 0
            except (TypeError, ValueError):
                lista_code = 0
            slug = POLICY_TO_BASE_SLUG.get(lista_code, "pl1")
            pl = plist_id(slug) if slug else None
            # Regla 02-05: LIMAUT habilita el boton Credito en preventa; NO es un limite en Gs.
            credito_preventa = bool(limaut == 1 or (str(limaut).strip() == "1" if limaut is not None else False))
            rows.append((uuid.uuid5(NS, f"cli:{idc}"), COMPANY_ID, "juridica" if txt(razon) else "fisica",
                         ruc_dv(ruc, dv), txt_keep(nrodoc, 20), razon_social[:255], txt(direc),
                         txt_keep(localidad, 100), txt_keep(tel, 25), txt_keep(email, 255), pl,
                         lista_code, credito_preventa,
                         "credito" if (diascred or 0) > 0 else "contado",
                         not bool(inactivo), *(ficha(v, n) for v, n in zip(datos, (60, 60, 40, 10, 120, 25, None)))))
            dt = _valid_mod_ts(fecmod)
            if dt and (max_ts is None or dt > max_ts):
                max_ts = dt
        n = upsert(pg, "customers", ["id", "company_id", "tipo_persona", "ruc", "ci", "razon_social",
                                      "direccion", "ciudad", "telefono", "email", "price_list_id",
                                      "precio_politica", "credito_preventa_habilitado",
                                      "pago_default", "activo", "barrio", "zona", "canal_venta",
                                      "categoria_cliente", "contribuyente", "telefono2", "observacion"], rows)
        return n, max_ts

    # 11-01: datos comerciales de la ficha, en el orden de las columnas de arriba
    datos_ficha = "BARRIO, ZONA, CANAL_DE_VENTA, CATEGPRIO, CONTRIBUYENTE, TELEFONO2, OBSERVACION"
    ids, max_ts, total = set(), (None if full else since), 0
    if full:
        sql = (
            "SELECT IDD, IDCLIENTES, RAZONSOCIAL, NOMBRE, APELLIDO, NRODOCUMENTO, RUC, DV, "
            f"DIRECION, LOCALIDAD, TELEFONO1, EMAIL, LIMAUT, DIASCRED, INACTIVO, LISTA, FECMOD, {datos_ficha} "
            "FROM clientes WHERE IDD > %s ORDER BY IDD LIMIT %s"
        )
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0):
            n, max_ts = _process_clientes(batch, max_ts, ids)
            total += n
        log(f"  clientes (FULL): {total} filas actualizadas (max FECMOD={max_ts})")
        if max_ts:
            set_watermark(pg, "clientes", last_synced_at=max_ts)
        return ids

    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCLIENTES, RAZONSOCIAL, NOMBRE, APELLIDO, NRODOCUMENTO, RUC, DV, "
            f"DIRECION, LOCALIDAD, TELEFONO1, EMAIL, LIMAUT, DIASCRED, INACTIVO, LISTA, FECMOD, {datos_ficha} "
            "FROM clientes WHERE FECMOD > %s ORDER BY FECMOD", (since,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log(f"  clientes: sin cambios (FECMOD > {since})")
        return set()
    total, max_ts = _process_clientes(legacy_rows, max_ts, ids)
    log(f"  clientes: {total} filas actualizadas (FECMOD > {since})")
    set_watermark(pg, "clientes", last_synced_at=max_ts)
    return ids


def sync_precios(pg, my, full=FULL_RELOAD):
    last_id, last_ts = get_watermark(pg, "precios")
    since = last_ts or datetime(2000, 1, 1)

    def _iva_price(raw, iva):
        return int((Decimal(str(raw or 0)) * (100 + iva) / 100)
                   .quantize(Decimal("1"), rounding=ROUND_HALF_UP))

    def _process_precios(batch, productos_validos, max_ts):
        rows = []
        en_cero = []
        tier_rows = []
        tier_cods = []
        for row in batch:
            if full:
                _pk, cod, *precios, c2, c3, c5, iva, fecmod = row
            else:
                cod, *precios, c2, c3, c5, iva, fecmod = row
            iva = iva if iva in (0, 5, 10) else 10  # mismo criterio que etl.py
            cod = txt_keep(cod, 50)
            if not cod or cod not in productos_validos:
                continue
            tier_cods.append(cod)
            pid = uuid.uuid5(NS, f"prod:{cod}")
            precios_iva = [_iva_price(p, iva) for p in precios]
            for (slug, _n), precio in zip(ALL_PRICE_LISTS, precios_iva):
                if precio and precio > 0:
                    rows.append((uuid.uuid5(NS, f"pp:{cod}:{slug}"), plist_id(slug), pid, precio,
                                 "PYG", True, _valid_mod_ts(fecmod)))
                else:
                    en_cero.append(uuid.uuid5(NS, f"pp:{cod}:{slug}"))
            # Regla 01-04: escalas por cantidad (CANTIDAD2/3 sobre pl1, CANTIDAD5 sobre pl4)
            p1, p2, p3, p4, p5 = precios_iva[0], precios_iva[1], precios_iva[2], precios_iva[3], precios_iva[4]
            if c2 and int(c2) > 1 and p2 > 0 and p2 < p1:
                tier_rows.append((uuid.uuid5(NS, f"tier:{cod}:pl1:c2"), COMPANY_ID, plist_id("pl1"),
                                  pid, int(c2), p2, "PYG", True))
            if c3 and int(c3) > 1 and p3 > 0 and p3 < p1:
                tier_rows.append((uuid.uuid5(NS, f"tier:{cod}:pl1:c3"), COMPANY_ID, plist_id("pl1"),
                                  pid, int(c3), p3, "PYG", True))
            if c5 and int(c5) > 1 and p5 > 0 and p5 < p4:
                tier_rows.append((uuid.uuid5(NS, f"tier:{cod}:pl4:c5"), COMPANY_ID, plist_id("pl4"),
                                  pid, int(c5), p5, "PYG", True))
            dt = _valid_mod_ts(fecmod)
            if dt and (max_ts is None or dt > max_ts):
                max_ts = dt
        if full:   # la corrida completa es el control diario: cuenta lo que la incremental no vio
            with pg.cursor() as cur:
                cur.execute("SELECT id, precio FROM price_list_items WHERE activo AND id = ANY(%s)", ([x[0] for x in rows],))
                hay = dict(cur.fetchall())
            distintos.extend(x[0] for x in rows if hay.get(x[0]) != x[3])
        n = upsert(pg, "price_list_items", ["id", "price_list_id", "product_id", "precio",
                                             "moneda", "activo", "updated_at"], rows)
        if en_cero and not DRY_RUN:   # el legacy lo puso en cero: ya no se vende por esa lista
            with pg.cursor() as cur:
                cur.execute("UPDATE price_list_items SET activo = false WHERE activo AND id = ANY(%s)", (en_cero,))
        # un tramo que el legacy ya no tiene se apaga: si no, se seguiria cobrando
        vigentes = {t[0] for t in tier_rows}
        viejos = [i for cod in tier_cods for i in (uuid.uuid5(NS, f"tier:{cod}:{t}") for t in ("pl1:c2", "pl1:c3", "pl4:c5")) if i not in vigentes]
        if viejos and not DRY_RUN:
            with pg.cursor() as cur:
                cur.execute("UPDATE sp_tiered_prices SET activo = false WHERE activo AND id = ANY(%s)", (viejos,))
            pg.commit()
        if tier_rows:
            upsert(pg, "sp_tiered_prices", ["id", "company_id", "price_list_id", "product_id",
                                            "min_qty", "precio_unitario", "moneda", "activo"], tier_rows)
        # products.precio_venta = Precio 1 (con IVA): el mismo precio en POS, catálogo móvil y reportes.
        p1_upd = [(precio, pid) for (_id, plid, pid, precio, *_r) in rows if plid == plist_id("pl1")]
        if p1_upd and not DRY_RUN:
            with pg.cursor() as cur:
                cur.executemany("UPDATE products SET precio_venta = %s, updated_at = now() WHERE id = %s AND precio_venta IS DISTINCT FROM %s", [(p, i, p) for p, i in p1_upd])
            pg.commit()
        return n, max_ts

    max_ts, total, distintos = (None if full else since), 0, []
    if full:
        productos_validos = {txt_keep(c, 50) for c in legacy_id_set(my, "productos", "CODIGO")}
        sql = (
            "SELECT pv.IDPRECIO, pv.CODIGO, pv.PRECIO1, pv.PRECIO2, pv.PRECIO3, pv.PRECIO4, pv.PRECIO5, "
            "pv.PRECIO6, pv.PRECIO7, pv.PRECIOSUG, pv.CANTIDAD2, pv.CANTIDAD3, pv.CANTIDAD5, p.IMPUESTO, pv.FECMOD "
            "FROM precios_ventas pv JOIN productos p ON p.CODIGO = pv.CODIGO "
            "WHERE pv.IDPRECIO > %s ORDER BY pv.IDPRECIO LIMIT %s"
        )
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0):
            n, max_ts = _process_precios(batch, productos_validos, max_ts)
            total += n
        log(f"  precios (FULL): {total} revisados, {len(distintos)} distintos corregidos (max FECMOD={max_ts})")
        if max_ts:
            set_watermark(pg, "precios", last_synced_at=max_ts)
        return

    with my.cursor() as cur:
        cur.execute(
            "SELECT pv.CODIGO, pv.PRECIO1, pv.PRECIO2, pv.PRECIO3, pv.PRECIO4, pv.PRECIO5, pv.PRECIO6, pv.PRECIO7, pv.PRECIOSUG, "
            "pv.CANTIDAD2, pv.CANTIDAD3, pv.CANTIDAD5, "
            # La tasa real es productos.IMPUESTO (coincide con lo facturado); IDIMPUESTO=0 en 5.208 productos.
            "p.IMPUESTO, pv.FECMOD FROM precios_ventas pv JOIN productos p ON p.CODIGO = pv.CODIGO "
            "WHERE pv.FECMOD > %s ORDER BY pv.FECMOD", (since,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log(f"  precios: sin cambios (FECMOD > {since})")
        return
    productos_validos = {txt_keep(c, 50) for c in legacy_id_set(my, "productos", "CODIGO")}
    total, max_ts = _process_precios(legacy_rows, productos_validos, max_ts)
    log(f"  precios: {total} filas actualizadas (FECMOD > {since})")
    set_watermark(pg, "precios", last_synced_at=max_ts)


def sync_stock(pg, my, valid_wh, full=FULL_RELOAD):
    last_id, last_ts = get_watermark(pg, "stock")
    since = last_ts or datetime(2000, 1, 1)

    def _process_stock(batch, productos_validos, max_ts):
        rows_by_key = {}
        for row in batch:
            if full:
                (_pk, id_dep, idprod, existencia, fechamod) = row
            else:
                (id_dep, idprod, existencia, fechamod) = row
            cod = txt_keep(idprod, 50)
            if not cod or cod not in productos_validos:
                continue
            wh = wh_uuid(id_dep)
            if wh not in valid_wh:
                wh = DEFAULT_WH_ID
            pid = uuid.uuid5(NS, f"prod:{cod}")
            rows_by_key[(wh, pid)] = (
                uuid.uuid5(NS, f"stock:{id_dep}:{cod}"),
                wh,
                pid,
                a_cantidad(existencia),
                0,
                datetime.now(timezone.utc),
            )
            dt = _valid_mod_ts(fechamod)
            if dt and (max_ts is None or dt > max_ts):
                max_ts = dt
        n = upsert(pg, "stock", ["id", "warehouse_id", "product_id", "cantidad",
                                  "cantidad_reservada", "updated_at"], list(rows_by_key.values()),
                   update_cols=["warehouse_id", "product_id", "cantidad", "updated_at"])
        return n, max_ts

    max_ts, total = (None if full else since), 0
    if full:
        productos_validos = {txt_keep(c, 50) for c in legacy_id_set(my, "productos", "CODIGO")}
        sql = (
            "SELECT ID_EXISTENCIA, ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA, FECHAMODIFICADO "
            "FROM existencia WHERE ID_EXISTENCIA > %s ORDER BY ID_EXISTENCIA LIMIT %s"
        )
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0):
            n, max_ts = _process_stock(batch, productos_validos, max_ts)
            total += n
        log(f"  stock (FULL): {total} filas actualizadas (max FECHAMODIFICADO={max_ts})")
        if max_ts:
            set_watermark(pg, "stock", last_synced_at=max_ts)
        return

    with my.cursor() as cur:
        cur.execute(
            "SELECT ID_DEPOSITO, IDPRODUCTOS, EXISTENCIA, FECHAMODIFICADO FROM existencia "
            "WHERE FECHAMODIFICADO > %s ORDER BY FECHAMODIFICADO", (since,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log(f"  stock: sin cambios (FECHAMODIFICADO > {since})")
        return
    productos_validos = {txt_keep(c, 50) for c in legacy_id_set(my, "productos", "CODIGO")}
    total, max_ts = _process_stock(legacy_rows, productos_validos, max_ts)
    log(f"  stock: {total} filas actualizadas (FECHAMODIFICADO > {since})")
    set_watermark(pg, "stock", last_synced_at=max_ts)


def sync_reservas(pg, my):
    """Regla 01-02: lo reservado por los pedidos abiertos del legacy (`reservas`, ~250 filas) mas lo que reservan los pedidos
    propios (PV-) sin facturar y los traslados propios pendientes. Se recalcula entero cada vez; el que ya no tiene reserva vuelve a 0."""
    with my.cursor() as cur:
        cur.execute("SELECT ID_DEPOSITO, IDPRODUCTO, SUM(CANTIDAD) FROM reservas GROUP BY 1, 2 HAVING SUM(CANTIDAD) > 0")
        filas = [(wh_uuid(d), uuid.uuid5(NS, f"prod:{txt_keep(p, 50)}"), a_cantidad(c)) for d, p, c in cur.fetchall() if txt_keep(p, 50)]
    with pg.cursor() as cur:
        cur.execute("CREATE TEMP TABLE tmp_reservas (w uuid, p uuid, c numeric(15,3)) ON COMMIT DROP")
        cur.executemany("INSERT INTO tmp_reservas VALUES (%s, %s, %s)", filas)
        cur.execute("""
            WITH r AS (
                SELECT w, p, sum(c) c FROM (
                    SELECT w, p, c FROM tmp_reservas
                    UNION ALL
                    SELECT o.warehouse_id, i.product_id, i.cantidad
                    FROM sales_orders o JOIN sales_order_items i ON i.order_id = o.id
                    WHERE o.company_id = %(c)s AND o.numero LIKE 'PV-%%' AND o.warehouse_id IS NOT NULL
                      AND o.estado IN ('borrador', 'pendiente_aprobacion', 'aprobado', 'en_preparacion', 'listo')
                    UNION ALL
                    SELECT t.warehouse_origen_id, i.product_id, i.cantidad_enviada
                    FROM stock_transfers t JOIN stock_transfer_items i ON i.transfer_id = t.id
                    WHERE t.company_id = %(c)s AND t.estado = 'pendiente') x
                GROUP BY 1, 2)
            UPDATE stock s SET cantidad_reservada = COALESCE(r.c, 0)
            FROM stock s2 JOIN warehouses w ON w.id = s2.warehouse_id AND w.company_id = %(c)s
                 LEFT JOIN r ON r.w = s2.warehouse_id AND r.p = s2.product_id
            WHERE s.id = s2.id AND s.cantidad_reservada IS DISTINCT FROM COALESCE(r.c, 0)
        """, {"c": COMPANY_ID})
        n = cur.rowcount
    (pg.rollback if DRY_RUN else pg.commit)()
    log(f"  reservas: {len(filas)} productos con reserva en el legacy, {n} filas de stock cambiadas")


# ----------------------------------------------------------------------------
# Documentos inmutables -> incremental por ID autoincrement
# ----------------------------------------------------------------------------
def condicion_venta(idtipo_venta):
    """tipo_ventas del legacy: 2 = Credito, 6 = Servicio Credito; el resto es contado."""
    return "credito" if (idtipo_venta or 0) in (2, 6) else "contado"


def backfill_condicion_ventas(pg, my):
    """Una vez: marca 'credito' las ventas ya importadas (antes se leía MODOPAGO, que nunca vale 1/2).
    Lee el legacy por rangos de PK, sin escanear la tabla entera de una vez."""
    with my.cursor() as cur:
        cur.execute("SELECT MAX(IDFACVENTAS) FROM fac_ventas")
        top = cur.fetchone()[0] or 0
    total, paso = 0, 50000
    for desde in range(0, top + 1, paso):
        with my.cursor() as cur:
            cur.execute("SELECT IDFACVENTAS FROM fac_ventas WHERE IDFACVENTAS > %s AND IDFACVENTAS <= %s "
                        "AND IDTIPO_VENTA IN (2, 6)", (desde, desde + paso))
            ids = [str(uuid.uuid5(NS, f"fac:{r[0]}")) for r in cur.fetchall()]
        if ids and not DRY_RUN:
            with pg.cursor() as c:
                c.execute("UPDATE sales SET condicion = 'credito' WHERE id = ANY(%s::uuid[]) AND condicion <> 'credito'", (ids,))
                total += c.rowcount
            pg.commit()
    log(f"  condicion: {total} ventas marcadas credito")


def sync_ventas(pg, my):
    last_id, _ = get_watermark(pg, "ventas")
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDFACVENTAS, IDCLIENTE, NUMFAC, MONTO, FECHA, IDTIPO_VENTA, TIMBRADO, RENDIDO, IDVENDEDOR, HORA, IDDEPOSITO "
            "FROM fac_ventas WHERE IDFACVENTAS > %s ORDER BY IDFACVENTAS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  ventas: sin filas nuevas")
        return set(), last_id
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    depositos = depositos_cargados(pg)
    max_id, rows = last_id, []
    for (idfac, idcli, numfac, monto, fecha, tipo_venta, timbrado, rendido, idvend, hora, iddep) in legacy_rows:
        idc = txt_keep(idcli, 15)
        cust = uuid.uuid5(NS, f"cli:{idc}") if (idc and idc in clientes_validos) else None
        total = money(monto)
        nf_int = money(numfac)
        timb_txt = txt_keep(timbrado, 20)
        obs = f"NUMFAC={nf_int} TIMB={timb_txt or ''}".strip()
        rows.append((uuid.uuid5(NS, f"fac:{idfac}"), COMPANY_ID, cust, str(idfac)[:20],
                     fecha_con_hora(fecha, hora) or datetime.now(), "factura",
                     condicion_venta(tipo_venta), "PYG", "completado",
                     total, total, total if rendido else 0, 0 if rendido else total, obs[:500],
                     txt_keep(idvend, 10), str(nf_int) if nf_int > 0 else None, timb_txt, deposito_venta(iddep, depositos)))
        max_id = max(max_id, idfac)
    n = upsert(pg, "sales", ["id", "company_id", "customer_id", "numero", "fecha",
                              "tipo_comprobante", "condicion", "moneda", "estado", "subtotal",
                              "total", "total_pagado", "saldo", "observaciones", "vendedor_codigo",
                              "factura_numero", "timbrado", "warehouse_id"], rows)
    log(f"  ventas: {n} filas nuevas (IDFACVENTAS {last_id} -> {max_id})")
    set_watermark(pg, "ventas", last_id=max_id)
    return {idfac for (idfac, *_r) in legacy_rows}, max_id


# 03-09: en las facturas de servicio (991, 992, 994) el legacy deja el SUBTOTAL del renglón en 0; vale cantidad por precio,
# que cierra con el monto de la factura en las 2.161 que hay
SUBTOTAL_VENTA = "IF(SUBTOTAL = 0 AND IDPRODUCTOS IN ('991', '992', '994'), CANTIDAD * PRECVENTA, SUBTOTAL)"


def sync_items_ventas(pg, my):
    last_id, _ = get_watermark(pg, "item_ventas")
    with my.cursor() as cur:
        cur.execute(
            f"SELECT ID, IDVENTAS, IDPRODUCTOS, CANTIDAD, PRECVENTA, {SUBTOTAL_VENTA}, COSTOPROMEDIO, "
            "GRAV10, GRAV5, EXENTAS FROM item_ventas WHERE ID > %s ORDER BY ID", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  item_ventas: sin filas nuevas")
        return last_id
    facturas_validas = legacy_id_set(my, "fac_ventas", "IDFACVENTAS")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idv, idprod, cant, precv, subt, costo, g10, g5, ex) in legacy_rows:
        max_id = max(max_id, iid)
        if idv not in facturas_validas:
            saltados += 1
            continue
        cod = txt_keep(idprod, 50)
        pid = uuid.uuid5(NS, f"prod:{cod}") if cod else PLACEHOLDER_PROD_ID
        tasa = iva_tasa(g10, g5, ex)
        total = money(subt)
        rows.append((uuid.uuid5(NS, f"item:{iid}"), uuid.uuid5(NS, f"fac:{idv}"), pid, num3(cant),
                     money(precv), 0, tasa, iva_monto_incluido(total, tasa), total, money(costo)))
    n = upsert(pg, "sale_items", ["id", "sale_id", "product_id", "cantidad", "precio_unitario",
                                   "descuento_monto", "iva_tasa", "iva_monto", "total",
                                   "costo_unitario"], rows)
    log(f"  item_ventas: {n} filas nuevas (ID {last_id} -> {max_id}{', ' + str(saltados) + ' saltadas sin factura' if saltados else ''})")
    set_watermark(pg, "item_ventas", last_id=max_id)
    return max_id


def textos_por_renglon(textos, n):
    """Lo que dice cada renglón de una factura de servicio: uno a uno si hay tantos textos como renglones; si no, todo el
    texto en cada uno (el legacy no guarda a cuál corresponde)."""
    textos = [t for t in textos if t and t != "0"]
    if len(textos) == n:
        return [t[:300] for t in textos]
    return [" / ".join(dict.fromkeys(textos))[:300] or None] * n


def sync_servicios(pg, my, todas=False):
    """03-09: texto (ventservicio) e importe de los renglones de las facturas de servicio, buscados por clave primaria."""
    desde = 0 if todas else max(0, get_watermark(pg, "servicios")[0] - 50)
    with my.cursor() as cur:
        cur.execute("SELECT ID, NUMFAC, DETALLE FROM ventservicio WHERE ID > %s ORDER BY ID", (desde,))
        filas = cur.fetchall()
    textos = {}
    for _id, numfac, detalle in filas:
        textos.setdefault(str(money(numfac)), []).append(txt_keep(detalle, 255))
    with pg.cursor() as cur:
        # las migradas al principio no tienen factura_numero: el número está en la observación
        cur.execute("""SELECT v.id, COALESCE(v.factura_numero, substring(v.observaciones FROM 'NUMFAC=([0-9]+)')), i.id, i.cantidad, i.precio_unitario, i.iva_tasa, i.total, i.descripcion
                       FROM sale_items i JOIN sales v ON v.id = i.sale_id JOIN products p ON p.id = i.product_id
                       WHERE v.company_id = %s AND v.tipo_comprobante = 'factura' AND p.sku IN ('991', '992', '994')
                         AND substring(v.id::text, 15, 1) = '5' AND (%s OR v.factura_numero = ANY(%s)) ORDER BY v.id, i.id""",
                    (COMPANY_ID, todas, list(textos)))
        facturas = {}
        for r in cur.fetchall():
            facturas.setdefault(r[:2], []).append(r[2:])
        cambios = []
        for (_sale, numero), renglones in facturas.items():
            for (iid, cant, precio, tasa, total, antes), texto in zip(renglones, textos_por_renglon(textos.get(numero, []), len(renglones))):
                nuevo = total or money(cant * precio)
                if nuevo != total or (texto and texto != antes):
                    cambios.append((nuevo, iva_monto_incluido(int(nuevo), tasa), texto, iid))
        if not DRY_RUN and cambios:
            cur.executemany("UPDATE sale_items SET total = %s, iva_monto = %s, descripcion = COALESCE(%s, descripcion) WHERE id = %s", cambios)
    pg.commit()
    if filas:
        set_watermark(pg, "servicios", last_id=max(f[0] for f in filas))
    log(f"  facturas de servicio: {len(facturas)} revisadas, {len(cambios)} renglones completados")


def actividad_de_activ(activ, por_idunico):
    """item_ventas.ACTIV = fecha y hora del pedido + IDUNICO de la actividad en los últimos 5 caracteres."""
    a = str(activ or "").strip()
    return por_idunico.get(a[-5:].lstrip("0")) if len(a) >= 5 else None


def sync_descuentos_actividad(pg, my, desde_id=None, ventana=60000):
    """Descuento y actividad de cada línea vendida (reglas 08-16 y 08-14): sale_items.descuento_monto / actividad_id,
    la aplicación que alimenta la rendición al proveedor y lo consumido del presupuesto. Repasa las últimas `ventana`
    líneas por clave primaria, así se repone solo lo que la reconciliación haya vuelto a traer."""
    hasta, _ = get_watermark(pg, "item_ventas")
    desde = desde_id if desde_id is not None else max(0, hasta - ventana)
    with my.cursor() as cur:
        cur.execute("SELECT IDUNICO, ID FROM actividad")
        por_idunico = {str(u).strip(): uuid.uuid5(NS, f"actividad:{i}") for u, i in cur.fetchall()}
    with pg.cursor() as cur:
        cur.execute("SELECT id FROM actividades WHERE company_id = %s", (COMPANY_ID,))
        conocidas = {uuid.UUID(str(r[0])) for r in cur.fetchall()}
    total = 0
    for a in range(desde, hasta, 50000):
        with my.cursor() as cur:
            cur.execute("SELECT ID, IDVENTAS, CANTIDAD, DESCUENTO, ACTIV FROM item_ventas "
                        "WHERE ID > %s AND ID <= %s AND DESCUENTO > 0", (a, min(a + 50000, hasta)))
            filas = []
            for iid, idv, cant, desc, activ in cur.fetchall():
                act = actividad_de_activ(activ, por_idunico)
                filas.append((uuid.uuid5(NS, f"item:{iid}"), uuid.uuid5(NS, f"fac:{idv}"), act if act in conocidas else None,
                              money(Decimal(str(desc)) * Decimal(str(cant or 0))), uuid.uuid5(NS, f"aplic:{iid}")))
        if not filas:
            continue
        with pg.cursor() as cur:
            cur.execute("CREATE TEMP TABLE IF NOT EXISTS _desc (item uuid, sale uuid, act uuid, monto numeric, aplic uuid) ON COMMIT DROP")
            cur.execute("TRUNCATE _desc")
            with cur.copy("COPY _desc FROM STDIN") as cp:
                for f in filas:
                    cp.write_row(f)
            cur.execute("""UPDATE sale_items si SET descuento_monto = d.monto, actividad_id = d.act FROM _desc d
                           WHERE si.id = d.item AND (si.descuento_monto IS DISTINCT FROM d.monto
                                                     OR si.actividad_id IS DISTINCT FROM d.act)""")
            total += cur.rowcount
            cur.execute("""INSERT INTO actividad_aplicaciones (id, company_id, actividad_id, sale_id, sale_item_id,
                                                               descuento_monto, valor, created_at)
                           SELECT d.aplic, s.company_id, d.act, s.id, si.id, d.monto, d.monto, s.fecha
                           FROM _desc d JOIN sale_items si ON si.id = d.item JOIN sales s ON s.id = si.sale_id
                           WHERE d.act IS NOT NULL
                           ON CONFLICT (id) DO UPDATE SET actividad_id = excluded.actividad_id,
                               descuento_monto = excluded.descuento_monto, valor = excluded.valor
                           WHERE actividad_aplicaciones.rendicion_id IS NULL
                             AND (actividad_aplicaciones.valor, actividad_aplicaciones.actividad_id)
                                 IS DISTINCT FROM (excluded.valor, excluded.actividad_id)""")
        (pg.rollback if DRY_RUN else pg.commit)()
    with pg.cursor() as cur:
        cur.execute("""DELETE FROM actividad_aplicaciones a WHERE a.company_id = %s AND a.rendicion_id IS NULL
                       AND NOT EXISTS (SELECT 1 FROM sale_items si WHERE si.id = a.sale_item_id)
                       AND NOT EXISTS (SELECT 1 FROM sales s WHERE s.id = a.sale_id)""", (COMPANY_ID,))
        cur.execute("""UPDATE actividades a SET consumido = x.v FROM (
                           SELECT c.id, COALESCE(SUM(p.valor), 0) AS v FROM actividades c
                           LEFT JOIN actividad_aplicaciones p ON p.actividad_id = c.id
                           WHERE c.company_id = %s GROUP BY c.id) x
                       WHERE a.id = x.id AND a.consumido IS DISTINCT FROM x.v""", (COMPANY_ID,))
    (pg.rollback if DRY_RUN else pg.commit)()
    log(f"  descuentos por actividad: {total} líneas actualizadas (ID {desde} -> {hasta})")
    return total


def ventas_a_reparar(legacy, im):
    """legacy / im: {IDFACVENTAS: (lineas, importe, costo, total_factura)}.
    Devuelve las facturas del legacy que en InteliMarket faltan o no coinciden. Tolerancia de
    1 Gs. por linea (redondeo de costos con decimales)."""
    malas = set()
    for idf, (n, imp, costo, tot) in legacy.items():
        otro = im.get(idf)
        tol = max(2, n)
        if (otro is None or otro[0] != n
                or any(abs(a - b) > tol for a, b in zip((imp, costo, tot), otro[1:]))):
            malas.add(idf)
    return malas


def reconciliar_ventas(pg, my, desde, hasta):
    """Vuelve a traer del legacy las facturas del rango que en InteliMarket no coinciden:
    lineas que el incremental salteo (llegaron antes que su cabecera) o facturas editadas
    despues de sincronizadas. Consultas por indices FECHA / IDVENTAS. Guarda antes una copia
    de las lineas reemplazadas (reversible)."""
    with my.cursor() as cur:
        cur.execute("SELECT IDFACVENTAS, MONTO FROM fac_ventas WHERE FECHA BETWEEN %s AND %s",
                    (desde, hasta))
        legacy = {idf: (0, 0, 0, money(m)) for idf, m in cur.fetchall()}
        if not legacy:
            return 0
        # por numero de factura (indice IDVENTAS), no por la FECHA de la linea: hay lineas
        # fechadas un dia despues que su factura
        cur.execute(f"SELECT IDVENTAS, COUNT(*), SUM(ROUND({SUBTOTAL_VENTA})), SUM(CANTIDAD*ROUND(COSTOPROMEDIO)) "
                    "FROM item_ventas WHERE IDVENTAS BETWEEN %s AND %s GROUP BY IDVENTAS",
                    (min(legacy), max(legacy)))
        for idv, n, imp, costo in cur.fetchall():
            if idv in legacy:
                legacy[idv] = (n, money(imp), money(costo), legacy[idv][3])
    with pg.cursor() as cur:
        cur.execute("""SELECT v.numero, count(vi.id), coalesce(round(sum(vi.total)), 0),
                              coalesce(round(sum(vi.cantidad * vi.costo_unitario)), 0), round(v.total)
                       FROM sales v LEFT JOIN sale_items vi ON vi.sale_id = v.id
                       WHERE v.company_id = %s AND v.tipo_comprobante = 'factura'
                         AND v.fecha >= %s AND v.fecha < %s::date + 1
                       GROUP BY v.id, v.numero, v.total""", (COMPANY_ID, desde, hasta))
        im = {int(num): (n, int(imp), int(costo), int(tot)) for num, n, imp, costo, tot in cur.fetchall()
              if str(num).isdigit()}
    malas = sorted(ventas_a_reparar(legacy, im))
    if not malas:
        log(f"  reconciliacion ventas {desde}..{hasta}: {len(legacy)} facturas, todas coinciden")
        return 0
    if DRY_RUN:
        log(f"  reconciliacion ventas {desde}..{hasta}: {len(malas)} de {len(legacy)} a reparar [DRY RUN]")
        return len(malas)
    respaldo = os.path.expanduser(f"~/casa-gonzalito/reconciliacion/ventas_{datetime.now():%Y%m%d_%H%M%S}.csv")
    os.makedirs(os.path.dirname(respaldo), exist_ok=True)
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    depositos = depositos_cargados(pg)
    for i in range(0, len(malas), 500):
        lote = malas[i:i + 500]
        marcas = ",".join(["%s"] * len(lote))
        with my.cursor() as cur:
            cur.execute("SELECT IDFACVENTAS, IDCLIENTE, NUMFAC, MONTO, FECHA, IDTIPO_VENTA, TIMBRADO, RENDIDO, "
                        f"IDVENDEDOR, HORA, IDDEPOSITO FROM fac_ventas WHERE IDFACVENTAS IN ({marcas})", lote)
            cabeceras = cur.fetchall()
            cur.execute(f"SELECT ID, IDVENTAS, IDPRODUCTOS, CANTIDAD, PRECVENTA, {SUBTOTAL_VENTA}, COSTOPROMEDIO, "
                        f"GRAV10, GRAV5, EXENTAS FROM item_ventas WHERE IDVENTAS IN ({marcas})", lote)
            lineas = cur.fetchall()
        ventas, items = [], []
        for (idfac, idcli, numfac, monto, fecha, tipo_venta, timbrado, rendido, idvend, hora, iddep) in cabeceras:
            idc = txt_keep(idcli, 15)
            cust = uuid.uuid5(NS, f"cli:{idc}") if (idc and idc in clientes_validos) else None
            total = money(monto)
            nf_int = money(numfac)
            timb_txt = txt_keep(timbrado, 20)
            obs = f"NUMFAC={nf_int} TIMB={timb_txt or ''}".strip()
            ventas.append((uuid.uuid5(NS, f"fac:{idfac}"), COMPANY_ID, cust, str(idfac)[:20],
                           fecha_con_hora(fecha, hora) or datetime.now(), "factura", condicion_venta(tipo_venta),
                           "PYG", "completado", total, total, total if rendido else 0,
                           0 if rendido else total, obs[:500], txt_keep(idvend, 10),
                           str(nf_int) if nf_int > 0 else None, timb_txt, deposito_venta(iddep, depositos)))
        for (iid, idv, idprod, cant, precv, subt, costo, g10, g5, ex) in lineas:
            cod = txt_keep(idprod, 50)
            pid = uuid.uuid5(NS, f"prod:{cod}") if cod else PLACEHOLDER_PROD_ID
            tasa = iva_tasa(g10, g5, ex)
            total = money(subt)
            items.append((uuid.uuid5(NS, f"item:{iid}"), uuid.uuid5(NS, f"fac:{idv}"), pid, num3(cant),
                          money(precv), 0, tasa, iva_monto_incluido(total, tasa), total, money(costo)))
        sale_ids = [r[0] for r in ventas]
        with pg.cursor() as cur, open(respaldo, "a") as f:
            cur.execute("SELECT * FROM sale_items WHERE sale_id = ANY(%s)", (sale_ids,))
            for r in cur.fetchall():
                f.write("\t".join("" if c is None else str(c) for c in r) + "\n")
        upsert(pg, "sales", ["id", "company_id", "customer_id", "numero", "fecha", "tipo_comprobante",
                             "condicion", "moneda", "estado", "subtotal", "total", "total_pagado",
                             "saldo", "observaciones", "vendedor_codigo", "factura_numero", "timbrado", "warehouse_id"], ventas)
        upsert(pg, "sale_items", ["id", "sale_id", "product_id", "cantidad", "precio_unitario",
                                  "descuento_monto", "iva_tasa", "iva_monto", "total", "costo_unitario"], items)
        with pg.cursor() as cur:
            cur.execute("DELETE FROM sale_items WHERE sale_id = ANY(%s) AND NOT (id = ANY(%s))",
                        (sale_ids, [r[0] for r in items]))
        pg.commit()
    with pg.cursor() as cur:  # el resumen mensual del dashboard de esos meses se recalcula solo
        cur.execute("DELETE FROM sales_summary_monthly WHERE mes >= date_trunc('month', %s::date) AND mes <= %s",
                    (desde, hasta))
    pg.commit()
    log(f"  reconciliacion ventas {desde}..{hasta}: {len(malas)} de {len(legacy)} reparadas (respaldo {respaldo})")
    return len(malas)


def a_borrar(im_ids, existentes, tope):
    """Documentos de InteliMarket que ya no existen en el legacy. Si son mas que `tope`
    no devuelve nada: es mas probable una falla de lectura que un borrado real."""
    faltan = set(im_ids) - set(existentes)
    return set() if len(faltan) > tope else faltan


def purgar_borrados(pg, my, dias=30, tope=20):
    """Borra de InteliMarket las facturas y notas de credito de los ultimos `dias` que se
    borraron en el legacy despues de sincronizadas (el incremental solo trae altas).
    Solo toca documentos con el UUID que les da este conector; respaldo antes de borrar."""
    desde = date.today() - timedelta(days=dias)
    tipos = (("factura", "fac", "fac_ventas", "IDFACVENTAS", lambda n: n),
             ("notacredito", "nc", "notacredito", "IDNOTACREDITO", lambda n: n[2:]))
    for tipo, pref, tabla, col, num_legacy in tipos:
        with pg.cursor() as cur:
            cur.execute("SELECT id, numero FROM sales WHERE company_id = %s AND tipo_comprobante = %s "
                        "AND fecha >= %s", (COMPANY_ID, tipo, desde))
            im = {}
            for sid, numero in cur.fetchall():
                n = num_legacy(str(numero))
                if n.isdigit() and str(sid) == str(uuid.uuid5(NS, f"{pref}:{int(n)}")):
                    im[int(n)] = sid
        existentes = set()
        ids = sorted(im)
        with my.cursor() as cur:
            for i in range(0, len(ids), 1000):
                lote = ids[i:i + 1000]
                cur.execute(f"SELECT {col} FROM {tabla} WHERE {col} IN ({','.join(['%s'] * len(lote))})", lote)
                existentes |= {r[0] for r in cur.fetchall()}
        faltan = set(im) - existentes
        borrar = a_borrar(im, existentes, tope)
        if faltan and not borrar:
            log(f"  borrados en legacy ({tipo}): {len(faltan)} > {tope}, NO se borra nada; revisar a mano")
            continue
        if not borrar:
            log(f"  borrados en legacy ({tipo}): ninguno en {len(im)} desde {desde}")
            continue
        if DRY_RUN:
            log(f"  borrados en legacy ({tipo}): {sorted(borrar)} [DRY RUN]")
            continue
        sale_ids = [im[n] for n in borrar]
        respaldo = os.path.expanduser(f"~/casa-gonzalito/reconciliacion/borrados_{tipo}_{datetime.now():%Y%m%d_%H%M%S}")
        os.makedirs(os.path.dirname(respaldo), exist_ok=True)
        with pg.cursor() as cur:
            for t, c in (("sales", "id"), ("sale_items", "sale_id")):
                cur.execute(f"SELECT * FROM {t} WHERE {c} = ANY(%s)", (sale_ids,))
                cols = [d[0] for d in cur.description]
                with open(f"{respaldo}.{t}.tsv", "w") as f:
                    f.write("\t".join(cols) + "\n")
                    for r in cur.fetchall():
                        f.write("\t".join("" if v is None else str(v) for v in r) + "\n")
            if tipo == "notacredito":
                cur.execute("DELETE FROM return_items WHERE return_id = ANY(%s)", (sale_ids,))
                cur.execute("DELETE FROM returns WHERE id = ANY(%s)", (sale_ids,))
            cur.execute("DELETE FROM sale_items WHERE sale_id = ANY(%s)", (sale_ids,))
            cur.execute("DELETE FROM sales WHERE id = ANY(%s)", (sale_ids,))
        pg.commit()
        log(f"  borrados en legacy ({tipo}): {sorted(borrar)} eliminados (respaldo {respaldo}.*)")


def purgar_cobros_pagos(pg, my):
    """Quita los cobros y pagos deshechos en el legacy despues de sincronizados (el incremental solo trae altas).
    El id sale del numero del legacy: se revisan los ultimos `VENTANA_COBROS` numeros, sin tocar lo cargado en InteliMarket."""
    ventana, tope = int(os.environ.get("VENTANA_COBROS", 5000)), int(os.environ.get("TOPE_COBROS", 60))
    for tipo, tabla, col, destino in (("cobro", "cobros", "IDCOBROS", "accounts_receivable_payments"), ("pago", "pagos", "IDPAGOS", "supplier_invoice_payments")):
        hasta, _ = get_watermark(pg, tabla)
        desde = max(0, hasta - ventana)
        with my.cursor() as cur:
            cur.execute(f"SELECT {col} FROM {tabla} WHERE {col} > %s AND {col} <= %s", (desde, hasta))
            vivos = {r[0] for r in cur.fetchall()}
        ids = {str(uuid.uuid5(NS, f"{tipo}:{n}")): n for n in range(desde + 1, hasta + 1) if n not in vivos}
        with pg.cursor() as cur:
            cur.execute(f"SELECT * FROM {destino} WHERE id = ANY(%s::uuid[])", (list(ids),))
            cols, filas = [d[0] for d in cur.description], cur.fetchall()
        sobran = [str(f[cols.index("id")]) for f in filas]
        if not sobran:
            log(f"  {tabla} deshechos en el legacy: ninguno en los ultimos {hasta - desde}")
            continue
        monto = sum(int(f[cols.index("monto")]) for f in filas)
        if not vivos or len(sobran) > tope or DRY_RUN:
            log(f"  {tabla} deshechos en el legacy: {len(sobran)} por {monto}, NO se borra nada ({'DRY RUN' if DRY_RUN else f'tope {tope}'})")
            continue
        respaldo = os.path.expanduser(f"~/casa-gonzalito/reconciliacion/deshechos_{tabla}_{datetime.now():%Y%m%d_%H%M%S}.tsv")
        os.makedirs(os.path.dirname(respaldo), exist_ok=True)
        with open(respaldo, "w") as f:
            f.write("\t".join(cols) + "\n" + "".join("\t".join("" if v is None else str(v) for v in r) + "\n" for r in filas))
        with pg.cursor() as cur:
            cur.execute(f"DELETE FROM {destino} WHERE id = ANY(%s::uuid[])", (sobran,))
        pg.commit()
        log(f"  {tabla} deshechos en el legacy: {len(sobran)} por {monto} eliminados (respaldo {respaldo})")


def sync_notas(pg, my):
    last_id, _ = get_watermark(pg, "notas")
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDNOTACREDITO, IDCLIENTE, NUMNOTACRED, MONTO, FECHA, CONCEPTO, HORA, "
            "IDVENDEDOR, IDFACVENTA, NUMFAC, IDDEPOSITO FROM notacredito WHERE IDNOTACREDITO > %s ORDER BY IDNOTACREDITO",
            (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  notas de crédito: sin filas nuevas")
        return set(), last_id
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    depositos = depositos_cargados(pg)
    max_id, rows, ids = last_id, [], set()
    for (idnc, idcli, numnc, monto, fecha, concepto, hora, idvend, idfacventa, numfac, iddep) in legacy_rows:
        max_id = max(max_id, idnc)
        ids.add(idnc)
        idc = txt_keep(idcli, 15)
        cust = uuid.uuid5(NS, f"cli:{idc}") if (idc and idc in clientes_validos) else None
        total = -abs(money(monto))
        nc_int = money(numnc)
        fac_ref = money(numfac)
        obs = f"NC {nc_int} REF_FAC={fac_ref} IDFAC={idfacventa or 0} {txt_keep(concepto) or ''}".strip()
        rows.append((uuid.uuid5(NS, f"nc:{idnc}"), COMPANY_ID, cust, f"NC{idnc}"[:20],
                     fecha_con_hora(fecha, hora) or datetime.now(), "notacredito", "contado", "PYG",
                     "completado", total, total, 0, 0, obs[:500],
                     str(nc_int) if nc_int > 0 else None, txt_keep(idvend, 10), deposito_venta(iddep, depositos)))
    n = upsert(pg, "sales", ["id", "company_id", "customer_id", "numero", "fecha",
                              "tipo_comprobante", "condicion", "moneda", "estado", "subtotal",
                              "total", "total_pagado", "saldo", "observaciones",
                              "factura_numero", "vendedor_codigo", "warehouse_id"], rows)
    log(f"  notas de crédito: {n} filas nuevas (IDNOTACREDITO {last_id} -> {max_id})")
    set_watermark(pg, "notas", last_id=max_id)
    return ids, max_id


# conceptonotacredito: id -> (codigo del motivo, nombre en pantalla). Los codigos que ya usaba InteliMarket se conservan
_MOTIVOS_NC = {
    1: ("reconocimiento_vencidos", "Reconocimiento de vencidos"), 2: ("acuerdo_comercial", "Acuerdo comercial"),
    3: ("diferencia_precio", "Descuento por diferencia de precio"), 4: ("descuentos_a_recuperar", "Descuentos a recuperar"),
    5: ("bonificaciones_otorgadas", "Bonificaciones otorgadas"), 6: ("descuentos_absorbidos", "Descuentos absorbidos por la empresa"),
    7: ("faltante", "Faltante en depósito"), 8: ("pvd_cerrado", "PVD cerrado"), 9: ("sin_dinero", "Sin dinero"),
    10: ("no_es_su_pedido", "No es su pedido"), 11: ("no_esta_el_dueno", "No está el dueño"), 12: ("no_tiene_envases", "No tiene envases"),
    13: ("corto_vencimiento", "Corto vencimiento o averiado"), 14: ("cambio_factura", "Cambio de factura"),
    15: ("negociacion_puntual", "Negociación puntual"), 16: ("error_pedido", "Error al procesar el pedido"),
    17: ("error_logistica", "Error de logística"), 18: ("promocion_2x1", "Acciones 2x1"), 19: ("faltante_inventario", "Faltante de inventario"),
    20: ("averiados", "Averiados"), 21: ("vencido", "Vencidos o por vencer"), 22: ("promo_tapa_dorada", "Promo tapa dorada CC PET 250 ml"),
    23: ("error_sistema", "Error de sistema"),
}
# que pasa con la mercaderia; el resto vuelve al deposito
_IMPACTO_NC = {"faltante": "sin_movimiento", "corto_vencimiento": "merma_cuarentena", "averiados": "merma_cuarentena", "vencido": "merma_cuarentena"}


def _texto_concepto(c):
    return " ".join(str(c or "").split()).lower()


def sync_motivos_nc(pg, my):
    """03-18: los conceptos de nota de credito con su marca (TIPO 0 descuento, 1 mercaderia). Devuelve texto -> codigo."""
    with my.cursor() as cur:
        cur.execute("SELECT Id_CONCEPTONOTACREDITO, CONCEPTO, TIPO FROM conceptonotacredito")
        filas = cur.fetchall()
    textos, rows = {}, []
    for i, concepto, tipo in filas:
        t = _texto_concepto(concepto)
        codigo, nombre = _MOTIVOS_NC.get(i) or (re.sub(r"[^a-z0-9]+", "_", t).strip("_")[:50], " ".join(str(concepto).split())[:150])
        textos[t] = codigo
        rows.append((COMPANY_ID, codigo, nombre, not int(tipo or 0), i))
    textos["descuentos a recuperara"] = "descuentos_a_recuperar"  # mal escrito en el legacy de 2016 a 2018
    if not DRY_RUN:
        with pg.cursor() as cur:
            cur.executemany("""INSERT INTO return_reasons (company_id, codigo, nombre, es_descuento, legacy_id) VALUES (%s, %s, %s, %s, %s)
                               ON CONFLICT (company_id, codigo) DO UPDATE SET es_descuento = EXCLUDED.es_descuento, legacy_id = EXCLUDED.legacy_id""", rows)
        pg.commit()
    log(f"  motivos de nota de credito: {len(rows)}")
    return textos


def sync_devoluciones(pg, textos):
    """Cada nota de credito del legacy tambien va a `returns` (pantalla Devoluciones). Sale de lo ya sincronizado en
    `sales`: se corto el 15-ago-2026 y completa sola lo que falte. No lleva fecha_aprobacion: asi no se vuelve a asentar."""
    with pg.cursor() as cur:
        cur.execute("CREATE TEMP TABLE tmp_conceptos (c text PRIMARY KEY, tipo text, motivo text, impacto text) ON COMMIT DROP")
        cur.executemany("INSERT INTO tmp_conceptos VALUES (%s, %s, %s, %s)",
                        [(t, "anulacion_factura" if m == "cambio_factura" else "devolucion_fisica", m, _IMPACTO_NC.get(m, "reingreso_disponible")) for t, m in textos.items()])
        cur.execute(r"""
            INSERT INTO returns (id, company_id, sale_id, customer_id, numero, fecha, tipo, motivo, motivo_detalle, estado, moneda,
                                 subtotal, iva_10, iva_5, total, nota_credito_id, observaciones, impacto_stock, sifen_estado,
                                 vendedor_codigo)
            SELECT n.id, n.company_id, f.id, n.customer_id, n.numero, n.fecha,
                   COALESCE(t.tipo, 'devolucion_fisica'), COALESCE(t.motivo, 'otro'), n.concepto, 'aprobado', n.moneda,
                   abs(n.total) - i.i10 - i.i5, i.i10, i.i5, abs(n.total), NULL, n.observaciones,
                   COALESCE(t.impacto, 'reingreso_disponible'), COALESCE(n.sifen_estado, 'pendiente'), n.vendedor_codigo
            FROM (SELECT s.*, substring(s.observaciones from 'IDFAC=([0-9]+)') AS idfac,
                         trim(regexp_replace(s.observaciones, '^NC [0-9]+ REF_FAC=[0-9-]+ IDFAC=[0-9]+ ?', '')) AS concepto
                  FROM sales s
                  WHERE s.company_id = %(c)s AND s.tipo_comprobante = 'notacredito' AND s.numero ~ '^NC[0-9]+$'
                    AND NOT EXISTS (SELECT 1 FROM returns r WHERE r.id = s.id)) n
            LEFT JOIN sales f ON f.company_id = n.company_id AND f.numero = n.idfac AND f.tipo_comprobante = 'factura'
            LEFT JOIN tmp_conceptos t ON t.c = lower(n.concepto)
            CROSS JOIN LATERAL (SELECT COALESCE(sum(abs(iva_monto)) FILTER (WHERE iva_tasa = 10), 0) i10,
                                       COALESCE(sum(abs(iva_monto)) FILTER (WHERE iva_tasa = 5), 0) i5
                                FROM sale_items WHERE sale_id = n.id) i
        """, {"c": COMPANY_ID})
        cab = cur.rowcount
        cur.execute(r"""
            INSERT INTO return_items (id, return_id, product_id, cantidad, precio_unitario, iva_tasa, iva_monto, total, condicion)
            SELECT si.id, si.sale_id, si.product_id, abs(si.cantidad), abs(si.precio_unitario), si.iva_tasa, abs(si.iva_monto),
                   abs(si.total), CASE WHEN r.impacto_stock = 'merma_cuarentena' THEN 'averiado' ELSE 'buen_estado' END
            FROM returns r JOIN sale_items si ON si.sale_id = r.id
            WHERE r.company_id = %(c)s AND r.numero ~ '^NC[0-9]+$' AND r.fecha >= '2026-08-01'
              AND NOT EXISTS (SELECT 1 FROM return_items x WHERE x.id = si.id)
        """, {"c": COMPANY_ID})
        items = cur.rowcount
    (pg.rollback if DRY_RUN else pg.commit)()
    log(f"  devoluciones: {cab} notas y {items} items agregados a returns{' [DRY RUN]' if DRY_RUN else ''}")


def vincular_devoluciones(pg, my, textos, todas=False):
    """Ata cada nota a su factura (IDFACVENTA) y la marca como descuento segun el legacy (DESCUENTO), no segun el concepto,
    con su motivo (03-18). `todas`: vuelve a recorrer la historia (--once=motivos_nc).
    Sin esto InteliMarket dejaba devolver de nuevo lo ya devuelto alla (03-16). La primera vez recorre todas por tandas de PK."""
    desde = 0 if todas else get_watermark(pg, "notas_vinculo")[0]
    atadas = 0
    while True:
        with my.cursor() as cur:
            cur.execute("SELECT IDNOTACREDITO, IDFACVENTA, DESCUENTO, CONCEPTO FROM notacredito WHERE IDNOTACREDITO > %s "
                        "ORDER BY IDNOTACREDITO LIMIT 10000", (desde,))
            filas = cur.fetchall()
        if not filas:
            break
        with pg.cursor() as cur:
            cur.execute("""
                UPDATE returns r SET sale_id = COALESCE(r.sale_id, f.id), es_descuento = v.d, motivo = v.m, motivo_detalle = v.t,
                       tipo = CASE WHEN v.d THEN 'ajuste_financiero' ELSE r.tipo END,
                       impacto_stock = CASE WHEN v.d THEN 'sin_movimiento' ELSE r.impacto_stock END
                FROM unnest(%s::uuid[], %s::uuid[], %s::boolean[], %s::text[], %s::text[]) v(id, fac, d, m, t) LEFT JOIN sales f ON f.id = v.fac
                WHERE r.id = v.id AND r.company_id = %s
                  AND ((r.es_descuento, r.motivo, COALESCE(r.motivo_detalle, '')) IS DISTINCT FROM (v.d, v.m, v.t) OR (r.sale_id IS NULL AND f.id IS NOT NULL))
            """, ([str(uuid.uuid5(NS, f"nc:{i}")) for i, _, _, _ in filas], [str(uuid.uuid5(NS, f"fac:{f or 0}")) for _, f, _, _ in filas],
                  [bool(d) for _, _, d, _ in filas], [textos.get(_texto_concepto(c), "otro") for *_, c in filas],
                  [" ".join(str(c or "").split()) for *_, c in filas], COMPANY_ID))
            atadas += cur.rowcount
        (pg.rollback if DRY_RUN else pg.commit)()
        desde = filas[-1][0]
        set_watermark(pg, "notas_vinculo", last_id=desde)
    if atadas:
        log(f"  devoluciones: {atadas} notas atadas a su factura o con motivo y marca corregidos{' [DRY RUN]' if DRY_RUN else ''}")


def sync_items_notas(pg, my):
    last_id, _ = get_watermark(pg, "item_notas")
    with my.cursor() as cur:
        cur.execute(
            "SELECT ID, IDNOTACREDITO, IDPRODUCTOS, CANTIDAD, PRECVENTA, SUBTOTAL, "
            "COSTOPROMEDIO, GRAV10, GRAV5, EXENTAS FROM itemnotacredito "
            "WHERE ID > %s ORDER BY ID", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  item_notacredito: sin filas nuevas")
        return last_id
    notas_validas = legacy_id_set(my, "notacredito", "IDNOTACREDITO")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idnc, idprod, cant, precv, subt, costo, g10, g5, ex) in legacy_rows:
        max_id = max(max_id, iid)
        if idnc not in notas_validas:
            saltados += 1
            continue
        cod = txt_keep(idprod, 50)
        pid = uuid.uuid5(NS, f"prod:{cod}") if cod else PLACEHOLDER_PROD_ID
        tasa = iva_tasa(g10, g5, ex)
        total = -abs(money(subt))
        rows.append((uuid.uuid5(NS, f"item_nc:{iid}"), uuid.uuid5(NS, f"nc:{idnc}"), pid,
                     num3(cant), money(precv), 0, tasa, iva_monto_incluido(total, tasa), total,
                     money(costo)))
    n = upsert(pg, "sale_items", ["id", "sale_id", "product_id", "cantidad", "precio_unitario",
                                   "descuento_monto", "iva_tasa", "iva_monto", "total",
                                   "costo_unitario"], rows)
    log(f"  item_notacredito: {n} filas nuevas (ID {last_id} -> {max_id}{', ' + str(saltados) + ' saltadas sin nota' if saltados else ''})")
    set_watermark(pg, "item_notas", last_id=max_id)
    return max_id


def sync_compras(pg, my, sup_code_map, full=FULL_RELOAD):
    last_id, _ = get_watermark(pg, "compras")
    cols = ["id", "company_id", "supplier_id", "numero", "numero_factura", "timbrado",
            "fecha_documento", "fecha", "estado", "moneda", "observaciones", "total", "subtotal",
            "base_gravada_10", "base_gravada_5", "base_exenta", "iva_10", "iva_5"]

    def _compra_row(row):
        (_pk_opt, idfc, idprov, numfac, fecha, fechadoc, timbrado, tot, subt, ex, g5, g10) = row
        cod = txt_keep(idprov, 20)
        sid = sup_code_map.get(cod, PLACEHOLDER_SUP_ID) if cod else PLACEHOLDER_SUP_ID
        nf_txt = txt_keep(numfac, 50)
        timb_txt = txt_keep(timbrado, 20)
        fdoc_dt = safe_dt(fechadoc) or safe_dt(fecha)
        obs = f"FACT={nf_txt or ''} TIMB={timb_txt or ''}".strip()
        d = desglose_iva_incluido(ex, g5, g10) or dict.fromkeys(
            ("base_exenta", "base_gravada_5", "iva_5", "base_gravada_10", "iva_10"))
        return (uuid.uuid5(NS, f"comp:{idfc}"), COMPANY_ID, sid, f"C{idfc}"[:20],
                nf_txt, timb_txt, fdoc_dt.date() if fdoc_dt else None,
                safe_dt(fecha) or datetime.now(), "recibido", "PYG", obs[:500],
                money(tot), money(subt), d["base_gravada_10"], d["base_gravada_5"],
                d["base_exenta"], d["iva_10"], d["iva_5"])

    if full:
        with my.cursor() as cur:
            cur.execute("SELECT MIN(IDFACCOMPRAS) FROM fac_compras WHERE FECHA >= '2026-01-01'")
            min_fc = cur.fetchone()[0] or 1
        sql = (
            "SELECT IDFACCOMPRAS, IDFACCOMPRAS, IDCODPROV, NUMFAC, FECHA, FECHADOC, TIMBRADO, "
            "(COALESCE(DEXENT, 0) + COALESCE(DGRAB, 0) + COALESCE(IVA, 0)) as tot, "
            "(COALESCE(DEXENT, 0) + COALESCE(DGRAB, 0)) as subt, "
            "COALESCE(DEXENT, 0), GRAB5IC, GRAB10IC "
            "FROM fac_compras WHERE IDFACCOMPRAS >= %s AND IDFACCOMPRAS > %s ORDER BY IDFACCOMPRAS LIMIT %s"
        )
        max_id, total, last_pk = last_id, 0, max(0, min_fc - 1)
        while True:
            with my.cursor() as cur:
                cur.execute(sql, (min_fc, last_pk, 2000))
                batch = cur.fetchall()
            if not batch:
                break
            rows = []
            for r in batch:
                max_id = max(max_id, r[0])
                rows.append(_compra_row(r))
            total += upsert(pg, "purchase_orders", cols, rows)
            last_pk = int(batch[-1][0])
            if len(batch) < 2000:
                break
            time.sleep(0.05)
        log(f"  compras (FULL 2026+): {total} filas actualizadas (max IDFACCOMPRAS={max_id})")
        set_watermark(pg, "compras", last_id=max_id)
        return max_id

    with my.cursor() as cur:
        cur.execute(
            "SELECT IDFACCOMPRAS, IDFACCOMPRAS, IDCODPROV, NUMFAC, FECHA, FECHADOC, TIMBRADO, "
            "(COALESCE(DEXENT, 0) + COALESCE(DGRAB, 0) + COALESCE(IVA, 0)) as tot, "
            "(COALESCE(DEXENT, 0) + COALESCE(DGRAB, 0)) as subt, "
            "COALESCE(DEXENT, 0), GRAB5IC, GRAB10IC "
            "FROM fac_compras "
            "WHERE IDFACCOMPRAS > %s ORDER BY IDFACCOMPRAS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  compras: sin filas nuevas")
        return last_id
    max_id, rows = last_id, []
    for r in legacy_rows:
        max_id = max(max_id, r[0])
        rows.append(_compra_row(r))
    n = upsert(pg, "purchase_orders", cols, rows)
    log(f"  compras: {n} filas nuevas (IDFACCOMPRAS {last_id} -> {max_id})")
    set_watermark(pg, "compras", last_id=max_id)
    return max_id


def sync_items_compras(pg, my):
    last_id, _ = get_watermark(pg, "item_compras")
    with my.cursor() as cur:
        cur.execute(
            # PPRECIOCOSTO es por bulto (hay PCANTIDAD bultos) y CANTIDAD son unidades: se guarda el precio por unidad
            "SELECT IDITEMCOMPRAS, IDFACCOMPRAS, IDPRODUCTO, CANTIDAD, PPRECIOCOSTO * COALESCE(PCANTIDAD / NULLIF(CANTIDAD, 0), 1), SUBTOTAL, "
            "GRAV10, GRAV5, EXENTAS, IMPUESTO FROM item_compras WHERE IDITEMCOMPRAS > %s "
            "ORDER BY IDITEMCOMPRAS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  item_compras: sin filas nuevas")
        return last_id
    compras_validas = legacy_id_set(my, "fac_compras", "IDFACCOMPRAS")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idfc, idprod, cant, pcosto, subt, g10, g5, ex, imp) in legacy_rows:
        max_id = max(max_id, iid)
        if idfc not in compras_validas:
            saltados += 1
            continue
        cod = txt_keep(idprod, 50)
        pid = uuid.uuid5(NS, f"prod:{cod}") if cod else PLACEHOLDER_PROD_ID
        tasa = iva_tasa(g10, g5, ex)
        if not tasa and g10 is None and imp in (5, 10):   # hasta may-2021 (y algunas despues) el legacy no guardaba el desglose, solo la tasa
            tasa = Decimal(imp)
        rows.append((uuid.uuid5(NS, f"item_comp:{iid}"), uuid.uuid5(NS, f"comp:{idfc}"), pid,
                     num3(cant), money(pcosto), tasa, money(subt)))
    n = upsert(pg, "purchase_order_items", ["id", "purchase_order_id", "product_id", "cantidad",
                                             "precio_unitario", "iva_tasa", "total"], rows)
    log(f"  item_compras: {n} filas nuevas (ID {last_id} -> {max_id}{', ' + str(saltados) + ' saltadas sin compra' if saltados else ''})")
    set_watermark(pg, "item_compras", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# ctas_a_cobrar -> sin columna de auditoría, se recalcula el agregado completo
# ----------------------------------------------------------------------------
def sync_cuentas(pg, my):
    """Regla 05-01 / 05-02: saldo_actual = SUM(MONTO - COBRO) sin filtrar CANCELADO,
    en cero para clientes ya cancelados."""
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCLIENTES, SUM(MONTO - COBRO) FROM ctas_a_cobrar "
            "WHERE MONTO - COBRO <> 0 GROUP BY IDCLIENTES"
        )
        legacy_rows = cur.fetchall()
    rows = []
    active_cids = []
    for (idcli, saldo_raw) in legacy_rows:
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            continue
        saldo = int(saldo_raw or 0)
        if not saldo:
            continue
        cid = uuid.uuid5(NS, f"cli:{idc}")
        active_cids.append(cid)
        rows.append((uuid.uuid5(NS, f"cta:{idc}"), cid, "PYG", 0, saldo, 30, True))
    n = upsert(pg, "customer_accounts", ["id", "customer_id", "moneda", "limite_credito",
                                          "saldo_actual", "dias_plazo", "activo"], rows,
               update_cols=["saldo_actual", "activo"])
    cleared = 0
    if not DRY_RUN:
        with pg.cursor() as cur:
            if active_cids:
                cur.execute(
                    "UPDATE customer_accounts ca SET saldo_actual = 0 "
                    "FROM customers c "
                    "WHERE ca.customer_id = c.id AND c.company_id = %s "
                    "AND ca.saldo_actual <> 0 "
                    "AND NOT (ca.customer_id = ANY(%s))",
                    (COMPANY_ID, active_cids),
                )
            else:
                cur.execute(
                    "UPDATE customer_accounts ca SET saldo_actual = 0 "
                    "FROM customers c "
                    "WHERE ca.customer_id = c.id AND c.company_id = %s "
                    "AND ca.saldo_actual <> 0",
                    (COMPANY_ID,),
                )
            cleared = cur.rowcount
        pg.commit()
    log(f"  cuentas por cobrar: {n} clientes con saldo ({cleared} cancelados puestos en 0)")


# ----------------------------------------------------------------------------
# Cuentas por cobrar/pagar A NIVEL DOCUMENTO (con vencimiento real)
#
# ctas_a_cobrar y ctas_a_pagar en el legacy tienen detalle documento a
# documento con fecha de vencimiento real (FECHA_VENCIMIENTO / FECHAVEN) —
# se recalculan saldos de documentos abiertos y cobros aplicados en cada corrida.
# ----------------------------------------------------------------------------
def _ar_row(iid, idcli, fechaven, numero, monto, cobro, fecha, clientes_validos, cobrador=None, vendedor=None):
    idc = txt_keep(idcli, 15)
    if not idc or idc not in clientes_validos:
        return None
    m = money(monto)
    cob = money(cobro)
    # Regla 05-02: saldo real MONTO - COBRO (sin anular por CANCELADO ni recortar negativos).
    saldo = m - cob
    estado = "pagado" if saldo == 0 else ("parcial" if cob > 0 else "pendiente")
    fv_dt = valid_venc_date(safe_dt(fechaven))
    return (
        uuid.uuid5(NS, f"ar:{iid}"), COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"),
        txt_keep(str(int(numero)) if numero else None, 50),
        safe_dt(fecha) or datetime.now(), fv_dt.date() if fv_dt else None,
        "PYG", m, saldo, "factura", estado, cobrador, vendedor,
    )


def sync_ctas_a_cobrar_docs(pg, my, full=FULL_RELOAD):
    last_id, _ = get_watermark(pg, "ctas_a_cobrar_docs")
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    cols = ["id", "company_id", "customer_id", "numero_documento",
            "fecha_emision", "fecha_vencimiento", "moneda",
            "monto_original", "saldo_pendiente", "tipo", "estado", "cobrador_id", "vendedor_id"]
    persona = persona_resolver(pg, my)  # IDCODICUENT es el cobrador e IDFUNCIONARIOS el vendedor (05-18)

    if full:
        sql = (
            "SELECT IDCTA_A_COBRAR, IDCLIENTES, FECHA_VENCIMIENTO, NUMERO, MONTO, COBRO, "
            "CANCELADO, FECHA, IDCODICUENT, IDFUNCIONARIOS FROM ctas_a_cobrar WHERE IDCTA_A_COBRAR > %s "
            "ORDER BY IDCTA_A_COBRAR LIMIT %s"
        )
        max_id, total, saltados = 0, 0, 0
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0, batch_size=2000, sleep_s=0.05):
            rows = []
            for (iid, idcli, fechaven, numero, monto, cobro, _canc, fecha, cobr, vend) in batch:
                max_id = max(max_id, iid)
                row = _ar_row(iid, idcli, fechaven, numero, monto, cobro, fecha, clientes_validos, persona(cobr), persona(vend))
                if row is None:
                    saltados += 1
                else:
                    rows.append(row)
            total += upsert(pg, "accounts_receivable", cols, rows)
        log(f"  ctas_a_cobrar (FULL): {total} filas (max ID={max_id}"
            f"{', ' + str(saltados) + ' saltadas sin cliente' if saltados else ''})")
        if max_id:
            set_watermark(pg, "ctas_a_cobrar_docs", last_id=max_id)
        return max_id

    merged = {}
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCTA_A_COBRAR, IDCLIENTES, FECHA_VENCIMIENTO, NUMERO, MONTO, COBRO, "
            "CANCELADO, FECHA, IDCODICUENT, IDFUNCIONARIOS FROM ctas_a_cobrar WHERE IDCTA_A_COBRAR > %s ORDER BY IDCTA_A_COBRAR",
            (last_id,))
        for r in cur.fetchall():
            merged[r[0]] = r
        cur.execute(
            "SELECT IDCTA_A_COBRAR, IDCLIENTES, FECHA_VENCIMIENTO, NUMERO, MONTO, COBRO, "
            "CANCELADO, FECHA, IDCODICUENT, IDFUNCIONARIOS FROM ctas_a_cobrar WHERE MONTO - COBRO <> 0"
        )
        open_rows = cur.fetchall()
        for r in open_rows:
            merged[r[0]] = r

    open_uuids = {uuid.uuid5(NS, f"ar:{r[0]}") for r in open_rows}
    max_id, rows, saltados = last_id, [], 0
    for r in merged.values():
        (iid, idcli, fechaven, numero, monto, cobro, _canc, fecha, cobr, vend) = r
        max_id = max(max_id, iid)
        row = _ar_row(iid, idcli, fechaven, numero, monto, cobro, fecha, clientes_validos, persona(cobr), persona(vend))
        if row is None:
            saltados += 1
        else:
            rows.append(row)

    n = upsert(pg, "accounts_receivable", cols, rows)

    reconciled = 0
    if not DRY_RUN:
        with pg.cursor() as cur:
            if open_uuids:
                cur.execute(
                    "UPDATE accounts_receivable SET saldo_pendiente = 0, estado = 'pagado' "
                    "WHERE company_id = %s AND sale_id IS NULL AND saldo_pendiente <> 0 "
                    "AND NOT (id = ANY(%s))",
                    (COMPANY_ID, list(open_uuids)),
                )
            else:
                cur.execute(
                    "UPDATE accounts_receivable SET saldo_pendiente = 0, estado = 'pagado' "
                    "WHERE company_id = %s AND sale_id IS NULL AND saldo_pendiente <> 0",
                    (COMPANY_ID,),
                )
            reconciled = cur.rowcount
        pg.commit()

    log(f"  ctas_a_cobrar (detalle): {n} upserts, {reconciled} canceladas conciliadas (ID {last_id} -> {max_id}"
        f"{', ' + str(saltados) + ' saltadas sin cliente' if saltados else ''})")
    set_watermark(pg, "ctas_a_cobrar_docs", last_id=max_id)
    return max_id


def _ap_row(iid, idprov, _idfc, numfac, fecha, fechaven, monto, pagos, idunique,
            sup_code_map, idunique_to_fc, po_pg_ids):
    cod = txt_keep(idprov, 20)
    # ctas_a_pagar.IDPROVEEDOR enlaza contra proveedor.CODIGO (337/337 abiertas).
    sup_id = sup_code_map.get(cod, PLACEHOLDER_SUP_ID) if cod else PLACEHOLDER_SUP_ID
    m = money(monto)
    pag = money(pagos)
    # Regla 07-12: conservar saldo negativo (notas de credito / creditos a favor).
    saldo = m - pag
    estado = "pagada" if saldo == 0 else ("parcial" if pag > 0 and saldo > 0 else "pendiente")
    fc_info = idunique_to_fc.get(int(idunique)) if (idunique and int(idunique) > 0) else None
    po_id = None
    timb_txt = None
    iva = None
    fecha_emision_dt = safe_dt(fecha) or datetime.now()
    if fc_info:
        cand_po = uuid.uuid5(NS, f"comp:{fc_info[0]}")
        if po_pg_ids is None or cand_po in po_pg_ids:
            po_id = cand_po
        fd = safe_dt(fc_info[1])
        if fd:
            fecha_emision_dt = fd
        if len(fc_info) > 2:
            timb_txt = txt_keep(fc_info[2], 20)
        if len(fc_info) > 4 and m > 0:
            iva = desglose_iva_incluido(0, fc_info[3], fc_info[4])
    fecha_emision = fecha_emision_dt.date()
    fv_dt = valid_venc_date(safe_dt(fechaven))
    fecha_vencimiento = fv_dt.date() if fv_dt else fecha_emision
    return (
        uuid.uuid5(NS, f"ap:{iid}"), COMPANY_ID, sup_id,
        txt_keep(numfac, 50) or f"SD-{iid}",
        timb_txt, fecha_emision, fecha_vencimiento,
        m, saldo, "PYG", po_id, estado,
        iva["iva_10"] if iva else None, iva["iva_5"] if iva else None,
    )


def _load_fac_compras_by_idunique(my, full=False):
    idunique_to_fc = {}
    if full:
        sql = (
            "SELECT IDFACCOMPRAS, IDUNIQUE, FECHADOC, TIMBRADO, GRAB5IC, GRAB10IC FROM fac_compras "
            "WHERE IDFACCOMPRAS > %s ORDER BY IDFACCOMPRAS LIMIT %s"
        )
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0, batch_size=2000, sleep_s=0.05):
            for (idfc, idu, fechadoc, timbrado, g5, g10) in batch:
                if idu and int(idu) > 0 and int(idu) not in idunique_to_fc:
                    idunique_to_fc[int(idu)] = (idfc, fechadoc, timbrado, g5, g10)
    else:
        with my.cursor() as cur:
            cur.execute(
                "SELECT IDFACCOMPRAS, IDUNIQUE, FECHADOC, TIMBRADO, GRAB5IC, GRAB10IC FROM fac_compras "
                "WHERE FECHA >= CURDATE() - INTERVAL 180 DAY AND IDUNIQUE > 0 "
                "ORDER BY IDFACCOMPRAS"
            )
            for (idfc, idu, fechadoc, timbrado, g5, g10) in cur.fetchall():
                if idu and int(idu) > 0 and int(idu) not in idunique_to_fc:
                    idunique_to_fc[int(idu)] = (idfc, fechadoc, timbrado, g5, g10)
    return idunique_to_fc


def sync_ctas_a_pagar_docs(pg, my, sup_code_map, full=FULL_RELOAD):
    last_id, _ = get_watermark(pg, "ctas_a_pagar_docs")
    idunique_to_fc = _load_fac_compras_by_idunique(my, full=full)
    po_pg_ids = pg_id_set(pg, "purchase_orders")
    cols = ["id", "company_id", "supplier_id", "numero_factura", "timbrado",
            "fecha_emision", "fecha_vencimiento", "total",
            "saldo_pendiente", "moneda", "purchase_order_id", "estado", "iva_10", "iva_5"]

    if full:
        sql = (
            "SELECT IDCTAS_A_PAGAR, IDPROVEEDOR, ID_FACCOMPRA, NUMFAC, FECHA, FECHAVEN, "
            "MONTO, PAGOS, CANCELADO, IDUNIQUE FROM ctas_a_pagar "
            "WHERE IDCTAS_A_PAGAR > %s ORDER BY IDCTAS_A_PAGAR LIMIT %s"
        )
        max_id, total = 0, 0
        for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0, batch_size=2000, sleep_s=0.05):
            rows = []
            for (iid, idprov, idfc, numfac, fecha, fechaven, monto, pagos, _canc, idunique) in batch:
                max_id = max(max_id, iid)
                rows.append(_ap_row(iid, idprov, idfc, numfac, fecha, fechaven, monto, pagos,
                                    idunique, sup_code_map, idunique_to_fc, po_pg_ids))
            total += upsert(pg, "supplier_invoices", cols, rows)
        log(f"  ctas_a_pagar (FULL): {total} filas (max ID={max_id}, {len(idunique_to_fc)} IDUNIQUE mapeados)")
        if max_id:
            set_watermark(pg, "ctas_a_pagar_docs", last_id=max_id)
        return max_id

    merged = {}
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCTAS_A_PAGAR, IDPROVEEDOR, ID_FACCOMPRA, NUMFAC, FECHA, FECHAVEN, "
            "MONTO, PAGOS, CANCELADO, IDUNIQUE FROM ctas_a_pagar "
            "WHERE IDCTAS_A_PAGAR > %s ORDER BY IDCTAS_A_PAGAR", (last_id,))
        for r in cur.fetchall():
            merged[r[0]] = r
        cur.execute(
            "SELECT IDCTAS_A_PAGAR, IDPROVEEDOR, ID_FACCOMPRA, NUMFAC, FECHA, FECHAVEN, "
            "MONTO, PAGOS, CANCELADO, IDUNIQUE FROM ctas_a_pagar WHERE MONTO - PAGOS <> 0"
        )
        open_rows = cur.fetchall()
        for r in open_rows:
            merged[r[0]] = r

    open_uuids = {uuid.uuid5(NS, f"ap:{r[0]}") for r in open_rows}
    max_id, rows = last_id, []
    for (iid, idprov, idfc, numfac, fecha, fechaven, monto, pagos, _canc, idunique) in merged.values():
        max_id = max(max_id, iid)
        rows.append(_ap_row(iid, idprov, idfc, numfac, fecha, fechaven, monto, pagos,
                            idunique, sup_code_map, idunique_to_fc, po_pg_ids))
    n = upsert(pg, "supplier_invoices", cols, rows)

    reconciled = 0
    if not DRY_RUN:
        with pg.cursor() as cur:
            if open_uuids:
                cur.execute(
                    "UPDATE supplier_invoices SET saldo_pendiente = 0, estado = 'pagada' "
                    "WHERE company_id = %s AND saldo_pendiente <> 0 AND substring(id::text, 15, 1) = '5' "
                    "AND NOT (id = ANY(%s))",
                    (COMPANY_ID, list(open_uuids)),
                )
            else:
                cur.execute(
                    "UPDATE supplier_invoices SET saldo_pendiente = 0, estado = 'pagada' "
                    "WHERE company_id = %s AND saldo_pendiente <> 0 AND substring(id::text, 15, 1) = '5'",
                    (COMPANY_ID,),
                )
            reconciled = cur.rowcount
        pg.commit()

    log(f"  ctas_a_pagar (detalle): {n} upserts, {reconciled} canceladas conciliadas (ID {last_id} -> {max_id})")
    set_watermark(pg, "ctas_a_pagar_docs", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# Historial de pagos/cobros reales (recibo por recibo)
#
# cobros y pagos son el detalle transaccion a transaccion (con numero de
# recibo/comprobante) de lo efectivamente cobrado/pagado contra cada
# documento de ctas_a_cobrar/ctas_a_pagar. El saldo agregado ya es correcto
# desde el MONTO-COBRO/MONTO-PAGOS de esas tablas (sync_ctas_a_*_docs) —
# esto agrega el detalle de auditoria (quien pago que, cuando, con que
# comprobante), que antes no existia en Intelimarket para nada.
# ----------------------------------------------------------------------------
def sync_cobros(pg, my):
    last_id, _ = get_watermark(pg, "cobros")
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCOBROS, IDCTAACOBRAR, MONTO, FECHA, RECIBO FROM cobros "
            "WHERE IDCOBROS > %s ORDER BY IDCOBROS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  cobros: sin filas nuevas")
        return last_id
    # Contra Postgres, no contra el legacy: algunas filas de ctas_a_cobrar se
    # saltean al migrar (cliente huerfano) y esos cobros quedarian con un
    # receivable_id que no existe -> FK violation.
    ar_pg_ids = pg_id_set(pg, "accounts_receivable")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idcta, monto, fecha, recibo) in legacy_rows:
        max_id = max(max_id, iid)
        ar_id = uuid.uuid5(NS, f"ar:{idcta}") if idcta else None
        if not ar_id or ar_id not in ar_pg_ids:
            saltados += 1
            continue
        rows.append((uuid.uuid5(NS, f"cobro:{iid}"), ar_id, "efectivo",
                     money(monto), "PYG", (safe_dt(fecha) or datetime.now()).date(),
                     txt_keep(recibo, 100)))
    n = upsert(pg, "accounts_receivable_payments", ["id", "receivable_id", "payment_method",
                                                      "monto", "moneda", "fecha_pago", "referencia"], rows)
    log(f"  cobros: {n} filas nuevas (ID {last_id} -> {max_id}"
        f"{', ' + str(saltados) + ' saltadas sin cuenta' if saltados else ''})")
    set_watermark(pg, "cobros", last_id=max_id)
    return max_id


def sync_pagos(pg, my):
    last_id, _ = get_watermark(pg, "pagos")
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDPAGOS, IDCTAPAGAR, MONTO, FECHA, COMPROBANTE FROM pagos "
            "WHERE IDPAGOS > %s ORDER BY IDPAGOS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  pagos: sin filas nuevas")
        return last_id
    ap_pg_ids = pg_id_set(pg, "supplier_invoices")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idcta, monto, fecha, comprobante) in legacy_rows:
        max_id = max(max_id, iid)
        ap_id = uuid.uuid5(NS, f"ap:{idcta}") if idcta else None
        if not ap_id or ap_id not in ap_pg_ids:
            saltados += 1
            continue
        rows.append((uuid.uuid5(NS, f"pago:{iid}"), ap_id, "efectivo",
                     money(monto), "PYG", (safe_dt(fecha) or datetime.now()).date(),
                     txt_keep(comprobante, 100), "confirmado"))
    n = upsert(pg, "supplier_invoice_payments", ["id", "invoice_id", "payment_method",
                                                   "monto", "moneda", "fecha_pago", "referencia", "estado"], rows)
    log(f"  pagos: {n} filas nuevas (ID {last_id} -> {max_id}"
        f"{', ' + str(saltados) + ' saltadas sin cuenta' if saltados else ''})")
    set_watermark(pg, "pagos", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# Liquidacion de caja por cobrador/ruta (NO es un cierre de POS)
#
# "cajas" en el legacy es una liquidacion diaria por cobrador/vendedor de
# ruta (907 cobradores distintos en la historia), no una caja registradora
# fisica con un usuario logueado. No entra en el modelo actual de
# cash_registers/cash_sessions de Intelimarket (pensado para POS, user_id
# obligatorio contra la tabla users real, que solo tiene el admin) — por
# eso tabla propia en vez de forzar el modelo existente. cajaautoriza trae
# el desglose del cierre (efectivo, anticipo, descuentos, etc.) por IDCAJA;
# si hay mas de una autorizacion para el mismo IDCAJA se toma la ultima.
# ----------------------------------------------------------------------------
def cajas_a_releer(last_id: int, abiertas: set, recientes: int = 1500, alcance: int = 20000) -> list[int]:
    """Cajas ya copiadas que hay que volver a leer: las del ultimo mes y las que aca siguen abiertas (04-18)."""
    return [i for i in range(max(1, last_id - alcance), last_id + 1)
            if i > last_id - recientes or uuid.uuid5(NS, f"caja:{i}") in abiertas]


def sync_cajas(pg, my):
    last_id, _ = get_watermark(pg, "cajas")
    with pg.cursor() as cur:
        cur.execute("SELECT id FROM route_cash_settlements WHERE NOT COALESCE(cerrado, FALSE)")
        abiertas = {r[0] for r in cur.fetchall()}
    columnas = ("SELECT IDCAJA, IDFUNCIONARIO, IDCOBRADOR, FECHA, CIERE, FECCIERE, "
                "ARENDIR, OBSERVACION, SNRO, USRCIERRE FROM cajas ")
    with my.cursor() as cur:
        cur.execute(columnas + "WHERE IDCAJA > %s ORDER BY IDCAJA", (last_id,))
        legacy_rows = list(cur.fetchall())
        nuevas = len(legacy_rows)
        releer = cajas_a_releer(last_id, abiertas)
        for k in range(0, len(releer), 1000):
            cur.execute(columnas + "WHERE IDCAJA IN %s ORDER BY IDCAJA", (tuple(releer[k:k + 1000]),))
            legacy_rows += cur.fetchall()
    if not legacy_rows:
        log("  cajas: sin filas nuevas")
        return last_id

    autoriza_by_caja = {}
    ids = sorted({r[0] for r in legacy_rows})
    with my.cursor() as cur:
        for k in range(0, len(ids), 1000):
            cur.execute(
                "SELECT ID, TOTAL, ANTICIPO, DESCUENTOS, OTROEGRESO, OTROINGRESO, "
                "PAGARES, EFECTIVO, USUARIO, IDCAJA FROM cajaautoriza WHERE IDCAJA IN %s ORDER BY ID", (tuple(ids[k:k + 1000]),))
            for (aid, total, anticipo, descuentos, otroegreso, otroingreso,
                 pagares, efectivo, usuario, idcaja) in cur.fetchall():
                autoriza_by_caja[idcaja] = (total, anticipo, descuentos, otroegreso,
                                             otroingreso, pagares, efectivo, usuario)

    max_id, rows = last_id, []
    for (idcaja, idfunc, idcobr, fecha, ciere, feccierre, arendir, obs, snro, usrcierre) in legacy_rows:
        max_id = max(max_id, idcaja)
        a = autoriza_by_caja.get(idcaja)
        total, anticipo, descuentos, otroegreso, otroingreso, pagares, efectivo, usr_autoriza = (
            a if a else (0, 0, 0, 0, 0, 0, 0, None))
        fc = safe_dt(feccierre)
        rows.append((
            uuid.uuid5(NS, f"caja:{idcaja}"), COMPANY_ID, txt_keep(snro, 20),
            txt_keep(idcobr, 20) or "SD", txt_keep(idfunc, 20),
            (safe_dt(fecha) or datetime.now()).date(), fc.date() if fc else None,
            bool(ciere), money(arendir), money(total), money(efectivo),
            money(anticipo), money(descuentos), money(otroegreso), money(otroingreso),
            money(pagares), txt(obs), txt_keep(usrcierre, 50) or txt_keep(usr_autoriza, 50),
        ))
    n = upsert(pg, "route_cash_settlements", [
        "id", "company_id", "codigo_legacy", "cobrador_codigo", "funcionario_codigo",
        "fecha", "fecha_cierre", "cerrado", "a_rendir", "total", "efectivo",
        "anticipo", "descuentos", "otro_egreso", "otro_ingreso", "pagares",
        "observaciones", "usuario_cierre",
    ], rows)
    log(f"  cajas: {nuevas} nuevas (ID {last_id} -> {max_id}), {n - nuevas} releidas")
    set_watermark(pg, "cajas", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# Rutas de venta/reparto (rutas + zparruta + iten_rutas)
#
# rutas = definicion de ruta (zona, dias de la semana que corre). zparruta
# = que cliente pertenece a que ruta (CODICLIE + RUTA, donde RUTA se junta
# contra rutas.ID — NO el autoincrement IDRUTA). iten_rutas da el orden de
# visita planificado por ruta+cliente. sales_routes.user_id se relajo a
# NULL-able (ver migracion de schema) porque IDFUNCIONARIO no es un
# usuario real de la app — se guarda como texto en funcionario_codigo.
# ----------------------------------------------------------------------------
DIAS_BITMASK = [(1, 1), (2, 2), (4, 3), (8, 4), (16, 5), (32, 6), (64, 7)]


def decode_dias_semana(dias):
    if not dias:
        return []
    dias = int(dias)
    return [iso for bit, iso in DIAS_BITMASK if dias & bit]


RAMA_POR_CARGO = {
    "Vendedor - Malta": "mix", "Vendedor - TREBOL L. RAATZ y otros": "mix", "VENDEDORES SANTA ROSA": "mix",
    "Vendedor - PARESA": "paresa",
}


def sync_vendedores(pg, my):
    """Vendedores nuevos y depósito del que venden (01-19, 01-27). La carga inicial fue única: el 5018 entró después,
    vendía todos los días y no existía acá. Solo agrega y completa vacíos: no pisa lo cargado en InteliMarket ni crea usuarios."""
    with my.cursor() as cur:
        cur.execute("SELECT f.IDFUNCIONARIO, f.NOMBRE, f.APELLIDO, f.CI_NUMERO, f.DEPOSITO, c.CARGO FROM funcionarios f "
                    "JOIN cargo_funcionarios c ON c.IDCARGO = f.IDCARGO WHERE f.ACTIVO = 1")
        filas = [r for r in cur.fetchall() if r[5] in RAMA_POR_CARGO and txt_keep(r[0], 10)]
    if DRY_RUN:
        return log(f"  vendedores: {len(filas)} en el legacy")
    nuevos = depositos = 0
    with pg.cursor() as cur:
        for cod, nombre, apellido, ci, dep, cargo in filas:
            cod = txt_keep(cod, 10)
            cur.execute(
                "INSERT INTO sales_reps (id, company_id, funcionario_codigo, nombre, cedula, rama, rol, activo) "
                "VALUES (%s, %s, %s, %s, %s, %s, 'vendedor', true) ON CONFLICT DO NOTHING",
                (uuid.uuid5(NS, f"salesrep:{cod}"), COMPANY_ID, cod, f"{txt(nombre) or ''} {txt(apellido) or ''}".strip(),
                 txt_keep(ci, 20), RAMA_POR_CARGO[cargo]))
            nuevos += cur.rowcount
            if dep and int(dep) > 0:
                cur.execute(
                    "UPDATE sales_reps SET warehouse_id = w.id FROM warehouses w WHERE w.id = %s "
                    "AND sales_reps.company_id = %s AND funcionario_codigo = %s AND warehouse_id IS NULL",
                    (wh_uuid(int(dep)), COMPANY_ID, cod))
                depositos += cur.rowcount
    pg.commit()
    log(f"  vendedores: {len(filas)} en el legacy, {nuevos} nuevos, {depositos} depósitos completados")


def sync_rutas(pg, my):
    with my.cursor() as cur:
        cur.execute("SELECT ID, IDFUNCIONARIO, DIAS, DESCRIPCION, ZONA, IDDIVISION FROM rutas WHERE ID > 0")
        legacy_rows = cur.fetchall()
        cur.execute("SELECT ID, DESCRIPTION FROM division")
        divisiones = [(COMPANY_ID, d, (txt(n) or f"División {d}")[:100]) for d, n in cur.fetchall()]
    if not DRY_RUN:
        with pg.cursor() as cur:
            cur.executemany("INSERT INTO sales_divisions (company_id, codigo, nombre) VALUES (%s, %s, %s) "
                            "ON CONFLICT (company_id, codigo) DO UPDATE SET nombre = excluded.nombre", divisiones)
    rows = []
    for (rid, idfunc, dias, descr, zona, div) in legacy_rows:
        rows.append((
            uuid.uuid5(NS, f"ruta:{rid}"), COMPANY_ID, (txt(descr) or f"Ruta {rid}")[:100],
            str(rid)[:20], txt_keep(idfunc, 20), json.dumps(decode_dias_semana(dias)),
            txt_keep(zona, 100), "activo", int(div or 0) or None,
        ))
    n = upsert(pg, "sales_routes", ["id", "company_id", "nombre", "codigo_legacy",
                                     "funcionario_codigo", "dias_semana", "zona", "estado", "division_id"], rows)
    # La ruta cambia de vendedor en el legacy (5014 -> 5018): la app la busca por usuario y se la mostraba al anterior.
    if not DRY_RUN:
        with pg.cursor() as cur:
            cur.execute(
                "UPDATE sales_routes sr SET user_id = v.user_id FROM (SELECT s.id, r.user_id FROM sales_routes s "
                "LEFT JOIN sales_reps r ON r.company_id = s.company_id AND r.funcionario_codigo = s.funcionario_codigo "
                "WHERE s.company_id = %s AND s.codigo_legacy IS NOT NULL) v "
                "WHERE v.id = sr.id AND sr.user_id IS DISTINCT FROM v.user_id", (COMPANY_ID,))
            if cur.rowcount:
                log(f"  rutas que cambiaron de vendedor: {cur.rowcount}")
        pg.commit()
    log(f"  rutas: {n} filas (resync completo, {len(legacy_rows)} en el legacy)")
    return {r[0] for r in legacy_rows}  # set de ID de ruta legacy validos


def sync_zparruta(pg, my, rutas_validas):
    """Regla 01-19: los clientes de cada ruta provienen de iten_rutas (con orden),
    NO de zparruta (que solo usa Paresa.exe). Elimina pares obsoletos sin visitas."""
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    with my.cursor() as cur:
        cur.execute("SELECT IDRUTA, IDCLIENTE, ORDEN FROM iten_rutas WHERE IDRUTA > 0 ORDER BY IDRUTA, ORDEN, ID")
        legacy_rows = cur.fetchall()

    pairs = {}
    saltados = 0
    for (idruta, idcli, orden) in legacy_rows:
        cli = txt_keep(idcli, 15)
        if not cli or cli not in clientes_validos or idruta not in rutas_validas:
            saltados += 1
            continue
        key = (idruta, cli)
        if key not in pairs:
            pairs[key] = orden or 0

    # Regla de negocio Gonzalito: ruta 437 (2017-SAN BLAS Sabado) hereda clientes de ruta 436 (Miercoles)
    if 437 in rutas_validas and 436 in rutas_validas:
        cli_437 = {cli for (r, cli) in pairs if r == 437}
        for (r, cli), orden in list(pairs.items()):
            if r == 436 and cli not in cli_437:
                pairs[(437, cli)] = orden

    rows = [
        (uuid.uuid5(NS, f"rutacli:{ruta}:{cli}"), uuid.uuid5(NS, f"ruta:{ruta}"),
         uuid.uuid5(NS, f"cli:{cli}"), orden)
        for (ruta, cli), orden in pairs.items()
    ]
    n = upsert(pg, "route_customers", ["id", "route_id", "customer_id", "orden_visita"], rows)

    deleted = 0
    if not DRY_RUN and rows:
        active_ids = [r[0] for r in rows]
        with pg.cursor() as cur:
            cur.execute(
                "DELETE FROM route_customers rc "
                "USING sales_routes sr "
                "WHERE rc.route_id = sr.id AND sr.company_id = %s AND sr.codigo_legacy IS NOT NULL "
                "AND NOT (rc.id = ANY(%s)) "
                "AND NOT EXISTS (SELECT 1 FROM route_visits rv WHERE rv.route_customer_id = rc.id)",
                (COMPANY_ID, active_ids),
            )
            deleted = cur.rowcount
        pg.commit()

    log(f"  iten_rutas (clientes x ruta): {n} filas en {len({r for r, _ in pairs})} rutas"
        f"{', ' + str(deleted) + ' obsoletas eliminadas' if deleted else ''}"
        f"{', ' + str(saltados) + ' saltadas sin ruta/cliente valido' if saltados else ''}")


# ----------------------------------------------------------------------------
# Viajes de camion (rescamion) — historial de reparto, SIN enlace a clientes
# especificos (el legacy no lo registra a ese nivel, no se inventa).
# ----------------------------------------------------------------------------
def sync_rescamion(pg, my):
    last_id, _ = get_watermark(pg, "rescamion")
    with my.cursor() as cur:
        cur.execute(
            "SELECT Id_RESCAMION, IDCAMION, IDCHOFER, IDADJUDANTE, KILOMSALIDA, "
            "KILOMLLEGADA, FECHA FROM rescamion WHERE Id_RESCAMION > %s ORDER BY Id_RESCAMION",
            (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  rescamion: sin filas nuevas")
        return last_id

    camiones = {}
    with my.cursor() as cur:
        cur.execute("SELECT IDCAMIONES, MARCA, MODELO, CHAPA FROM camiones")
        for (cid, marca, modelo, chapa) in cur.fetchall():
            camiones[cid] = txt_keep(chapa, 20) or f"{txt(marca) or ''} {txt(modelo) or ''}".strip() or None
    choferes = {}
    with my.cursor() as cur:
        cur.execute("SELECT IDFUNCIONARIO, NOMBRE, APELLIDO FROM funcionarios")
        for (idf, nom, ape) in cur.fetchall():
            nombre = " ".join(p for p in (txt(nom), txt(ape)) if p)
            if nombre:
                choferes[txt_keep(idf, 10)] = nombre

    max_id, rows = last_id, []
    for (iid, idcamion, idchofer, idadjud, kmsal, kmlleg, fecha) in legacy_rows:
        max_id = max(max_id, iid)
        placa = camiones.get(idcamion)
        chofer_nombre = choferes.get(txt_keep(idchofer, 10))
        ayudante_nombre = choferes.get(txt_keep(idadjud, 10))
        km_txt = f"Km {kmsal}-{kmlleg}" if kmsal or kmlleg else None
        descr = " | ".join(p for p in (
            f"Ayudante: {ayudante_nombre}" if ayudante_nombre else None, km_txt,
        ) if p)
        fc = safe_dt(fecha) or datetime.now()
        rows.append((
            uuid.uuid5(NS, f"viaje:{iid}"), COMPANY_ID,
            f"Viaje {placa or idcamion or ''} {fc.date().isoformat()}"[:200],
            (txt(descr) or None), chofer_nombre, placa, fc, "completado" if kmlleg else "programado",
        ))
    n = upsert(pg, "routes", ["id", "company_id", "nombre", "descripcion", "driver_name",
                               "vehicle_plate", "fecha", "estado"], rows)
    log(f"  rescamion (viajes de camion): {n} filas nuevas (ID {last_id} -> {max_id})")
    set_watermark(pg, "rescamion", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# Contabilidad real (plan de cuentas + libro diario de partida doble)
#
# Confirmado con datos reales: plan_de_cuentas es un plan de cuentas de
# verdad (Activo/Pasivo/Patrimonio/Ingreso/Egreso con rubros/subrubros), y
# assiento/assiento1/assientohist son asientos contables reales (campo DH
# = Debe/Haber) generados automaticamente por cada venta/compra, con Debe
# = Haber. Vivo desde 2007 hasta hoy. SOLO se migran los datos crudos por
# ahora (sin pantallas/reportes todavia — eso es una decision aparte,
# dado el volumen ~3.26M lineas y que es un modulo nuevo, no una pantalla
# existente esperando datos).
#
# El libro del legacy es assiento (vivo) + assientohist (años archivados), sin IDASIENTO en comun.
# assiento1 es un respaldo manual de abril-2026 que ningun programa lee: NO se copia (pisaba lineas
# corregidas despues). El mayor, el diario y los resultados del legacy usan FECHADOC, no FECHA.
# ----------------------------------------------------------------------------
def sync_plan_de_cuentas(pg, my):
    with my.cursor() as cur:
        cur.execute(
            "SELECT CODICUENT, CATEGORIA, TIPO, SECTOR, RUBROS, SUBRUBROS, INACTIVO, REFERENCIA "
            "FROM plan_de_cuentas"
        )
        legacy_rows = cur.fetchall()
    rows = []
    for (cod, categoria, tipo, sector, rubros, subrubros, inactivo, nombre) in legacy_rows:
        rows.append((
            uuid.uuid5(NS, f"cuenta:{cod}"), COMPANY_ID, str(cod),
            txt(categoria), txt(tipo), txt(sector), txt(rubros), txt(subrubros),
            not bool(inactivo), txt(nombre),
        ))
    n = upsert(pg, "general_ledger_accounts", ["id", "company_id", "codigo_legacy",
                                                 "categoria", "tipo", "sector", "rubro",
                                                 "subrubro", "activo", "nombre"], rows)
    # Los informes contables leen account_plans: su nombre salia del texto de un asiento cualquiera.
    if DRY_RUN:
        return {str(cod) for (cod, *_r) in legacy_rows}
    with pg.cursor() as cur:
        cur.execute("""UPDATE account_plans p SET nombre = left(g.nombre, 200) FROM general_ledger_accounts g
                       WHERE g.company_id = p.company_id AND g.codigo_legacy = p.codigo AND g.company_id = %s
                         AND g.nombre <> '' AND p.nombre IS DISTINCT FROM left(g.nombre, 200)""", (COMPANY_ID,))
    pg.commit()
    log(f"  plan_de_cuentas: {n} filas (resync completo)")
    return {str(cod) for (cod, *_r) in legacy_rows}


CONTAB_IDS_HORA = 6000  # IDASIENTO hacia atras en cada corrida horaria (~5 dias)
CONTAB_MARGEN_IDS = 20000  # IDASIENTO hacia atras (~1 mes): alcanza lo que el legacy re-fecho antes de la ventana


def contab_desde() -> date:
    """Inicio de la ventana contable: CONTAB_DESDE o el dia 1 de hace ~2 meses. Los domingos, el libro vivo
    completo: el legacy tambien corrige asientos de años anteriores."""
    if os.getenv("CONTAB_DESDE"):
        return date.fromisoformat(os.environ["CONTAB_DESDE"])
    hoy = datetime.now(ZoneInfo("America/Asuncion"))
    if hoy.weekday() == 6 and hoy.hour == 5:
        return date(1900, 1, 1)
    return (hoy.date() - timedelta(days=75)).replace(day=1)


ASIENTO_SELECT = "SELECT IDASIENTO, IDCODICUENT, ID_CAJAS, NUMERDOC, FECHADOC, CONCEPTO, MONTO, FECHA, DH, GROUPO "
ASIENTO_COLS = ["id", "company_id", "account_id", "numero_documento", "fecha", "fecha_doc", "concepto", "monto",
                "tipo", "origen_legacy", "grupo_comprobante", "legacy_caja_id", "legacy_id"]


def _cuentas_por_codigo(pg):
    with pg.cursor() as cur:
        cur.execute("SELECT codigo_legacy, id FROM general_ledger_accounts WHERE company_id = %s", (COMPANY_ID,))
        return {str(k).strip(): v for (k, v) in cur.fetchall() if k is not None}


def _fila_asiento(r, acc_map, origen=None):
    """Linea del legacy -> general_ledger_entries. None si no tiene fecha."""
    (ida, idcta, idcaja, ndoc, fdoc, conc, monto, fecha, dh, grupo) = r
    fe = safe_dt(fecha)
    if not fe:
        return None
    fd, lid = safe_dt(fdoc), int(ida)
    return (uuid.uuid5(NS, f"asiento:{lid}"), COMPANY_ID, acc_map.get(str(idcta).strip()),
            txt_keep(ndoc, 20), fe.date(), fd.date() if fd else fe.date(),
            txt_keep(conc, 255), money(monto), "debe" if not dh else "haber",
            origen or f"legacy:{lid}", int(grupo) if grupo is not None else None,
            int(idcaja) if idcaja is not None else None, lid)


def sync_asientos(pg, my):
    """Años archivados. El libro vivo (assiento) lo escribe solo sync_contabilidad_ventana."""
    last_id, _ = get_watermark(pg, "assientohist")
    acc_map, n = None, 0
    sql = ASIENTO_SELECT + "FROM assientohist WHERE IDASIENTO > %s ORDER BY IDASIENTO LIMIT %s"
    for lote in _fetch_chunked_by_pk(my, sql, 0, start_pk=last_id):
        acc_map = acc_map if acc_map is not None else _cuentas_por_codigo(pg)
        filas = [f for f in (_fila_asiento(r, acc_map, "assientohist") for r in lote) if f]
        n += upsert(pg, "general_ledger_entries", ASIENTO_COLS, filas)
        set_watermark(pg, "assientohist", last_id=int(lote[-1][0]))
    log(f"  assientohist: {n} filas nuevas")


# ----------------------------------------------------------------------------
# Detalle de movimientos de efectivo por caja (efectivo)
#
# route_cash_settlements.efectivo ya tiene el TOTAL correcto (via
# cajaautoriza). Esto es el detalle linea por linea detras de ese total —
# pedido explicito del usuario junto con vpedidos.
# ----------------------------------------------------------------------------
def sync_efectivo(pg, my):
    last_id, _ = get_watermark(pg, "efectivo")
    with my.cursor() as cur:
        cur.execute(
            "SELECT ID, IDCAJA, FECHA, MONTO, OBS, RECIBO, MONEDA FROM efectivo "
            "WHERE ID > %s ORDER BY ID", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  efectivo: sin filas nuevas")
        return last_id
    cajas_pg_ids = pg_id_set(pg, "route_cash_settlements")
    max_id, rows, saltados = last_id, [], 0
    for (iid, idcaja, fecha, monto, obs, recibo, moneda) in legacy_rows:
        max_id = max(max_id, iid)
        caja_id = uuid.uuid5(NS, f"caja:{idcaja}") if idcaja else None
        if not caja_id or caja_id not in cajas_pg_ids:
            saltados += 1
            continue
        fc = safe_dt(fecha)
        if not fc:
            continue
        rows.append((
            uuid.uuid5(NS, f"efectivo:{iid}"), caja_id, fc.date(), money(monto),
            txt_keep(obs, 200), txt_keep(recibo, 20), txt_keep(moneda, 20),
        ))
    n = upsert(pg, "route_cash_settlement_movements", ["id", "settlement_id", "fecha",
                                                          "monto", "observaciones", "recibo", "moneda"], rows)
    log(f"  efectivo: {n} filas nuevas (ID {last_id} -> {max_id}"
        f"{', ' + str(saltados) + ' saltadas sin caja valida' if saltados else ''})")
    set_watermark(pg, "efectivo", last_id=max_id)
    return max_id


# ----------------------------------------------------------------------------
# Pedidos tomados por vendedores de ruta (vpedidos)
#
# App movil de toma de pedidos: cada linea es un item pedido por un
# vendedor a un cliente, con GPS y hora. Live hasta hoy (9,96M filas).
# ~34% de las filas son solo "marca de visita" sin producto (CODIPROD=-1,
# CAN=0) — se excluyen, no son pedidos. El resto (~6,59M lineas) se
# agrupa por cliente+vendedor+fecha en un pedido (no hay un ID de pedido
# explicito en el legacy a ese nivel — cada fila es una linea suelta).
# vendedor_id queda NULL (CODIFUNC no es un usuario real de la app, igual
# que en el resto de esta migracion) — el codigo se guarda en
# observaciones. Los totales de cada pedido se recalculan al final desde
# sus items, para que corridas incrementales que agregan mas lineas al
# mismo pedido (mismo cliente+vendedor+dia, otra hora del dia) no dejen
# el total desactualizado.
# ----------------------------------------------------------------------------
def _hora_pedido(fecfin, fecha):
    """FECFIN es la hora en que se cerró el pedido en el teléfono (AAAAMMDDHHMMSS). Vale solo si es del mismo día."""
    try:
        h = datetime.strptime(str(fecfin or "").strip()[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return fecha
    return h if h.date() == fecha.date() else fecha


def _punto(lat, lon):
    """Coordenadas del teléfono, solo si caen en la región (0 es sin señal)."""
    try:
        la, lo = float(lat or 0), float(lon or 0)
    except ValueError:
        return None, None
    return (la, lo) if -28 < la < -19 and -63 < lo < -53 else (None, None)


def sync_pedidos(pg, my, desde_id=None, ventana=30000, lote=5000):
    """vpedidos: un pedido por REF (01-28). El importe de la línea es CAN x (PRECIO - DESCCU); DES no es un porcentaje.
    CODIPROD -1 es visita: STATUS 0 a 8 es el motivo de no venta y 99 el cliente que quedó sin visitar (no se copia).
    Los lotes de los teléfonos entran a la vez y algunos aparecen después de haber pasado de largo: por eso se
    repasan siempre los últimos `ventana` ID y se agrega lo que falte. Repaso completo: --once=pedidos_ruta --desde-id=0"""
    ultimo, _ = get_watermark(pg, "pedidos")
    desde = desde_id if desde_id is not None else max(0, ultimo - ventana)
    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    productos_validos = {txt_keep(c, 50) for c in legacy_id_set(my, "productos", "CODIGO")}
    with my.cursor() as cur:
        cur.execute("SELECT IDUNICO, ID FROM actividad")
        por_idunico = {str(u).strip(): uuid.uuid5(NS, f"actividad:{i}") for u, i in cur.fetchall()}
    with pg.cursor() as cur:
        cur.execute("SELECT id FROM actividades WHERE company_id = %s", (COMPANY_ID,))
        actividades = {uuid.UUID(str(r[0])) for r in cur.fetchall()}
        cur.execute("SELECT funcionario_codigo, id FROM sales_reps WHERE company_id = %s AND funcionario_codigo IS NOT NULL", (COMPANY_ID,))
        reps = dict(cur.fetchall())
        cur.execute("SELECT config->'motivos_no_venta' FROM companies WHERE id = %s", (COMPANY_ID,))
        motivos = {int(m["codigo"]): m["concepto"] for m in ((cur.fetchone() or [None])[0] or [])}
    sql = ("SELECT ID, REF, CODICLIE, CODIFUNC, FECHA, CODIPROD, CAN, PRECIO, SUBTOTAL, DESCCU, ACT, RUTA, FECFIN, LAT, LON, STATUS "
           "FROM vpedidos WHERE ID > %s AND ((CODIPROD <> '-1' AND CAN > 0) OR (CODIPROD = '-1' AND STATUS < 99)) ORDER BY ID LIMIT %s")
    max_id, n_ped, n_lin, n_vis, saltadas = ultimo, 0, 0, 0, 0
    for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0, batch_size=lote, sleep_s=0.05, start_pk=desde):
        max_id = max(max_id, batch[-1][0])
        if desde_id is None:   # en la corrida normal, de lo ya pasado solo interesa lo que falta
            ids = [uuid.uuid5(NS, f"pedido_item:{r[0]}") for r in batch] + [uuid.uuid5(NS, f"visita:{r[0]}") for r in batch]
            with pg.cursor() as cur:
                cur.execute("SELECT id FROM sales_order_items WHERE id = ANY(%s) UNION ALL SELECT id FROM inteliforce_visits WHERE id = ANY(%s)", (ids, ids))
                ya = {uuid.UUID(str(r[0])) for r in cur.fetchall()}
            batch = [r for r in batch if uuid.uuid5(NS, f"pedido_item:{r[0]}") not in ya and uuid.uuid5(NS, f"visita:{r[0]}") not in ya]
        pedidos, lineas, visitas = {}, [], []
        for iid, ref, codiclie, codifunc, fecha, codiprod, can, precio, subtotal, desccu, act, ruta, fecfin, lat, lon, status in batch:
            cli, func, fc = txt_keep(codiclie, 15), txt_keep(codifunc, 10) or "SD", safe_dt(fecha)
            if not cli or cli not in clientes_validos or not fc:
                saltadas += 1
                continue
            hora, (la, lo) = _hora_pedido(fecfin, fc), _punto(lat, lon)
            if str(codiprod).strip() == "-1":
                if func in reps:
                    visitas.append((uuid.uuid5(NS, f"visita:{iid}"), COMPANY_ID, reps[func], uuid.uuid5(NS, f"cli:{cli}"), "vendedor", "sin_pedido",
                                    la, lo, hora, hora, int(status or 0), motivos.get(int(status or 0))))
                continue
            prod = txt_keep(codiprod, 50)
            if not prod or prod not in productos_validos:
                saltadas += 1
                continue
            base = f"pedido:{cli}:{func}:{fc.date().isoformat()}"
            k = (base, str(ref or "").strip())
            pedidos.setdefault(k, {"cli": cli, "func": func, "hora": hora, "lat": la, "lon": lo, "ruta": txt_keep(ruta, 20)})
            a = actividad_de_activ(act, por_idunico)
            lineas.append((iid, k, uuid.uuid5(NS, f"prod:{prod}"), num3(can), money(precio), money(desccu), a if a in actividades else None, money(subtotal)))
        if visitas:
            upsert(pg, "inteliforce_visits", ["id", "company_id", "sales_rep_id", "customer_id", "rol", "estado", "checkin_lat", "checkin_lng",
                                              "checkin_at", "checkout_at", "motivo_no_venta_codigo", "motivo_no_venta"], visitas)
            n_vis += len(visitas)
        if not pedidos:
            continue
        # El primer pedido del día de un cliente conserva el id que ya tenía; los siguientes llevan el suyo.
        primero = {k: uuid.uuid5(NS, k[0]) for k in pedidos}
        propio = {k: uuid.uuid5(NS, f"{k[0]}:{k[1]}") for k in pedidos}
        with pg.cursor() as cur:
            cur.execute("SELECT id, numero FROM sales_orders WHERE id = ANY(%s) OR numero = ANY(%s)",
                        (list(primero.values()) + list(propio.values()), [f"P{k[1]}" for k in pedidos]))
            numero_de = {uuid.UUID(str(i)): n for i, n in cur.fetchall()}
        dueno = {n: i for i, n in numero_de.items()}
        id_de, filas = {}, []
        for k, o in pedidos.items():
            num, p1, p2 = f"P{k[1]}"[:20], primero[k], propio[k]
            sin_ref = f"P{p1.hex[:15]}"
            oid = p2 if p2 in numero_de or numero_de.get(p1, sin_ref) not in (num, sin_ref, f"P{p1.hex[:14]}R") else p1
            if dueno.get(num, oid) != oid:   # la misma REF en otro cliente o día: queda con un número propio
                num = f"P{oid.hex[:14]}R"
            numero_de[oid], dueno[num], id_de[k] = num, oid, oid
            filas.append((oid, COMPANY_ID, uuid.uuid5(NS, f"cli:{o['cli']}"), num, o["hora"], "completado", "contado",
                          f"Vendedor legacy: {o['func']}" + (f" | Ruta: {o['ruta']}" if o["ruta"] else ""), o["func"], o["ruta"], o["lat"], o["lon"]))
        items = [(uuid.uuid5(NS, f"pedido_item:{i}"), id_de[k], pid, can, pre, dcu, Decimal("0"), a, tot) for i, k, pid, can, pre, dcu, a, tot in lineas]
        with pg.cursor() as cur:
            cur.execute("SELECT DISTINCT order_id FROM sales_order_items WHERE id = ANY(%s)", ([i[0] for i in items],))
            tocados = {uuid.UUID(str(r[0])) for r in cur.fetchall()} | set(id_de.values())
        upsert(pg, "sales_orders", ["id", "company_id", "customer_id", "numero", "fecha", "estado", "condicion", "observaciones", "vendedor_codigo",
                                    "ruta_codigo", "latitud", "longitud"], filas,
               update_cols=["customer_id", "numero", "fecha", "observaciones", "vendedor_codigo", "ruta_codigo", "latitud", "longitud"])
        upsert(pg, "sales_order_items", ["id", "order_id", "product_id", "cantidad", "precio_unitario", "descuento_unitario", "descuento_pct",
                                         "actividad_id", "total"], items)
        if not DRY_RUN:
            with pg.cursor() as cur:
                cur.execute("UPDATE sales_orders so SET subtotal = agg.total, total = agg.total FROM (SELECT order_id, COALESCE(SUM(total), 0) AS total "
                            "FROM sales_order_items WHERE order_id = ANY(%s) GROUP BY 1) agg WHERE so.id = agg.order_id", (list(tocados),))
            pg.commit()
        n_ped += len(filas); n_lin += len(items)
    log(f"  vpedidos: {n_ped} pedidos ({n_lin} lineas), {n_vis} visitas sin venta (ID {ultimo} -> {max_id}, {saltadas} lineas sin cliente, producto o fecha)")
    if desde_id is None or max_id > ultimo:
        set_watermark(pg, "pedidos", last_id=max_id)
    return max_id


def sync_limite_credito(pg, my, full=FULL_RELOAD):
    """limite_de_credito en el legacy tiene varias filas por cliente (una por
    IDDIVISION: 1-5), pero solo IDDIVISION=4 es el limite de credito real en
    uso. Regla 02-10: recarga completa (solo ~5.969 filas) para capturar cambios
    de limite, plazo, tipo (L/C/N/S/D) y facturas permitidas sin pisar `activo`."""
    sql = (
        "SELECT IDLIMITE, IDCLIENTE, LIMITE_CREDITO, PLAZO, TIPO, PERMITIDO "
        "FROM limite_de_credito WHERE IDDIVISION = 4 AND IDLIMITE > %s "
        "ORDER BY IDLIMITE LIMIT %s"
    )
    legacy_rows = [r for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0, batch_size=2000, sleep_s=0.05) for r in batch]
    if not legacy_rows:
        log("  limite_de_credito: sin filas en division 4")
        return 0

    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    with my.cursor() as cur:   # el atraso que se tolera va en la ficha del cliente, no en la del límite
        cur.execute("SELECT IDCLIENTES, DIASCRED FROM clientes WHERE DIASCRED > 0")
        tolerancia = {txt_keep(c, 15): int(d) for c, d in cur.fetchall()}
    max_id, por_cliente, saltados = 0, {}, 0
    for (iid, idcli, limite, plazo, tipo, permitido) in legacy_rows:
        max_id = max(max_id, iid)
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            saltados += 1
            continue
        tipo_norm = (txt_keep(tipo, 2) or "N").upper()
        permitidas = int(permitido) if permitido and int(permitido) > 0 else 0
        por_cliente[idc] = (money(limite), int(plazo) if plazo else 0, tipo_norm, permitidas, tolerancia.get(idc, 0))

    ca_rows = [
        (uuid.uuid5(NS, f"credit:{idc}"), COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"),
         lim, lim, 0, plazo, tipo_norm, permitidas, tolera, True)
        for idc, (lim, plazo, tipo_norm, permitidas, tolera) in por_cliente.items()
    ]
    upsert(pg, "credit_accounts",
           ["id", "company_id", "customer_id", "limite_credito", "saldo_disponible",
            "saldo_utilizado", "dias_plazo", "tipo_credito", "facturas_permitidas", "dias_tolerancia", "activo"], ca_rows,
           update_cols=["limite_credito", "dias_plazo", "tipo_credito", "facturas_permitidas", "dias_tolerancia"])

    ccl_rows = [
        (uuid.uuid5(NS, f"ccl:{idc}"), COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"),
         lim, lim, 0, plazo)
        for idc, (lim, plazo, _tipo, _perm, _tol) in por_cliente.items()
    ]
    upsert(pg, "customer_credit_limits",
           ["id", "company_id", "customer_id", "limite_credito", "limite_disponible",
            "saldo_utilizado", "dias_credito"], ccl_rows,
           update_cols=["limite_credito", "dias_credito"])

    cust_ids = [str(uuid.uuid5(NS, f"cli:{idc}")) for idc in por_cliente]
    if not DRY_RUN and cust_ids:
        with pg.cursor() as cur:
            cur.execute(
                "UPDATE customer_accounts ca SET limite_credito = lc.limite_credito "
                "FROM credit_accounts lc WHERE lc.customer_id = ca.customer_id "
                "AND ca.customer_id = ANY(%s::uuid[])", (cust_ids,),
            )
            cur.execute(
                "UPDATE customers c SET credito_limite = lc.limite_credito "
                "FROM credit_accounts lc WHERE lc.customer_id = c.id "
                "AND c.id = ANY(%s::uuid[])", (cust_ids,),
            )
        pg.commit()

    log(f"  limite_de_credito: {len(por_cliente)} clientes con limite/estado real "
        f"(max ID {max_id}, {saltados} sin cliente valido)")
    set_watermark(pg, "limite_credito", last_id=max_id)
    return max_id


def sync_saldo_credito(pg, my):
    """Deuda del cliente como en el legacy (Deudas/Index.asp): facturas a crédito + pagarés + cheques devueltos
    + cheques a plazo sin cobrar, más las cuentas por cobrar de ventas hechas en InteliMarket.
    Regla 05-01: crea credit_accounts/customer_credit_limits faltantes para todo deudor y alinea ambas tablas."""
    with my.cursor() as cur:
        cur.execute(
            "SELECT c, SUM(m) FROM ("
            " SELECT IDCLIENTES c, MONTO-COBRO m FROM ctas_a_cobrar WHERE MONTO-COBRO <> 0"
            " UNION ALL SELECT IDCLIENTES, MONTO-COBRO FROM pagares WHERE MONTO-COBRO <> 0"
            " UNION ALL SELECT IDCLIENTES, VALOR-COBRO FROM chequesdevuelta WHERE VALOR-COBRO <> 0"
            " UNION ALL SELECT IDCLIENTES, VALOR-COBRO FROM cheques_recibidos WHERE VALOR-COBRO <> 0"
            ") t GROUP BY c")
        raw_deuda = [(txt_keep(c, 15), int(m or 0)) for c, m in cur.fetchall() if txt_keep(c, 15)]
    deuda = {str(uuid.uuid5(NS, f"cli:{idc}")): monto for idc, monto in raw_deuda}
    if DRY_RUN:
        return
    with pg.cursor() as cur:
        cur.execute("SELECT id FROM customers WHERE company_id = %s", (COMPANY_ID,))
        valid_cust_ids = {r[0] for r in cur.fetchall()}

        missing_ca = []
        missing_ccl = []
        for idc, _monto in raw_deuda:
            cid = uuid.uuid5(NS, f"cli:{idc}")
            if cid not in valid_cust_ids:
                continue
            missing_ca.append((uuid.uuid5(NS, f"credit:{idc}"), COMPANY_ID, cid, 0, 0, 0, 0, "N", 0, True))
            missing_ccl.append((uuid.uuid5(NS, f"ccl:{idc}"), COMPANY_ID, cid, 0, 0, 0, 0))
        if missing_ca:
            cur.executemany(
                "INSERT INTO credit_accounts "
                "(id, company_id, customer_id, limite_credito, saldo_disponible, saldo_utilizado, "
                "dias_plazo, tipo_credito, facturas_permitidas, activo) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (customer_id) DO NOTHING",
                missing_ca,
            )
        if missing_ccl:
            cur.executemany(
                "INSERT INTO customer_credit_limits "
                "(id, company_id, customer_id, limite_credito, limite_disponible, saldo_utilizado, dias_credito) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                missing_ccl,
            )

        cur.execute("CREATE TEMP TABLE _deuda (customer_id uuid PRIMARY KEY, monto numeric) ON COMMIT DROP")
        cur.executemany("INSERT INTO _deuda VALUES (%s, %s)", list(deuda.items()))
        cur.execute("""
            UPDATE credit_accounts ca SET
              saldo_utilizado = COALESCE(d.monto, 0) + COALESCE(im.monto, 0),
              saldo_disponible = ca.limite_credito - COALESCE(d.monto, 0) - COALESCE(im.monto, 0)  -- negativo si está pasado: recortado a 0, un pago parcial le abría crédito
            FROM credit_accounts ca2
            LEFT JOIN _deuda d ON d.customer_id = ca2.customer_id
            LEFT JOIN (SELECT ar.customer_id, SUM(ar.saldo_pendiente) monto FROM accounts_receivable ar
                       JOIN sales s ON s.id = ar.sale_id
                       WHERE ar.estado = 'pendiente' AND s.numero ~ '^[0-9]{8}-[A-Z0-9]{3}-[0-9]+$'
                       GROUP BY ar.customer_id) im ON im.customer_id = ca2.customer_id
            WHERE ca.id = ca2.id AND ca.company_id = %s
        """, (str(COMPANY_ID),))
        n = cur.rowcount
        cur.execute("""
            UPDATE customer_credit_limits ccl SET
              limite_credito = ca.limite_credito,
              saldo_utilizado = ca.saldo_utilizado,
              limite_disponible = ca.saldo_disponible
            FROM credit_accounts ca
            WHERE ccl.customer_id = ca.customer_id AND ca.company_id = %s
        """, (str(COMPANY_ID),))
    pg.commit()
    log(f"  saldo de crédito: {n} cuentas recalculadas ({len(deuda)} clientes con deuda en el legacy)")


def sync_cheques_deuda(pg, my):
    """Regla 05-14: sincroniza solo cheques a plazo, cheques devueltos y pagares
    ABIERTOS (VALOR-COBRO <> 0 / MONTO-COBRO <> 0) desde el legacy.
    No se ejecuta en la corrida por defecto hasta que se limpie el historico viejo de `checks`."""
    bancos = {}
    persona = persona_resolver(pg, my)
    with my.cursor() as cur:
        cur.execute("SELECT IDBANCO, NOMBRE FROM bancos")
        for (bid, bnom) in cur.fetchall():
            bancos[bid] = txt_keep(bnom, 100) or f"BANCO {bid}"
        cur.execute("SELECT IDLOCALIDAD, NOMBRE FROM localidad")
        plazas = {pid: txt_keep(pnom, 80) for (pid, pnom) in cur.fetchall()}

        cur.execute(
            "SELECT IDCHEQUESRECIBIDOS, IDCLIENTES, IDBANCO, NOCHEQUE, VALOR, COBRO, FECHA, FECVEN, IDLOCALIDAD, CODCOB "
            "FROM cheques_recibidos WHERE VALOR - COBRO <> 0"
        )
        recibidos = cur.fetchall()

        cur.execute(
            "SELECT ID, IDCLIENTES, IDBANCO, NOCHEQUE, VALOR, COBRO, FECHA, IDLOCALIDAD, CODCOB "
            "FROM chequesdevuelta WHERE VALOR - COBRO <> 0"
        )
        devueltos = cur.fetchall()

        cur.execute(
            "SELECT IDPAGARES, IDCLIENTES, NUMERO, MONTO, COBRO, FECHA, FECHA_VENCIMIENTO, IDFUNCIONARIOS, MOTIVO "
            "FROM pagares WHERE MONTO - COBRO <> 0"
        )
        pagares = cur.fetchall()

        cur.execute(
            "SELECT ID, IDCLIENTES, IDBANCO, NOCHEQUE, VALOR, FECHA, IDLOCALIDAD "
            "FROM cheques_al_dia WHERE DEPOSITADO = 0 AND FECHA >= '2026-01-01'"
        )
        al_dia = cur.fetchall()

    clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
    rows = []
    open_ids = []

    for (iid, idcli, idbanco, nocheque, valor, cobro, fecha, fecven, plaza, cobr) in recibidos:
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            continue
        rid = uuid.uuid5(NS, f"chk_rec:{iid}")
        open_ids.append(rid)
        fe = safe_dt(fecha)
        fv = valid_venc_date(safe_dt(fecven))
        rows.append((
            rid, COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"), "cheque",
            txt_keep(nocheque, 50) or f"CHR-{iid}", bancos.get(idbanco, "SIN BANCO"),
            money(valor), money(cobro), "PYG",
            fe.date() if fe else None, fv.date() if fv else None,
            "cartera", True, f"LEGACY:chk_rec:{iid}", plazas.get(plaza), persona(cobr),
        ))

    for (iid, idcli, idbanco, nocheque, valor, cobro, fecha, plaza, cobr) in devueltos:
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            continue
        rid = uuid.uuid5(NS, f"chk_dev:{iid}")
        open_ids.append(rid)
        fe = safe_dt(fecha)
        rows.append((
            rid, COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"), "cheque",
            txt_keep(nocheque, 50) or f"CHD-{iid}", bancos.get(idbanco, "SIN BANCO"),
            money(valor), money(cobro), "PYG",
            fe.date() if fe else None, fe.date() if fe else None,
            "rechazado", False, f"LEGACY:chk_dev:{iid}", plazas.get(plaza), persona(cobr),
        ))

    for (iid, idcli, numero, monto, cobro, fecha, fecven, cobr, motivo) in pagares:
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            continue
        rid = uuid.uuid5(NS, f"pagare:{iid}")
        open_ids.append(rid)
        fe = safe_dt(fecha)
        fv = valid_venc_date(safe_dt(fecven))
        rows.append((
            rid, COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"), "pagare",
            txt_keep(numero, 50) or f"PAG-{iid}", None,
            money(monto), money(cobro), "PYG",
            fe.date() if fe else None, fv.date() if fv else None,
            "cartera", False, f"LEGACY:pagare:{iid} {txt_keep(motivo, 150) or ''}".strip(), None, persona(cobr),
        ))

    for (iid, idcli, idbanco, nocheque, valor, fecha, plaza) in al_dia:
        idc = txt_keep(idcli, 15)
        if not idc or idc not in clientes_validos:
            continue
        rid = uuid.uuid5(NS, f"chk_dia:{iid}")
        open_ids.append(rid)
        fe = safe_dt(fecha)
        rows.append((
            rid, COMPANY_ID, uuid.uuid5(NS, f"cli:{idc}"), "cheque",
            txt_keep(nocheque, 50) or f"CH-{iid}", bancos.get(idbanco, "SIN BANCO"),
            money(valor), 0, "PYG",
            fe.date() if fe else None, fe.date() if fe else None,
            "cartera", False, f"LEGACY:chk_dia:{iid}", plazas.get(plaza), None,
        ))

    n = upsert(
        pg, "checks",
        ["id", "company_id", "customer_id", "tipo", "numero", "banco",
         "monto", "monto_cobrado", "moneda", "fecha_emision", "fecha_vencimiento", "estado", "es_diferido", "observaciones", "plaza", "cobrador_id"],
        rows,
    )
    closed = 0
    if not DRY_RUN:
        with pg.cursor() as cur:
            if open_ids:
                cur.execute(
                    "UPDATE checks SET estado = 'acreditado', updated_at = now() "
                    "WHERE company_id = %s AND observaciones LIKE 'LEGACY:%%' "
                    "AND estado <> 'acreditado' AND NOT (id = ANY(%s))",
                    (COMPANY_ID, open_ids),
                )
            else:
                cur.execute(
                    "UPDATE checks SET estado = 'acreditado', updated_at = now() "
                    "WHERE company_id = %s AND observaciones LIKE 'LEGACY:%%' "
                    "AND estado <> 'acreditado'",
                    (COMPANY_ID,),
                )
            closed = cur.rowcount
        pg.commit()
    log(f"  cheques_deuda: {n} abiertos ({len(recibidos)} recibidos, {len(devueltos)} devueltos, "
        f"{len(pagares)} pagares, {len(al_dia)} al_dia_2026), {closed} acreditados")


def sync_facfirmclie(pg, my):
    """Regla 05-03: clientes autorizados para factura firmada desde facfirmclie."""
    with my.cursor() as cur:
        cur.execute("SELECT CODICLIE FROM facfirmclie")
        auth_ids = [uuid.uuid5(NS, f"cli:{txt_keep(r[0], 15)}") for r in cur.fetchall() if txt_keep(r[0], 15)]
    if DRY_RUN:
        log(f"  facfirmclie (DRY_RUN): {len(auth_ids)} autorizados")
        return
    with pg.cursor() as cur:
        cur.execute(
            "UPDATE customers SET factura_firmada_autorizada = false WHERE company_id = %s AND factura_firmada_autorizada = true",
            (COMPANY_ID,),
        )
        n = 0
        if auth_ids:
            cur.execute(
                "UPDATE customers SET factura_firmada_autorizada = true WHERE company_id = %s AND id = ANY(%s)",
                (COMPANY_ID, auth_ids),
            )
            n = cur.rowcount
    pg.commit()
    log(f"  facfirmclie: {n} clientes autorizados para factura firmada ({len(auth_ids)} en legacy)")


def sync_precios_especiales(pg, my):
    """Regla 01-05: precioalt -> customer_price_rules. ATTRIBUTO 1 suma el porcentaje, 0 lo resta (comprobado con facturas).

    Reemplazo completo de lo que vino del legacy; lo cargado en InteliMarket (created_by) no se toca.
    """
    with my.cursor() as cur:
        cur.execute("SELECT CODIGO, IDPROVEEDOR FROM proveedor")
        prov = {txt_keep(c, 20): i for c, i in cur.fetchall() if txt_keep(c, 20)}
        cur.execute("SELECT ID, CODICLIE, CODPROD, IDLINEA, CODIPROV, DESCUENTO, ATTRIBUTO FROM precioalt WHERE COALESCE(INACTIVO, 0) = 0 ORDER BY ID DESC")
        leg = cur.fetchall()
    rows = []
    for (iid, cli, prod, linea, cprov, pct, attr) in leg:
        if not pct or not txt(cli):
            continue
        p, l, v = txt(prod), txt(linea), prov.get(txt(cprov))
        ref = (uuid.uuid5(NS, f"prod:{p}") if p else None, uuid.uuid5(NS, f"linea:{l}") if l and not p else None,
               uuid.uuid5(NS, f"prov:{v}") if v and not p and not l else None)
        if any(ref):
            rows.append((uuid.uuid5(NS, f"precioalt:{iid}"), COMPANY_ID, uuid.uuid5(NS, f"cli:{txt(cli)}"), *ref, pct if attr == 1 else -pct))
    if DRY_RUN:
        return log(f"  precios especiales (DRY_RUN): {len(rows)}")
    with pg.cursor() as cur:
        cur.execute("DELETE FROM customer_price_rules WHERE company_id = %s AND created_by IS NULL", (COMPANY_ID,))
        n = 0
        for r in rows:
            cur.execute("""INSERT INTO customer_price_rules (id, company_id, customer_id, product_id, linea_id, supplier_id, porcentaje)
                           SELECT v.* FROM (VALUES (%s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::uuid, %s::numeric)) v(id, c, cli, p, l, s, pct)
                           WHERE EXISTS (SELECT 1 FROM customers WHERE id = v.cli)
                             AND (v.p IS NULL OR EXISTS (SELECT 1 FROM products WHERE id = v.p))
                             AND (v.l IS NULL OR EXISTS (SELECT 1 FROM product_lines WHERE id = v.l))
                             AND (v.s IS NULL OR EXISTS (SELECT 1 FROM suppliers WHERE id = v.s))
                           ON CONFLICT DO NOTHING""", r)
            n += cur.rowcount
    pg.commit()
    log(f"  precios especiales por cliente: {n} de {len(leg)}")


def sync_timbrados_prov(pg, my):
    """Regla 07-03: timbrados de proveedores con vigencia desde timbprov (IDPROVEEDOR = proveedor.CODIGO)."""
    hoy = date.today()
    with my.cursor() as cur:
        cur.execute("SELECT IDPROVEEDOR, CODIGO FROM proveedor")
        cod_to_id = {txt_keep(cod, 20): idp for (idp, cod) in cur.fetchall() if txt_keep(cod, 20)}
        cur.execute("SELECT Id_TIMBPROV, IDPROVEEDOR, TIMBRADO, FECINICIAL, FECFINAL, INACTIVO FROM timbprov")
        leg = cur.fetchall()
    rows = []
    for (tid, idprov_cod, timb, fini, ffin, inact) in leg:
        cod = txt_keep(idprov_cod, 20)
        t_str = txt_keep(timb, 20)
        real_idp = cod_to_id.get(cod)
        if not real_idp or not t_str:
            continue
        fi = safe_dt(fini)
        ff = safe_dt(ffin)
        if not ff:
            continue
        ff_date = ff.date()
        activo = (not bool(inact)) and (ff_date >= hoy)
        rows.append((
            uuid.uuid5(NS, f"timbprov:{tid}"), COMPANY_ID, uuid.uuid5(NS, f"prov:{real_idp}"),
            t_str, fi.date() if fi else None, ff_date, activo, int(tid),
        ))
    n = upsert(
        pg, "supplier_timbrados",
        ["id", "company_id", "supplier_id", "timbrado", "fecha_inicio", "fecha_fin", "activo", "legacy_id"],
        rows,
    )
    log(f"  timbrados_prov: {n} timbrados sincronizados ({len(leg)} en legacy)")


def sync_stock_minmax(pg, my, valid_wh):
    """Regla 06-12: minimos y maximos por deposito desde existencia (STOCKMIN/STOCKMAX)."""
    sql = (
        "SELECT ID_EXISTENCIA, ID_DEPOSITO, IDPRODUCTOS, STOCKMIN, STOCKMAX "
        "FROM existencia WHERE ID_EXISTENCIA > %s ORDER BY ID_EXISTENCIA LIMIT %s"
    )
    with pg.cursor() as cur:
        cur.execute("SELECT s.warehouse_id, s.product_id, COALESCE(s.stock_minimo, 0)::int, COALESCE(s.stock_maximo, 0)::int FROM stock s "
                    "JOIN products p ON p.id = s.product_id WHERE p.company_id = %s", (COMPANY_ID,))
        aca = {(str(w), str(p)): (a, b) for w, p, a, b in cur.fetchall()}
    alla = {}
    for batch in _fetch_chunked_by_pk(my, sql, pk_col_idx=0):
        for (_pk, id_dep, idprod, smin, smax) in batch:
            cod = txt_keep(idprod, 50)
            if not cod:
                continue
            smin_i = int(round(float(smin or 0)))
            smax_i = int(round(float(smax or 0)))
            k = (str(wh_uuid(id_dep)), str(uuid.uuid5(NS, f"prod:{cod}")))
            alla[k] = max(alla.get(k, (0, 0)), (smin_i, smax_i))  # hay productos repetidos en el mismo deposito, uno con 0
    # tambien el que alla volvio a 0; un deposito desconocido no pisa los minimos de otro
    upd = [(*v, *k) for k, v in alla.items() if aca.get(k, v) != v]
    if DRY_RUN or not upd:
        log(f"  stock_minmax: {len(upd)} filas con min/max distinto")
        return
    with pg.cursor() as cur:
        cur.executemany(
            "UPDATE stock SET stock_minimo = %s, stock_maximo = %s WHERE warehouse_id = %s AND product_id = %s",
            upd,
        )
    pg.commit()
    log(f"  stock_minmax: {len(upd)} filas actualizadas en stock")


def sync_kardex(pg, my, valid_wh):
    """Regla 06-04: kardex desde histexisinv. Relee los ultimos 45 dias (o desde KARDEX_DESDE) porque el legacy anula poniendo la
    cantidad en 0 y a veces borra la linea: lo que ya no esta alla se quita aca, si no la existencia a una fecha no cierra."""
    desde = os.getenv("KARDEX_DESDE") or (date.today() - timedelta(days=45)).isoformat()
    with pg.cursor() as cur:
        cur.execute("SELECT id, cantidad, tipo, warehouse_id, created_at, costo_unitario FROM inventory_movements WHERE company_id = %s "
                    "AND referencia_type = 'legacy_histexisinv' AND created_at >= %s", (COMPANY_ID, safe_dt(desde)))
        antes = {str(r[0]): (a_cantidad(r[1]), r[2], str(r[3]), r[4].replace(tzinfo=None), int(r[5] or 0)) for r in cur.fetchall()}
    vistos = set()
    with my.cursor() as cur:
        cur.execute("SELECT MIN(ID) FROM histexisinv WHERE FECHA >= %s", (desde,))
        min_id = cur.fetchone()[0]
    if not min_id:
        log(f"  kardex: sin movimientos desde {desde}")
        return
    _ORIG_MAP = {
        "ventas": "salida_venta",
        "devolucion": "entrada_devolucion",
        "elimdevolucion": "ajuste",
        "compras": "entrada_compra",
        "inventario": "ajuste",
    }
    sql = (
        "SELECT ID, ORIG, IDPROD, DEP, CANTIDAD, FECHA, NUMDOC, PCOST, PRECIOPROMEDIO, IDUNICO "
        "FROM histexisinv WHERE ID > %s ORDER BY ID LIMIT %s"
    )
    total = 0
    last_pk = int(min_id) - 1
    while True:
        with my.cursor() as cur:
            cur.execute(sql, (last_pk, 5000))
            batch = cur.fetchall()
        if not batch:
            break
        last_pk = batch[-1][0]
        rows = []
        for (kid, orig, idprod, dep, cantidad, fecha, numdoc, pcost, pprom, idunico) in batch:
            f = safe_dt(fecha)
            if not f or f.date().isoformat() < desde:
                continue
            cod = txt_keep(idprod, 50)
            if not cod:
                continue
            wh = wh_uuid(dep)
            if wh not in valid_wh:
                wh = DEFAULT_WH_ID
            orig_raw = (orig or "").strip()
            orig_low = orig_raw.lower()
            tipo = _ORIG_MAP.get(orig_low)
            if not tipo:
                tipo = "transferencia" if "transferencia" in orig_low else "ajuste"
            qty = a_cantidad(cantidad)
            if qty == 0:
                continue
            costo = int(gs(pprom if pprom else pcost))
            mid = uuid.uuid5(NS, f"kardex:{kid}")
            vistos.add(str(mid))
            if antes.get(str(mid)) == (qty, tipo, str(wh), f, costo):
                continue
            rows.append((
                mid, COMPANY_ID, wh, uuid.uuid5(NS, f"prod:{cod}"),
                tipo, qty, costo, "legacy_histexisinv",
                f"{orig_raw} {txt_keep(numdoc, 40) or ''}".strip()[:255],
                f,
            ))
        if rows:
            n = upsert(
                pg, "inventory_movements",
                ["id", "company_id", "warehouse_id", "product_id", "tipo", "cantidad",
                 "costo_unitario", "referencia_type", "motivo", "created_at"],
                rows,
            )
            total += n
    sobran = set(antes) - vistos
    if sobran and vistos:
        with pg.cursor() as cur:
            cur.execute("DELETE FROM inventory_movements WHERE id = ANY(%s::uuid[])", (list(sobran),))
        (pg.rollback if DRY_RUN else pg.commit)()
    log(f"  kardex: {total} movimientos nuevos o cambiados y {len(sobran) if vistos else 0} anulados en el legacy, desde {desde}")


def sync_stock_fotos(pg, my, valid_wh):
    """06-16: fotos de existencia del legacy (ciereexis, 2014 a marzo 2026). A mano y leyendo la copia: sync_desde_copia.py --once=stock_fotos."""
    with pg.cursor() as cur:
        cur.execute("SELECT id FROM products WHERE company_id = %s", (COMPANY_ID,))
        productos = {r[0] for r in cur.fetchall()}
    with my.cursor() as cur:
        cur.execute("SELECT DISTINCT FECHA FROM ciereexis WHERE FECHA > '2000-01-01' ORDER BY 1")
        fechas = [r[0] for r in cur.fetchall()]
    total = sin_producto = 0
    for f in fechas:
        with my.cursor() as cur:
            cur.execute("SELECT ID_DEPOSITO, IDPRODUCTOS, SUM(EXISTENCIA), MAX(PRECPROM) FROM ciereexis WHERE FECHA = %s "
                        "AND EXISTENCIA <> 0 GROUP BY 1, 2", (f,))
            lote = cur.fetchall()
        filas = {}
        for dep, cod, cant, costo in lote:
            pid, wh = uuid.uuid5(NS, f"prod:{txt_keep(cod, 50)}"), wh_uuid(dep)
            if pid not in productos or wh not in valid_wh:
                sin_producto += 1
                continue
            filas[(wh, pid)] = (COMPANY_ID, f, wh, pid, cant, int(gs(costo or 0)), "legacy")
        with pg.cursor() as cur:
            cur.execute("DELETE FROM stock_fotos WHERE company_id = %s AND fecha = %s AND origen = 'legacy'", (COMPANY_ID, f))
            cur.executemany("INSERT INTO stock_fotos (company_id, fecha, warehouse_id, product_id, cantidad, costo, origen) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING", list(filas.values()))
        (pg.rollback if DRY_RUN else pg.commit)()
        total += len(filas)
    log(f"  stock_fotos: {len(fechas)} fechas, {total} lineas; {sin_producto} de productos o depositos que ya no existen")


def _coordenadas(lat, lon):
    """LAT/LON del legacy son texto cargado a mano. Igual que su GEOFIX: si vino sin signo se lo pone; lo que no cae en la region se descarta."""
    try:
        la, lo = -abs(float(str(lat).replace(",", "."))), -abs(float(str(lon).replace(",", ".")))
    except ValueError:
        return None, None
    return (la, lo) if -28 < la < -19 and -63 < lo < -54 else (None, None)


def sync_paresa_maestros(pg, my):
    """Reglas 08-01..08-09, 11-08: CODISAP, cuenta servicio, ramo/subramo/zparruta, equipos de frio."""
    with my.cursor() as cur:
        cur.execute("SELECT CODIGO, CODISAP, CODCTASERVICIO FROM productos WHERE CODISAP IS NOT NULL OR CODCTASERVICIO IS NOT NULL")
        prod_rows = cur.fetchall()
        cur.execute("SELECT CODRAMO, RAMO FROM ramo")
        ramos = {str(k).strip(): txt_keep(v, 120) for (k, v) in cur.fetchall() if k is not None}
        cur.execute("SELECT CODSUBRAMO, SUBRAMO, CODRAMO FROM subramo")
        filas = [r for r in cur.fetchall() if r[0] is not None]
        subramos = {str(k).strip(): txt_keep(v, 120) for (k, v, _r) in filas}
        ramo_de = {str(k).strip(): str(r).strip() for (k, _v, r) in filas if r is not None}
        cur.execute("SELECT CODLOC, DESCRIPCION FROM zparesalocalidad")
        locs = {str(k).strip(): txt_keep(v, 120) for (k, v) in cur.fetchall() if k is not None}
        cur.execute("SELECT IDCLIENTES, CODRAMO, CODSUB, NOMBRE, LAT, LON FROM clientes")
        cli_base = {txt_keep(r[0], 15): r[1:] for r in cur.fetchall() if txt_keep(r[0], 15)}
        cur.execute("SELECT CODICLIE, PARCLIE, CODFUNC, IDZONA, IDLOCALIDAD FROM zparruta WHERE IDDIVISION = 2")
        zpar = {txt_keep(r[0], 15): r[1:] for r in cur.fetchall() if txt_keep(r[0], 15)}
        cur.execute("SELECT IDMATERIALES, IDCLIENTE, CODBARRA, IDTIPOMAT, MARCA, NOSERIE, FECHAENT, CODIFUNC, LOGO FROM material")
        mats = cur.fetchall()
        cur.execute("SELECT IDTIPOMAT, TIPOMATERIAL FROM tipomateriales")
        tipos = {k: txt_keep(v, 80) for (k, v) in cur.fetchall()}

    if DRY_RUN:
        log(f"  paresa_maestros (DRY_RUN): prod={len(prod_rows)} zpar={len(zpar)} mat={len(mats)}")
        return

    with pg.cursor() as cur:
        p_upd = [
            (txt_keep(sap, 40), txt_keep(cta, 30), uuid.uuid5(NS, f"prod:{txt_keep(cod, 50)}"))
            for (cod, sap, cta) in prod_rows if txt_keep(cod, 50)
        ]
        if p_upd:
            cur.executemany("UPDATE products SET codisap = %s, cuenta_servicio = %s WHERE id = %s", p_upd)

        c_upd = []
        for idc, (c_ramo, c_sub, nombre, lat, lon) in cli_base.items():
            zp = zpar.get(idc)
            parclie = txt_keep(zp[0], 20) if zp else None
            vfunc = txt_keep(zp[1], 20) if zp else None
            idzona = str(zp[2]).strip() if (zp and zp[2] is not None) else None
            idloc = str(zp[3]).strip() if (zp and zp[3] is not None) else None
            cr = str(c_ramo).strip() if c_ramo is not None else None
            cs = str(c_sub).strip() if c_sub is not None else None
            cr = ramo_de.get(cs, cr)  # el ramo es el del subramo; el de la ficha del cliente quedo viejo en muchos
            lat, lon = _coordenadas(lat, lon)
            c_upd.append((
                idc, cr, ramos.get(cr) if cr else None, cs, subramos.get(cs) if cs else None,
                idloc, locs.get(idloc) if idloc else None, parclie, vfunc, idzona,
                txt_keep(txt(nombre), 150),  # nombre comercial (NOMBRE del archivo PARESA)
                lat, lon, lat, lon,
                uuid.uuid5(NS, f"cli:{idc}"),
            ))
        if c_upd:
            cur.executemany(
                """UPDATE customers SET codigo_legacy=%s, cod_ramo=%s, ramo_nombre=%s,
                   cod_subramo=%s, subramo_nombre=%s, paresa_localidad_cod=%s, paresa_localidad=%s,
                   paresa_parclie=%s, paresa_vendedor_cod=%s, paresa_zona_cod=%s,
                   nombre_fantasia=COALESCE(NULLIF(nombre_fantasia, ''), %s),
                   lat=COALESCE(%s, lat), lng=COALESCE(%s, lng),
                   -- la ubicacion tomada desde la app manda sobre la del legacy
                   latitud=CASE WHEN latitud IS NULL OR longitud IS NULL THEN %s ELSE latitud END,
                   longitud=CASE WHEN latitud IS NULL OR longitud IS NULL THEN %s ELSE longitud END
                   WHERE id = %s""",
                c_upd,
            )
    pg.commit()

    mat_rows = []
    for (mid, idcli, cbar, tipomat, marca, serie, fent, codfunc, logo) in mats:
        idc = txt_keep(idcli, 15)
        cod_int = " ".join("0" if v is None else str(v).strip() for v in (serie, cbar))[:80]  # CONCAT(serie, ' ', barra) del legacy
        fe = safe_dt(fent)
        mat_rows.append((
            uuid.uuid5(NS, f"mat:{mid}"), COMPANY_ID, int(mid),
            uuid.uuid5(NS, f"cli:{idc}") if idc else None,
            cod_int, txt_keep(cbar, 80), txt_keep(serie, 80),
            tipos.get(tipomat), txt_keep(marca, 80), txt_keep(logo, 80),
            fe.date() if fe else None, txt_keep(codfunc, 20), True,
        ))
    n_mat = upsert(
        pg, "customer_cold_equipment",
        ["id", "company_id", "legacy_id", "customer_id", "codigo_interno", "codigo_barra",
         "numero_serie", "tipo_equipo", "marca", "logo", "fecha_entrega", "funcionario_codigo", "activo"],
        mat_rows,
    )
    with pg.cursor() as cur:  # el equipo que el legacy borro deja de informarse
        cur.execute("UPDATE customer_cold_equipment SET activo = false WHERE activo AND legacy_id IS NOT NULL AND NOT legacy_id = ANY(%s)",
                    ([int(m[0]) for m in mats],))
    pg.commit()
    log(f"  paresa_maestros: {len(p_upd)} prod CODISAP, {len(c_upd)} clientes, {n_mat} equipos de frio")


def sync_relacionglobal(pg, my):
    """Regla 09-13: relacionglobal -> accounting_role_mappings y proveedor.IDCUENTA -> suppliers.cuenta_contable."""
    with my.cursor() as cur:
        cur.execute("SELECT ID, REFERENCIA, IDCUENTA FROM relacionglobal")
        # dos nombres estan repetidos, uno con cuenta y otro en 0: gana el que tiene cuenta
        rg = sorted(cur.fetchall(), key=lambda r: bool(r[2]))
        cur.execute("SELECT IDPROVEEDOR, IDCUENTA FROM proveedor WHERE IDCUENTA IS NOT NULL")
        provs = cur.fetchall()
    if DRY_RUN:
        log(f"  relacionglobal (DRY_RUN): {len(rg)} roles, {len(provs)} cuentas proveedor")
        return
    with pg.cursor() as cur:
        for (rid, ref, idcta) in rg:
            rk = (txt_keep(ref, 80) or f"role_{rid}").lower().replace(" ", "_").replace("/", "_")
            cur.execute(
                """INSERT INTO accounting_role_mappings (company_id, role_key, descripcion, account_code, legacy_id)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (company_id, role_key) DO UPDATE
                   SET descripcion = EXCLUDED.descripcion, account_code = EXCLUDED.account_code, legacy_id = EXCLUDED.legacy_id""",
                (COMPANY_ID, rk, txt_keep(ref, 150), str(idcta), int(rid)),
            )
        # 09-11: el legacy no tiene rol para lo que se retiene a proveedores; siempre se carga a mano en la 2132
        cur.execute("""INSERT INTO accounting_role_mappings (company_id, role_key, descripcion, account_code)
                       SELECT company_id, 'retencion_iva_proveedores', 'Retencion de IVA a proveedores', codigo_legacy
                       FROM general_ledger_accounts WHERE company_id = %s AND codigo_legacy = '2132'
                       ON CONFLICT (company_id, role_key) DO NOTHING""", (COMPANY_ID,))
        # El IPS figura con 2141, que es la deuda que nace al cerrar sueldos; su factura el legacy la pasa a 21153
        p_upd = [("21153" if str(cta) == "2141" else str(cta), uuid.uuid5(NS, f"prov:{idp}")) for (idp, cta) in provs if idp is not None and cta]
        if p_upd:
            cur.executemany("UPDATE suppliers SET cuenta_contable = %s WHERE id = %s", p_upd)
    pg.commit()
    log(f"  relacionglobal: {len(rg)} roles contables, {len(p_upd)} cuentas de proveedor")


def sync_cta_cte_personal(pg, my, completo=True):
    """Reglas 10-01, 10-11, 10-18: migra periodosueldo, cta_cte_funcionarios (IDPERIODO>=262 o CIERE=0)
    y marca credit_notes.es_descuento desde notacredito.DESCUENTO. Tambien el padron de funcionarios (10-02).
    En la corrida horaria (completo=False) solo mira el tramo final de cada tabla por PK."""
    concepto_map = {
        1: "anticipo",
        2: "faltante",
        3: "sobrante",
        5: "sueldo",
        6: "bonificacion",
        8: "ips",
        9: "saldo_cobrar",
        10: "saldo_negativo_anterior",
    }
    with my.cursor() as cur:
        cur.execute("SELECT ID, NOMBRE, FECHAINI, FECHAFIN, CIERE FROM periodosueldo WHERE FECHAINI >= '2026-01-01' ORDER BY ID")
        per_rows = cur.fetchall()
        cur.execute("SELECT MAX(IDCTACTEFUNCIONARIOS) FROM cta_cte_funcionarios")
        desde_cc = 0 if completo else (cur.fetchone()[0] or 0) - 12000  # mas de un año de movimientos
        cur.execute("SELECT MAX(IDNOTACREDITO) FROM notacredito")
        desde_nc = 0 if completo else (cur.fetchone()[0] or 0) - 3000
        cur.execute("SELECT f.IDFUNCIONARIO, f.NOMBRE, f.APELLIDO, f.CI_NUMERO, f.ACTIVO, c.CARGO, s.SUCURSAL, f.DEPOSITO, f.CATEGORIA, "
                    "f.TELEFONO1, f.FECHAING, f.SUCURSAL FROM funcionarios f LEFT JOIN cargo_funcionarios c ON c.IDCARGO = f.IDCARGO "
                    "LEFT JOIN sucursal s ON s.ID = f.SUCURSAL")
        funcs = {}
        padron = {}
        for fid, nom, ape, ci, activo, cargo, sucursal, deposito, vinculo, tel, ingreso, suc_cod in cur.fetchall():
            if fid is None or not str(fid).strip():
                continue
            f_str = str(fid).strip()
            if f_str.isdigit():
                f_str = str(int(f_str))
            full_nom = f"{txt_keep(nom, 70) or ''} {txt_keep(ape, 70) or ''}".strip()
            funcs[f_str] = (full_nom[:150] or None, txt_keep(ci, 30), txt_keep(ape, 70))
            ing = safe_dt(ingreso)
            padron[f_str] = (str(fid).strip(), bool(activo), ficha(cargo, 60), ficha(sucursal, 60), uuid.uuid5(NS, f"wh:{deposito}") if deposito else None,
                             ficha(vinculo, 30), ficha(tel, 25), ing.date() if ing and ing.year > 1950 else None, str(suc_cod) if suc_cod else None)
        cur.execute(
            """SELECT IDCTACTEFUNCIONARIOS, IDFUNCIONARIOS, IDCONCEPTOS, ID_CAJA,
                      NUMERO, MONTO, OBSERVACION, DEBITOCREDITO, FECHA, FECHAVENCIMIENTO,
                      CIERE, IDPERIODO
               FROM cta_cte_funcionarios
               WHERE IDCTACTEFUNCIONARIOS >= %s AND (IDPERIODO >= 262 OR CIERE = 0)
               ORDER BY IDCTACTEFUNCIONARIOS""", (desde_cc,)
        )
        cc_rows = cur.fetchall()
        cur.execute(
            """SELECT IDNOTACREDITO, DESCUENTO
               FROM notacredito
               WHERE IDNOTACREDITO >= %s AND DESCUENTO = 1""", (desde_nc,)
        )
        nc_desc_ids = cur.fetchall()

    if DRY_RUN:
        log(f"  cta_cte_personal (DRY_RUN): periodos={len(per_rows)} movs={len(cc_rows)} nc_desc={len(nc_desc_ids)}")
        return

    # 0. Padron: user_id es el mismo que usan las cajas, para cargarle el faltante a la persona correcta
    resolve = make_func_resolver(pg, my)
    with pg.cursor() as cur:
        cur.executemany(
            """INSERT INTO employees (company_id, codigo, nombre, cedula, apellido, user_id, activo, cargo, sucursal, warehouse_id, vinculo, telefono, fecha_ingreso, sucursal_codigo)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (company_id, codigo) DO UPDATE SET nombre = EXCLUDED.nombre, cedula = EXCLUDED.cedula, apellido = EXCLUDED.apellido,
                   user_id = EXCLUDED.user_id, activo = EXCLUDED.activo, cargo = EXCLUDED.cargo, sucursal = EXCLUDED.sucursal,
                   warehouse_id = EXCLUDED.warehouse_id, vinculo = EXCLUDED.vinculo, telefono = EXCLUDED.telefono, fecha_ingreso = EXCLUDED.fecha_ingreso,
                   sucursal_codigo = EXCLUDED.sucursal_codigo""",
            [(COMPANY_ID, k, funcs[k][0] or k, funcs[k][1], funcs[k][2], resolve(crudo), *datos) for k, (crudo, *datos) in padron.items() if k])
    pg.commit()

    # 1. Periodos
    per_ym_map = {}
    with pg.cursor() as cur:
        for (pid_leg, nom, fini, ffin, ciere) in per_rows:
            if not fini:
                continue
            ym = f"{fini.year:04d}-{fini.month:02d}"
            per_ym_map[int(pid_leg)] = ym
            estado = "cerrado" if ciere else "abierto"
            cur.execute(
                """INSERT INTO payroll_periods (company_id, periodo_ym, legacy_periodo_id, nombre, fecha_inicio, fecha_fin, estado)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (company_id, periodo_ym) DO UPDATE
                   SET legacy_periodo_id = EXCLUDED.legacy_periodo_id,
                       nombre = EXCLUDED.nombre,
                       fecha_inicio = EXCLUDED.fecha_inicio,
                       fecha_fin = EXCLUDED.fecha_fin,
                       estado = CASE WHEN payroll_periods.estado = 'cerrado' THEN 'cerrado' ELSE EXCLUDED.estado END""",
                (COMPANY_ID, ym, int(pid_leg), txt_keep(nom, 60), fini, ffin, estado),
            )
        cur.execute("SELECT periodo_ym, id FROM payroll_periods WHERE company_id = %s", (COMPANY_ID,))
        pg_per_map = {r[0]: r[1] for r in cur.fetchall()}
    pg.commit()

    # 2. Movimientos cta_cte_funcionarios
    mov_rows = []
    for (lid, idfunc, idconc, idcaja, numero, monto, obs, dc, fecha, fvenc, ciere, idper) in cc_rows:
        ecod = str(idfunc).strip() if idfunc is not None else ""
        if ecod.isdigit():
            ecod = str(int(ecod))
        ecod = ecod or None
        enom, ci = funcs.get(ecod, (None, None))[:2] if ecod else (None, None)
        tipo = concepto_map.get(int(idconc or 0), "anticipo")
        # el legacy guarda importes negativos ("Saldo a Cobrar" en contra): cambian de lado, no de tamaño
        signo = "debito" if (int(dc or 0) == 0) == ((monto or 0) >= 0) else "credito"
        fe = safe_dt(fecha)
        fv = safe_dt(fvenc)
        fe_d = fe.date() if fe else (fv.date() if fv else date.today())
        fv_d = fv.date() if fv else fe_d
        ym = per_ym_map.get(int(idper)) if (idper is not None and int(idper) in per_ym_map) else f"{fv_d.year:04d}-{fv_d.month:02d}"
        pid_pg = pg_per_map.get(ym)
        m_int = int(abs(Decimal(str(monto or 0))).quantize(Decimal("1"), rounding=ROUND_CEILING))
        mov_rows.append((
            uuid.uuid5(NS, f"ctacte_func:{lid}"),
            COMPANY_ID,
            None,
            ecod,
            enom,
            ci,
            tipo,
            signo,
            m_int,
            ym,
            pid_pg,
            fe_d,
            fv_d,
            1,
            1,
            txt_keep(obs, 300) or tipo,
            f"LEGACY-{idcaja}" if idcaja else (txt_keep(numero, 100) if numero else None),
            bool(ciere),
            False,
            False,
            "pendiente",
            int(lid),
        ))
    # upsert por legacy_id usando ON CONFLICT (company_id, legacy_id)
    with pg.cursor() as cur:
        cur.executemany(
            """INSERT INTO employee_account_movements
                   (id, company_id, employee_user_id, employee_codigo, employee_nombre, cedula,
                    tipo, signo, monto, periodo_ym, periodo_id, fecha, fecha_vencimiento,
                    cuota_numero, cuota_total, concepto, referencia, cerrado, anulado,
                    sueldok_synced, sueldok_sync_status, legacy_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (company_id, legacy_id) WHERE legacy_id IS NOT NULL DO UPDATE
               SET employee_codigo = EXCLUDED.employee_codigo,
                   employee_nombre = EXCLUDED.employee_nombre,
                   cedula = EXCLUDED.cedula,
                   tipo = EXCLUDED.tipo,
                   signo = EXCLUDED.signo,
                   monto = EXCLUDED.monto,
                   periodo_ym = EXCLUDED.periodo_ym,
                   periodo_id = EXCLUDED.periodo_id,
                   fecha = EXCLUDED.fecha,
                   fecha_vencimiento = EXCLUDED.fecha_vencimiento,
                   concepto = EXCLUDED.concepto,
                   cerrado = EXCLUDED.cerrado""",
            mov_rows,
        )
    pg.commit()

    # 3. Marcar credit_notes.es_descuento = true para notacredito.DESCUENTO = 1
    nc_upd = [(uuid.uuid5(NS, f"nc:{nid}"), COMPANY_ID) for (nid, _d) in nc_desc_ids if nid is not None]
    with pg.cursor() as cur:
        if nc_upd:
            cur.executemany(
                "UPDATE credit_notes SET es_descuento = true WHERE id = %s AND company_id = %s",
                nc_upd,
            )
            cur.executemany(
                "UPDATE credit_notes SET es_descuento = true WHERE company_id = %s AND numero = %s",
                [(COMPANY_ID, str(nid)) for (nid, _d) in nc_desc_ids if nid is not None],
            )
    pg.commit()
    log(f"  cta_cte_personal: {len(per_rows)} periodos, {len(mov_rows)} movimientos, {len(nc_upd)} NC descuento marcadas")


def sync_contabilidad_reciente(pg, my):
    """Cada hora, las ultimas lineas de assiento (altas, cambios y bajas). Sin esto el libro queda en las 05:00 y la
    conciliacion de la noche lo compara con documentos del dia. Lo re-fechado mas atras lo corrige la ventana diaria."""
    with my.cursor() as cur:
        cur.execute("SELECT MAX(IDASIENTO) FROM assiento")
        ultimo = cur.fetchone()[0]
    if not ultimo:
        return
    desde_id = max(0, int(ultimo) - CONTAB_IDS_HORA)
    sql = ASIENTO_SELECT + "FROM assiento WHERE IDASIENTO > %s ORDER BY IDASIENTO LIMIT %s"
    leg_rows = [r for lote in _fetch_chunked_by_pk(my, sql, 0, start_pk=desde_id) for r in lote]
    if DRY_RUN:
        log(f"  contab_reciente (DRY_RUN): {len(leg_rows)} lineas desde el asiento {desde_id}")
        return
    acc_map = _cuentas_por_codigo(pg)
    rows = [f for f in (_fila_asiento(r, acc_map) for r in leg_rows) if f]
    if not rows:
        return
    with pg.cursor() as cur:  # se compara por numero de linea y no por fecha: la fecha se cambia hacia atras
        cur.execute(
            "DELETE FROM general_ledger_entries WHERE company_id = %s AND origen_legacy LIKE 'legacy:%%' "
            "AND legacy_id > %s", (COMPANY_ID, desde_id))
        deleted = cur.rowcount
    n = upsert(pg, "general_ledger_entries", ASIENTO_COLS, rows)  # confirma tambien el borrado
    log(f"  contab_reciente: {n} lineas desde el asiento {desde_id} ({deleted} previas reemplazadas)")


def sync_contabilidad_ventana(pg, my):
    """Reglas 09-01, 09-02, 09-15: resincroniza assiento en ventana (altas, cambios, bajas) con GROUPO y FECHADOC.
    Trae por rango de PK desde un margen antes de la ventana, asi actualiza tambien las lineas que el legacy
    re-fecho hacia atras. Borra e inserta en una sola transaccion."""
    desde = contab_desde()
    with my.cursor() as cur:
        cur.execute("SELECT MIN(IDASIENTO) FROM assiento WHERE FECHA >= %s", (desde,))
        primero = cur.fetchone()[0]
    if primero is None:
        log(f"  contab_ventana: sin lineas desde {desde}, no se toca nada")
        return
    sql = ASIENTO_SELECT + "FROM assiento WHERE IDASIENTO > %s ORDER BY IDASIENTO LIMIT %s"
    leg_rows = [r for lote in _fetch_chunked_by_pk(my, sql, 0, start_pk=max(0, int(primero) - CONTAB_MARGEN_IDS))
                for r in lote]
    if DRY_RUN:
        log(f"  contab_ventana (DRY_RUN): {len(leg_rows)} lineas desde {desde}")
        return
    acc_map = _cuentas_por_codigo(pg)
    rows = [f for f in (_fila_asiento(r, acc_map) for r in leg_rows) if f]
    with pg.cursor() as cur:
        cur.execute(
            "DELETE FROM general_ledger_entries WHERE company_id = %s AND (id = ANY(%s) OR "
            "(fecha >= %s AND (origen_legacy LIKE 'legacy:%%' OR origen_legacy IN ('assiento', 'assiento1'))))",
            (COMPANY_ID, [r[0] for r in rows], desde),
        )
        deleted = cur.rowcount
    n = upsert(  # el commit de upsert confirma tambien el borrado
        pg, "general_ledger_entries", ASIENTO_COLS,
        rows,
    )
    log(f"  contab_ventana: {n} lineas sincronizadas, ventana desde {desde} ({deleted} previas reemplazadas)")


# ----------------------------------------------------------------------------
# V8: puntos de expedicion en uso (numeracion). No emite ni activa la emision.
# ----------------------------------------------------------------------------
def sync_puntos_emision(pg, my):
    """Deja en punto_emision_secuencias el proximo numero (ultimo del legacy + 1) de cada punto del timbrado
    vigente con documentos en el ultimo año. Solo avanza; repetible."""
    hoy = date.today()
    with my.cursor() as cur:
        cur.execute("SELECT TIPOCOMPROBANTE, PREFIJO, TIMBRADO FROM timbrados WHERE FINAL >= %s", (hoy,))
        timbrados = cur.fetchall()
    n = 0
    for (tipo_leg, prefijo, timbrado) in timbrados:
        pref = (txt_keep(prefijo) or "").zfill(9)  # serie(3) + establecimiento(3) + punto(3)
        if (txt_keep(tipo_leg) or "").upper() == "CREDITO":
            tipo, tabla, col = "nota_credito", "notacredito", "NUMNOTACRED"
        else:
            tipo, tabla, col = "factura", "fac_ventas", "NUMFAC"
        base = int(pref) * 10 ** 7
        with my.cursor() as cur:  # ultimo numero usado: rango sobre el indice del numero
            cur.execute(f"SELECT {col}, FECHA FROM {tabla} WHERE {col} BETWEEN %s AND %s ORDER BY {col} DESC LIMIT 1",
                        (base + 1, base + 9999999))
            r = cur.fetchone()
        fecha = safe_dt(r[1]) if r else None
        if not fecha or (hoy - fecha.date()).days > 365:
            continue
        proximo = int(r[0]) - base + 1
        est, punto = pref[3:6], pref[6:9]
        # El numero aprobado por la DNIT (dentro del CDC) puede adelantarse al del legacy: nunca repetir uno usado
        with pg.cursor() as cur:
            cur.execute("SELECT max(substr(cdc, 18, 7)::int) FROM sales WHERE company_id = %s AND fecha >= now() - interval '90 days' "
                        "AND cdc ~ '^[0-9]{44}$' AND substr(cdc, 1, 2) = %s AND substr(cdc, 12, 6) = %s",
                        (COMPANY_ID, "05" if tipo == "nota_credito" else "01", est + punto))
            proximo = max(proximo, (cur.fetchone()[0] or 0) + 1)
        log(f"  puntos_emision: {est}-{punto} {tipo} proximo {proximo}{' [DRY RUN]' if DRY_RUN else ''}")
        n += 1
        if DRY_RUN:
            continue
        with pg.cursor() as cur:
            cur.execute("UPDATE punto_emision_secuencias SET numero_actual = GREATEST(numero_actual, %s), updated_at = now() "
                        "WHERE company_id = %s AND establecimiento = %s AND punto_emision = %s AND tipo_documento = %s "
                        "AND timbrado_id IN (SELECT id FROM sifen_timbrados WHERE company_id = %s AND numero = %s)",
                        (proximo, COMPANY_ID, est, punto, tipo, COMPANY_ID, str(timbrado)))
            if cur.rowcount == 0:
                cur.execute("INSERT INTO punto_emision_secuencias (id, company_id, timbrado_id, establecimiento, "
                            "punto_emision, tipo_documento, numero_actual, numero_final, activo, created_at, updated_at) "
                            "SELECT %s, %s, id, %s, %s, %s, %s, 9999999, true, now(), now() FROM sifen_timbrados "
                            "WHERE company_id = %s AND numero = %s AND activo "
                            "ORDER BY (tipo_comprobante = %s) DESC, id LIMIT 1",
                            (uuid.uuid5(NS, f"punto:{timbrado}:{est}:{punto}:{tipo}"), COMPANY_ID, est, punto, tipo,
                             proximo, COMPANY_ID, str(timbrado), tipo))
                if cur.rowcount == 0:
                    log(f"  puntos_emision: falta el timbrado {timbrado} en InteliMarket, {est}-{punto} no se carga")
        pg.commit()
    return n


# ----------------------------------------------------------------------------
# Post-proceso: recalcular IVA solo de las ventas/notas/compras tocadas esta corrida
# ----------------------------------------------------------------------------
# Catalogo feestado del legacy. 0 (pendiente) y 5 (enviado) = firmado, sin respuesta de la DNIT guardada.
_ESTADO_FE = {1: "aprobado", 4: "aprobado", 2: "rechazado_legacy", 3: "rechazado_legacy", 6: "cancelado_legacy"}


def _sifen_estado_from_fe(estado, cdc):
    """Mapea estado de feenvios a sales.sifen_estado.
    IMPORTANTE: nunca devolver 'pendiente'/'error_envio'/'rechazado' para documentos
    legacy, para que scheduler.reintentar_pendientes nunca intente reemitirlos en Intelifact."""
    c = txt_keep(cdc, 50)
    if not c or c == "0":
        return None
    return _ESTADO_FE.get(int(estado or 0), "sin_respuesta")


def _refrescar_respuestas_sifen(pg, my, dias=45):
    """La respuesta de SIFEN llega despues de la firma: se releen las recientes, no solo las filas nuevas."""
    with my.cursor() as cur:
        cur.execute(
            "SELECT ESTADO, CDC FROM feenvios WHERE FECHA >= DATE_SUB(CURDATE(), INTERVAL %s DAY) "
            "AND ESTADO <> 0", (dias,))
        filas = cur.fetchall()
    por_estado = {}
    for estado, cdc in filas:
        est = _sifen_estado_from_fe(estado, cdc)
        if est and est != "sin_respuesta":
            por_estado.setdefault(est, []).append(txt_keep(cdc, 50))
    n = 0
    if DRY_RUN:
        return n
    with pg.cursor() as cur:
        for est, cdcs in por_estado.items():
            for tabla in ("sales", "credit_notes"):
                cur.execute(
                    f"UPDATE {tabla} SET sifen_estado = %s WHERE company_id = %s AND cdc = ANY(%s) "
                    "AND sifen_estado IS DISTINCT FROM %s", (est, COMPANY_ID, cdcs, est))
                n += cur.rowcount
    pg.commit()
    return n


def _parse_fechafirma(val):
    s = txt_keep(val, 50)
    if not s or s == "0":
        return None
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ASUNCION_TZ)
        return dt
    except ValueError:
        return None


def _apply_feenvios_batch(pg, rows):
    fac_updates = []
    nc_sales_updates = []
    nc_cn_updates = []
    max_id = 0
    for (fid, numfac, timb, cdc, tipo, estado, qr, cod_hash, fechafirma) in rows:
        max_id = max(max_id, fid)
        c = txt_keep(cdc, 50)
        if not c or c == "0":
            continue
        nf = txt_keep(numfac, 30)
        if not nf:
            continue
        est = _sifen_estado_from_fe(estado, c)
        timb_txt = txt_keep(timb, 20)
        qr_txt = txt_keep(qr, 1000)
        hash_txt = txt_keep(cod_hash, 100)
        ff = _parse_fechafirma(fechafirma)
        if tipo == 1 or nf.upper().startswith("NC"):
            nc_num = nf[2:].strip() if nf.upper().startswith("NC") else nf
            nc_sales_updates.append((c, timb_txt, qr_txt, hash_txt, est, ff, COMPANY_ID, nc_num))
            nc_cn_updates.append((c, timb_txt, qr_txt, hash_txt, est, ff, COMPANY_ID, nc_num, f"{nc_num}.0"))
        else:
            fac_updates.append((c, timb_txt, qr_txt, hash_txt, est, ff, COMPANY_ID, nf))

    if not DRY_RUN:
        with pg.cursor() as cur:
            if fac_updates:
                cur.executemany(
                    "UPDATE sales SET "
                    "cdc = %s, timbrado = COALESCE(%s, timbrado), link_qr = %s, "
                    "codigo_hash = %s, sifen_estado = %s, sifen_fecha_respuesta = %s "
                    "WHERE company_id = %s AND tipo_comprobante = 'factura' AND factura_numero = %s",
                    fac_updates,
                )
            if nc_sales_updates:
                cur.executemany(
                    "UPDATE sales SET "
                    "cdc = %s, timbrado = COALESCE(%s, timbrado), link_qr = %s, "
                    "codigo_hash = %s, sifen_estado = %s, sifen_fecha_respuesta = %s "
                    "WHERE company_id = %s AND tipo_comprobante = 'notacredito' AND factura_numero = %s",
                    nc_sales_updates,
                )
            if nc_cn_updates:
                cur.executemany(
                    "UPDATE credit_notes SET "
                    "cdc = %s, timbrado = COALESCE(%s, timbrado), link_qr = %s, "
                    "codigo_hash = %s, sifen_estado = %s, sifen_fecha_respuesta = %s "
                    "WHERE company_id = %s AND factura_numero IN (%s, %s)",
                    nc_cn_updates,
                )
        pg.commit()
    return max_id, len(fac_updates), len(nc_sales_updates)


def sync_sifen_datos(pg, my, full=FULL_RELOAD):
    """Regla 03-15: completa factura_numero, timbrado, cdc, link_qr, codigo_hash,
    sifen_estado y vendedor/IVA de notas de credito desde fac_ventas, notacredito y feenvios."""
    if full:
        # Paso A: factura_numero y timbrado en fac_ventas desde 2026-07-01
        with my.cursor() as cur:
            cur.execute("SELECT MIN(IDFACVENTAS) FROM fac_ventas WHERE FECHA >= '2026-07-01'")
            min_fv = cur.fetchone()[0] or 1
        fv_count, last_pk = 0, max(0, min_fv - 1)
        while True:
            with my.cursor() as cur:
                cur.execute(
                    "SELECT IDFACVENTAS, NUMFAC, TIMBRADO FROM fac_ventas "
                    "WHERE IDFACVENTAS > %s ORDER BY IDFACVENTAS LIMIT 2000", (last_pk,))
                batch = cur.fetchall()
            if not batch:
                break
            upd = []
            for (idfac, numfac, timb) in batch:
                nf_int = money(numfac)
                upd.append((str(nf_int) if nf_int > 0 else None, txt_keep(timb, 20), uuid.uuid5(NS, f"fac:{idfac}")))
            if not DRY_RUN and upd:
                with pg.cursor() as cur:
                    cur.executemany(
                        "UPDATE sales SET factura_numero = %s, timbrado = COALESCE(%s, timbrado) "
                        "WHERE id = %s AND (factura_numero IS DISTINCT FROM %s OR timbrado IS DISTINCT FROM COALESCE(%s, timbrado))",
                        [(nf, t, sid, nf, t) for (nf, t, sid) in upd],
                    )
                pg.commit()
            fv_count += len(batch)
            last_pk = int(batch[-1][0])
            if len(batch) < 2000:
                break
            time.sleep(0.05)
        log(f"  sifen (A fac_ventas): {fv_count} facturas verificadas desde 2026-07-01")

        # Paso B: notacredito desde 2026-07-01 -> sales (factura_numero, vendedor_codigo, IVA cabecera) + credit_notes nuevas
        with pg.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(numero::bigint), 0) FROM credit_notes WHERE numero ~ '^[0-9]+$'")
            max_cn_num = cur.fetchone()[0] or 0
        with my.cursor() as cur:
            cur.execute("SELECT MIN(IDNOTACREDITO) FROM notacredito WHERE FECHA >= '2026-07-01'")
            min_nc = cur.fetchone()[0] or 1
        nc_count, nc_ids_all, cn_new, last_pk = 0, [], 0, max(0, min_nc - 1)
        clientes_validos = {txt_keep(c, 15) for c in legacy_id_set(my, "clientes", "IDCLIENTES")}
        while True:
            with my.cursor() as cur:
                cur.execute(
                    "SELECT IDNOTACREDITO, IDCLIENTE, NUMNOTACRED, MONTO, FECHA, CONCEPTO, HORA, "
                    "IDVENDEDOR, IDFACVENTA, NUMFAC FROM notacredito "
                    "WHERE IDNOTACREDITO > %s ORDER BY IDNOTACREDITO LIMIT 2000", (last_pk,))
                batch = cur.fetchall()
            if not batch:
                break
            sales_upd = []
            cn_candidates = []
            batch_nc_uuids = []
            for (idnc, idcli, numnc, monto, fecha, concepto, hora, idvend, idfacventa, numfac) in batch:
                nc_int = money(numnc)
                nf_str = str(nc_int) if nc_int > 0 else None
                fac_ref = money(numfac)
                vend = txt_keep(idvend, 10)
                sid = uuid.uuid5(NS, f"nc:{idnc}")
                batch_nc_uuids.append(sid)
                nc_ids_all.append(idnc)
                obs = f"NC {nc_int} REF_FAC={fac_ref} IDFAC={idfacventa or 0} {txt_keep(concepto) or ''}".strip()[:500]
                sales_upd.append((nf_str, vend, obs, sid))
                if idnc > max_cn_num:
                    idc = txt_keep(idcli, 15)
                    cust_id = uuid.uuid5(NS, f"cli:{idc}") if (idc and idc in clientes_validos) else None
                    sale_ref_id = uuid.uuid5(NS, f"fac:{idfacventa}") if idfacventa else None
                    fdt = fecha_con_hora(fecha, hora) or datetime.now()
                    cn_candidates.append((
                        idnc, uuid.uuid5(NS, f"cn:{idnc}"), COMPANY_ID, cust_id, sale_ref_id,
                        str(idnc), nf_str, str(fac_ref) if fac_ref > 0 else None,
                        fdt, (txt_keep(concepto, 255) or "Nota de Crédito SIFEN"),
                        money(monto), vend,
                    ))
            if not DRY_RUN:
                with pg.cursor() as cur:
                    cur.executemany(
                        "UPDATE sales SET factura_numero = %s, vendedor_codigo = %s, observaciones = %s WHERE id = %s",
                        sales_upd,
                    )
                    if cn_candidates:
                        cur.execute(
                            "SELECT sale_id, "
                            "ABS(SUM(CASE WHEN iva_tasa=10 THEN iva_monto ELSE 0 END)), "
                            "ABS(SUM(CASE WHEN iva_tasa=5 THEN iva_monto ELSE 0 END)), "
                            "ABS(SUM(CASE WHEN iva_tasa=0 THEN total ELSE 0 END)) "
                            "FROM sale_items WHERE sale_id = ANY(%s) GROUP BY sale_id",
                            ([uuid.uuid5(NS, f"nc:{c[0]}") for c in cn_candidates],),
                        )
                        iva_by_nc = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}
                        cn_rows = []
                        for (idnc, cid, comp, cust_id, sale_ref_id, num_s, nf_str, ref_str, fdt, conc, mnt, vend) in cn_candidates:
                            i10, i5, ex = iva_by_nc.get(uuid.uuid5(NS, f"nc:{idnc}"), (0, 0, 0))
                            cn_rows.append((
                                cid, comp, cust_id, sale_ref_id, num_s, nf_str, ref_str,
                                fdt, conc, mnt, i10, i5, ex, "17090459", "emitido", vend,
                            ))
                        cur.executemany(
                            "INSERT INTO credit_notes "
                            "(id, company_id, customer_id, sale_id, numero, factura_numero, factura_referencia, "
                            "fecha, concepto, monto, iva_10, iva_5, exentas, timbrado, sifen_estado, vendedor_codigo) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                            "ON CONFLICT (id) DO NOTHING",
                            cn_rows,
                        )
                        cn_new += len(cn_rows)
                pg.commit()
            nc_count += len(batch)
            last_pk = int(batch[-1][0])
            if len(batch) < 2000:
                break
            time.sleep(0.05)
        recalcular_iva(pg, set(), set(nc_ids_all), set())
        log(f"  sifen (B notacredito): {nc_count} NCs actualizadas + IVA cabecera, {cn_new} filas nuevas en credit_notes")

        # Paso C: feenvios desde 2026-07-01
        with my.cursor() as cur:
            cur.execute("SELECT MIN(IdFEENVIOS) FROM feenvios WHERE FECHA >= '2026-07-01'")
            min_fe = cur.fetchone()[0] or 1
        max_id, tot_f, tot_nc, last_pk = 0, 0, 0, max(0, min_fe - 1)
        while True:
            with my.cursor() as cur:
                cur.execute(
                    "SELECT IdFEENVIOS, NUMFAC, NUMEROTIMBRADO, CDC, TIPO, ESTADO, LINKQR, CODIGOHASH, FECHAFIRMA "
                    "FROM feenvios WHERE IdFEENVIOS > %s ORDER BY IdFEENVIOS LIMIT 2000", (last_pk,))
                batch = cur.fetchall()
            if not batch:
                break
            b_max, nf_cnt, nnc_cnt = _apply_feenvios_batch(pg, batch)
            max_id = max(max_id, b_max)
            tot_f += nf_cnt
            tot_nc += nnc_cnt
            last_pk = int(batch[-1][0])
            if len(batch) < 2000:
                break
            time.sleep(0.05)
        log(f"  sifen (C feenvios FULL): {tot_f} facturas, {tot_nc} NCs (max IdFEENVIOS={max_id})")
        if max_id:
            set_watermark(pg, "sifen_feenvios", last_id=max_id)
        return max_id

    cambios = _refrescar_respuestas_sifen(pg, my)
    if cambios:
        log(f"  sifen: {cambios} documentos con respuesta nueva")
    last_id, _ = get_watermark(pg, "sifen_feenvios")
    with my.cursor() as cur:
        cur.execute(
            "SELECT IdFEENVIOS, NUMFAC, NUMEROTIMBRADO, CDC, TIPO, ESTADO, LINKQR, CODIGOHASH, FECHAFIRMA "
            "FROM feenvios WHERE IdFEENVIOS > %s ORDER BY IdFEENVIOS", (last_id,))
        legacy_rows = cur.fetchall()
    if not legacy_rows:
        log("  sifen (feenvios): sin filas nuevas")
        return last_id
    max_id, tot_f, tot_nc = _apply_feenvios_batch(pg, legacy_rows)
    log(f"  sifen (feenvios): {tot_f} facturas, {tot_nc} NCs (ID {last_id} -> {max_id})")
    set_watermark(pg, "sifen_feenvios", last_id=max_id)
    return max_id


def recalcular_iva(pg, sale_ids, nota_ids=None, purchase_ids=None):
    if not sale_ids and not nota_ids and not purchase_ids:
        return
    if DRY_RUN:
        log("  [dry-run] saltando recálculo de IVA")
        return
    with pg.cursor() as cur:
        ids = [uuid.uuid5(NS, f"fac:{i}") for i in (sale_ids or set())] + \
              [uuid.uuid5(NS, f"nc:{i}") for i in (nota_ids or set())]
        for ch in _chunks(ids, 5000):
            cur.execute("""
                WITH l AS (  -- las facturas de servicio (tipo 6) traen el SUBTOTAL del renglón en 0: vale cantidad por precio
                  SELECT sale_id, iva_tasa, CASE WHEN en_cero THEN bruto ELSE total END AS total,
                         CASE WHEN en_cero THEN ROUND(bruto * iva_tasa / (100 + iva_tasa)) ELSE iva_monto END AS iva_monto
                  FROM (SELECT i.sale_id, i.iva_tasa, i.total, i.iva_monto, ROUND(i.cantidad * i.precio_unitario) AS bruto,
                               SUM(i.total) OVER f = 0 AND ABS(SUM(ROUND(i.cantidad * i.precio_unitario)) OVER f - v.total) <= 5 AS en_cero
                        FROM sale_items i JOIN sales v ON v.id = i.sale_id WHERE i.sale_id = ANY(%s) WINDOW f AS (PARTITION BY i.sale_id)) x),
                a AS (
                  SELECT sale_id,
                    SUM(CASE WHEN iva_tasa=10 THEN total ELSE 0 END) t10,
                    SUM(CASE WHEN iva_tasa=10 THEN iva_monto ELSE 0 END) i10,
                    SUM(CASE WHEN iva_tasa=5  THEN total ELSE 0 END) t5,
                    SUM(CASE WHEN iva_tasa=5  THEN iva_monto ELSE 0 END) i5,
                    SUM(CASE WHEN iva_tasa=0  THEN total ELSE 0 END) tex
                  FROM l GROUP BY sale_id)
                UPDATE sales s SET
                  base_gravada_10 = a.t10 - a.i10, iva_10 = a.i10,
                  base_gravada_5  = a.t5  - a.i5,  iva_5  = a.i5,
                  base_exenta     = a.tex
                FROM a WHERE s.id = a.sale_id
            """, (ch,))
        # Compras: el IVA sale de la cabecera del legacy (sync_compras), no de las lineas
        # (~16% de item_compras no marca GRAV10/GRAV5/EXENTAS).
    pg.commit()
    log("  IVA de cabeceras recalculado")


# ----------------------------------------------------------------------------
# Viajes de reparto + cajas de cobrador (piloto de trips / route_sessions)
#
# Legacy: cajas (una por carga/salida) -> rescamion (camion, chofer, km) + fac_resumen (carga:
# peso, monto) -> fac_ventas.ID_CAJA (facturas del viaje); cajaautoriza = rendicion autorizada;
# cobros*.ID_CAJAS = lo cobrado contra esa caja. IM tiene UNA sesion y UN viaje por
# (cobrador, fecha) (UNIQUE), asi que varias cajas del mismo cobrador y dia se consolidan.
# Ventana: 60 dias (VIAJES_DESDE=YYYY-MM-DD para fijarla) en la primera corrida; despues se
# reprocesan los ultimos ~600 IDCAJA (cajas abiertas que cierran despues). Todas las consultas
# al legacy son por rango de PK/indice (IDCAJA, ID_CAJA, ID_CAJAS), nunca por fecha sola.
# No pisa lo que IM maneja: filas ya existentes en estado terminal se saltan.
# ----------------------------------------------------------------------------
VIAJES_REVISAR = 600  # IDCAJA hacia atras en corridas incrementales (~14 dias)


def _chunks(seq, n=5000):
    seq = list(seq)
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _estados(pg, table, ids):
    """{id: estado} de filas ya existentes en Postgres (para no pisar lo que IM ya maneja)."""
    out = {}
    for ch in _chunks(ids):
        with pg.cursor() as cur:
            cur.execute(f"SELECT id, estado FROM {table} WHERE id = ANY(%s)", (ch,))
            out.update(dict(cur.fetchall()))
    return out


def _ocupados(pg, table, desde):
    """{(cobrador_id, fecha): id} ya existentes (cualquier origen) — UNIQUE (company, cobrador, fecha)."""
    with pg.cursor() as cur:
        cur.execute(f"SELECT cobrador_id, fecha, id FROM {table} WHERE company_id = %s AND fecha >= %s",
                    (COMPANY_ID, desde))
        return {(r[0], r[1]): r[2] for r in cur.fetchall()}


def _rango(my, sql, lo, hi):
    with my.cursor() as cur:
        cur.execute(sql, (lo, hi))
        return cur.fetchall()


def _primer_idcaja(my, desde):
    """Menor IDCAJA cuya FECHA >= desde, por biseccion sobre la PK (cada sondeo es 1 fila)."""
    with my.cursor() as cur:
        cur.execute("SELECT MAX(IDCAJA) FROM cajas")
        hi = cur.fetchone()[0] or 0
        lo = 0
        while lo < hi:
            mid = (lo + hi) // 2
            cur.execute("SELECT FECHA FROM cajas WHERE IDCAJA >= %s ORDER BY IDCAJA LIMIT 1", (mid,))
            r = cur.fetchone()
            f = safe_dt(r[0]) if r else None
            if r and f and f.date() >= desde:
                hi = mid
            else:
                lo = mid + 1
    return max(1, lo - 300)  # margen: IDCAJA no es perfectamente monotono con FECHA


def make_func_resolver(pg, my):
    """Codigo de funcionario legacy -> users.id (users.email = CI, como en create_accounts.py);
    si no tiene usuario, uuid5 determinista (no se crean usuarios aca)."""
    with my.cursor() as cur:
        cur.execute("SELECT IDFUNCIONARIO, CI_NUMERO FROM funcionarios")
        ci = {txt_keep(c, 10): txt_keep(n) for c, n in cur.fetchall()}
    with pg.cursor() as cur:
        cur.execute("SELECT email, id FROM users")
        users = dict(cur.fetchall())

    def resolve(code):
        code = txt_keep(code, 10)
        if not code:
            return None
        return users.get(ci.get(code)) or uuid.uuid5(NS, f"func:{code}")
    return resolve


def persona_resolver(pg, my):
    """Como make_func_resolver, pero 0 es «sin asignar»."""
    resolve = make_func_resolver(pg, my)
    return lambda code: resolve(code) if str(code or "0").strip() != "0" else None


def sync_cobradores(pg, my):
    """Regla 05-18: cobrador de la ficha del cliente (CODCOBRADOR); lo heredan sus documentos nuevos."""
    persona = persona_resolver(pg, my)
    with my.cursor() as cur:
        cur.execute("SELECT IDCLIENTES, CODCOBRADOR FROM clientes")
        filas = [(uuid.uuid5(NS, f"cli:{txt_keep(c, 15)}"), persona(q)) for c, q in cur.fetchall() if txt_keep(c, 15)]
    if DRY_RUN:
        return
    with pg.cursor() as cur:
        cur.execute("CREATE TEMP TABLE _cobr (id uuid PRIMARY KEY, q uuid) ON COMMIT DROP")
        cur.executemany("INSERT INTO _cobr VALUES (%s, %s) ON CONFLICT DO NOTHING", filas)
        cur.execute("UPDATE customers c SET cobrador_id = t.q FROM _cobr t WHERE c.id = t.id AND c.company_id = %s AND c.cobrador_id IS DISTINCT FROM t.q", (COMPANY_ID,))
        n = cur.rowcount
    pg.commit()
    log(f"  cobrador de los clientes: {n} cambios de {len(filas)}")


# Carga sin cobrador (IDCOBRADOR=0 en el legacy). cobrador_id es NOT NULL en route_sessions/trips y no es FK:
# el uuid nulo no corresponde a ningun usuario (la pantalla muestra el nombre vacio) y no exige tocar el esquema.
SIN_COBRADOR = uuid.UUID(int=0)


def ventana_cajas(pg, my):
    """Cajas a procesar en esta corrida: dict por IDCAJA (incluye las cargas sin cobrador)."""
    from datetime import timedelta
    last_id, _ = get_watermark(pg, "viajes")
    desde = (date.fromisoformat(os.environ["VIAJES_DESDE"]) if os.getenv("VIAJES_DESDE")
             else date.today() - timedelta(days=60))
    lo = _primer_idcaja(my, desde) if (not last_id or os.getenv("VIAJES_DESDE") or "--recalc-cajas" in sys.argv) else max(1, last_id - VIAJES_REVISAR)
    with my.cursor() as cur:
        cur.execute(
            "SELECT IDCAJA, IDFUNCIONARIO, IDCOBRADOR, FECHA, CIERE, ARENDIR, FECCIERE, OBSERVACION, SURCUSAL "
            "FROM cajas WHERE IDCAJA >= %s ORDER BY IDCAJA", (lo,))
        rows = cur.fetchall()
    cajas = []
    for (idcaja, func, cobr, fecha, ciere, arendir, fcierre, obs, sucursal) in rows:
        f = safe_dt(fecha)
        if not f or f.date() < desde:
            continue
        cajas.append(dict(id=idcaja, func=func, cobr=(txt(cobr) or "")[:10] or None, fecha=f.date(), ciere=bool(ciere),
                          arendir=money(arendir), fcierre=safe_dt(fcierre), obs=txt(obs),
                          sucursal=str(sucursal or "1").strip()[:20] or "1"))
    if last_id and cajas and not os.getenv("VIAJES_DESDE") and "--recalc-cajas" not in sys.argv:  # incremental: el primer dia puede estar partido por el limite de IDCAJA
        fmin = min(c["fecha"] for c in cajas)
        cajas = [c for c in cajas if c["fecha"] > fmin]
    sin_cobr = [c for c in cajas if not c["cobr"]]
    if sin_cobr:
        log(f"  viajes: {len(sin_cobr)} cargas sin cobrador asignado (IDCOBRADOR=0, Gs. "
            f"{sum(c['arendir'] for c in sin_cobr):,}) se importan sin cobrador")
    return {c["id"]: c for c in cajas}, (last_id, lo, desde)


def sync_camiones(pg, my):
    with my.cursor() as cur:
        cur.execute("SELECT IDCAMIONES, MARCA, MODELO, CHAPA, CAPACIAD, OBSERVACION FROM camiones")
        legacy_rows = cur.fetchall()
    with pg.cursor() as cur:
        cur.execute("SELECT patente, id FROM trip_vehicles WHERE company_id = %s", (COMPANY_ID,))
        usadas = dict(cur.fetchall())
    rows, patente_de = [], {}
    for (cid, marca, modelo, chapa, cap, obs) in sorted(legacy_rows):
        vid = uuid.uuid5(NS, f"camion:{cid}")
        pat = (txt_keep(chapa, 15) or "").upper()
        if pat in ("", "0", "."):
            pat = f"LEG-{cid}"
        if usadas.get(pat, vid) != vid:  # chapa repetida en el legacy (ej. OAL 707) o ya creada en IM
            pat = f"{pat[:10]}-{cid}"
        usadas[pat] = vid
        patente_de[cid] = pat
        # CAPACIAD mezcla toneladas (<=40) y kg: se normaliza a kg; 0 = sin dato
        cap = float(cap or 0)
        kg = cap * 1000 if 0 < cap <= 40 else cap
        desc = " ".join(p for p in (txt(marca), txt(modelo), f"({txt(obs)})" if txt(obs) else None) if p)
        rows.append((vid, COMPANY_ID, pat, desc[:100] or None, Decimal(str(kg)).quantize(Decimal("0.01")), True))
    n = upsert(pg, "trip_vehicles", ["id", "company_id", "patente", "descripcion", "max_weight_kg", "activo"], rows)
    log(f"  camiones: {n} filas (resync completo)")
    return patente_de


def _numdoc(v):
    """NUMFAC/NUMERO del legacy vienen como double o varchar: se normalizan a texto para cruzarlos."""
    try:
        return str(int(float(v)))
    except (TypeError, ValueError):
        return (txt_keep(v) or "").strip()


_BANCO = ("BCO", "BANCO", "GNB", "INTERFISA", "B.N.F", "CTA.CTE", "CTA CTE", "CTA.", "FAMILIAR", "ITAU", "SUDAMERIS")


def tipo_asiento(dh, extra):
    """cajaassiento: DH=1 es un ingreso; DH=0 sale de la caja: deposito si la cuenta es un banco, gasto si no."""
    if dh == 1:
        return "otro_ingreso"
    return "deposito" if any(b in (extra or "").upper() for b in _BANCO) else "gasto"


def leer_cajas_legacy(my, lo, hi):
    """Todo lo que cierra una caja en el sistema viejo, por rango de IDCAJA (solo PK/indices ID_CAJA*).
    Devuelve {idcaja: dict(mov=componentes de calcular_rendicion, items=[...], efectivo/cheques=lo entregado,
    faltante=lo que el legacy carga al funcionario en cta_cte_funcionarios)}. Ver 'Como cierra una caja' en el spec."""
    r = lambda sql: _rango(my, sql, lo, hi)
    cajas = {}

    def caja(i):
        return cajas.setdefault(i, dict(mov={}, items=[], efectivo=0, cheques=0, faltante=0))

    def suma(i, k, m):
        mv = caja(i)["mov"]
        mv[k] = mv.get(k, 0) + m

    # ── Fuente de verdad de rendición (04-06 / 04-07): tabla `movimiento` del legacy ──
    # Evita el doble conteo de cheques (antes sumaba cheques_recibidos + cheques_al_dia + cobroschequesrecibidos).
    _MOV_MAP_1 = {
        "mercaderias en transito ventas": ("facturas", None),
        "ventas": ("facturas", None),
        "cobros facturas": ("cobros", "cobro"),
        "cobros cheques a plazo": ("cobros_cheques_plazo", "cobro_cheque_plazo"),
        "cobros cheques devueltos": ("cobros_cheques_devueltos", "cobro_cheque_devuelto"),
        "cobros pagares": ("cobros_pagares", "cobro_pagare"),
        "otros ingresos": ("otros_ingresos", "otro_ingreso"),
    }
    _MOV_MAP_0 = {
        "factura firmada": ("credito", "credito"),
        "devoluciones": ("devoluciones", "devolucion"),
        "otros egresos": ("gastos", "gasto"),
        "pagares": ("pagares", "pagare_entregado"),
        "cheques devueltos": ("cheques_devueltos", "cheque_devuelto"),
        "pagosproveedores": ("pagos_proveedores", "pago_proveedor"),
        "anticipos/personales": ("anticipos", "anticipo"),
    }
    for (idc, ctrl, conc, m) in r(
        "SELECT IDCAJA, CONTROL, CONCEPTO, SUM(MONTO) FROM movimiento "
        "WHERE IDCAJA BETWEEN %s AND %s GROUP BY IDCAJA, CONTROL, CONCEPTO"
    ):
        val = int(gs(m))
        if not val:
            continue
        c_raw = (conc or "").strip()
        c_key = c_raw.lower()
        if int(ctrl or 0) == 1:
            mapped = _MOV_MAP_1.get(c_key)
            if mapped:
                suma(idc, mapped[0], val)
                if mapped[1]:
                    caja(idc)["items"].append((mapped[1], f"mov:{idc}:{ctrl}:{c_raw}", c_raw[:50], val, "movimiento", None))
        else:
            if c_key == "efectivo":
                caja(idc)["efectivo"] += val
            elif c_key in ("cheques al dia", "cheques a plazo"):
                caja(idc)["cheques"] += val
            else:
                mapped = _MOV_MAP_0.get(c_key)
                if mapped:
                    suma(idc, mapped[0], val)
                    if mapped[1]:
                        caja(idc)["items"].append((mapped[1], f"mov:{idc}:{ctrl}:{c_raw}", c_raw[:50], val, "movimiento", None))
    # faltante (DEBITOCREDITO=0) o sobrante (1) que el legacy carga al funcionario
    for idc, m, dc in r("SELECT ID_CAJA, MONTO, DEBITOCREDITO FROM cta_cte_funcionarios WHERE ID_CAJA BETWEEN %s AND %s"):
        caja(idc)["faltante"] += int(gs(m)) * (1 if not dc else -1)
    return cajas


def limpiar_formato_antiguo(pg, cajas):
    """Antes habia una sesion por (cobrador, fecha) con ids uuid5 'rsesion:<cobr>:<fecha>': se borran las que el sync
    habia creado en esta ventana (sus liquidaciones/items caen en cascada); las nuevas son una por caja."""
    viejas = {(c["cobr"], c["fecha"]) for c in cajas.values() if c["cobr"]}
    sids = [uuid.uuid5(NS, f"rsesion:{c}:{f.isoformat()}") for c, f in viejas]
    n = 0
    for ch in _chunks(sids, 2000):
        if DRY_RUN:
            continue
        with pg.cursor() as cur:
            cur.execute("DELETE FROM route_liquidations WHERE route_session_id = ANY(%s)", (ch,))
            cur.execute("UPDATE trips SET route_session_id = NULL WHERE route_session_id = ANY(%s)", (ch,))
            cur.execute("DELETE FROM route_sessions WHERE id = ANY(%s) AND legacy_caja_id IS NULL", (ch,))
            n += cur.rowcount
        pg.commit()
    if n:
        log(f"  cajas_ruta: {n} sesiones del formato antiguo (por cobrador+dia) reemplazadas")


def sync_cajas_ruta(pg, my, cajas, resolve, recalc: bool = False):
    """Una route_session por CAJA/SALIDA (cajas.IDCAJA). Con recalc=True reescribe liquidaciones migradas (no nativas)."""
    if not cajas:
        log("  cajas_ruta: sin cajas nuevas")
        return {}
    from api.src.ruta_caja.rendicion import calcular_rendicion
    lo, hi = min(cajas), max(cajas)
    leg = leer_cajas_legacy(my, lo, hi)
    autor = {r[0]: r[1:] for r in _rango(
        my, "SELECT IDCAJA, PAGARES, DESCUENTOS, AUTOR, FECHA FROM cajaautoriza WHERE IDCAJA BETWEEN %s AND %s", lo, hi)}
    pagares = _rango(my, "SELECT IDCOBROS, ID_CAJAS, IDCLIENTES, NUMEDOCU, MONTO FROM cobrospagares "
                         "WHERE ID_CAJAS BETWEEN %s AND %s", lo, hi)
    cheques = _rango(my, "SELECT IDCOBROS, ID_CAJAS, IDCLIENTES, NOCHEQUE, MONTO FROM cobroschequesrecibidos "
                         "WHERE ID_CAJAS BETWEEN %s AND %s", lo, hi)
    limpiar_formato_antiguo(pg, cajas)
    sid_de = {i: uuid.uuid5(NS, f"rsesion:caja:{i}") for i in cajas}
    ya = _estados(pg, "route_sessions", list(sid_de.values()))

    sess, liq, saltadas = [], [], 0
    for i, c in cajas.items():
        if ya.get(sid_de[i], "abierta") != "abierta":
            saltadas += 1  # sesion ya cerrada (por el sync o por IM): no se toca
            continue
        cu = resolve(c["cobr"]) or SIN_COBRADOR
        sess.append((sid_de[i], COMPANY_ID, cu, None, c["fecha"], "cerrada" if c["ciere"] else "abierta", 0,
                     datetime.combine(c["fecha"], datetime.min.time()), (c["fcierre"] if c["ciere"] else None),
                     resolve(c["func"]) or cu, i, c.get("sucursal", "1"), c["arendir"]))
    n_s = upsert(pg, "route_sessions", ["id", "company_id", "cobrador_id", "route_id", "fecha", "estado",
                                        "fondo_inicial", "opened_at", "closed_at", "created_by", "legacy_caja_id", "sucursal", "monto_a_rendir"], sess)
    nuevas_sid = {r[0] for r in sess}
    if not DRY_RUN:  # en Columbia la sucursal se corrige tambien en las ya cerradas (04-22)
        with pg.cursor() as cur:
            cur.executemany("UPDATE route_sessions s SET sucursal=%s WHERE s.id=%s AND s.sucursal<>%s AND NOT EXISTS "
                            "(SELECT 1 FROM route_liquidations l WHERE l.route_session_id=s.id AND l.global_closing_id IS NOT NULL)",
                            [(c["sucursal"], sid_de[i], c["sucursal"]) for i, c in cajas.items() if c.get("sucursal")])
        pg.commit()

    liq_de, items = {}, []
    for i, c in cajas.items():
        if not c["ciere"] or (not recalc and sid_de[i] not in nuevas_sid):
            continue
        d = leg.get(i) or dict(mov={}, items=[], efectivo=0, cheques=0)
        a = autor.get(i, (0, 0, 0, None))
        lid = liq_de[i] = uuid.uuid5(NS, f"rliq:caja:{i}")
        total = calcular_rendicion(d["mov"])
        liq.append((lid, sid_de[i], d["efectivo"], d["cheques"], money(a[0]), 0, money(a[1]),
                    total["total"], total["cobros"], "autorizada",
                    f"Legacy caja {i}" + (f" | {c['obs']}" if c["obs"] else ""),
                    safe_dt(a[3]) or c["fcierre"]))
        for (tipo, iid, num, m, banco, cli) in d["items"]:
            items.append((uuid.uuid5(NS, f"rliqitem:{tipo}:{iid}"), lid, tipo, num, banco, m,
                          uuid.uuid5(NS, f"cli:{txt_keep(cli, 15)}") if txt_keep(cli, 15) else None))
    for tipo, filas in (("cheque", cheques), ("pagare", pagares)):
        for (iid, idc, cli, num, m) in filas:
            if idc in liq_de:
                items.append((uuid.uuid5(NS, f"rliqitem:{tipo}:{iid}"), liq_de[idc], tipo,
                              (txt_keep(num, 50) or str(iid)), None, money(m),
                              uuid.uuid5(NS, f"cli:{txt_keep(cli, 15)}") if txt_keep(cli, 15) else None))
    if not recalc:
        existentes = _estados(pg, "route_liquidations", list(liq_de.values()))  # una liquidacion existente no se reescribe
        liq = [r for r in liq if r[0] not in existentes]
    else:
        for ch in _chunks(list(liq_de.values()), 1000):
            if not DRY_RUN:
                with pg.cursor() as cur:
                    cur.execute("DELETE FROM route_liquidation_items WHERE liquidation_id = ANY(%s)", (ch,))
                pg.commit()
    n_l = upsert(pg, "route_liquidations", ["id", "route_session_id", "efectivo_declarado", "cheques_declarado",
                                            "pagares_declarado", "nc_aplicadas", "descuentos_autorizados",
                                            "efectivo_esperado", "total_cobrado_ar", "estado", "observaciones",
                                            "fecha_autorizacion"], liq)
    nuevas = {r[0] for r in liq}
    n_i = upsert(pg, "route_liquidation_items", ["id", "liquidation_id", "tipo", "numero", "banco", "monto", "customer_id"],
                 [r for r in items if r[1] in nuevas])
    log(f"  cajas_ruta: {len(cajas)} cajas -> {n_s} route_sessions (una por caja), {n_l} route_liquidations, {n_i} items"
        f"{', ' + str(saltadas) + ' sesiones saltadas (ya cerradas)' if saltadas else ''}")
    return sid_de


def _tripulacion_viajes(pg, my, resolve, de_viaje):
    """Chofer y ayudante de cada viaje (11-07), tambien en los ya cerrados. No pisa lo cargado en InteliMarket."""
    with my.cursor() as cur:
        cur.execute("SELECT IDFUNCIONARIO, NOMBRE, APELLIDO FROM funcionarios")
        nombres = {txt_keep(i, 10): " ".join(x for x in (txt(n), txt(a)) if x)[:100] for i, n, a in cur.fetchall()}
    filas = []
    for tid, par in de_viaje.items():
        chofer, ayudante = (c if c in nombres else None for c in (txt_keep(p, 10) for p in par or (None, None)))
        if chofer or ayudante:
            filas.append((resolve(chofer), nombres.get(chofer), resolve(ayudante), nombres.get(ayudante), tid))
    if DRY_RUN or not filas:
        return
    with pg.cursor() as cur:
        cur.executemany("UPDATE trips SET chofer_id=%s, chofer_nombre=%s, ayudante_id=%s, ayudante_nombre=%s "
                        "WHERE id=%s AND chofer_nombre IS NULL AND ayudante_nombre IS NULL", filas)
    pg.commit()
    log(f"  chofer y ayudante de los viajes: {len(filas)} revisados")


def sync_viajes(pg, my, cajas, resolve, patente_de, sesiones):
    """rescamion + fac_resumen -> trips (1 por cobrador+fecha); fac_ventas.ID_CAJA -> trip_stops (1 por factura)
    con un sales_order 'facturado' por factura (trip_stops lo exige) y sus items desde sale_items."""
    if not cajas:
        return
    lo, hi = min(cajas), max(cajas)
    res = {}
    tripulacion = {}  # caja -> (chofer, ayudante) de su primera carga
    for (idc, cam, km_s, km_l, chofer, ayudante) in _rango(
            my, "SELECT IDCAJA, IDCAMION, KILOMSALIDA, KILOMLLEGADA, IDCHOFER, IDADJUDANTE FROM rescamion "
                "WHERE IDCAJA BETWEEN %s AND %s ORDER BY Id_RESCAMION", lo, hi):
        res.setdefault(idc, []).append((cam, km_s or 0, km_l or 0))
        tripulacion.setdefault(idc, (chofer, ayudante))
    peso = {}
    for (idc, p) in _rango(my, "SELECT IDCAJA, PESO FROM fac_resumen WHERE IDCAJA BETWEEN %s AND %s", lo, hi):
        peso[idc] = peso.get(idc, 0) + float(p or 0)
    facs = {}
    for (idf, idc) in _rango(my, "SELECT IDFACVENTAS, ID_CAJA FROM fac_ventas WHERE ID_CAJA BETWEEN %s AND %s", lo, hi):
        facs.setdefault(idc, []).append(idf)

    grupos = {}
    for c in cajas.values():
        if c["id"] in res or c["arendir"] > 0:  # carga sin rescamion: viaje 'SIN-CAMION' (sus facturas deben rendir)
            # sin cobrador no se consolida: un viaje por caja
            grupos.setdefault((c["cobr"] or f"caja:{c['id']}", c["fecha"]), []).append(c)
    ocupados = _ocupados(pg, "trips", min((k[1] for k in grupos), default=date.today()))
    tid_de = {k: uuid.uuid5(NS, f"trip:{k[0]}:{k[1].isoformat()}") for k in grupos}
    ya = _estados(pg, "trips", list(tid_de.values()))

    trips, plan, multi_camion, cerrados = [], [], 0, {}
    for k, cs in grupos.items():
        tid, cu = tid_de[k], (resolve(cs[0]["cobr"]) or SIN_COBRADOR)
        ajeno = None if cu == SIN_COBRADOR else ocupados.get((cu, k[1]))
        if (ajeno and ajeno != tid) or ya.get(tid, "en_ruta") not in ("en_ruta", "completado"):
            continue
        rs = [r for c in cs for r in res.get(c["id"], [])] or [(0, 0, 0)]
        cam = rs[0][0]
        if len({r[0] for r in rs}) > 1:
            multi_camion += 1  # el legacy usa >1 camion ese dia: IM solo guarda el del primer viaje
        mismos = [r for r in rs if r[0] == cam]
        completo = all(c["ciere"] for c in cs)
        kilos = Decimal(str(round(sum(peso.get(c["id"], 0) for c in cs), 2)))
        plan.append((tid, completo, [f for c in cs for f in facs.get(c["id"], [])]))
        if ya.get(tid) == "completado":  # el viaje no se toca, pero al cobrador le abren más cajas ese mismo día: sus facturas entran igual
            cerrados[tid] = kilos
            continue
        trips.append((tid, COMPANY_ID, cu, patente_de.get(cam) or "SIN-CAMION", k[1],
                      "completado" if completo else "en_ruta", min(r[1] for r in mismos), max(r[2] for r in mismos),
                      kilos,
                      sesiones.get(min(c["id"] for c in cs)), resolve(cs[0]["func"]) or cu))
    n_t = upsert(pg, "trips", ["id", "company_id", "cobrador_id", "patente", "fecha", "estado", "km_salida",
                               "km_llegada", "peso_total_kg", "route_session_id", "despachante_id"], trips)
    _tripulacion_viajes(pg, my, resolve, {tid_de[k]: next((tripulacion[c["id"]] for c in cs if c["id"] in tripulacion), None) for k, cs in grupos.items()})

    # de los viajes ya completados solo se agregan las paradas que faltan o quedaron pendientes
    paradas = _estados(pg, "trip_stops", [uuid.uuid5(NS, f"tstop:{f}") for t, _c, fs in plan if t in cerrados for f in fs])
    plan = [(t, comp, [f for f in fs if t not in cerrados or paradas.get(uuid.uuid5(NS, f"tstop:{f}"), "pendiente") == "pendiente"]) for t, comp, fs in plan]
    if cerrados and not DRY_RUN:
        with pg.cursor() as cur:
            cur.executemany("UPDATE trips SET peso_total_kg = %s WHERE id = %s AND COALESCE(peso_total_kg, 0) < %s", [(k, t, k) for t, k in cerrados.items()])
        pg.commit()
    sale_ids = {uuid.uuid5(NS, f"fac:{f}"): f for _t, _c, fs in plan for f in fs}
    ventas = {}
    for ch in _chunks(sale_ids):
        with pg.cursor() as cur:
            cur.execute("SELECT id, customer_id, fecha, condicion, total, vendedor_codigo FROM sales "
                        "WHERE id = ANY(%s)", (ch,))
            ventas.update({r[0]: r[1:] for r in cur.fetchall()})
    so, soi, stops, sti, sin_venta = [], [], [], [], 0
    for tid, completo, fs in plan:
        for orden, idf in enumerate(sorted(fs), 1):
            vid = uuid.uuid5(NS, f"fac:{idf}")
            v = ventas.get(vid)
            if not v or not v[0]:  # factura no migrada o sin cliente (trip_stops.customer_id es NOT NULL)
                sin_venta += 1
                continue
            cust, fecha, cond, total, vend = v
            oid = uuid.uuid5(NS, f"so_fac:{idf}")
            sid = uuid.uuid5(NS, f"tstop:{idf}")
            so.append((oid, COMPANY_ID, cust, f"F{idf}", fecha, "facturado", cond, total, total, vid,
                       "legacy_viaje", vend))
            stops.append((sid, tid, oid, cust, orden, "entregado" if completo else "pendiente"))
    for ch in _chunks({r[9] for r in so}):
        with pg.cursor() as cur:
            cur.execute("SELECT id, sale_id, product_id, cantidad, precio_unitario, iva_tasa, iva_monto, total "
                        "FROM sale_items WHERE sale_id = ANY(%s)", (ch,))
            for (iid, sale_id, prod, cant, prec, tasa, ivam, tot) in cur.fetchall():
                oid = uuid.uuid5(NS, f"so_fac:{sale_ids[sale_id]}")
                soi.append((uuid.uuid5(NS, f"soi:{iid}"), oid, prod, cant, cant, prec, tasa, ivam, tot, iid))
    entregado = {s[2] for s in stops if s[5] == "entregado"}
    stop_de = {s[2]: s[0] for s in stops}
    for (iid_, oid, prod, cant, cant_f, prec, tasa, ivam, tot, sale_item) in soi:
        sti.append((uuid.uuid5(NS, f"tsi:{sale_item}"), stop_de[oid], iid_, prod, cant,
                    cant if oid in entregado else 0))
    upsert(pg, "sales_orders", ["id", "company_id", "customer_id", "numero", "fecha", "estado", "condicion",
                                "subtotal", "total", "sale_id", "origen", "vendedor_codigo"], so)
    upsert(pg, "sales_order_items", ["id", "order_id", "product_id", "cantidad", "cantidad_facturada",
                                     "precio_unitario", "iva_tasa", "iva_monto", "total"],
           [r[:9] for r in soi])
    upsert(pg, "trip_stops", ["id", "trip_id", "sales_order_id", "customer_id", "orden_visita", "estado"], stops)
    upsert(pg, "trip_stop_items", ["id", "stop_id", "sales_order_item_id", "product_id", "cantidad_asignada",
                                   "cantidad_entregada"], sti)
    # si una carga que estaba sin cobrador ya lo tiene, sus paradas pasaron a otro viaje: borrar el vacio
    sueltos = [uuid.uuid5(NS, f"trip:caja:{c['id']}:{c['fecha'].isoformat()}") for c in cajas.values() if c["cobr"]]
    if not DRY_RUN and sueltos:
        with pg.cursor() as cur:
            cur.execute("DELETE FROM trips t WHERE t.id = ANY(%s) AND t.estado = 'en_ruta' "
                        "AND NOT EXISTS (SELECT 1 FROM trip_stops s WHERE s.trip_id = t.id)", (sueltos,))
        pg.commit()
    # cada parada rinde a la caja/salida de su factura; cada sesion apunta a su viaje (si el viaje existe)
    if not DRY_RUN:
        with pg.cursor() as cur:
            for idc, fs in facs.items():
                sid = sesiones.get(idc)
                if sid and idc in cajas and fs:
                    cur.execute("UPDATE trip_stops SET route_session_id = %s WHERE id = ANY(%s) "
                                "AND route_session_id IS DISTINCT FROM %s",
                                (sid, [uuid.uuid5(NS, f"tstop:{f}") for f in fs], sid))
            for k, cs in grupos.items():
                for c in cs:
                    sid = sesiones.get(c["id"])
                    if sid:
                        cur.execute("UPDATE route_sessions SET trip_id = %s WHERE id = %s AND trip_id IS DISTINCT FROM %s "
                                    "AND EXISTS (SELECT 1 FROM trips WHERE id = %s)", (tid_de[k], sid, tid_de[k], tid_de[k]))
        pg.commit()
    log(f"  viajes: {n_t} trips, {len(stops)} paradas (facturas), {len(sti)} items; {sin_venta} facturas sin venta/cliente "
        f"en IM, {multi_camion} dias con >1 camion (se guarda el primero)")


def vincular_docs_caja(pg, my, lo, hi):
    """Enlaza facturas y notas de credito migradas con su caja legacy (ID_CAJA, indexado) para PARESA 08-01/08-03.
    No usa sales.route_session_id: la rendicion sumaria las notas como facturas. Repetible."""
    docs = [(idc, False, uuid.uuid5(NS, f"fac:{i}")) for (i, idc) in _rango(
        my, "SELECT IDFACVENTAS, ID_CAJA FROM fac_ventas WHERE ID_CAJA BETWEEN %s AND %s", lo, hi)]
    docs += [(idc, bool(d), uuid.uuid5(NS, f"nc:{i}")) for (i, idc, d) in _rango(
        my, "SELECT IDNOTACREDITO, ID_CAJA, DESCUENTO FROM notacredito WHERE ID_CAJA BETWEEN %s AND %s", lo, hi)]
    if DRY_RUN or not docs:
        log(f"  docs_caja: {len(docs)} documentos (cajas {lo}..{hi}){' [DRY RUN]' if DRY_RUN else ''}")
        return len(docs)
    with pg.cursor() as cur:
        # los que el legacy saco de una caja del rango
        cur.execute("UPDATE sales SET legacy_caja_id = NULL WHERE company_id = %s AND legacy_caja_id BETWEEN %s AND %s "
                    "AND NOT (id = ANY(%s))", (COMPANY_ID, lo, hi, [d[2] for d in docs]))
        cur.executemany(
            "UPDATE sales SET legacy_caja_id = %s, es_descuento = %s WHERE id = %s "
            "AND (legacy_caja_id IS DISTINCT FROM %s OR es_descuento IS DISTINCT FROM %s)",
            [(idc, desc, sid, idc, desc) for (idc, desc, sid) in docs])
    pg.commit()
    log(f"  docs_caja: {len(docs)} documentos enlazados a su caja ({lo}..{hi})")
    return len(docs)


def refrescar_a_rendir(pg, my):
    """Lo que cada caja abierta tiene por rendir, también las anteriores a la ventana: es lo que respalda la cuenta 1127 (09-20)."""
    with pg.cursor() as cur:
        cur.execute("SELECT legacy_caja_id FROM route_sessions WHERE company_id = %s AND legacy_caja_id IS NOT NULL AND estado = 'abierta'", (COMPANY_ID,))
        ids = [r[0] for r in cur.fetchall()]
    if not ids:
        return
    with my.cursor() as cur:
        cur.execute(f"SELECT IDCAJA, IF(CIERE = 0, ARENDIR, 0) FROM cajas WHERE IDCAJA IN ({','.join(['%s'] * len(ids))})", ids)
        montos = [(money(m), COMPANY_ID, i) for i, m in cur.fetchall()]
    if DRY_RUN:
        return
    with pg.cursor() as cur:
        cur.executemany("UPDATE route_sessions SET monto_a_rendir = %s WHERE company_id = %s AND legacy_caja_id = %s", montos)
    pg.commit()
    log(f"  cajas_ruta: por rendir de {len(montos)} cajas abiertas")


def sync_viajes_y_cajas(pg, my):
    last_id, _ = get_watermark(pg, "viajes")
    patente_de = sync_camiones(pg, my)
    resolve = make_func_resolver(pg, my)
    cajas, _info = ventana_cajas(pg, my)
    recalc = "--recalc-cajas" in sys.argv
    sesiones = sync_cajas_ruta(pg, my, cajas, resolve, recalc=recalc)
    sync_viajes(pg, my, cajas, resolve, patente_de, sesiones)
    refrescar_a_rendir(pg, my)
    if cajas:
        vincular_docs_caja(pg, my, min(cajas), max(cajas))
        set_watermark(pg, "viajes", last_id=max(max(cajas), last_id))


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main():
    t0 = time.time()
    log("=" * 64)
    log(f"Sync incremental Casa Gonzalito → Intelimarket{' [DRY RUN]' if DRY_RUN else ''}")
    log(f"Legacy: {MYSQL['user']}@{MYSQL['host']}/{MYSQL['database']}")
    log("=" * 64)

    pg, my = pg_conn(), mysql_conn()
    ensure_watermark_table(pg)

    entities = {
        "categorias": lambda: sync_categorias(pg, my),
        "depositos": lambda: sync_depositos(pg, my),
        "proveedores": lambda: sync_proveedores(pg, my),
        "productos": None,   # necesita cat_map, se arma abajo
        "actividades": lambda: sync_actividades(pg, my),
        "iva_sin_desglose": None,  # facturas migradas sin IVA en la cabecera: --once=iva_sin_desglose
        "servicios": None,  # texto e importe de las facturas de servicio; toda la historia: --once=servicios --full
        "descuentos": None,  # descuento y actividad por linea; a mano desde un ID: --once=descuentos --desde-id=N
        "condicion": lambda: backfill_condicion_ventas(pg, my),
        "clientes": lambda: sync_clientes(pg, my),
        "cobradores": lambda: sync_cobradores(pg, my),
        "facfirmclie": lambda: sync_facfirmclie(pg, my),
        "timbrados_prov": lambda: sync_timbrados_prov(pg, my),
        "precios_especiales": None,
        "stock_minmax": None,
        "kardex": None,
        "stock_fotos": None,  # a mano, una vez
        "paresa_maestros": lambda: sync_paresa_maestros(pg, my),
        "relacionglobal": lambda: sync_relacionglobal(pg, my),
        "contab_ventana": lambda: sync_contabilidad_ventana(pg, my),
        "contab_reciente": lambda: sync_contabilidad_reciente(pg, my),
        "puntos_emision": lambda: sync_puntos_emision(pg, my),
        "cta_cte_personal": lambda: sync_cta_cte_personal(pg, my),
        "precios": None,     # necesita codigos, se arma abajo
        "reservas": lambda: sync_reservas(pg, my),
        "stock": None,       # necesita valid_wh, se arma abajo
        "ventas": None,      # necesita cli_ids
        "notas": None,
        "motivos_nc": None,  # a mano: motivo y marca de toda la historia de notas
        "compras": None,     # necesita sup_map
        "cuentas": lambda: sync_cuentas(pg, my),
        "cuentas_docs": None,  # ar + ap, se arman abajo
        "pagos_cobros": None,  # historial de pagos/cobros, se arma abajo
        "cajas": lambda: sync_cajas(pg, my),
        "vendedores": None,  # se arma abajo, junto con las rutas
        "rutas": None,  # rutas + zparruta, se arma abajo
        "rescamion": lambda: sync_rescamion(pg, my),
        "viajes": lambda: sync_viajes_y_cajas(pg, my),
        "contabilidad": None,  # plan de cuentas + asientos, se arma abajo
        "plan_cuentas": None,
        "efectivo": lambda: sync_efectivo(pg, my),
        "pedidos_ruta": lambda: sync_pedidos(pg, my),
        "limite_credito": lambda: sync_limite_credito(pg, my),
        "saldo_credito": lambda: sync_saldo_credito(pg, my),
        "cheques_deuda": lambda: sync_cheques_deuda(pg, my),
        "sifen": lambda: sync_sifen_datos(pg, my),
        "reconciliar": None,  # a mano, ver mas abajo
        "borrados": None,  # facturas/notas borradas en el legacy, ultimos 30 dias
    }
    if ONLY and ONLY not in entities:
        log(f"ERROR: entidad desconocida '{ONLY}'. Opciones: {', '.join(entities)}")
        sys.exit(1)

    log("\n[1] Maestros chicos (resync completo)")
    cat_map = sync_categorias(pg, my) if not ONLY or ONLY in ("categorias", "productos") else {}
    valid_wh = sync_depositos(pg, my) if not ONLY or ONLY in ("depositos", "stock", "stock_minmax", "kardex", "stock_fotos") else {DEFAULT_WH_ID}
    sup_map = sync_proveedores(pg, my) if not ONLY or ONLY in ("proveedores", "compras", "productos", "cuentas_docs") else {}

    log("\n[2] Entidades mutables (incremental por FECMOD/FECHAMODIFICADO)")
    codigos = clientes = set()
    if not ONLY or ONLY == "productos":
        codigos, _costos = sync_productos(pg, my, cat_map, sup_map)
    if not ONLY or ONLY == "actividades":
        sync_actividades(pg, my)
    if not ONLY or ONLY == "clientes":
        clientes = sync_clientes(pg, my)
        sync_facfirmclie(pg, my)
    if ONLY == "facfirmclie":
        sync_facfirmclie(pg, my)
    if not ONLY or ONLY == "precios_especiales":
        sync_precios_especiales(pg, my)
    if not ONLY or ONLY == "timbrados_prov":
        sync_timbrados_prov(pg, my)
    if ONLY == "stock_fotos":
        sync_stock_fotos(pg, my, valid_wh)
    # cambian poco y se recargan enteros: una vez por dia, de madrugada
    diaria = not ONLY and datetime.now(ZoneInfo("America/Asuncion")).hour == 5
    if diaria or ONLY == "paresa_maestros":
        sync_paresa_maestros(pg, my)
    if diaria or ONLY == "relacionglobal":
        sync_relacionglobal(pg, my)
    if not ONLY or ONLY == "puntos_emision":
        sync_puntos_emision(pg, my)
    if not ONLY or ONLY == "precios":
        sync_precios(pg, my, full=FULL_RELOAD or diaria)
    if not ONLY or ONLY == "stock":
        sync_stock(pg, my, valid_wh)
    if diaria or ONLY == "stock_minmax":
        sync_stock_minmax(pg, my, valid_wh)
    if not ONLY or ONLY == "kardex":  # pegado a la existencia: juntos dan la existencia a una fecha
        sync_kardex(pg, my, valid_wh)
    if not ONLY or ONLY in ("stock", "reservas"):
        sync_reservas(pg, my)

    log("\n[3] Documentos (incremental por ID autoincrement)")
    sale_ids, notas_ids, purchase_ids = set(), set(), set()
    if not ONLY or ONLY == "ventas":
        facturas, _ = sync_ventas(pg, my)
        sale_ids |= facturas
        sync_items_ventas(pg, my)
        # lineas salteadas o facturas editadas despues de sincronizadas: ultimos 7 dias
        hoy = date.today()
        reconciliar_ventas(pg, my, hoy - timedelta(days=7), hoy)
    if not ONLY or ONLY in ("ventas", "servicios"):
        sync_servicios(pg, my, todas=ONLY == "servicios" and FULL_RELOAD)
    if not ONLY or ONLY in ("ventas", "descuentos"):
        desde_id = next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--desde-id=")), None)
        sync_descuentos_actividad(pg, my, desde_id)
    if ONLY == "iva_sin_desglose":
        with pg.cursor() as cur:
            cur.execute("""SELECT v.numero FROM sales v WHERE v.company_id = %s AND v.tipo_comprobante = 'factura' AND v.total > 0
                           AND COALESCE(v.iva_10, 0) + COALESCE(v.iva_5, 0) + COALESCE(v.base_exenta, 0) = 0
                           AND v.numero ~ '^[0-9]+$' AND EXISTS (SELECT 1 FROM sale_items i WHERE i.sale_id = v.id)
                           -- antes de 2022 el legacy no marcaba la tasa por renglón: sin tasa no es exenta, es desconocida
                           AND NOT EXISTS (SELECT 1 FROM sale_items i WHERE i.sale_id = v.id AND COALESCE(i.iva_tasa, 0) = 0)""", (COMPANY_ID,))
            ids = [int(r[0]) for r in cur.fetchall()]
        log(f"  facturas con renglones y sin desglose: {len(ids)}")
        recalcular_iva(pg, set(ids))
    if ONLY == "reconciliar":  # a mano: --once=reconciliar --desde=AAAA-MM-DD --hasta=AAAA-MM-DD
        arg = {a.split("=", 1)[0]: a.split("=", 1)[1] for a in sys.argv if a.startswith("--") and "=" in a}
        reconciliar_ventas(pg, my, arg["--desde"], arg["--hasta"])
    if not ONLY or ONLY == "notas":
        n_ids, _max_id = sync_notas(pg, my)
        notas_ids |= n_ids
        sync_items_notas(pg, my)
        textos = sync_motivos_nc(pg, my)
        sync_devoluciones(pg, textos)
        vincular_devoluciones(pg, my, textos)
    if ONLY == "motivos_nc":
        vincular_devoluciones(pg, my, sync_motivos_nc(pg, my), todas=True)
        with pg.cursor() as cur:  # borradas en el legacy antes de que la purga las alcanzara: se anulan, no se borran
            cur.execute("""UPDATE returns r SET estado = 'anulado' WHERE company_id = %s AND numero ~ '^NC[0-9]+$' AND estado = 'aprobado'
                             AND NOT EXISTS (SELECT 1 FROM sales s WHERE s.id = r.id) RETURNING numero""", (COMPANY_ID,))
            log(f"  devoluciones anuladas porque su nota ya no existe: {sorted(x[0] for x in cur.fetchall())}")
        (pg.rollback if DRY_RUN else pg.commit)()
    if not ONLY or ONLY == "sifen":
        sync_sifen_datos(pg, my)
    if not ONLY or ONLY == "borrados":
        purgar_borrados(pg, my)
    if not ONLY or ONLY == "compras":
        sync_compras(pg, my, sup_map)
        sync_items_compras(pg, my)

    log("\n[4] Cuentas por cobrar (recálculo completo — sin columna de auditoría en legacy)")
    if not ONLY or ONLY == "cuentas":
        sync_cuentas(pg, my)

    log("\n[4b] Cuentas por cobrar/pagar a nivel documento (con vencimiento real)")
    if not ONLY or ONLY in ("cuentas_docs", "cobradores"):
        sync_cobradores(pg, my)
    if not ONLY or ONLY == "cuentas_docs":
        sync_ctas_a_cobrar_docs(pg, my)
        sync_ctas_a_pagar_docs(pg, my, sup_map)

    log("\n[4c] Historial de pagos/cobros (detalle de recibos/comprobantes)")
    if not ONLY or ONLY == "pagos_cobros":
        sync_cobros(pg, my)
        sync_pagos(pg, my)
        purgar_cobros_pagos(pg, my)

    log("\n[4d] Liquidacion de caja por cobrador/ruta")
    if not ONLY or ONLY == "cajas":
        sync_cajas(pg, my)

    log("\n[4e] Rutas de venta/reparto")
    if not ONLY or ONLY in ("rutas", "vendedores"):
        sync_vendedores(pg, my)
    if not ONLY or ONLY == "rutas":
        rutas_validas = sync_rutas(pg, my)
        sync_zparruta(pg, my, rutas_validas)
    if not ONLY or ONLY == "rescamion":
        sync_rescamion(pg, my)

    if ONLY == "condicion":  # solo a mano, una vez: corrige ventas viejas mal marcadas contado
        backfill_condicion_ventas(pg, my)

    log("\n[4e2] Viajes de reparto + cajas de cobrador (trips / route_sessions)")
    if not ONLY or ONLY == "viajes":
        sync_viajes_y_cajas(pg, my)

    log("\n[4f] Contabilidad (plan de cuentas + libro diario)")
    if not ONLY or ONLY in ("contabilidad", "plan_cuentas"):
        sync_plan_de_cuentas(pg, my)
    if not ONLY or ONLY == "contabilidad":
        sync_asientos(pg, my)
    # ~70.000 lineas del MySQL productivo: una vez por dia, de madrugada, no en cada corrida horaria
    if ONLY in ("contabilidad", "contab_ventana") or diaria:
        sync_contabilidad_ventana(pg, my)
    elif not ONLY or ONLY == "contab_reciente":
        sync_contabilidad_reciente(pg, my)

    log("\n[4g] Efectivo por caja + pedidos de vendedores de ruta")
    if not ONLY or ONLY == "efectivo":
        sync_efectivo(pg, my)
    if not ONLY or ONLY == "pedidos_ruta":  # a mano desde un ID: --once=pedidos_ruta --desde-id=N
        sync_pedidos(pg, my, next((int(a.split("=", 1)[1]) for a in sys.argv if a.startswith("--desde-id=")), None))

    log("\n[4h] Limite de credito por cliente")
    if not ONLY or ONLY == "limite_credito":
        sync_limite_credito(pg, my)
    if not ONLY or ONLY in ("limite_credito", "saldo_credito"):
        sync_saldo_credito(pg, my)
    if not ONLY or ONLY in ("limite_credito", "saldo_credito", "cheques_deuda"):
        sync_cheques_deuda(pg, my)
    if not ONLY or ONLY == "cta_cte_personal":
        sync_cta_cte_personal(pg, my, completo=bool(ONLY))

    log("\n[5] Post-proceso")
    recalcular_iva(pg, sale_ids, notas_ids, set())

    my.close()
    pg.close()
    log("=" * 64)
    log(f"✓ Sync completo en {time.time()-t0:,.1f}s")
    log("=" * 64)


if __name__ == "__main__":
    main()
