#!/bin/sh
set -eu
cd "$(dirname "$0")/../.."
case "${1:-}" in
    "") fastblood build web ;;
    --install) ;;
    *) echo "Usage: $0 [--install]" >&2; exit 2 ;;
esac
python3 platform/web/install.py
