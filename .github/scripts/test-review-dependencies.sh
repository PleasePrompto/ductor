#!/usr/bin/env bash
# Exercise the dependency review policy against a local history without API access.
set -euo pipefail

gate="$PWD/.github/scripts/review-dependencies.sh"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
git init -q
git config user.name test
git config user.email test@example.invalid
git commit -qm base --allow-empty
base=$(git rev-parse HEAD)
export GITHUB_REPOSITORY=owner/repo GITHUB_REPOSITORY_OWNER=owner
gh() { printf '%s\n' "$reviews"; }
export -f gh
export reviews='[[]]'
change() {
  mkdir -p "$(dirname "$1")"
  echo changed >> "$1"
  git add -- "$1"
  git commit -qm change
  head=$(git rev-parse HEAD)
}
deny() {
  if bash "$gate" "$base" "$head" 1 >/dev/null; then
    echo "Expected the dependency review gate to fail"
    exit 1
  fi
}
change README.md
bash "$gate" "$base" "$head" 1
for path in pyproject.toml uv.lock .github/workflows/ci.yml Dockerfile.sandbox nested/package.json 'other dir/requirements-dev.txt'; do
  base=$head
  change "$path"
  deny
  reviews="[[{\"user\":{\"login\":\"owner\"},\"state\":\"APPROVED\",\"commit_id\":\"$head\"}]]"
  bash "$gate" "$base" "$head" 1
  reviews=${reviews/owner/visitor}
  deny
  reviews=${reviews/visitor/owner}
  change README.md
  deny
done
