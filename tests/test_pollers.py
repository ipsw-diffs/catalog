from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _mock(directory: Path, name: str, body: str) -> None:
    path = directory / name
    path.write_text("#!/bin/sh\nset -eu\n" + body)
    path.chmod(0o755)


SHARDS = ("macos-15", "macos-26")
HEAD = "a" * 40
BLOCKED_REPLY = {
    "message": "Repository access blocked",
    "block": {"reason": "tos", "created_at": "2026-11-24T09:45:21Z"},
}


def _shard_api(
    tmp_path: Path,
    *,
    api_fails: bool = False,
    blocked: bool = False,
) -> dict[str, str]:
    """Write the shard registry and a gh mock; return the environment that runs them."""
    automation = tmp_path / "work/automation"
    automation.mkdir(parents=True)
    (automation / "shards.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "shards": [
                    {
                        "id": shard,
                        "repository": f"https://github.com/ipsw-diffs/{shard}",
                        "branch": "main",
                    }
                    for shard in SHARDS
                ],
            }
        )
    )
    fixture = tmp_path / "fixture"
    fixture.mkdir()
    mocks = tmp_path / "mocks"
    mocks.mkdir()
    if api_fails:
        api = "echo 'HTTP 502: Bad Gateway' >&2; exit 1"
    else:
        api = f"printf '%s\\n' '{json.dumps({'sha': HEAD})}'"
    if blocked:
        api = (
            f"case \"$2\" in */macos-26/*) printf '%s\\n' '{json.dumps(BLOCKED_REPLY)}'; "
            "exit 1 ;; esac\n" + api
        )
    _mock(
        mocks,
        "gh",
        f"""
case "$1" in
  api)
    case "$*" in
      *appledb/commits*) cat "$FIXTURE/appledb"; exit 0 ;;
      *contents/track.json*)
        id=$(echo "$*" | sed 's|.*ipsw-diffs/||; s|/contents.*||')
        printf '{{"id":"%s","major_version":%s,"appledb_platform":"macOS"}}' \\
          "$id" "$(echo "$id" | cut -d- -f2)"; exit 0 ;;
      *contents/osFiles*) cat "$FIXTURE/index"; exit 0 ;;
      *macos-15/commits*) if test -f "$FIXTURE/head"; then cat "$FIXTURE/head"; exit 0; fi ;;
    esac
{api}
    ;;
  workflow)
    printf '%s %s\\n' "$3" "$5" >> "$FIXTURE/dispatches"
    test ! -e "$FIXTURE/fail" ;;
  *) exit 9 ;;
esac
""",
    )
    return {
        **os.environ,
        "PATH": f"{mocks}{os.pathsep}{os.environ['PATH']}",
        "FIXTURE": str(fixture),
    }


def _shard_inventory(env: dict[str, str], tmp_path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", str(ROOT / "scripts/shard-inventory.sh"), "automation/shards.json"],
        cwd=tmp_path / "work",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_shard_inventory_lists_a_blocked_shard_with_githubs_reason(tmp_path: Path) -> None:
    result = _shard_inventory(_shard_api(tmp_path, blocked=True), tmp_path)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [
        {
            "id": "macos-15",
            "repository": "https://github.com/ipsw-diffs/macos-15",
            "branch": "main",
            "commit": HEAD,
        },
        {
            "id": "macos-26",
            "repository": "https://github.com/ipsw-diffs/macos-26",
            "branch": "main",
            "blocked": "tos",
        },
    ]


def test_shard_inventory_fails_on_any_other_api_error(tmp_path: Path) -> None:
    result = _shard_inventory(_shard_api(tmp_path, api_fails=True), tmp_path)

    assert result.returncode != 0
    assert result.stdout == ""
    assert "cannot read the main head of macos-15:\nHTTP 502: Bad Gateway" in result.stderr


def _poll(tmp_path: Path, env: dict[str, str], revision: str) -> int:
    fixture = tmp_path / "fixture"
    (fixture / "appledb").write_text(revision * 40)
    (fixture / "index").write_text(
        json.dumps(
            [
                {"type": "dir", "name": "24x - 15.x", "sha": revision * 40},
                {"type": "dir", "name": "25x - 26.x", "sha": HEAD},
            ]
        )
    )
    return subprocess.run(  # noqa: S603
        ["bash", str(ROOT / "scripts/check-updates.sh"), str(tmp_path / "state")],
        cwd=tmp_path / "work",
        env=env,
        check=False,
    ).returncode


def test_one_observation_dispatches_only_changed_inputs(tmp_path: Path) -> None:
    env = _shard_api(tmp_path)
    fixture = tmp_path / "fixture"
    assert _poll(tmp_path, env, "a") == 0
    assert not (fixture / "dispatches").exists()
    (fixture / "head").write_text(json.dumps({"sha": "b" * 40}))
    assert _poll(tmp_path, env, "b") == 0
    assert _poll(tmp_path, env, "b") == 0
    assert (fixture / "dispatches").read_text().splitlines() == [
        "catalog-publish.yml ipsw-diffs/catalog",
        "discover.yml ipsw-diffs/macos-15",
    ]


def test_failed_dispatch_is_retried_and_blocked_shard_is_skipped(tmp_path: Path) -> None:
    env = _shard_api(tmp_path, blocked=True)
    fixture = tmp_path / "fixture"
    assert _poll(tmp_path, env, "a") == 0
    (fixture / "fail").touch()
    assert _poll(tmp_path, env, "b") != 0
    (fixture / "fail").unlink()
    assert _poll(tmp_path, env, "b") == 0
    assert (fixture / "dispatches").read_text().splitlines() == [
        "discover.yml ipsw-diffs/macos-15",
        "discover.yml ipsw-diffs/macos-15",
    ]
    assert not (tmp_path / "state/macos-26.policy").exists()


def test_unreadable_inventory_fails_without_dispatch(tmp_path: Path) -> None:
    assert _poll(tmp_path, _shard_api(tmp_path, api_fails=True), "a") != 0
    assert not (tmp_path / "fixture/dispatches").exists()
