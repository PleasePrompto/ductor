#!/usr/bin/env bash
# Run from the base revision. Only inspect the PR as data, before installing anything.
set -euo pipefail

base=${1:?expected base SHA}
head=${2:?expected PR head SHA}
number=${3:?expected PR number}
[[ "$base" =~ ^[0-9a-f]{40}$ && "$head" =~ ^[0-9a-f]{40}$ && "$number" =~ ^[0-9]+$ ]]

paths=$(mktemp)
trap 'rm -f -- "$paths"' EXIT
git diff --no-ext-diff --no-textconv --no-renames --name-only -z "$base...$head" > "$paths"
review=false
shopt -s nocasematch
while IFS= read -r -d '' path; do
  case "/$path" in
    /.github/*|*/.gitmodules|*/.gitattributes|*/.pre-commit-config.*|*/Dockerfile*|*/Containerfile*|*/compose*.y*ml|*/docker-compose*.y*ml|\
    */pyproject.toml|*/setup.py|*/setup.cfg|*/hatch_build.py|*/uv.toml|*/requirements*|*/constraints*|*/Pipfile*|*/.python-version|\
    */*.lock|*/*-lock.*|*/package.json|*/.npmrc|*/.yarnrc*|*/.pypirc|*/pip.conf|*/justfile|*/Makefile|*/action.y*ml|\
    */*.whl|*/*.tgz|*/*.tar.gz|*/*.dll|*/*.exe|*/*.dylib|*/*.so|*/vendor/*|*/node_modules/*|\
    /ductor_bot/infra/install.py|/ductor_bot/infra/updater.py|/ductor_bot/infra/docker*.py|/ductor_bot/cli_commands/install.py)
      review=true
      break
      ;;
  esac
done < "$paths"
if [[ "$review" == false ]]; then
  exit 0
fi

# Match the repository owner's last decisive review to this exact revision.
gh api --paginate --slurp "repos/$GITHUB_REPOSITORY/pulls/$number/reviews?per_page=100" |
  jq -e --arg owner "$GITHUB_REPOSITORY_OWNER" --arg head "$head" '
    [ .[][] | select(.user.login == $owner and .state != "COMMENTED" and .state != "PENDING") ]
    | last | .state == "APPROVED" and .commit_id == $head
  ' >/dev/null || {
    echo "::error::Installation, workflow or dependency files changed. The repository owner must review and approve this exact PR commit, then re-run checks."
    exit 1
  }
