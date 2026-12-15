#!/usr/bin/env bash
# An interrupted atomic push must have both refs. Never replace either one.
set -euo pipefail

branch="generated/$TRACK_ID-$NEXT_BUILD"
refs=$(git ls-remote origin "refs/heads/$branch" "refs/tags/$SOURCE_TAG")
if [[ -z "$refs" ]]; then
  echo 'resume=false' >> "$GITHUB_OUTPUT"
  exit 0
fi
head=$(awk '$2 ~ /^refs\/heads\// {print $1}' <<< "$refs")
source_commit=$(awk '$2 ~ /^refs\/tags\// {print $1}' <<< "$refs")
if [[ -z "$head" || -z "$source_commit" ]]; then
  echo "Incomplete publication for $branch. Review branch and $SOURCE_TAG together." >&2
  exit 1
fi

# Full history and tags were checked out at the start of the job.
if [[ "$(git show -s --format=%P "$head")" != "$source_commit" ||
  "$(git show -s --format=%P "$source_commit")" != "$GITHUB_SHA" ||
  "$(git rev-parse "refs/tags/$SOURCE_TAG")" != "$source_commit" ]]; then
  echo "$branch and $SOURCE_TAG must preserve the publication chain from $GITHUB_SHA" >&2
  exit 1
fi
git rev-parse --verify "$source_commit:$DIFF_NAME" > /dev/null
git diff --exit-code --name-only "$GITHUB_SHA" "$source_commit" -- . ":(exclude)$DIFF_NAME"
manifest="$MANIFESTS_RELATIVE/$DIFF_NAME.json"
provenance="provenance/$DIFF_NAME.json"
git diff --exit-code --name-only "$GITHUB_SHA" "$head" -- . ':(exclude)README.md' \
  ":(exclude)diffs/$DIFF_NAME" ":(exclude)$manifest" ":(exclude)$provenance"
for commit in "$source_commit" "$head"; do
  if git cat-file commit "$commit" | grep '^gpgsig ' > /dev/null; then
    echo "Unexpected signature on $commit" >&2
    exit 1
  fi
done
git show "$head:$provenance" | jq -e --slurpfile decision "$RUNNER_TEMP/discovery-before.json" '
  .source_tag == env.SOURCE_TAG and .workflow_commit == env.GITHUB_SHA and
  .catalog_commit == env.CATALOG_COMMIT and .signatures.commit == env.SYMBOLICATOR_COMMIT and
  .discovery.edges[0] == $decision[0].edges[0]' > /dev/null || {
  echo "$branch provenance differs from the selected workflow, source or inputs" >&2
  exit 1
}
git checkout --quiet --detach "$head"
printf 'resume=true\ncommit=%s\n' "$source_commit" >> "$GITHUB_OUTPUT"
