#!/bin/sh
set -eu
cd "$(dirname "$0")"
rm -rf build
mkdir -p build/wheels build/extension
uv export -q --no-dev --no-hashes --no-emit-project >build/requirements.txt
uv pip install -q --target build/wheels --python-version 3.13 --python-platform aarch64-manylinux_2_31 \
  --only-binary :all: --no-deps -r build/requirements.txt
cp -R app/. README.md LICENSE build/extension/
cp -R build/wheels/websockets build/wheels/fastcrc build/extension/
mkdir -p build/extension/pymavlink/dialects/v20 build/extension/pymavlink/generator
for file in __init__.py mavutil.py mavextra.py rotmat.py mavexpression.py DFReader.py dialects/__init__.py \
  dialects/v20/__init__.py dialects/v20/ardupilotmega.py generator/__init__.py generator/mavcrc.py generator/mavparse.py; do
  cp "build/wheels/pymavlink/$file" "build/extension/pymavlink/$file"
done
cp -R build/wheels/pymavlink/dfindexer build/extension/pymavlink/
mkdir -p build/extension/licences
for package in websockets fastcrc pymavlink; do
  mkdir -p "build/extension/licences/$package"
  find "build/wheels/$package"-*.dist-info \( -iname 'licen*' -o -name METADATA \) -type f -exec cp {} "build/extension/licences/$package/" \;
done
cp licences/*.txt build/extension/licences/pymavlink/
find build/extension \( -name tests -o -name __pycache__ -o -name '*.pyi' -o -name '*.a' -o -name includes \) -prune -exec rm -rf {} +
uv run python -m compileall -q --invalidation-mode unchecked-hash build/extension
