#!/usr/bin/env bash
# Only a tree just revalidated on the same main revision is eligible for reuse.
set -euo pipefail

ref="refs/heads/$BRANCH"
tree=$(git rev-parse 'HEAD^{tree}')
existing=$(git ls-remote origin "$ref")
others=$(gh api --paginate "repos/$GITHUB_REPOSITORY/pulls?state=open&base=main&per_page=100" |
  jq -r --arg branch "$BRANCH" --arg repo "$GITHUB_REPOSITORY" '
    .[] | select(.head.repo.full_name == $repo and .head.ref != $branch and
      (.head.ref | startswith("generated/catalog-"))) | .html_url')
if [[ -n "$others" ]]; then
  echo "Another catalog tree is awaiting review. Resolve before publishing $BRANCH:" >&2
  echo "$others" >&2
  exit 1
fi
if [[ -z "$existing" ]]; then
  git push --atomic origin "HEAD:$ref"
else
  git fetch --quiet --no-tags origin "$ref"
  if [[ "$(git rev-parse 'FETCH_HEAD^{tree}')" != "$tree" ||
    "$(git show -s --format=%P FETCH_HEAD)" != "$GITHUB_SHA" ]]; then
    echo "$BRANCH differs from the validated catalog tree or main revision" >&2
    exit 1
  fi
  git checkout --quiet --detach FETCH_HEAD
fi
