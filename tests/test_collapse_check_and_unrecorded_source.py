"""D40: a QC rule that was never applied, and a provenance that was never recorded, must both read as unknown.

TWO FINDINGS OF ONE SHAPE, both measured on 2026-11-30 and both the repository's recurring defect — absence
arriving as presence.

QC-ELONG. `qc.check_generation` applies the translation-collapse rule only when `elongation_mean` was read,
and "absent stays silent" is correct: a run predating the channel is unknown, not healthy. What was missing is
that nothing RECORDED which of those two happened, so a run the rule never looked at was indistinguishable in
the store from one it cleared. 240 of 435 reportable rows have no evidence the rule ever ran (232 steady
state, 8 kinetic), and in one group the silence is provably wrong: four `gene_knockout/KO:argS` kinetic rows
are `ok`, `["ok","ok","ok"]` and reportable, and their generation 0 is byte-identical to a rerun measuring
0.047 aa/s against a kinetic wild type's 16.7.

ARM-2. `corpus_schema.arm_conflicts` compares KNOWN against KNOWN by design, because making NULL an arm key
would manufacture one giant "unknown" arm. The corpus therefore had no surface at all for a row whose model
source is absent while its arm-mates' is recorded — which is exactly how eight unreproducible kinetic rows
pooled, as seeds of the same design, into S1's own reference.

WHAT THESE TESTS ARE FOR. Not that the numbers above are right — `evals`/the audit report those. That each
mechanism DISTINGUISHES the three states it claims to, and that neither can be satisfied by silence.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

import json  # noqa: E402

from cellarium import corpus_schema, qc  # noqa: E402


def gen(i: int, **kw) -> dict:
    g = {"i": i, "growth": 0.0002, "ppgpp": None, "divided": True, "t_start": 0.0, "t_end": 2500.0, "fc_end": 2}
    g.update(kw)
    return g


# ---------------------------------------------------------------------------------------------------------
# QC-ELONG: three states, and the third is not either of the others
# ---------------------------------------------------------------------------------------------------------

def test_a_witnessed_run_with_elongation_values_says_the_check_ran():
    row = {"per_generation": json.dumps([gen(0, elong=15.3), gen(1, elong=16.1)]), "reportable": True}
    c = qc.collapse_check(row)
    assert c["state"] == qc.COLLAPSE_CHECK_RAN
    assert c["grain"] == "per_generation"
    assert (c["generations_witnessed"], c["generations_checked"]) == (2, 2)


def test_a_witnessed_run_with_no_elongation_values_says_the_check_was_skipped():
    """The state that was invisible: the channel is witnessed as ABSENT, so the rule was silent and the run
    still scored ok. This is the 240-row case, once new rows carry the witness."""
    row = {"per_generation": json.dumps([gen(0, elong=None), gen(1, elong=None)]), "reportable": True}
    c = qc.collapse_check(row)
    assert c["state"] == qc.COLLAPSE_CHECK_SKIPPED
    assert c["generations_checked"] == 0


def test_a_row_with_no_witness_is_unwitnessed_and_not_reported_as_checked():
    """`elong` was added on 2026-11-30, so every earlier row is here. A last-generation rate is NOT evidence
    that the rule ran on the earlier generations, and folding it in would be the defect in a new costume."""
    row = {"per_generation": json.dumps([gen(0), gen(1), gen(2)]), "effective_elongation_rate": 16.7,
           "reportable": True}
    c = qc.collapse_check(row)
    assert c["state"] == qc.COLLAPSE_CHECK_UNWITNESSED
    assert c["grain"] == "last_generation_only"
    assert c["generations_checked"] is None, "an unwitnessed row must not claim a count of checked generations"


def test_a_row_with_neither_a_witness_nor_a_rate_has_no_evidence_at_all():
    row = {"per_generation": json.dumps([gen(0)]), "effective_elongation_rate": None, "reportable": True}
    c = qc.collapse_check(row)
    assert c["state"] == qc.COLLAPSE_CHECK_UNWITNESSED
    assert c["grain"] == "none"


def test_an_unreadable_or_absent_per_generation_field_does_not_raise():
    for pg in (None, "", "not json", "[1, 2, 3]", []):
        c = qc.collapse_check({"per_generation": pg, "effective_elongation_rate": None})
        assert c["state"] == qc.COLLAPSE_CHECK_UNWITNESSED


def test_the_coverage_count_separates_reportable_rows_with_no_evidence():
    rows = [
        {"per_generation": json.dumps([gen(0, elong=15.0)]), "reportable": True, "elongation_model": "kinetic"},
        {"per_generation": json.dumps([gen(0, elong=None)]), "reportable": True, "elongation_model": "kinetic"},
        {"per_generation": json.dumps([gen(0)]), "effective_elongation_rate": None, "reportable": True,
         "elongation_model": "steady_state"},
        {"per_generation": json.dumps([gen(0)]), "effective_elongation_rate": 15.0, "reportable": True,
         "elongation_model": "steady_state"},
        {"per_generation": json.dumps([gen(0, elong=None)]), "reportable": False, "elongation_model": "kinetic"},
    ]
    cov = qc.collapse_check_coverage(rows)
    assert cov["n_rows"] == 5 and cov["n_reportable"] == 4
    assert cov["by_state"] == {qc.COLLAPSE_CHECK_RAN: 1, qc.COLLAPSE_CHECK_SKIPPED: 2,
                               qc.COLLAPSE_CHECK_UNWITNESSED: 2}
    # the headline: reportable rows where nothing says the rule ran — the skipped one and the evidence-free one
    assert cov["reportable_with_no_evidence_the_check_ran"] == 2
    assert cov["reportable_with_no_evidence_by_mode"] == {"kinetic": 1, "steady_state": 1}
    assert cov["threshold_aa_per_s"] == 1.0


def test_the_coverage_count_is_not_satisfied_by_an_empty_row_set():
    cov = qc.collapse_check_coverage([])
    assert cov["n_rows"] == 0
    assert cov["reportable_with_no_evidence_the_check_ran"] == 0
    assert cov["by_state"] == {}


# ---------------------------------------------------------------------------------------------------------
# ARM-2: an unrecorded source is not agreement
# ---------------------------------------------------------------------------------------------------------

def arm_row(rid: str, **kw) -> dict:
    r = {"id": rid, "kb_sha256": "KB1", "operons": "on", "elongation_model": "kinetic"}
    r.update(kw)
    return r


def test_an_unrecorded_source_beside_a_recorded_one_is_disclosed():
    rows = [arm_row("new1", model_sha256="a+b"), arm_row("new2", model_sha256="a+b"),
            arm_row("old1", model_sha256=None)]
    out = corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",))
    assert len(out) == 1
    d = out[0]
    assert d["unrecorded_ids"] == ["old1"]
    assert (d["n_unrecorded"], d["n_in_arm"], d["n_recorded"]) == (1, 3, 2)
    assert d["fraction_unrecorded"] == round(1 / 3, 3)
    assert d["recorded_values"]["model_sha256"] == ["a+b"]


def test_an_arm_that_is_entirely_silent_is_not_disclosed():
    """The rule `arm_conflicts` already follows, in the other direction: with nothing recorded there is nothing
    to disagree with, and flagging the whole pre-provenance corpus against itself is noise, not a finding."""
    rows = [arm_row("old1", model_sha256=None), arm_row("old2", model_sha256=None)]
    assert corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",)) == []


def test_an_arm_where_everything_is_recorded_is_not_disclosed():
    rows = [arm_row("a", model_sha256="x"), arm_row("b", model_sha256="y")]
    assert corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",)) == []


def test_correlated_columns_collapse_into_one_disclosure_per_arm():
    """Five ARM2_COLUMNS written by one writer are absent together. Four facts reported sixteen times is how a
    disclosure becomes noise; the first version of this function did exactly that."""
    rows = [arm_row("new", model_sha256="a", runsim_argv="cmd", image_digest="sha"),
            arm_row("old", model_sha256=None, runsim_argv=None, image_digest=None)]
    out = corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256", "runsim_argv",
                                                                   "image_digest"))
    assert len(out) == 1, [d["columns"] for d in out]
    assert out[0]["columns"] == ["image_digest", "model_sha256", "runsim_argv"]


def test_two_arms_are_disclosed_separately_and_sorted_by_size():
    rows = [arm_row("k_new", model_sha256="a"), arm_row("k_old", model_sha256=None),
            arm_row("s_new", elongation_model="steady_state", model_sha256="a"),
            arm_row("s_old1", elongation_model="steady_state", model_sha256=None),
            arm_row("s_old2", elongation_model="steady_state", model_sha256=None)]
    out = corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",))
    assert [d["arm"]["elongation_model"] for d in out] == ["steady_state", "kinetic"]
    assert [d["n_unrecorded"] for d in out] == [2, 1]


def test_arm_conflicts_still_refuses_to_see_this_case():
    """The division of labour, pinned. `arm_conflicts` must stay known-vs-known: if it ever started treating a
    NULL as a mismatch it would flag the whole pre-ARM-2 corpus against every new row."""
    rows = [arm_row("new", model_sha256="a+b"), arm_row("old", model_sha256=None)]
    assert corpus_schema.arm_conflicts(rows, columns=("model_sha256",)) == []
    assert corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",)) != []


def test_a_recorded_disagreement_is_still_arm_conflicts_job_not_this_ones():
    rows = [arm_row("one", model_sha256="a+b"), arm_row("two", model_sha256="c+d")]
    assert corpus_schema.arm_conflicts(rows, columns=("model_sha256",)) != []
    assert corpus_schema.unrecorded_source_conflicts(rows, columns=("model_sha256",)) == []
