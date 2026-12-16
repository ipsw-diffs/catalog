from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.helpers import commit_all, git, init_repo, populate_destination

if TYPE_CHECKING:
    from tests.helpers import Repositories

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
BRANCH = "generated/ios-1-A2"
REPOSITORY = "ipsw-diffs/ios-1"
TAG = "payload/report"


def _fixture(tmp_path: Path) -> dict[str, str]:
    repo = tmp_path / "work"
    origin = tmp_path / "remote"
    init_repo(repo)
    init_repo(origin)
    git(repo, "remote", "add", "origin", str(origin))
    (repo / "track.json").write_text("{}")
    base = commit_all(repo, "main")
    (repo / "report").mkdir()
    (repo / "report/README.md").write_text("report")
    source = commit_all(repo, "payload")
    git(repo, "tag", TAG)
    (repo / "diffs").mkdir()
    (repo / "report").rename(repo / "diffs/report")
    (repo / "provenance").mkdir()
    (tmp_path / "discovery-before.json").write_text('{"edges":[{"build":"A2"}]}')
    (repo / "provenance/report.json").write_text(
        json.dumps(
            {
                "source_tag": TAG,
                "workflow_commit": base,
                "catalog_commit": "a" * 40,
                "signatures": {"commit": "b" * 40},
                "discovery": {"edges": [{"build": "A2"}]},
            }
        )
    )
    head = commit_all(repo, "publish")
    git(repo, "push", "--quiet", "--atomic", "origin", f"HEAD:refs/heads/{BRANCH}", TAG)
    return {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_SHA": base,
        "GITHUB_REPOSITORY": REPOSITORY,
        "MANIFESTS_RELATIVE": "manifests",
        "CATALOG_COMMIT": "a" * 40,
        "SYMBOLICATOR_COMMIT": "b" * 40,
        "TRACK_ID": "ios-1",
        "DIFF_NAME": "report",
        "NEXT_BUILD": "A2",
        "SOURCE_COMMIT": source,
        "SOURCE_TAG": TAG,
        "BRANCH": BRANCH,
        "EXPECTED_HEAD": head,
        "TREE": git(repo, "rev-parse", "HEAD^{tree}"),
    }


def _run(env: dict[str, str], script: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", str(SCRIPTS / script), *args],
        cwd=Path(env["RUNNER_TEMP"]) / "work",
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )


def _github(tmp_path: Path, env: dict[str, str]) -> None:
    pull = {
        "html_url": "https://github.com/ipsw-diffs/ios-1/pull/1",
        "head": {"repo": {"full_name": REPOSITORY}, "ref": BRANCH, "sha": env["EXPECTED_HEAD"]},
        "base": {"ref": "main", "sha": env["GITHUB_SHA"]},
        "state": "open",
        "draft": False,
        "merged": False,
        "merge_commit_sha": None,
    }
    (tmp_path / "pull").write_text(json.dumps(pull))
    (tmp_path / "sleep").write_text("#!/bin/sh\nset -eu\nexit 0\n")
    (tmp_path / "sleep").chmod(0o755)
    gh = tmp_path / "gh"
    gh.write_text(r"""#!/bin/sh
set -eu
cd "$RUNNER_TEMP"
case "$1 $2" in
  "api --paginate") cat open-pulls ;;
  "api --method")
    if test -f exists; then echo '[{"number":1}]'; else echo '[]'; fi ;;
  "api repos/ipsw-diffs/ios-1/pulls/1") cat pull ;;
  "api repos/ipsw-diffs/ios-1/git/commits/"*)
    jq -n '{tree:{sha:env.TREE},parents:[{sha:env.GITHUB_SHA}]}' ;;
  "pr create") touch exists; exit 1 ;;
  "pr merge")
    echo "$*" >> attempts
    if test ! -f attempted; then
      touch attempted
      echo "Base branch was modified" >&2
      exit 1
    fi
    jq '.merged=true | .state="closed" | .merge_commit_sha=env.EXPECTED_HEAD' pull > result
    mv result pull
    exit 1 ;;
  *) exit 9 ;;
esac
""")
    gh.chmod(0o755)


