#!/usr/bin/env bash
# Run once from a trusted host timer. Each successful dispatch checkpoints its own input.
set -euo pipefail

state=${1:?usage: check-updates.sh STATE_DIRECTORY}
scripts=$(dirname "${BASH_SOURCE[0]}")
mkdir -p "$state"
inventory=$(bash "$scripts/shard-inventory.sh" automation/shards.json)
heads=$(jq -cr 'map({id,commit})' <<< "$inventory")

dispatch_change() {
  local key=$1 revision=$2 repo=$3 workflow=$4
  local prior="$state/$key"
  if [[ -f "$prior" ]]; then
    if [[ "$(cat "$prior")" == "$revision" ]]; then return; fi
    gh workflow run "$workflow" --repo "$repo" --ref main || return 1
    echo "Dispatched $repo $workflow"
  fi
  # Seed without triggering all shards on first use.
  printf '%s\n' "$revision" > "$prior.next" && mv "$prior.next" "$prior"
}

failed=0
dispatch_change catalog "$heads" ipsw-diffs/catalog catalog-publish.yml || failed=1

# Directory tree IDs are change hints only. Each caller re-runs exact discovery.
commit=$(gh api repos/littlebyteorg/appledb/commits/main --jq .sha)
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
tracks=$(jq -r '.[] | select(.commit) | [.id, .commit] | @tsv' <<< "$inventory")
while IFS=$'\t' read -r id head; do
  [[ "$id" =~ ^(ios|macos)-[0-9]+$ && "$head" =~ ^[0-9a-f]{40}$ ]]
  policy="$state/$id.policy"
  if [[ ! -f "$policy" || "$(jq -r .head "$policy")" != "$head" ]]; then
    gh api -H 'Accept: application/vnd.github.raw+json' \
      "repos/ipsw-diffs/$id/contents/track.json?ref=$head" |
      jq -e --arg id "$id" --arg head "$head" '
        select(.id == $id and (.appledb_platform == "macOS" or
          .appledb_platform == "iPadOS" or .appledb_platform == "iOS")) |
        {head: $head, os: .appledb_platform, major: .major_version}' > "$policy.next"
    mv "$policy.next" "$policy"
  fi
  os=$(jq -er .os "$policy")
  major=$(jq -er .major "$policy")
  index="$state/$os.index"
  if [[ ! -f "$index" || "$(jq -r .commit "$index")" != "$commit" ]]; then
    gh api "repos/littlebyteorg/appledb/contents/osFiles/$os?ref=$commit" |
      jq -e --arg commit "$commit" '{commit: $commit, dirs:
        [.[] | select(.type == "dir") | {name,sha}]}' > "$index.next"
    mv "$index.next" "$index"
  fi
  trees=$(jq -ce --arg suffix " - $major.x" '
    [.dirs[] | select(.name | endswith($suffix)) | .sha] | sort |
    if length > 0 then . else error("missing AppleDB directories for " + $suffix) end' "$index")
  dispatch_change "$id" "$trees" "ipsw-diffs/$id" discover.yml || failed=1
done <<< "$tracks"
exit "$failed"
