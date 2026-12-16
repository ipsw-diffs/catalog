#!/usr/bin/env bash
# Dispatches catalog-publish.yml whenever a shard's main branch moves, and every
# REPUBLISH_INTERVAL seconds so a publication waiting for AppleDB is retried, until
# POLL_DURATION has passed. GitHub runs scheduled workflows hours late, so this loop is what
# carries a merged shard diff to the catalog and the social publisher within minutes.
set -euo pipefail

: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
: "${GH_TOKEN:?GH_TOKEN is required}"
: "${POLL_INTERVAL:?POLL_INTERVAL is required}"
: "${POLL_DURATION:?POLL_DURATION is required}"
: "${REPUBLISH_INTERVAL:?REPUBLISH_INTERVAL is required}"

scripts="$(dirname "${BASH_SOURCE[0]}")"
healthy=false
last_heads=""
last_dispatch=$((-REPUBLISH_INTERVAL))

# A shard GitHub has blocked reads as "blocked", so the other shards still publish.
shard_heads() {
  bash "$scripts/shard-inventory.sh" automation/shards.json |
    jq --exit-status --raw-output 'map("\(.id)=\(.commit // "blocked")") | join(" ")'
}

poll_once() {
  local heads
  heads="$(shard_heads)" || {
    echo "::warning::could not read every shard head"; return 1
  }
  if [ "$heads" = "$last_heads" ] &&
    [ $((SECONDS - last_dispatch)) -lt "$REPUBLISH_INTERVAL" ]; then
    return
  fi
  if gh workflow run catalog-publish.yml --repo "$GITHUB_REPOSITORY" --ref main; then
    last_heads="$heads"
    last_dispatch=$SECONDS
    echo "::notice::dispatched catalog-publish.yml"
  else
    echo "::warning::could not dispatch catalog-publish.yml"
    return 1
  fi
}

end=$((SECONDS + POLL_DURATION))
while [ "$SECONDS" -lt "$end" ]; do
  started=$SECONDS
  if poll_once; then healthy=true; else healthy=false; fi
  pause=$((started + POLL_INTERVAL - SECONDS))
  left=$((end - SECONDS))
  if [ "$pause" -gt "$left" ]; then
    pause=$left
  fi
  if [ "$pause" -gt 0 ]; then
    sleep "$pause"
  fi
done
if [[ -n "${GITHUB_OUTPUT:-}" ]]; then echo 'finished=true' >> "$GITHUB_OUTPUT"; fi
if [[ "$healthy" != true ]]; then
  echo "::error::The last catalog check failed"
  exit 1
fi
