"""D44: the tombstone invariant, checked on the tree a CLONE would get, not on this machine's working copy.

WHY A SEPARATE MODULE. `tests/test_tombstones_not_readable.py` asserts that no tombstoned row is reachable
from `data/manifest/*.parquet`, and it reads the working tree — where a tombstone has already moved its row
into `data/manifest/dropped/`. A clone gets whatever is COMMITTED, and on 2026-11-30 those two diverged: eight
rows were tombstoned, `data/manifest/dropped.json` was committed with the record, and the shard move was held
back under the standing instruction not to commit the manifest shards. Locally everything passed. CI, which
starts from a clone, failed three tests on exactly the row set that had been dropped.

That is this repository's "absence needs an absent machine" lesson in its sharpest form: the local suite could
not catch it, because the local suite was looking at the half of the state that was consistent. So this reads
the committed objects directly — `git show HEAD:<path>` — and asks the same question of them.

It is deliberately cheap: three git reads and one duckdb query over the manifest directory, no tree export.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import pytest  # noqa: E402

from cellarium import manifest  # noqa: E402


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, timeout=120)


def _committed_paths(prefix: str) -> list[str]:
    r = _git("ls-tree", "-r", "--name-only", "HEAD", prefix)
    if r.returncode != 0:
        return []
    return [p for p in r.stdout.decode().split() if p.endswith(".parquet")]


@pytest.fixture(scope="module")
def committed(tmp_path_factory):
    """The committed manifest directory, materialised from git objects into a temp dir."""
    if _git("rev-parse", "HEAD").returncode != 0:
        pytest.skip("not a git checkout with a commit")
    dropped = _git("show", "HEAD:data/manifest/dropped.json")
    if dropped.returncode != 0:
        pytest.skip("no committed data/manifest/dropped.json")
    out = tmp_path_factory.mktemp("committed_manifest")
    paths = _committed_paths("data/manifest")
    if not paths:
        pytest.skip("no committed manifest shards")
    for p in paths:
        blob = _git("show", f"HEAD:{p}")
        assert blob.returncode == 0, p
        dest = out / Path(p).relative_to("data/manifest")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(blob.stdout)
    return {"dir": out, "dropped": json.loads(dropped.stdout.decode("utf-8")),
            "live": sorted(x.as_posix() for x in out.glob("*.parquet")),
            "quarantine": sorted(x.as_posix() for x in (out / "dropped").glob("*.parquet"))}


def test_no_committed_tombstone_is_reachable_from_the_committed_glob(committed):
    """The invariant CI failed on. A clone that has the RECORD of a drop and not the MOVE sees the dropped
    rows through the glob every reader uses, which is the silent-resurrection failure tombstones exist to
    prevent."""
    duckdb = pytest.importorskip("duckdb")
    keys = {d["key"] for d in committed["dropped"] if d.get("key")}
    if not keys or not committed["live"]:
        pytest.skip("nothing tombstoned, or no committed live shard")
    rows = duckdb.connect().execute(
        f"SELECT id, simout_path FROM read_parquet({committed['live']!r}, union_by_name=true)").fetchall()
    reachable = sorted({i for i, sp in rows
                        if manifest.dedup_key_py({"id": i, "simout_path": sp}) in keys})
    assert not reachable, (
        f"{len(reachable)} tombstoned run(s) are reachable from the COMMITTED manifest glob: {reachable[:8]}. "
        "The record of the drop was committed without the shard move — commit the shards too, or revert the "
        "record; a repository holding half of a tombstone is worse than one holding neither.")


def test_the_committed_quarantine_holds_one_row_per_committed_tombstone(committed):
    """The other half: a move that lost rows is as bad as one that never happened."""
    duckdb = pytest.importorskip("duckdb")
    keys = {d["key"] for d in committed["dropped"] if d.get("key")}
    if not keys:
        pytest.skip("nothing tombstoned in the committed tree")
    assert committed["quarantine"], "tombstones are recorded but no quarantine shard is committed"
    n = duckdb.connect().execute(
        f"SELECT count(*) FROM read_parquet({committed['quarantine']!r}, union_by_name=true)").fetchone()[0]
    assert n == len(keys), (f"{n} rows quarantined in the committed tree for {len(keys)} committed "
                            f"tombstones — the move is partial")
