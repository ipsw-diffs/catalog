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
    moving_head: bool = False,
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
    elif moving_head:
        api = (
            'printf x >> "$FIXTURE/api-calls"\n'
            'printf \'{"sha":"%040d"}\\n\' "$(($(wc -c < "$FIXTURE/api-calls")))"'
        )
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
{api}
    ;;
  workflow) printf '%s\\n' "$3" >> "$FIXTURE/dispatches" ;;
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


def _poll_catalog(
    tmp_path: Path,
    *,
    moving_head: bool,
    republish: str,
    api_fails: bool = False,
    blocked: bool = False,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    env = _shard_api(tmp_path, moving_head=moving_head, api_fails=api_fails, blocked=blocked)
    result = subprocess.run(  # noqa: S603
        ["bash", str(ROOT / "scripts/poll-catalog.sh")],
        cwd=tmp_path / "work",
        env={
            **env,
            "GITHUB_REPOSITORY": "ipsw-diffs/catalog",
            "GH_TOKEN": "unused",
            "POLL_INTERVAL": "1",
            "POLL_DURATION": "3",
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            "REPUBLISH_INTERVAL": republish,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    dispatches = tmp_path / "fixture/dispatches"
    return result, dispatches.read_text().splitlines() if dispatches.exists() else []


def test_catalog_poller_publishes_once_while_shards_stay_put(tmp_path: Path) -> None:
    result, dispatches = _poll_catalog(tmp_path, moving_head=False, republish="100")

    assert result.returncode == 0, result.stderr
    assert dispatches == ["catalog-publish.yml"]


def test_catalog_poller_publishes_again_when_a_shard_moves(tmp_path: Path) -> None:
    result, dispatches = _poll_catalog(tmp_path, moving_head=True, republish="100")

    assert result.returncode == 0, result.stderr
    assert len(dispatches) >= 2  # noqa: PLR2004


def test_catalog_poller_retries_waiting_publication_on_its_interval(tmp_path: Path) -> None:
    result, dispatches = _poll_catalog(tmp_path, moving_head=False, republish="1")

    assert result.returncode == 0, result.stderr
    assert len(dispatches) >= 2  # noqa: PLR2004


def test_catalog_poller_publishes_the_other_shards_when_github_blocks_one(
    tmp_path: Path,
) -> None:
    result, dispatches = _poll_catalog(tmp_path, moving_head=False, republish="100", blocked=True)

    assert result.returncode == 0, result.stderr
    assert dispatches == ["catalog-publish.yml"]
    assert "could not read every shard head" not in result.stdout


def test_catalog_poller_does_not_publish_on_unreadable_heads(tmp_path: Path) -> None:
    result, dispatches = _poll_catalog(tmp_path, moving_head=False, republish="100", api_fails=True)

    assert result.returncode != 0
    assert dispatches == []
    assert "::warning::could not read every shard head" in result.stdout
    assert "::error::The last catalog check failed" in result.stdout
    assert (tmp_path / "output").read_text().strip() == "finished=true"
