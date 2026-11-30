"""D38: a seed directory that holds no simOut is not a seed with local raw.

`raw.seed_runs` documents "every seed of the design that has raw simOut ON LOCAL DISK" and tested only that the
seed DIRECTORY exists. A crashed run leaves its root behind with `design.json` and `sim.log` and no simOut at all,
so that run counted as local raw while every raw-reading tool correctly refused it.

Measured on 2026-11-30: after a deposit reclaimed the readable seeds of
`gene_knockout/KO:relA#tl:93af15#ic:with_aa`, its only remaining local seed was the crashed one.
`conformance.raw_backed_designs` therefore reported the design as raw-backed, the tool-conformance sweep picked it
as its probe, and all nine tools it reached answered "no local raw" — collapsing the sweep's coverage for a reason
that had nothing to do with the tools. Absence that reads as presence, which is this repository's recurring defect.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from cellarium import raw  # noqa: E402

ROWS = [
    {"id": "crashed_1", "seed": 1, "qc": "crashed", "perturbation": "gene_knockout", "condition": "KO:x"},
    {"id": "readable_2", "seed": 2, "qc": "ok", "perturbation": "gene_knockout", "condition": "KO:x"},
]


def _store(monkeypatch, tmp_path):
    """A crashed seed root (no simOut, as the runner leaves it) and a readable one (one generation)."""
    crashed = tmp_path / "crashed" / "000001"
    crashed.mkdir(parents=True)
    (crashed / "design.json").write_text("{}", encoding="utf-8")
    (crashed / "sim.log").write_text("Traceback (most recent call last):\n", encoding="utf-8")
    readable = tmp_path / "readable" / "000002"
    (readable / "generation_000000" / "000000" / "simOut").mkdir(parents=True)
    roots = {"crashed_1": str(crashed), "readable_2": str(readable)}
    monkeypatch.setattr(raw.store, "list_results", lambda *a, **k: list(ROWS))
    monkeypatch.setattr(raw, "_seed_root", lambda rid: roots.get(rid))
    return roots


def test_a_crashed_seed_root_without_simout_is_not_local_raw(monkeypatch, tmp_path):
    _store(monkeypatch, tmp_path)
    assert raw.seed_runs("crashed_1") == [], (
        "a seed root holding no simOut was reported as a seed with local raw; every raw-reading tool then "
        "refuses the design the caller was told it could read")


def test_a_readable_seed_root_is_still_local_raw(monkeypatch, tmp_path):
    _store(monkeypatch, tmp_path)
    got = raw.seed_runs("readable_2")
    assert len(got) == 1 and got[0]["result_id"] == "readable_2"
    assert got[0]["n_gens"] == 1, "a readable seed must still report its generation count"


def test_the_design_level_read_counts_only_the_readable_seeds(monkeypatch, tmp_path):
    """The failure as it actually happened: asked for the DESIGN, the answer must not include the crashed seed."""
    _store(monkeypatch, tmp_path)
    monkeypatch.setattr(raw, "_seed_root", raw._seed_root)          # keep the patched resolver
    got = raw.seed_runs("gene_knockout/KO:x")
    assert [r["result_id"] for r in got] == ["readable_2"], (
        f"the design read returned {[r['result_id'] for r in got]}; the crashed seed must not be counted")
    assert all(r["n_gens"] >= 1 for r in got), "a returned seed with n_gens 0 is the bug restated"
