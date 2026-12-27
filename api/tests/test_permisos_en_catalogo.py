"""Un permiso que una ruta o pantalla exige y no esta en el catalogo no se le puede dar a nadie."""
import glob
import os
import re

from api.src.rbac.schemas import DEFAULT_PERMISSIONS, DEFAULT_ROLES

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_permisos_exigidos_existen():
    catalogo = {p[0] for p in DEFAULT_PERMISSIONS}
    exigidos = {}
    for patron, rx in (("api/src/**/*.py", r"require_permission\(\s*[\"']([a-z_]+:[a-z_]+)"),
                       ("ui-web/src/**/*.ts*", r"(?:permission[=:]\s*|hasPermission\()[\"']([a-z_]+:[a-z_]+)")):
        for f in glob.glob(os.path.join(RAIZ, patron), recursive=True):
            for p in re.findall(rx, open(f, encoding="utf-8").read()):
                exigidos.setdefault(p, os.path.relpath(f, RAIZ))
    assert not {p: f for p, f in exigidos.items() if p not in catalogo}
    assert not {p for r in DEFAULT_ROLES for p in r.get("permissions", []) if p not in catalogo}
