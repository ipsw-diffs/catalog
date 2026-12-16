#!/usr/bin/env bash
# Older ipsw versions can exit zero and emit a README after entire volume jobs fail.
set -euo pipefail

# The CLI inventory omits AppleDB's optional AEA metadata. Bind it to the exact
# selected URL and the local input name, keeping it out of discovery and provenance.
write_ota_entry() {
  local side=$1 decision="$RUNNER_TEMP/discovery-before.json" path commit
  path=$(jq -er --arg side "$side" '.edges[0][$side].appledb_path // ""' "$decision")
  # Pallas-only sources have no AppleDB record. ipsw can use automatic lookup.
  if [[ -z "$path" ]]; then return 0; fi
  commit=$(jq -er '.appledb.commit' "$decision")
  [[ "$commit" =~ ^[0-9a-f]{40}$ ]]
  git -C "$RUNNER_TEMP/ipsw-config/appledb" show "$commit:$path" |
    jq -c --slurpfile decision "$decision" --arg side "$side" '
      $decision[0].edges[0][$side].source as $source |
      [.sources[] | select(.type == "ota") | .links[] |
       select(.active == true and .url == $source.url) |
       .decryptionKey | strings | select(length > 0)] | unique |
      if length > 1 then error("ambiguous AppleDB OTA metadata")
      elif length == 1 then {filename: $source.input, key: .[0]}
      else empty end'
}

if [[ "${INPUT_KIND:-}" == ota && ("$PREVIOUS_INPUT" == *.aea || "$NEXT_INPUT" == *.aea) ]]; then
  database=$(mktemp "$RUNNER_TEMP/ota-metadata.XXXXXXXX")
  trap 'rm -f "$database"' EXIT
  {
    if [[ "$PREVIOUS_INPUT" == *.aea ]]; then write_ota_entry from; fi
    if [[ "$NEXT_INPUT" == *.aea ]]; then write_ota_entry to; fi
  } | jq -s . > "$database"
  if jq -e 'length > 0' "$database" > /dev/null; then
    set -- --key-db "$database" "$@"
  fi
fi

ipsw diff --no-color "$@" 2>&1 | awk '
  { print; fflush() }
  /failed to process .+ volume|failed to finalize .+ job|disabling .+ job: setup failed/ ||
  /failed to run volume-major jobs|diff report is incomplete|failed to set up .+ task/ {
    incomplete = 1
  }
  END {
    if (incomplete) {
      print "::error::ipsw reported an incomplete comparison. Refusing publication."
      exit 1
    }
  }
'
