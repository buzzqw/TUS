#!/bin/sh
# Solo build KDP (senza copertina): usa obss.py --kdp-only.
exec python3 "$(dirname "$0")/obss.py" --kdp-only "$@"
