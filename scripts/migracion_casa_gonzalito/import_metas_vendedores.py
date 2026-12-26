"""Importa METASVENDEDORES (2026+) desde metas.jsonl a sales_targets (idempotente, regla 08-23 / Etapa 3.3)."""
from __future__ import annotations

import calendar
import json
import os
import sys
import uuid
from datetime import date
from decimal import Decimal

import psycopg

NS = uuid.UUID("a3f0c8d2-5e14-4b9a-8c21-7f6e3d2b1a00")
COMPANY_ID = "00000000-0000-0000-0000-000000000010"


def norm_name(s: str | None) -> str:
    if not s:
        return ""
    return " ".join(str(s).upper().replace("_", " ").replace("-", " ").split())


def main() -> None:
    jsonl_path = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/casa-gonzalito/auditoria_dic/acc/metas.jsonl")
    desde_periodo = os.environ.get("METAS_DESDE", "202601")

    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        # leer desde api.src.config
        sys.path.insert(0, os.getcwd())
        from api.src.config import settings
        db_url = settings.database_url
    db_url = db_url.replace("+asyncpg", "").replace("postgresql+psycopg", "postgresql")

    rows = []
    with open(jsonl_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if obj.get("_t") != "METASVENDEDORES":
                continue
            per = str(obj.get("PERIODO") or "").strip()
            if len(per) != 6 or per < desde_periodo:
                continue
            rows.append(obj)

    print(f"Leidas {len(rows)} filas METASVENDEDORES >= {desde_periodo} de {jsonl_path}")
    if not rows:
        return

    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, trim(funcionario_codigo) FROM sales_reps WHERE company_id = %s AND funcionario_codigo IS NOT NULL",
                (COMPANY_ID,),
            )
            rep_map = {str(cod).strip(): rid for (rid, cod) in cur.fetchall() if cod}

            cur.execute("SELECT id, nombre FROM product_lines WHERE company_id = %s", (COMPANY_ID,))
            line_map = {norm_name(nom): lid for (lid, nom) in cur.fetchall() if nom}

            created_reps = 0
            created_lines = 0
            upserted = 0
            by_periodo: dict[str, int] = {}

            for obj in rows:
                per = str(obj["PERIODO"]).strip()
                year, month = int(per[:4]), int(per[4:6])
                last_day = calendar.monthrange(year, month)[1]
                p_ini = date(year, month, 1)
                p_fin = date(year, month, last_day)

                vcod = str(obj.get("VENDEDORID") or "").strip()
                linea_raw = str(obj.get("LINEA") or "").strip()
                if not vcod or not linea_raw:
                    continue

                rep_id = rep_map.get(vcod)
                if not rep_id:
                    rep_id = uuid.uuid5(NS, f"sales_rep:{vcod}")
                    cur.execute(
                        """INSERT INTO sales_reps (id, company_id, funcionario_codigo, nombre, rol, activo)
                           VALUES (%s, %s, %s, %s, 'vendedor', true)
                           ON CONFLICT (id) DO NOTHING""",
                        (rep_id, COMPANY_ID, vcod, f"Vendedor {vcod}"),
                    )
                    rep_map[vcod] = rep_id
                    created_reps += 1

                lkey = norm_name(linea_raw)
                line_id = line_map.get(lkey)
                if not line_id:
                    line_id = uuid.uuid5(NS, f"pline_meta:{lkey}")
                    cur.execute(
                        """INSERT INTO product_lines (id, company_id, nombre, rama, activo)
                           VALUES (%s, %s, %s, 'paresa', true)
                           ON CONFLICT (id) DO NOTHING""",
                        (line_id, COMPANY_ID, linea_raw[:150]),
                    )
                    line_map[lkey] = line_id
                    created_lines += 1

                tid = uuid.uuid5(NS, f"meta:{per}:{vcod}:{lkey}")
                op_vta = Decimal(str(obj.get("OP_VTA") or 0)).quantize(Decimal("0.01"))
                monto_vta = Decimal(str(obj.get("MONTOVENTA") or 0)).quantize(Decimal("1"))

                cur.execute(
                    """INSERT INTO sales_targets
                           (id, company_id, sales_rep_id, periodo_tipo, periodo_inicio, periodo_fin,
                            product_line_id, monto_gs, cantidad_unidades, origen)
                       VALUES (%s, %s, %s, 'mensual', %s, %s, %s, %s, %s, 'metasvendedores')
                       ON CONFLICT (id) DO UPDATE
                       SET sales_rep_id = EXCLUDED.sales_rep_id,
                           periodo_inicio = EXCLUDED.periodo_inicio,
                           periodo_fin = EXCLUDED.periodo_fin,
                           product_line_id = EXCLUDED.product_line_id,
                           monto_gs = EXCLUDED.monto_gs,
                           cantidad_unidades = EXCLUDED.cantidad_unidades,
                           origen = 'metasvendedores',
                           updated_at = now()""",
                    (tid, COMPANY_ID, rep_id, p_ini, p_fin, line_id, monto_vta, op_vta),
                )
                upserted += 1
                by_periodo[per] = by_periodo.get(per, 0) + 1

        conn.commit()
    print(f"OK upserted={upserted}, created_reps={created_reps}, created_lines={created_lines}")
    print("Por periodo:", sorted(by_periodo.items()))


if __name__ == "__main__":
    main()
