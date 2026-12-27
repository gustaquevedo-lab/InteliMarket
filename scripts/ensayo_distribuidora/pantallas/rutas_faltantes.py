"""Direcciones del API que la interfaz llama y no existen, y funciones que los modulos llaman y no existen.   (raiz del repo)  .venv/bin/python scripts/.../rutas_faltantes.py"""
import ast, glob, importlib, os, re, sys, warnings
warnings.filterwarnings("ignore"); sys.path.insert(0, "."); os.environ.setdefault("JWT_SECRET_KEY", "x" * 40); os.environ.setdefault("APP_SECRET_KEY", "y" * 40)
import logging; logging.disable(logging.CRITICAL)
from api.src.main import app
esq = app.openapi()["paths"]
norm = lambda p: re.sub(r"\{[^}]*\}", "*", p).rstrip("/")
hay = {}
for p, ms in esq.items(): hay.setdefault(norm(p), set()).update(m.upper() for m in ms)
patrones = [(re.compile("^" + re.escape(p).replace(r"\*", "[^/]+") + "$"), ms) for p, ms in hay.items()]
def existe(m, u):
    return any(m in ms and r.match(u) for r, ms in patrones)
ALIAS = dict(re.findall(r"const (\w+) = [`\"'](/[\w/.-]+)[`\"']", "\n".join(open(f).read() for f in glob.glob("ui-web/src/api/*.ts"))))
faltan = {}
for f in glob.glob("ui-web/src/**/*.ts*", recursive=True):
    s = open(f).read()
    local = {**ALIAS, **dict(re.findall(r"const (\w+) = [`\"'](/[\w/.-]+)[`\"']", s))}
    for m in re.finditer(r"client\.(get|post|put|patch|delete)(?:<(?:[^()]|\([^()]*\))*?>)?\(\s*([`\"'])(.*?)\2", s, re.S):
        u = m.group(3).split("?")[0]
        u = re.sub(r"\$\{(\w+)\}", lambda k: local.get(k.group(1), "X"), u, count=1) if u.startswith("${") else u
        u = re.sub(r"\$\{[^}]*\}", "X", u).rstrip("/")
        if not u.startswith("/"): continue
        cand = [u] if u.startswith("/api") else ["/api" + u, u]
        if not any(existe(m.group(1).upper(), c) for c in cand): faltan.setdefault(f"{m.group(1).upper()} {u}", f"{f}:{s[:m.start()].count(chr(10)) + 1}")
for k, v in sorted(faltan.items()): print("RUTA", k, " ", v)
n = 0
for f in sorted(glob.glob("api/src/**/*.py", recursive=True)):
    m = f[:-3].replace("/", ".").removesuffix(".__init__")
    try: M = importlib.import_module(m)
    except Exception as e: print("NO IMPORTA", m, repr(e)[:120]); n += 1; continue
    vistos = set()
    for x in ast.walk(ast.parse(open(f).read())):
        if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name):
            o = getattr(M, x.value.id, None)
            if type(o).__name__ == "module" and not hasattr(o, x.attr) and (x.value.id, x.attr) not in vistos:
                vistos.add((x.value.id, x.attr)); print("FUNCION", f"{f}:{x.lineno} {x.value.id}.{x.attr}"); n += 1
print(f"{len(faltan)} rutas y {n} funciones faltantes")
sys.exit(bool(n))
