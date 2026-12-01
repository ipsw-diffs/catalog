#!/usr/bin/env bash
# Prints every shard's branch head as a JSON inventory. A shard whose repository GitHub has
# blocked (its API reply carries a "block" object) is listed with GitHub's reason instead of
# a commit, so one blocked shard cannot stop the others from publishing. Any other failure to
# read a head is an error.
set -euo pipefail
shopt -s inherit_errexit

if [[ $# -ne 1 ]]; then
  echo "usage: $0 REGISTRY" >&2
  exit 2
fi

errors=$(mktemp)
trap 'rm -f "$errors"' EXIT

inventory='[]'
while IFS=$'\t' read -r id repository branch; do
  slug=${repository#https://github.com/}
  if reply=$(gh api "repos/$slug/commits/$branch" 2>"$errors"); then
    commit=$(jq --raw-output '.sha' <<< "$reply")
    if [[ ! "$commit" =~ ^[0-9a-f]{40}$ ]]; then
      echo "$id returned a non-canonical commit: $commit" >&2
      exit 1
    fi
    shard=$(jq --compact-output --null-input \
      --arg id "$id" --arg repository "$repository" --arg branch "$branch" \
      --arg commit "$commit" \
      '{id: $id, repository: $repository, branch: $branch, commit: $commit}')
  elif reason=$(jq --exit-status --raw-output '.block.reason | strings | select(length > 0)' \
    <<< "$reply" 2>/dev/null); then
    shard=$(jq --compact-output --null-input \
      --arg id "$id" --arg repository "$repository" --arg branch "$branch" \
      --arg blocked "$reason" \
      '{id: $id, repository: $repository, branch: $branch, blocked: $blocked}')
  else
    echo "cannot read the $branch head of $id:" >&2
    cat "$errors" >&2
    exit 1
  fi
  inventory=$(jq --compact-output --argjson shard "$shard" '. + [$shard]' <<< "$inventory")
done < <(jq --raw-output '.shards[] | [.id, .repository, .branch] | @tsv' "$1")

printf '%s\n' "$inventory"
