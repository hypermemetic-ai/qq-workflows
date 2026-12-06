#!/usr/bin/env bash
set -euo pipefail

name=${1:-}
case "$name" in ben3|unlimited-svg) ;; *) echo 'Choose ben3 or unlimited-svg' >&2; exit 2 ;; esac
src=$(cd "$(dirname "$0")" && pwd)
dir="$HOME/tmp/ai-toolkit/$name"
mkdir -p "$dir" "$HOME/.local/bin"
cd "$dir"

fetch() {
  local url=$1 file=$2 digest=$3
  if [[ -f $file ]] && echo "$digest  $file" | sha256sum --check --status; then
    return
  fi
  local tmp
  tmp=$(mktemp "./download.XXXXXXXX")
  if curl --retry 3 -fsSL "$url" -o "$tmp" && echo "$digest  $tmp" | sha256sum -c -; then
    mv "$tmp" "$file"
  else
    rm -f "$tmp"
    return 1
  fi
}

if [[ $name == ben3 ]]; then
  model=https://huggingface.co/PramaLLC/BEN3/resolve/7b3e49e2b12e5ea3fc18ca52a410dc9fe3e9f538
  fetch "$model/ben3.py" ben3.py a59ae9e429558212fb77e44c691b3c6b7d2385c1efc1b27fc4ee7e5271a1c469
  fetch "$model/ben3.pth" ben3.pth 9cdac727cb8df75158fc996af8c311b5f61590e638710b6b8af3c6eee4f90e97
  python3 -m venv env
  env/bin/python -m pip install --index-url https://download.pytorch.org/whl/cpu 'torch==2.9.1'
  env/bin/python -m pip install 'transformers==4.57.6' opencv-python-headless Pillow
  install -m644 "$src/ben3.py" run.py
else
  model=https://huggingface.co/markldn/Unlimited-SVG-GGUF/resolve/f54081eec87ea8d3d93a6103e026ef5bdd2ee8f8
  fetch "$model/Unlimited-SVG-Q8_0.gguf" Unlimited-SVG-Q8_0.gguf e35778a7dd13d9cf1fa2a506e918c3d665d90226a5054f36d1a410db0dcfcaa1
  fetch "$model/mmproj-Unlimited-SVG-F16.gguf" mmproj-Unlimited-SVG-F16.gguf e227ad3627b131b3cf6b3a97d15135f30cacd45df3925b377bfbd15d1805f13a
  fetch https://github.com/ggml-org/llama.cpp/releases/download/b12038/llama-b12038-bin-ubuntu-x64.tar.gz llama.tar.gz 46b89b9a84c7a0fa46e89911034c4f6d3024150cb5d477e1426b921f81f4ddab
  mkdir -p runtime
  tar -xzf llama.tar.gz --strip-components=1 -C runtime
  install -m644 "$src/unlimited_svg.py" run.py
fi
install -m755 "$src/run-local" "$HOME/.local/bin/$name"
