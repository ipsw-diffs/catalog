# Firmware diff automation

The catalog links to immutable shard revisions. Discovery, generation, catalog publication
and social posting are separate jobs. Generation and catalog publication each open and
squash-merge their own pull request after local checks. The two merges are independent.

## What triggers work

Each shard runs discovery on its existing staggered hourly schedule and on manual dispatch.
A PR touching the track, reports, manifests or caller runs read-only discovery. The catalog
checks hourly for merged reports, and social checks hourly for work left in the queue.

For lower latency, run one short check from the root of a trusted, up-to-date catalog
checkout on a host with GitHub CLI access to dispatch the shard and catalog workflows.
This avoids keeping a hosted runner active during the wait between checks. For example,
the command for a five-minute host timer on macOS is the following, in Fish or zsh.

```sh
bash scripts/check-updates.sh ~/Library/Caches/ipsw-diffs/observations
```

Use a single timer with no overlapping runs. The first observation seeds the directory.
Subsequent invocations compare each AppleDB platform and major version directory's tree ID
and dispatch discovery only for changed tracks. A changed shard main revision triggers
catalog publication. A failed dispatch leaves its checkpoint unchanged and exits nonzero.
The authoritative checks still run in Actions. For example, a Pallas-only build can be
discovered by scheduled discovery before AppleDB changes. GitHub schedules can run late.
The host timer is separate from this repository and is not installed by a checkout.

## Rolling out a catalog workflow change

1. Land the catalog change first. Fetch origin so the local catalog commit is reachable
   from `origin/main`. The helper uses the full local HEAD as the reusable workflow pin.
2. In the clean catalog checkout, run the following for each clean shard checkout.
   Here `/path/to/ios-27` is the shard's repository root.

   ```sh
   bash scripts/prepare-shard.sh /path/to/ios-27
   ```

   This regenerates the shard README from the actual reports and recursive manifest
   set, writes the discovery caller using the existing cron minute, and removes the
   superseded polling caller. Review each diff before landing it. The helper makes
   local edits only. No branch, commit, push, PR or dispatch is created.
3. Check the caller pin and active schedules in each shard. Until the caller changes,
   a shard can keep using the old pinned poller. After the transition, a running old
   poller may fail its final dispatch because its caller was removed.
4. Confirm the next scheduled discovery completes and that the README lists every
   manifest. Seed the host timer if needed. Never restart a held or disabled shard
   as part of the rollout.

## Discovery and generation

The authoritative platform, device, major, anchor and OTA setting are in each shard's
`track.json`. Discovery reads AppleDB Git objects, checks selected URLs, sizes and SHA-256
digests against the ipsw inventory, and uses merged build pairs to determine missing
comparisons per version train. The anchor can start an unpublished train. Ambiguous
ordering stops discovery. iOS 17 uses an iPadOS source. Full OTA fallback and Pallas
discovery are currently limited to opted-in macOS tracks.

Only a candidate on main from a schedule or dispatch can generate. An open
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
