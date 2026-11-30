#!/bin/sh
# Launcher: tutta la logica e' in obss.py (unico file, solo stdlib Python).
exec python3 "$(dirname "$0")/obss.py" "$@"
