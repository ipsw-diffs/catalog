#!/usr/bin/env bash
# Publish a validated tree. Neither a retry nor an ambiguous API response may change the input.
set -euo pipefail

: "${GITHUB_REPOSITORY:?missing repository}"
: "${GITHUB_SHA:?missing validated main revision}"
branch=$1
title=$2
body=$3
repo="repos/$GITHUB_REPOSITORY"
head=$(git rev-parse HEAD)
tree=$(git rev-parse 'HEAD^{tree}')

check_refs() {
  local remote
  remote=$(git ls-remote --exit-code origin "refs/heads/$branch")
  [[ "${remote%%[[:space:]]*}" == "$head" ]] || {
    echo "Publication branch $branch moved from $head. Review before merging." >&2
    exit 1
  }
  if [[ -n "${SOURCE_TAG:-}" ]]; then
    remote=$(git ls-remote --exit-code origin "refs/tags/$SOURCE_TAG")
    [[ "${remote%%[[:space:]]*}" == "${SOURCE_COMMIT:?missing payload revision}" ]] || {
      echo "Source tag $SOURCE_TAG no longer matches $SOURCE_COMMIT" >&2
      exit 1
    }
  fi
}

find_pull() {
  gh api --method GET "$repo/pulls" -f state=all -f "head=${GITHUB_REPOSITORY%/*}:$branch" |
    jq -er 'if length == 0 then "new" elif length == 1 then .[0].number
      else error("multiple pull requests for publication branch") end'
}

read_pull() {
  gh api "$repo/pulls/$number" |
    jq -ec --arg repo "$GITHUB_REPOSITORY" --arg branch "$branch" --arg head "$head" '
      if .head.repo.full_name != $repo or .head.ref != $branch or .head.sha != $head
         or .base.ref != "main" or .draft != false
      then error("unexpected publication PR head, base or draft status")
      else . end'
}

verify_merge() {
  local merged
  merged=$(jq -er '.merge_commit_sha | select(test("^[0-9a-f]{40}$"))' <<< "$pull")
  gh api "$repo/git/commits/$merged" |
    jq -e --arg tree "$tree" --arg base "$GITHUB_SHA" '
      .tree.sha == $tree and [.parents[].sha] == [$base]' > /dev/null || {
      echo "Merged commit $merged differs from the validated tree or base. Review required." >&2
      exit 1
    }
  jq -er '.html_url' <<< "$pull"
}

number=$(find_pull)
if [[ "$number" == new ]]; then
  check_refs
  if url=$(gh pr create --repo "$GITHUB_REPOSITORY" --base main --head "$branch" \
    --title "$title" --body-file "$body"); then
    number=${url##*/}
  else
    echo "Checking whether GitHub accepted the PR despite the error" >&2
    number=$(find_pull)
  fi
fi
[[ "$number" =~ ^[0-9]+$ ]] || {
  echo "No unique PR for $branch" >&2; exit 1
}

# Re-read before every attempt, including after a lost merge response.
for delay in 0 2 5 10; do
  if ((delay)); then sleep "$delay"; fi
  pull=$(read_pull)
  if jq -e '.merged == true' <<< "$pull" > /dev/null; then
    verify_merge
    exit 0
  fi
  if ((delay == 10)); then break; fi
  jq -e --arg base "$GITHUB_SHA" '.state == "open" and .base.sha == $base' \
    <<< "$pull" > /dev/null || {
      echo "PR #$number closed or main moved from $GITHUB_SHA. Revalidate first." >&2
      exit 1
    }
  check_refs
  if gh pr merge "$number" --repo "$GITHUB_REPOSITORY" --squash --match-head-commit "$head" >&2; then
    pull=$(read_pull)
    if jq -e '.merged == true' <<< "$pull" > /dev/null; then
      verify_merge
      exit 0
    fi
  fi
done
echo "Could not confirm merge of $branch at $head. Preserved PR #$number for review." >&2
exit 1
