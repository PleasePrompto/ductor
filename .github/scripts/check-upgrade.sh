#!/usr/bin/env bash
# Exercise the published 0.20.1 package and the exact wheel destined for PyPI.
set -euo pipefail

version="${1:?expected wheel version}"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export UV_LINK_MODE=copy
uv venv --python 3.13 "$work/venv"
python="$work/venv/bin/python"
mkdir "$work/home"
check_install() {
  env -i HOME="$work/home" PATH="$work/venv/bin:/usr/bin:/bin" LC_ALL=C.UTF-8 \
    "$python" -I tests/upgrade_check.py "$@"
}
uv pip install --python "$python" 'ductor[api,slack,matrix]==0.20.1'
check_install before 0.20.1
uv pip install --python "$python" --upgrade "dist/ductor-$version-py3-none-any.whl[api,slack,matrix]"
uv pip check --python "$python"
check_install after "$version"
check_install after "$version"
