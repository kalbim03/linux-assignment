#!/bin/sh
set -eu
exec python3 -c 'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8088/api/latest",timeout=5).read().decode())'
