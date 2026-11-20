#!/bin/zsh
# Freezes the FastAPI backend (Python 3.13 + deps) and exports the dashboard
# as static files, into build/payload/{backend,web} for build.sh to bundle.
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(cd .. && pwd)
PY=/opt/homebrew/bin/python3.13   # brew install python@3.13
VENV=build/pyenv
OUT=build/payload

[[ -x $VENV/bin/python ]] || $PY -m venv $VENV
$VENV/bin/pip install -q -r $ROOT/backend/requirements-dev.txt

rm -rf $OUT && mkdir -p $OUT
$VENV/bin/pyinstaller --noconfirm --log-level WARN --onedir \
  --name tradim-backend \
  --paths $ROOT/backend \
  --collect-submodules uvicorn \
  --collect-submodules scheduler \
  --copy-metadata apscheduler \
  --distpath $OUT --workpath build/pyinstaller --specpath build/pyinstaller \
  $ROOT/backend/serve.py
mv $OUT/tradim-backend $OUT/backend

(cd $ROOT/frontend && npm ci --silent && NEXT_PUBLIC_API_URL= npm run build >/dev/null)
cp -R $ROOT/frontend/out $OUT/web
echo "Payload ready in $OUT"
