#!/usr/bin/env bash
# Older ipsw versions can exit zero and emit a README after entire volume jobs fail.
set -euo pipefail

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
