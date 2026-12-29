#!/bin/sh
set -eu
cd "$(dirname "$0")"
rm -rf build dist
mkdir -p build/wheels dist/arm64
uv export -q --no-dev --no-hashes --no-emit-project >build/requirements.txt
uv pip install -q --target build/wheels --python-version 3.13 --python-platform aarch64-manylinux_2_31 \
  --only-binary :all: --no-deps -r build/requirements.txt
cp -R app/. README.md LICENSE extension.json icon.svg dist/
cp -R build/wheels/fastcrc dist/arm64/
mkdir -p dist/pymavlink/dialects/v20 dist/pymavlink/generator
for file in __init__.py mavutil.py mavextra.py rotmat.py mavexpression.py DFReader.py dialects/__init__.py \
  dialects/v20/__init__.py dialects/v20/ardupilotmega.py generator/__init__.py generator/mavcrc.py generator/mavparse.py; do
  cp "build/wheels/pymavlink/$file" "dist/pymavlink/$file"
done
cp -R build/wheels/pymavlink/dfindexer dist/pymavlink/
mkdir -p dist/licences
for package in fastcrc pymavlink; do
  mkdir -p "dist/licences/$package"
  find "build/wheels/$package"-*.dist-info \( -iname 'licen*' -o -name METADATA \) -type f -exec cp {} "dist/licences/$package/" \;
done
cp licences/*.txt dist/licences/pymavlink/
find dist \( -name tests -o -name __pycache__ -o -name '*.pyi' -o -name '*.a' -o -name includes \) -prune -exec rm -rf {} +
go run github.com/aircast-one/aircast-cli/cmd/aircast-cli@v0.1.1-0.20261228194339-46d1c960bc27 "${1:-check}" dist
