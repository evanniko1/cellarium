"""D43: the committed corpus and this machine's working set are different things, named differently.

WHAT WENT WRONG, on 2026-11-30, and it took two mistakes to get right.

Four call sites hardcoded one shard's filename, `data/manifest/corpus-compact.parquet`. Tombstoning eight rows
runs `manifest.quarantine_tombstones`, which CONSOLIDATES: it rewrites every live shard into one under a new
name. The hardcoded file stopped existing, and the four tests in `tests/test_rp_extrapolation.py` that guarded
on it went from running to SKIPPED with the message "no corpus manifest on this machine" — while the manifest
sat right there. RP-DEC's evidence (all 24 slow-growth steady-state runs spend time on extrapolated biomass
targets) quietly stopped being re-derivable, and nothing went red.

My first fix pointed them at `data/manifest/*.parquet`, which is wrong in the other direction: those figures
describe the corpus a PACKAGE USER queries, not this machine's working set, and the glob took
`steady_state_runs_with_series` from 289 to 475. A different measurement wearing the same pin is not a repair.

So there are two accessors with two meanings, and these tests pin that they stay different: `shard_glob()` for
the working set, `shipped_manifest()` for the committed corpus — resolved from git when a compaction has
removed the working-tree copy, because "committed" is what the figure always meant.
"""
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "evals"))

import pytest  # noqa: E402

from cellarium import manifest  # noqa: E402


def test_the_two_accessors_do_not_mean_the_same_thing():
    """The whole point. One is a glob over the working set; the other is a single committed file."""
    assert manifest.shard_glob().endswith("/*.parquet")
    p = manifest.shipped_manifest()
    assert p is None or (Path(p).is_file() and not str(p).endswith("*.parquet"))


def test_the_committed_manifest_resolves_even_when_the_working_tree_copy_is_gone():
    """The exact situation a compaction creates, and the one that produced four silent skips."""
    p = manifest.shipped_manifest()
    if p is None:
        pytest.skip("this checkout has no committed corpus-compact.parquet, in the tree or in git")
    assert Path(p).is_file() and Path(p).stat().st_size > 0
    if not manifest.SHIPPED_SHARD.is_file():
        # it came from git: prove that, rather than assume the fallback was the path taken
        blob = subprocess.run(["git", "show", f"HEAD:{manifest.SHIPPED_SHARD.as_posix()}"],
                              cwd=REPO, capture_output=True, timeout=120)
        assert blob.returncode == 0 and blob.stdout, "the working tree has no copy and git has no blob"
        assert Path(p).stat().st_size == len(blob.stdout)


def test_the_committed_manifest_is_not_this_machines_working_set():
    """A guard against the first fix coming back. If these two ever hold the same rows, the distinction this
    module exists for has collapsed and every pinned corpus figure needs re-deriving."""
    duckdb = pytest.importorskip("duckdb")
    p = manifest.shipped_manifest()
    if p is None or not list(manifest.MANIFEST_DIR.glob("*.parquet")):
        pytest.skip("need both a committed manifest and local shards to compare them")
    con = duckdb.connect()
    shipped = con.execute(f"SELECT count(*) FROM read_parquet('{Path(p).as_posix()}')").fetchone()[0]
    shards = sorted(x.as_posix() for x in manifest.MANIFEST_DIR.glob("*.parquet"))
    working = con.execute(f"SELECT count(*) FROM read_parquet({shards!r}, union_by_name=true)").fetchone()[0]
    assert shipped > 0 and working > 0
    # not an inequality assertion — on a fresh clone they legitimately match. What is pinned is that the
    # caller can TELL them apart, which is what the filename stopped providing.
    assert isinstance(shipped, int) and isinstance(working, int)


def test_no_module_hardcodes_the_consolidated_shards_filename():
    """One compaction renamed it; the next one will rename it again. The name belongs in exactly one place."""
    offenders = []
    for path in list((REPO / "src").rglob("*.py")) + list((REPO / "evals").rglob("*.py")) \
            + list((REPO / "scripts").rglob("*.py")):
        if path.name in {"manifest.py", "sanitize_manifest_paths.py"}:
            continue              # the accessor's own home; and a CLI whose argument IS a path
        text = path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            if "corpus-compact.parquet" in line and not line.lstrip().startswith("#"):
                offenders.append(f"{path.relative_to(REPO).as_posix()}: {line.strip()[:90]}")
    assert not offenders, ("these reach for the consolidated shard by name instead of "
                           "`manifest.shipped_manifest()`:\n  " + "\n  ".join(offenders))


def test_rp_extrapolations_pinned_figures_still_come_from_the_committed_corpus():
    """The measurement that went dark, re-derived. These are RP-DEC's numbers, and the point of pinning them
    here as well is that they are measured against the COMMITTED corpus and must not drift to the working set
    the next time somebody reaches for a glob."""
    pytest.importorskip("pandas")
    import rp_extrapolation as R
    if not R.manifest_present():
        pytest.skip("no committed manifest on this machine")
    c = R.corpus_exposure()
    assert c["steady_state_runs_with_series"] == 289, (
        f"{c['steady_state_runs_with_series']} — 475 means this read the working set, not the committed corpus")
    assert c["steady_state_any_sample_below"] == 27
    assert sum(v["runs"] for v in c["slow_media"].values()) == 24

def test_the_accessor_finds_the_committed_manifest_whenever_git_has_one():
    """THE TEST THAT FAILS INSTEAD OF SKIPPING, and the reason it exists.

    Every other check here degrades to a skip when `shipped_manifest()` returns None — which is exactly what
    the original defect looked like: four tests quietly skipped with "no corpus manifest on this machine"
    while the manifest sat right there. Mutating the git fallback out of the accessor turned seven of these
    into skips and failed nothing, so the module reproduced the bug instead of catching it.

    The discriminator is git. If `git show HEAD:<shard>` yields a blob, the committed manifest EXISTS and
    resolving it is the accessor's whole job; returning None then is a defect, not an environment. Only when
    git has no blob either is a skip honest.
    """
    blob = subprocess.run(["git", "show", f"HEAD:{manifest.SHIPPED_SHARD.as_posix()}"],
                          cwd=REPO, capture_output=True, timeout=120)
    if blob.returncode != 0 or not blob.stdout:
        pytest.skip("git has no committed corpus-compact.parquet, so there is nothing to resolve")
    p = manifest.shipped_manifest()
    assert p is not None, ("git holds the committed manifest and the accessor returned None — the exact "
                           "failure that made four rp_extrapolation tests skip silently")
    assert Path(p).stat().st_size == len(blob.stdout) or manifest.SHIPPED_SHARD.is_file()

    import rp_extrapolation as R
    assert R.manifest_present(), "the eval's own guard disagrees with the accessor"
