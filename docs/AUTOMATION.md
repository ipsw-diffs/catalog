# Firmware diff automation

The catalog links to immutable shard revisions. Discovery, generation, catalog publication
and social posting are separate jobs. Generation and catalog publication each open and
squash-merge their own pull request after local checks. The two merges are independent.

## Shards and shared code

Each shard has one caller at `.github/workflows/discover.yml`. It pins the reusable
workflow in `ipsw-diffs/diff-action` to a full commit SHA. Keep the device, platform,
major version, anchor and OTA policy in `track.json`. The caller sets the schedule,
event filters and permissions. It contains no firmware commands.

The reusable workflow coordinates polling, discovery, generation holds and generation.
Its composite action watches the shard. It pins the same catalog revision as the
nested `discover.yml` and `generate.yml` workflows. The catalog remains responsible for
the selection algorithm, source queries, actual ipsw diff command, immutable publication
and verification. Changes to the action or catalog take effect only after updating the pins.

## Five-minute polling on GitHub

The shard's hourly schedule starts a monitor. It reads the current policy and manifests
from main every five minutes, including opted-in OTA inventories. When it sees a candidate
it dispatches the same caller with `poll=false`. That run repeats discovery and may
generate one report. The two modes use separate concurrency groups. Manual dispatch
defaults to one check. PR events only run read-only discovery.

The catalog's `catalog-poll.yml` checks shard revisions every five minutes and dispatches
publication when they change. It also retries every 30 minutes for pending labels.
Catalog publication and social reporting retain their hourly backup schedules.

A monitor that completes its polling window starts the next worker. A failed final check
marks the run failed even if earlier samples succeeded. The handoff still runs. Cancellation
and setup failures leave recovery to the next scheduled run. The five-minute interval
is a target, subject to GitHub scheduling and query time. Nine enabled shards plus the
catalog occupy about ten hosted Linux runners continuously. No host timer is required.

## Rolling out a change

1. Publish catalog changes first. Update the catalog SHA in the composite action and both
   nested calls in `diff-action`, then run its tests and publish it. The checkout must be
   clean, at `origin/main`, and beside this repository.
2. From the clean catalog checkout run the following in Fish or zsh for each clean shard.

   ```sh
   bash scripts/prepare-shard.sh /path/to/ios-27
   ```

   The helper preserves the staggered cron minute and track, regenerates the README from
   recursive manifests, writes the single pinned caller and removes a legacy poll caller
   if present. It makes local edits only. Review the diff before landing it.
3. Confirm the new caller's commit SHA is reachable, then verify a read-only discovery
   run before enabling automatic generation. An hourly schedule or a manual dispatch
   with **poll** selected starts the monitor. Confirm the catalog polling schedule too.
   Keep disabled shards out of the rollout and preserve existing generation holds.

## Discovery and generation

The authoritative platform, device, major, anchor and OTA setting are in each shard's
`track.json`. Discovery reads AppleDB Git objects, checks selected URLs, sizes and SHA-256
digests against the ipsw inventory, and uses merged build pairs to determine missing
comparisons per version train. The anchor can start an unpublished train. Ambiguous
ordering stops discovery. iOS 17 uses an iPadOS source. Full OTA fallback and Pallas
discovery are currently limited to opted-in macOS tracks. Each full OTA keeps its ZIP
or AEA extension. A single comparison can span both containers. For AEA inputs the
runner looks up optional AppleDB metadata by exact source URL at the discovery commit
and supplies it privately to ipsw under the local input name. The temporary file is
removed on exit. Download sizes and SHA-256 checks apply to both containers.

Only a candidate on main from a workflow dispatch can generate. An open
`generation-failed` issue holds that shard. The workflow selects the first edge again,
downloads and verifies both inputs, and runs ipsw. The wrapper rejects known volume
and task failure diagnostics even if ipsw exits successfully and writes a partial README.
It commits the source payload,
tags it as `payload/DIFF`, and creates a second commit with the published layout,
manifest, provenance and README. The README uses all shard manifests, including
historical sources and nested device directories. A workflow pin fixes the tools
without freezing the list of reports.

Before pushing, generation checks the report inputs, source and destination inventories,
canonical manifest, provenance, payload tag and README, and confirms discovery no longer
queues the build. It pushes the generated branch and tag together. Publication checks
the PR head and base, uses the expected head when merging, then compares the squash
commit's parent and tree with the validated main revision and publication tree.

### Recovering an interrupted publication

Read the failed run before closing a generation hold. Keep both the branch and tag.
After the hold is closed, a new discovery can revalidate an interrupted pair without
downloading firmware again. Both commits must have the expected parents and scope.
The recorded workflow, tooling, signatures and selected edge must still agree.
A lone ref, changed input, changed base, different head or closed unmerged PR needs review.
If the PR already merged, check the merged tree before clearing the hold.

Both publishers look up the existing PR and reread its state between bounded merge
attempts. A lost reply can resolve to a verified merge. Automation never deletes a tag
or rewrites the branch to resolve a disagreement.

## Catalog publication

`automation/shards.json` is the reviewed inventory. Detection resolves main commits
and reconciles locally. The write job repeats reconciliation at those exact commits.
A GitHub block response skips the affected shard in both reconciliation and audit.
Other failures to read a shard stop the run. The skipped reports keep their recorded
identities. The iOS 26 browser links to frozen legacy sources where possible and marks
shard-only reports unavailable. Remove this presentation exception after reinstatement
and a successful audit of the restored revisions.

A new manifest must agree with its immutable tag and source tree. Reconciliation checks
the selected discovery inputs against the recorded roles, URLs, sizes and digests.
The remote audit compares the recorded commits and trees. Its logical byte total comes
from the catalog entry and is checked against the manifest. Generation and initial
reconciliation measure bytes from the blobs.

Release names come from a pinned AppleDB commit. When a build is missing, publication
can query Pallas. It records just the label fields and the observation date in
`metadata/releases.pallas.json` when needed so CI can reproduce the result offline
against the same AppleDB revision. AppleDB takes precedence once it has the build.
If both sources lack a label, only newly generated pairs using the unresolved build
are set aside. The next reconciliation will pick them up again.

Publication runs the checks inside the job before creating a content-addressed branch.
If it already exists, its tree and parent must match the regenerated candidate.
A different open catalog publication PR requires review before another tree can publish.
GitHub may [require approval for PR workflows][triggers] opened with the job token.
Independent PR CI therefore cannot substitute for checks in the writing job.

## Social reporting

A verified catalog merge explicitly dispatches [the social publisher](../social/README.md).
The publisher also handles pushes to main that touch `catalog.json`. Its environment
must be restricted to main. Require Code Owner review on the workflows, scripts, publisher,
automation files and CODEOWNERS. Keep posting credentials in the social environment.

The publisher reads the catalog and release names at the same revision. A changed or
removed historical row stops queue synchronization. Preparation errors leave the report
queued. A send with an uncertain outcome requires manual review of the state issue.
Bootstrap clears the queue and pending state. Never use it as a retry.

[triggers]: https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow
