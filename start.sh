#!/usr/bin/env sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    printf '%s\n' 'Crie o ambiente .venv e instale backend/requirements.txt conforme o README.' >&2
    exit 1
fi
if [ ! -d frontend/node_modules ]; then
    npm --prefix frontend ci
fi
npm --prefix frontend run build
exec .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
