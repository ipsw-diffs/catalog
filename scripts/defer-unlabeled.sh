#!/usr/bin/env bash
# Move only untracked reconciliation outputs. The next run rediscovers them from the shard.
set -euo pipefail

missing="$RUNNER_TEMP/missing.json"
deferred=$(mktemp -d "$RUNNER_TEMP/deferred.XXXXXXXX")
mkdir "$deferred/entries" "$deferred/specs"
git ls-files --others --exclude-standard -- entries > "$deferred/candidates"
while IFS= read -r entry; do
  wait_for_label=$(jq -r --slurpfile missing "$missing" '
    . as $entry | any($missing[0][]; .[0] == $entry.platform and
      (.[1] == $entry.from.build or .[1] == $entry.to.build))' "$entry")
  if [[ "$wait_for_label" == true ]]; then
    spec="specs/${entry#entries/}"
    [[ "$(git ls-files --others --exclude-standard -- "$spec")" == "$spec" ]]
    echo "::notice::Deferring $entry until both builds have labels"
    mv "$entry" "$deferred/entries/"
    mv "$spec" "$deferred/specs/"
  fi
done < "$deferred/candidates"
