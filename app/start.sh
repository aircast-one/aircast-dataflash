export PYTHONPYCACHEPREFIX="$STATE_DIRECTORY/pycache"
python3 -m compileall -q --invalidation-mode checked-hash . || true
exec python3 main.py
