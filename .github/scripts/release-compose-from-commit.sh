#!/usr/bin/env bash
set -euo pipefail

sha="$1"
if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Invalid release commit SHA." >&2
  exit 1
fi
if ! git merge-base --is-ancestor "$sha" refs/remotes/origin/main &&
   ! git merge-base --is-ancestor "$sha" refs/remotes/origin/stable; then
  echo "Release commit is not in the protected branch history." >&2
  exit 1
fi
git show "$sha:docker-compose.yml"
