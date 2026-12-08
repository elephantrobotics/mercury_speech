#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")"

sudo apt-get update
sudo apt-get install -y ca-certificates curl build-essential portaudio19-dev

export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null; then
    curl -fsSL --retry 3 https://astral.sh/uv/install.sh | sh
fi

if [[ ! -e .venv && ! -L .venv ]]; then
    uv venv --managed-python --python 3.10 .venv
fi
if [[ ! -f .venv/pyvenv.cfg ]] || ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 10))'; then
    echo "Expected a Python 3.10 virtual environment in .venv. Move the existing path aside and rerun setup.sh." >&2
    exit 1
fi

uv pip install --python .venv/bin/python -r requirements.txt
uv pip check --python .venv/bin/python
.venv/bin/python scripts/online_dialogue.py --help
