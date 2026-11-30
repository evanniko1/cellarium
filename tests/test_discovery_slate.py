"""The eight-candidate slate is checked, not believed.

A slate of research proposals written as prose decays silently: the mode a question needs, the registry key it
rests on and the columns its falsifier reads all live in code that moves, and this repository has already
shipped a document whose prose ran ten versions ahead of the code it described. So everything about these
specs that the repository CAN verify is verified here.

What is deliberately not tested: whether any of these questions is interesting. That is judgement, it lives in
`RECOMMENDATION`, and a test that asserted it would be asserting my own opinion back to me.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "evals"))

import pytest  # noqa: E402
from discovery_slate import BY_ID, RECOMMENDATION, SLATE, requirement, summary  # noqa: E402

from cellarium import capability as C  # noqa: E402
from cellarium import gate  # noqa: E402


def test_the_slate_has_eight_specs_with_unique_ids():
    assert len(SLATE) == 8, [s.id for s in SLATE]
    assert [s.id for s in SLATE] == ["C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"]
    assert len(BY_ID) == 8


@pytest.mark.parametrize("spec", SLATE, ids=lambda s: s.id)
def test_every_spec_is_complete(spec):
    """A spec missing its falsifier is a wish. Each field is required because each one is a way the proposal
    could otherwise be unfalsifiable, unattributable or unrunnable."""
    assert spec.mode in C.ELONGATION_MODES, spec.mode
    assert spec.designs and all(spec.designs), spec.designs
    assert spec.seeds >= 3, "fewer than three seeds cannot carry the registered statistic"
    assert spec.generations >= 3
    assert spec.readouts and all(spec.readouts)
    assert len(spec.falsifier) > 80, "a falsifier has to say what observation refutes it"
    assert "efuted" in spec.falsifier or "efute" in spec.falsifier
    assert len(spec.plain.split(".")) >= 3, "the plain explanation is two sentences"
    assert len(spec.establishes) > 40 and len(spec.does_not_establish) > 40
    assert spec.rank in {"run_now", "hold", "later"}
    assert len(spec.why_rank) > 40
    assert spec.lab_quantity, "the lab flag has to name the simulated quantity it refers to"
    assert spec.existing_runs, "say what can be read before any new simulation"


@pytest.mark.parametrize("spec", SLATE, ids=lambda s: s.id)
def test_every_declared_capability_is_a_registry_key(spec):
    """A spec resting on a capability the registry does not declare would be refused or admitted for reasons
    nobody wrote down. An EMPTY tuple is allowed and means the ignorance rule applies — that is C1's case, and
    it is a note on the spec rather than a silent gap."""
    for key in spec.capabilities:
        assert key in C._BY_KEY, f"{spec.id} names {key!r}, which is not a capability record"


@pytest.mark.parametrize("spec", SLATE, ids=lambda s: s.id)
def test_the_gate_decides_each_spec_the_way_it_claims(spec):
    """`expected_gate` is the load-bearing claim: a spec that the gate would refuse is not runnable, and
    finding that out after the Council has deliberated wastes the deliberation. Checked against the real
    deterministic lookup, with no model call."""
    d = gate.decide(requirement(spec), mode=spec.mode)
    assert d.verdict == spec.expected_gate, (
        f"{spec.id} claims {spec.expected_gate!r} and the gate says {d.verdict!r} "
        f"(blocking {d.blocking}, reason {d.reason[:160]!r})")


@pytest.mark.parametrize("spec", SLATE, ids=lambda s: s.id)
def test_a_specs_capabilities_are_representable_in_the_mode_it_is_asked_in(spec):
    """The S3 failure, pinned per spec: a question needing two capabilities that live in different modes is
    unanswerable however it is phrased, and the slate must not contain one by accident."""
    for key in spec.capabilities:
        assert gate.representable(key, spec.mode) is not False, (
            f"{spec.id} is asked in {spec.mode} and needs {key}, which that mode does not represent")


@pytest.mark.parametrize("spec", [s for s in SLATE if s.reference], ids=lambda s: s.id)
def test_every_reference_records_how_it_was_checked(spec):
    """Three of eleven reported numbers had decayed the last time this repository audited itself, and a wrong
    DOI in a committed spec is the same failure. A reference is either verified against a record or marked
    unverified; there is no third state, and an unverified one must say the spec does not rest on it."""
    r = spec.reference
    assert r.doi.startswith("10."), r.doi
    assert r.verified in {"unverified"} or r.verified.startswith("pubmed "), r.verified
    assert len(r.what_it_reports) > 40
    if r.verified == "unverified":
        assert "NOT CONFIRMED" in r.what_it_reports, (
            f"{spec.id}'s reference is unverified and does not say so in the text a reader sees")
        assert spec.rank != "run_now", (
            f"{spec.id} is recommended to run now on an unverified reference")
    else:
        assert r.pmid.isdigit(), f"{spec.id} claims a PubMed check with no pmid"


def test_the_blind_questions_state_no_simulated_result():
    """The campaign's blindness invariant. A seed question that contains the answer is not a question, and the
    Council's whole value rests on it not having been told."""
    banned = ("we found", "we measured", "our runs", "the model shows", "turns out", "as expected",
              "confirms", "collapsed to", "aa/s", "fold-change")
    for s in SLATE:
        low = s.seed_question.lower()
        for b in banned:
            assert b not in low, f"{s.id}'s seed question leaks a result: {b!r}"
        assert low.rstrip().endswith(".") or "?" in low, s.id
        assert "?" in s.seed_question, f"{s.id}'s seed question does not ask anything"


