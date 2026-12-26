#!/bin/bash
# Pone la foto inicial de la copia al dia con el codigo nuevo: aplica migraciones y recarga productos desde la COPIA del legacy.
#   preparar_copia.sh 20261226100000_categoria_sector_numeracion.py [...]     (una vez por migracion nueva)
set -euo pipefail
R=$(cd "$(dirname "$0")/../.." && pwd); H=intellihouse@minisforum-ia; E=casa-gonzalito/ensayo_pg
ssh $H "mkdir -p $E/repo/mig"; scp -q "$R/scripts/ensayo_distribuidora/migrar.py" "$R/scripts/ensayo_distribuidora/recargar_productos.py" $H:$E/; (cd "$R/api/alembic/versions" && scp -q "$@" $H:$E/repo/mig/)
(cd "$R" && COPYFILE_DISABLE=1 tar cf - --exclude=__pycache__ --exclude='._*' api/src scripts/migracion_casa_gonzalito) | ssh $H "tar xf - -C $E/repo 2>/dev/null"
ssh $H "cd ~/$E/repo; ~/intelimarket/.venv/bin/python ../migrar.py postgresql+psycopg://intelimarket@127.0.0.1:5455/base_ensayo $(printf 'mig/%s ' "$@"); ~/intelimarket/.venv/bin/python ../recargar_productos.py"
