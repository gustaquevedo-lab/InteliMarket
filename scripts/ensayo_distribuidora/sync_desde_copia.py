"""Corre el conector leyendo la COPIA local del legacy (no el MySQL de producción). El destino es PG_DSN, o la base de la copia
si se pasa --base=pantallas.   python sync_desde_copia.py --base=pantallas --once=descuentos --desde-id=20034878"""
import configparser, os, runpy, sys
c = configparser.ConfigParser(); c.read(os.path.expanduser("~/casa-gonzalito/auditoria_dic/lector.cnf")); k = c["client"]
os.environ.update(MYSQL_HOST=k.get("host", "127.0.0.1").strip("'\""), MYSQL_PORT=k.get("port", "3306"), MYSQL_USER=k["user"].strip("'\""),
                  MYSQL_PASSWORD=k.get("password", "").strip("'\""), MYSQL_DB="columbia")
base = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--base=")), None)
sys.argv = [a for a in sys.argv if not a.startswith("--base=")]
if base: os.environ["PG_DSN"] = f"postgresql://intelimarket@127.0.0.1:5455/{base}"
sys.argv[0] = os.path.abspath("scripts/migracion_casa_gonzalito/sync_incremental.py")
sys.path.insert(0, os.path.dirname(sys.argv[0])); runpy.run_path(sys.argv[0], run_name="__main__")
