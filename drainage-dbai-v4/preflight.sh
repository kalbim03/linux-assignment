#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec .venv-v4/bin/python -B -m live.preflight
