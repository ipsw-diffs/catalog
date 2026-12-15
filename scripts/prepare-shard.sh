#!/usr/bin/env bash
# Prepare local reviewable edits only after the shared workflow commit is available.
set -euo pipefail

shard=$(cd "${1:?usage: prepare-shard.sh SHARD_CHECKOUT}" && pwd)
catalog=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$catalog"
action="$(dirname "$catalog")/diff-action"
pin=$(git -C "$action" rev-parse --verify HEAD)
if [[ "$(git -C "$action" rev-parse --verify origin/main)" != "$pin" ||
  -n "$(git -C "$action" status --porcelain)" ]]; then
  echo "Use a clean diff-action checkout at the published origin/main revision" >&2
  exit 1
fi
git -C "$action" cat-file -e "$pin:.github/workflows/diff.yml"
git -C "$action" cat-file -e "$pin:action.yml"
if [[ -n "$(git status --porcelain)" || -n "$(git -C "$shard" status --porcelain)" ]]; then
  echo "Prepare from clean catalog and shard checkouts" >&2
  exit 1
fi
id=$(jq -er .id "$shard/track.json")
repo=$(jq -er --arg id "$id" '.shards[] | select(.id == $id) | .repository' automation/shards.json)
if [[ "$id" == ios-26 ]]; then
  echo "ios-26 rollout is on hold pending restoration and verification" >&2
  exit 1
fi
origin=$(git -C "$shard" remote get-url origin)
case "${origin%.git}" in
  "$repo" | "git@github.com:ipsw-diffs/$id" | "ssh://git@github.com/ipsw-diffs/$id") ;;
  *)
    echo "Expected $repo as the shard's origin" >&2; exit 1
    ;;
esac
workflows="$shard/.github/workflows"
minute=$(sed -nE 's/^    - cron: "([0-9]+) .*/\1/p' "$workflows/discover.yml")
if [[ ! "$minute" =~ ^[0-5]?[0-9]$ || "$repo" != "https://github.com/ipsw-diffs/$id" ]]; then
  echo "Cannot determine the hourly discovery schedule for $id" >&2
  exit 1
fi
git -C "$shard" ls-files --error-unmatch README.md .github/workflows/discover.yml > /dev/null
if [[ -f "$workflows/poll.yml" ]]; then
  git -C "$shard" ls-files --error-unmatch .github/workflows/poll.yml > /dev/null
fi
uv run --frozen ipsw-diff-catalog render-archive --manifests-dir "$shard/manifests" \
  --destination-repository "$repo" --output "$shard/README.md"
sed -e "s/@PIN@/$pin/g" -e "s/@SHARD@/$id/g" -e "s/@MINUTE@/$minute/g" \
  automation/discover.yml.in > "$workflows/discover.yml"
if [[ -f "$workflows/poll.yml" ]]; then
  unlink "$workflows/poll.yml"
fi
git -C "$shard" diff --check
git -C "$shard" diff --stat