def test_lost_create_and_merge_replies_and_transient_base_error(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _github(tmp_path, env)
    for _ in range(2):
        result = _run(env, "publish-pr.sh", BRANCH, "title", "body")
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip().endswith("/pull/1")
    attempts = (tmp_path / "attempts").read_text().splitlines()
    assert len(attempts) == 2  # noqa: PLR2004
    assert all(f"--match-head-commit {env['EXPECTED_HEAD']}" in line for line in attempts)


@pytest.mark.parametrize("change", ["head", "base", "tag", "draft", "tree", "closed"])
def test_changed_publication_requires_review(tmp_path: Path, change: str) -> None:
    env = _fixture(tmp_path)
    _github(tmp_path, env)
    (tmp_path / "exists").touch()
    pull = json.loads((tmp_path / "pull").read_text())
    if change in {"head", "base"}:
        pull[change]["sha"] = "f" * 40
    elif change == "draft":
        pull["draft"] = True
    elif change == "closed":
        pull["state"] = "closed"
    elif change == "tag":
        env["SOURCE_COMMIT"] = "c" * 40
    elif change == "tree":
        pull.update(merged=True, merge_commit_sha="a" * 40)
        env["TREE"] = "f" * 40
    (tmp_path / "pull").write_text(json.dumps(pull))
    assert _run(env, "publish-pr.sh", BRANCH, "title", "body").returncode != 0
    assert not (tmp_path / "attempts").exists()


@pytest.mark.parametrize("change", ["none", "base", "catalog", "edge", "missing-tag", "extra-file"])
def test_resume_shard_push_is_bound_to_inputs_and_scope(tmp_path: Path, change: str) -> None:
    env = _fixture(tmp_path)
    repo = tmp_path / "work"
    if change == "base":
        env["GITHUB_SHA"] = "0" * 40
    elif change == "catalog":
        env["CATALOG_COMMIT"] = "c" * 40
    elif change == "edge":
        (tmp_path / "discovery-before.json").write_text('{"edges":[{"build":"A3"}]}')
    elif change == "missing-tag":
        env["SOURCE_TAG"] = "payload/missing"
    elif change == "extra-file":
        (repo / "other").write_text("unexpected")
        commit_all(repo, "unexpected change")
        git(repo, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
    git(repo, "checkout", "--detach", "HEAD~2")
    result = _run(env, "resume-generation.sh")
    if change == "none":
        assert result.returncode == 0, result.stderr
        assert git(repo, "rev-parse", "HEAD") == env["EXPECTED_HEAD"]
        assert "resume=true" in (tmp_path / "output").read_text()
    else:
        assert result.returncode != 0
        assert not (tmp_path / "output").exists()


def test_catalog_resumes_only_equal_tree_on_same_base(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _github(tmp_path, env)
    (tmp_path / "open-pulls").write_text("[]")
    env["GITHUB_SHA"] = env["SOURCE_COMMIT"]
    result = _run(env, "catalog-branch.sh")
    assert result.returncode == 0, result.stderr
    repo = tmp_path / "work"
    (repo / "extra").write_text("change")
    commit_all(repo, "different tree")
    assert _run(env, "catalog-branch.sh").returncode != 0


def test_catalog_stops_before_pushing_a_competing_tree(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    _github(tmp_path, env)
    env["BRANCH"] = "generated/catalog-new"
    other = {
        "head": {"repo": {"full_name": REPOSITORY}, "ref": "generated/catalog-old"},
        "html_url": "https://example.com/pull/1",
    }
    (tmp_path / "open-pulls").write_text(json.dumps([other]))
    result = _run(env, "catalog-branch.sh")
    assert result.returncode != 0
    assert "https://example.com/pull/1" in result.stderr
    assert not git(tmp_path / "work", "ls-remote", "origin", f"refs/heads/{env['BRANCH']}")


def test_only_new_unlabeled_reports_are_deferred(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    repo = tmp_path / "work"
    for directory in ("entries", "specs"):
        (repo / directory).mkdir()
        for name, platform in (("known", "iOS"), ("ready", "macOS"), ("waiting", "iOS")):
            row = {"platform": platform, "from": {"build": "A1"}, "to": {"build": "A2"}}
            (repo / directory / f"{name}.json").write_text(json.dumps(row))
        git(repo, "add", f"{directory}/known.json")
    (tmp_path / "missing.json").write_text('[["iOS", "A2"]]')
    result = _run(env, "defer-unlabeled.sh")
    assert result.returncode == 0, result.stderr
    for directory in ("entries", "specs"):
        assert sorted(x.name for x in (repo / directory).iterdir()) == ["known.json", "ready.json"]


def test_resume_without_existing_refs_allows_initial_generation(tmp_path: Path) -> None:
    env = _fixture(tmp_path)
    env.update(NEXT_BUILD="A3", SOURCE_TAG="payload/new")
    result = _run(env, "resume-generation.sh")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "output").read_text().strip() == "resume=false"


def test_prepare_local_shard_preserves_schedule_and_pins_action(
    tmp_path: Path,
    repositories: Repositories,
) -> None:
    catalog = tmp_path / "catalog"
    init_repo(catalog)
    (catalog / "scripts").mkdir()
    (catalog / "automation").mkdir()
    script = catalog / "scripts/prepare-shard.sh"
    script.write_bytes((SCRIPTS / script.name).read_bytes())
    template = Path("automation/discover.yml.in")
    (catalog / template).write_bytes(template.read_bytes())
    (catalog / "automation/shards.json").write_text(
        json.dumps({"shards": [{"id": "ios-1", "repository": f"https://github.com/{REPOSITORY}"}]})
    )
    commit_all(catalog, "catalog")
    action = tmp_path / "diff-action"
    init_repo(action)
    (action / ".github/workflows").mkdir(parents=True)
    (action / ".github/workflows/diff.yml").write_text("shared workflow")
    (action / "action.yml").write_text("composite")
    pin = commit_all(action, "action")
    git(action, "update-ref", "refs/remotes/origin/main", pin)
    shard = repositories.destination
    populate_destination(repositories)
    git(shard, "remote", "set-url", "origin", f"https://github.com/{REPOSITORY}.git")
    (shard / "track.json").write_text('{"id":"ios-1"}')
    (shard / "README.md").write_text("stale")
    workflows = shard / ".github/workflows"
    workflows.mkdir(parents=True)
    (workflows / "poll.yml").write_text("polling")
    caller = workflows / "discover.yml"
    caller.write_text('    - cron: "23 * * * *"\n')
    head = commit_all(shard, "caller")
    uv = tmp_path / "uv"
    uv.write_text('#!/bin/sh\nset -eu\nshift 3\nexec ipsw-diff-catalog "$@"\n')
    uv.chmod(0o755)
    result = subprocess.run(  # noqa: S603
        ["bash", str(script), str(shard)],
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert git(shard, "rev-parse", "HEAD") == head
    assert not (workflows / "poll.yml").exists()
    assert 'cron: "23 * * * *"' in caller.read_text()
    assert f"ipsw-diffs/diff-action/.github/workflows/diff.yml@{pin}" in caller.read_text()
    assert caller.read_text().count("uses:") == 1
    assert "github.event_name == 'schedule'" in caller.read_text()
    assert "ipsw-diffs/catalog/" not in caller.read_text()
    assert repositories.spec.entrypoint in (shard / "README.md").read_text()


@pytest.mark.parametrize(
    ("log", "code", "passes"),
    [
        ("Scanning filesystem volume", 0, True),
        ("Skipping SystemOS volume (DMG digest unchanged)", 0, True),
        ("failed to process filesystem volume error=failed to mount Old fs volume", 0, False),
        ("failed to finalize machos job", 0, False),
        ("disabling entitlements job: setup failed", 0, False),
        ("diff report is incomplete", 0, False),
        ("unexpected exit", 2, False),
    ],
)
def test_generator_rejects_incomplete_output_even_if_a_report_exists(
    tmp_path: Path, log: str, code: int, *, passes: bool
) -> None:
    ipsw = tmp_path / "ipsw"
    ipsw.write_text(
        '#!/bin/sh\nset -eu\ntest "$1" = diff\necho "$LOG" >&2\n'
        'echo "Creating diff file Markdown README"\nexit "$CODE"\n'
    )
    ipsw.chmod(0o755)
    result = subprocess.run(  # noqa: S603
        ["bash", str(SCRIPTS / "run-diff.sh")],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "LOG": log,
            "CODE": str(code),
        },
        text=True,
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) is passes
    assert log in result.stdout


@pytest.mark.parametrize("failure", [False, True])
def test_aea_metadata_is_private_pinned_and_temporary(tmp_path: Path, *, failure: bool) -> None:
    repo = tmp_path / "ipsw-config/appledb"
    repo.parent.mkdir()
    init_repo(repo)
    url = "https://updates.cdn-apple.com/full.aea"
    record = repo / "25G5511b.json"
    links = [
        {"active": True, "url": url, "decryptionKey": "fixture-only"},
        {"active": True, "url": "https://example.com/other", "decryptionKey": "unrelated"},
    ]
    record.write_text(json.dumps({"sources": [{"type": "ota", "links": links}]}))
    commit = commit_all(repo, "pinned OTA metadata")
    record.write_text("{}")
    decision = {
        "appledb": {"commit": commit},
        "edges": [
            {
                "to": {
                    "appledb_path": record.name,
                    "source": {"url": url, "input": "Mac17,6_26.7.5_25G5511b_OTA.aea"},
                }
            }
        ],
    }
    (tmp_path / "discovery-before.json").write_text(json.dumps(decision))
    tool = tmp_path / "ipsw"
    tool.write_text("""#!/bin/sh
set -eu
test "$3" = --key-db
test "$(ls -ld "$4" | cut -c1-10)" = "-rw-------"
jq -e 'length == 1 and .[0].filename == env.NEXT_INPUT and .[0].key == "fixture-only"' "$4"
echo verified
exit "$RESULT"
""")
    tool.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "INPUT_KIND": "ota",
        "PREVIOUS_INPUT": "Mac17,6_26.7.4_25G429_OTA.zip",
        "NEXT_INPUT": "Mac17,6_26.7.5_25G5511b_OTA.aea",
        "RESULT": "1" if failure else "0",
    }
    result = subprocess.run(  # noqa: S603
        ["bash", str(SCRIPTS / "run-diff.sh")], env=env, text=True, capture_output=True, check=False
    )
    assert result.returncode == int(failure)
    assert "verified" in result.stdout
    assert "fixture-only" not in result.stdout + result.stderr
    assert not list(tmp_path.glob("ota-metadata.*"))
