#!/bin/sh
set -eu
cd "$(dirname "$0")"
python3 -c 'import sys; assert sys.version_info >= (3,12), sys.version'
if [ -e .venv-v4 ]; then echo 'Existing venv: no overwrite; use existing after verifying import'; .venv-v4/bin/python -c 'import pymysql'; exit; fi
python3 -m venv .venv-v4
.venv-v4/bin/python -m pip install -r requirements.txt
.venv-v4/bin/python -c 'import pymysql; print("PyMySQL import OK")'
