#!/bin/sh
# Resolve o diretório do próprio arquivo, inclusive com espaços no caminho.
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
exec python3 "$project_dir/src/sistema.py" --web --abrir
