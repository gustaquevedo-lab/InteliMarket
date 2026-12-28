"""Un nombre sin importar recién falla cuando alguien usa esa pantalla (así «Sugerir por Mín/Máx» y los filtros de gastos daban error siempre)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]


def test_no_hay_nombres_sin_definir():
    ruff = shutil.which("ruff", path=str(Path(sys.executable).parent)) or shutil.which("ruff")
    if not ruff:
        pytest.skip("ruff no está instalado")
    r = subprocess.run([ruff, "check", "--isolated", "--select", "F821", "--output-format", "concise", "api/src", "scripts/migracion_casa_gonzalito"], cwd=RAIZ, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