def test_the_recommendation_partitions_the_slate_exactly_once():
    ranked = RECOMMENDATION["run_now"] + RECOMMENDATION["hold"] + RECOMMENDATION["later"]
    assert sorted(ranked) == [s.id for s in SLATE], ranked
    assert len(set(ranked)) == len(ranked), "a spec appears in two ranks"
    for rank in ("run_now", "hold", "later"):
        for sid in RECOMMENDATION[rank]:
            assert BY_ID[sid].rank == rank, f"{sid} is ranked {BY_ID[sid].rank} and listed under {rank}"


def test_the_cost_of_each_spec_is_derived_and_not_asserted():
    """Numbers in a plan are the first thing to rot. These are computed from the audit's measured minutes per
    generation, so a change to that constant moves every estimate instead of leaving eight stale ones."""
    from discovery_slate import MIN_PER_GENERATION, PARALLELISM
    for s in SLATE:
        assert s.n_runs == len(s.designs) * s.seeds
        assert 0 <= s.runs_already_local <= s.n_runs, s.id
        assert s.new_runs == s.n_runs - s.runs_already_local
        expected = round(s.new_runs * s.generations * MIN_PER_GENERATION / 60.0 / PARALLELISM, 1)
        assert s.hours_at_parallel == expected
    rows = summary()
    assert len(rows) == 8
    assert all(r["hours_at_parallel_6"] >= 0 for r in rows)
    assert any(r["hours_at_parallel_6"] == 0 for r in rows), (
        "no spec is free to start, which contradicts the slate's own claim about C1")


def test_no_design_string_carries_a_placeholder():
    """A costing error caught on 2026-11-30: C2's four designs were written `KO:<gene>` and its run count was
    reported as twelve, which was twelve PER GENE against a real seventy-two for the six-gene panel. A
    placeholder in a design list divides the cost by the size of a panel nobody wrote down."""
    for s in SLATE:
        for d in s.designs:
            assert "<" not in d and ">" not in d, f"{s.id} has a placeholder design: {d!r}"


def test_at_least_one_spec_can_be_started_without_a_new_simulation():
    """The slate would be worth much less if every candidate cost a campaign. C1's first pass is a read of raw
    already on disk, and this pins that at least one such entry exists and says so."""
    free = [s for s in SLATE if "read" in s.existing_runs.lower() or "readable" in s.existing_runs.lower()]
    assert free, "no spec can be started from data already on disk"
    assert "C1" in {s.id for s in free}
