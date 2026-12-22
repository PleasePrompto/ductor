#!/usr/bin/env bash
# Install each supported upgrade baseline in its own temporary user profile.
set -euo pipefail

version="${1:?expected wheel version}"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export UV_LINK_MODE=copy

check_install() {
  env -i HOME="$profile/home" PATH="$profile/venv/bin:/usr/bin:/bin" LC_ALL=C.UTF-8 \
    "$python" -I tests/upgrade_check.py "$@"
}

for baseline in 0.20.1 0.20.2 0.30.0; do
  profile="$work/$baseline"
  mkdir -p "$profile/home"
  # Early CPython 3.11 builds expose an aiogram import failure hidden by later patches.
  runtime=3.13
  if [[ "$baseline" == 0.30.0 ]]; then
    runtime=3.11.8
  fi
  uv venv --python "$runtime" "$profile/venv"
  python="$profile/venv/bin/python"
  uv pip install --refresh-package ductor --python "$python" "ductor[api,slack,matrix]==$baseline"
  check_install before "$baseline"
  uv pip install --python "$python" --upgrade "dist/ductor-$version-py3-none-any.whl[api,slack,matrix]"
  uv pip check --python "$python"
  check_install after "$version"
  check_install after "$version"
done
