"""D45 / GATE-S1-CHG: a lesion in the charging machinery is not starvation of the medium.

WHAT WENT WRONG. S1 asks which leucine isoacceptors lose charging first when LeuRS is partly depleted, and
says so in the question text: "of synthetase limitation by graded knockdown, not amino-acid starvation". Only
the kinetic model charges isoacceptors separately, so kinetic is the only mode that can answer it. Rerunning
the turn drew a refusal twice, on TWO DIFFERENT keys:

  * read as starvation -> `amino_acid_starvation` -> `ppgpp_stringent_response`, steady_state only;
  * read as a medium with amino acids in it -> `amino_acid_supply` -> `amino_acid_uptake_from_the_medium`,
    steady_state only.

Both are medium conditions, both are absent from kinetic, so whichever way the parser read the medium the
turn was refused in the one mode that computes the quantity it asked for. That is a pincer, not a single
mislabel, and it is why the fix is keyed to the INTERVENTION rather than to either medium word.

WHAT THIS FIX IS NOT, and the distinction is the whole of its honesty. It does not admit ppGpp under kinetic.
The registry's own `ppgpp_stringent_response` record warns that "we knocked out the synthetase and ppGpp did
not rise" is a publishable claim that is GUARANTEED BY CONSTRUCTION under either kinetic model, so a ppGpp
readout in this turn must still be refused -- and a test here holds that line. What changes is that a medium
condition no longer imports ppGpp into a readout that does not itself read ppGpp.

WHY A LABEL IS PART OF THE RULE. ppGpp is held constant under kinetic, so the stringent-response feedback
that RelA would exert on charging is absent. A charging result from these runs is therefore the NO-FEEDBACK
LIMIT -- which is informative (it is the control arm of the Council's own Rival B, that ppGpp equalises
charging loss across isoacceptors and masks any intrinsic unevenness) but is not the intact cell's ranking.
Admitting the readout without that label would trade an over-refusal for a quietly overclaimed answer, so the
label is asserted here, not left to the caller.

BOTH DIRECTIONS ARE PROBED, because a rule that only ever admits cannot be told apart from deleting the
dependency: medium starvation with no lesion still requires ppGpp, a charging lesion is still refused under
`coarse_kinetic` (which has no charging model at all), and a relA knockout is NOT a charging-machinery lesion
-- relA is a (p)ppGpp synthetase, and S1's own design list contains exactly that run.
"""
import csv
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from cellarium import gate  # noqa: E402

KINETIC, STEADY, COARSE = "kinetic", "steady_state", "coarse_kinetic"

# Literals, so a registry move fails here loudly instead of agreeing with itself. Checked 2026-12-01.
ISO = "per_isoacceptor_trna_charging"
PER_AA = "per_amino_acid_trna_charging"
PPGPP = "ppgpp_stringent_response"
UPTAKE = "amino_acid_uptake_from_the_medium"

# The intervention S1 and C1 actually carry.
LESION = "graded knockdown of leuS (LeuRS), an aminoacyl-tRNA synthetase"


def ro(observable, granularity, deps=(), quantity=""):
    return gate.Readout(quantity=quantity, observable=observable, granularity=granularity,
                        regulatory_dependencies=tuple(deps))


def req(*readouts, intervention="", entity="", deps=(), observable="trna_charging",
        granularity="per_isoacceptor", question=""):
    return gate.Requirement(entity=entity, intervention=intervention, observable=observable,
                            granularity=granularity, regulatory_dependencies=tuple(deps),
                            raw_question=question, parser="manual", readouts=tuple(readouts))


# --- the rule's own surface ------------------------------------------------------------------------------

def test_the_new_dependency_is_declared_and_requires_only_that_charging_is_represented():
    """`charging_capacity_limitation` is what a synthetase lesion rides on: the model must charge that amino
    acid for the lesion to have any represented consequence. That capability holds in steady_state AND
    kinetic, which is why the substitution lifts the refusal; it is absent from coarse_kinetic, which is why
    the rule still refuses there."""
    assert gate.DEPENDENCY_REQUIRES[gate.CHARGING_LESION_DEPENDENCY] == (PER_AA,)
    assert gate.representable(PER_AA, KINETIC) is True
    assert gate.representable(PER_AA, COARSE) is False


def test_the_medium_conditions_the_rule_replaces_are_exactly_the_two_that_refused_S1():
    assert set(gate.MEDIUM_CONDITION_DEPENDENCIES) == {"amino_acid_starvation", "amino_acid_supply"}
    for dep, key in (("amino_acid_starvation", PPGPP), ("amino_acid_supply", UPTAKE)):
        assert key in gate.DEPENDENCY_REQUIRES[dep]
        assert gate.representable(key, KINETIC) is False, (
            f"{key} is the key that refused S1 under kinetic; if it is now representable this test is "
            "measuring nothing")


# --- the defect, both arms of the pincer -----------------------------------------------------------------

def test_a_synthetase_knockdown_read_as_starvation_is_admitted_under_kinetic():
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
                        intervention=LESION, entity="leuS"), mode=KINETIC)
    assert d.verdict == "answer", d.reason
    assert PPGPP not in d.required_capabilities
    assert ISO in d.required_capabilities


def test_the_same_turn_read_as_medium_supply_is_also_admitted():
    """The other arm. A rule that fixed only the starvation reading would leave the turn refused half the
    time, which -- the parse being stochastic -- is indistinguishable from not fixing it."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_supply",)),
                        intervention=LESION, entity="leuS"), mode=KINETIC)
    assert d.verdict == "answer", d.reason
    assert UPTAKE not in d.required_capabilities


def test_the_correction_also_applies_to_a_turn_with_no_readouts():
    """The single-question path must not drift from the readout path -- S1 was parsed both ways on different
    turns."""
    d = gate.decide(req(intervention=LESION, entity="leuS", deps=("amino_acid_starvation",)), mode=KINETIC)
    assert d.verdict == "answer", d.reason
    assert PPGPP not in d.required_capabilities


# --- what the fix must NOT do ----------------------------------------------------------------------------

def test_a_ppgpp_readout_in_the_same_turn_is_still_refused():
    """The protective half. The registry warns that a flat ppGpp under kinetic is guaranteed by construction,
    so the turn is admitted for charging and refused for ppGpp, with the refused key kept out of the
    admission."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
                        ro("ppgpp", "aggregate", ("amino_acid_starvation",), quantity="ppgpp_conc"),
                        intervention=LESION, entity="leuS"), mode=KINETIC)
    assert PPGPP in d.blocking
    assert PPGPP not in d.required_capabilities
    assert len(d.admitted_readouts) == 1 and len(d.refused_readouts) == 1
    assert d.refused_readouts[0]["observable"] == "ppgpp"


def test_medium_starvation_without_a_lesion_still_requires_the_stringent_response():
    """The direction that tells a fix from a deletion. No intervention, so no correction, so the dependency
    stands and kinetic is still refused."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
                        intervention="shift to a medium without leucine"), mode=KINETIC)
    assert d.verdict == "refuse", d.reason
    assert PPGPP in d.blocking


def test_a_charging_lesion_is_still_refused_under_coarse_kinetic():
    """coarse_kinetic returns np.zeros(86) for charged fraction -- the absence of a charging model. The rule
    must not convert a medium refusal into a licence to read 0.00 as total de-acylation."""
    d = gate.decide(req(ro("trna_charging", "per_amino_acid", ("amino_acid_starvation",)),
                        intervention=LESION, entity="leuS"), mode=COARSE)
    assert d.verdict == "refuse", d.reason
    assert PER_AA in d.blocking


def test_the_medium_condition_is_SUBSTITUTED_and_not_merely_deleted():
    """Caught by mutation: dropping the medium dependency without putting anything in its place passed every
    other test here, because they all read an observable that requires charging anyway. `elongation` at
    `aggregate` requires NOTHING from the observable table, so the substituted dependency is the only source
    of a requirement — and under coarse_kinetic, where charged fraction is identically zero, it must refuse.
    A rule that merely deleted would answer."""
    assert gate.REQUIRES[("elongation", "aggregate")] == (), (
        "this test needs an observable that requires nothing, or it cannot tell substitution from deletion")
    r = req(ro("elongation", "aggregate", ("amino_acid_starvation",)),
            intervention=LESION, entity="leuS", observable="elongation", granularity="aggregate")
    assert gate.CHARGING_LESION_DEPENDENCY in gate.decide(r, mode=KINETIC).requirement.readouts[0] \
        .regulatory_dependencies
    d = gate.decide(r, mode=COARSE)
    assert d.verdict == "refuse", d.reason
    assert PER_AA in d.blocking


def test_a_charging_gene_named_without_a_lesion_does_not_trigger_the_rule():
    """Also caught by mutation. `entity` is often the gene whose charging is being READ, so naming leuS while
    the intervention is a medium shift must leave the dependency alone -- otherwise the rule fires on the
    commonest parse of a genuine starvation question."""
    r = req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
            intervention="shift to a medium without leucine", entity="leuS")
    assert not gate.charging_machinery_lesion(r)
    assert gate.decide(r, mode=KINETIC).verdict == "refuse"


def test_a_refusal_reports_each_required_capability_once():
    """Pre-existing, surfaced by this rule: the refuse path listed a key once per refused readout that needed
    it, so S1's four readouts under coarse_kinetic reported seven capabilities for three distinct ones. The
    order is part of a reproducible decision, so the dedup must preserve it."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
                        ro("trna_charging", "per_amino_acid", ("amino_acid_starvation",)),
                        ro("ppgpp", "aggregate", ("amino_acid_starvation",)),
                        intervention=LESION, entity="leuS"), mode=COARSE)
    assert d.verdict == "refuse", d.reason
    caps = list(d.required_capabilities)
    assert caps == list(dict.fromkeys(caps)), f"duplicated capabilities in a refusal: {caps}"
    assert set(caps) == {ISO, PER_AA, PPGPP}


def test_the_synthetase_is_recognised_by_its_protein_name_as_well_as_its_gene():
    """The Council writes LeuRS/ArgRS, which is neither the gene symbol nor an `aminoacyl` phrase. A turn
    saying only "LeuRS depletion" named the same lesion and was missed."""
    assert gate.charging_machinery_lesion(req(intervention="graded depletion of LeuRS"))
    assert gate.charging_machinery_lesion(req(intervention="knockdown of ArgRS"))
    assert not gate.charging_machinery_lesion(req(intervention="knockdown of RelA"))


def test_a_relA_knockout_is_not_a_charging_machinery_lesion():
    """relA is a (p)ppGpp synthetase, not an aminoacyl-tRNA synthetase, and S1's own design list knocks it out
    to test whether the stringent response equalises charging loss. That turn READS ppGpp, so the rule firing
    on the word "synthetase" alone would admit exactly the question it must refuse."""
    d = gate.decide(req(ro("ppgpp", "aggregate", ("amino_acid_starvation",)),
                        intervention="knockout of relA, the ppGpp synthetase", entity="relA"), mode=KINETIC)
    assert not gate.charging_machinery_lesion(d.requirement)
    assert d.verdict == "refuse"
    assert PPGPP in d.blocking


def test_a_lesion_only_MENTIONED_in_the_question_text_does_not_trigger_the_rule():
    """Consistent with D39: the gate judges what a turn asks for, not every mechanism its prose names. The
    lesion is read from the intervention, so a turn whose text merely refers to a synthetase knockdown as out
    of scope keeps its dependency."""
    r = req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
            intervention="remove leucine from the medium",
            question="unlike a graded knockdown of leuS, this asks about amino-acid starvation")
    assert not gate.charging_machinery_lesion(r)
    assert gate.decide(r, mode=KINETIC).verdict == "refuse"


# --- the label ------------------------------------------------------------------------------------------

def test_the_admission_is_labelled_as_the_no_feedback_limit():
    """Without this the fix trades an over-refusal for a quiet overclaim: the charging numbers come from runs
    where ppGpp cannot move, so they are the no-feedback limit and the decision must say so."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("amino_acid_starvation",)),
                        intervention=LESION, entity="leuS"), mode=KINETIC)
    blob = " ".join(d.notes).lower()
    assert "stringent" in blob and ("no-feedback" in blob or "held constant" in blob), d.notes
    assert any("charging_capacity_limitation" in n for n in d.notes), (
        "the substitution itself must be recorded, or an auditor cannot see that the gate changed the "
        "parser's reading")


def test_the_label_is_not_attached_where_the_feedback_is_present():
    """In steady_state ppGpp is computed, so the caveat would be false. A note that fires everywhere carries
    no information."""
    d = gate.decide(req(ro("trna_charging", "per_amino_acid", ("amino_acid_starvation",)),
                        intervention=LESION, entity="leuS"), mode=STEADY)
    assert d.verdict == "answer", d.reason
    assert "no-feedback" not in " ".join(d.notes).lower()


# --- the gene list is derived, not invented ---------------------------------------------------------------

def test_the_charging_machinery_genes_match_the_vendored_charging_reactions():
    """The 21 catalysts come from the model's own `trna_charging_reactions.tsv`, which is what
    `transcription.synthetase_names` is built from. Re-derived here so that a vendored-data change fails this
    test rather than silently narrowing the rule."""
    p = REPO / "vendor" / "v301" / "reconstruction" / "ecoli" / "flat" / "trna_charging_reactions.tsv"
    if not p.exists():
        import pytest
        pytest.skip("vendored charging reactions not present")
    rows = [ln for ln in p.read_text(encoding="utf-8").splitlines() if not ln.startswith("#")]
    catalysts = set()
    n_reactions = 0
    for row in csv.DictReader(rows, delimiter="\t"):
        n_reactions += 1
        raw = row.get("catalyzed_by") or ""
        if raw:
            try:
                vals = json.loads(raw.replace("'", '"'))
            except Exception:
                vals = [raw]
            catalysts |= {str(v) for v in vals}
    assert n_reactions == 86, f"{n_reactions} charging reactions; the 86 tracked species is a load-bearing count"
    assert len(catalysts) == 21, sorted(catalysts)
    derived = {gate._gene_symbol_for_catalyst(c) for c in catalysts}
    missing = derived - set(gate.CHARGING_MACHINERY_GENES)
    assert not missing, f"derived from the model's own table but absent from the rule: {sorted(missing)}"
    extra = set(gate.CHARGING_MACHINERY_GENES) - derived
    assert extra == set(gate.CHARGING_MACHINERY_EXTRA_SUBUNITS), (
        f"names in the rule that the table does not derive: {sorted(extra)} -- every one must be a declared "
        "second subunit of a catalyst, not a guess")


def test_the_gene_list_is_read_from_the_symbol_and_not_from_a_substring():
    """`argS` must not be matched inside an unrelated word, and a gene the model does not call a charging
    catalyst must not match at all."""
    assert gate.charging_machinery_lesion(req(intervention="knockdown of argS", entity="argS"))
    assert not gate.charging_machinery_lesion(req(intervention="knockdown of margSomething"))
    assert not gate.charging_machinery_lesion(req(intervention="knockdown of pfkA", entity="pfkA"))


# --- the constraints this change must not break -----------------------------------------------------------

def test_the_rule_does_not_consult_the_unwired_implied_dependency_table():
    """GATE-8b-C stays unwired: this rule is keyed to the intervention, which that table says nothing about."""
    import inspect
    for fn in (gate.charging_machinery_lesion, gate.decide, gate._decide_readouts):
        assert "IMPLIED_DEPENDENCIES" not in inspect.getsource(fn)
    assert gate.IMPLIED_DEPENDENCIES_STATUS["wired"] is False


def test_no_stored_gate_eval_verdict_moves():
    """The 303 scored records replayed through today's `decide`, offline.

    This rule is invisible to held-out set v1 BY CONSTRUCTION, not by luck: v1's records carry observable,
    granularity and dependencies and no `intervention`, which is the only field the rule reads. That keeps
    0.783/0.804 describing the code -- and it is equally the reason v1 offers no evidence FOR the rule, which
    is recorded as a limitation rather than smoothed over.
    """
    total = 0
    for name in ("gate_eval_heldout.json", "gate_eval.json", "gate_eval_8framings.json"):
        p = REPO / "evals" / "results" / name
        if not p.exists():
            continue
        for r in json.loads(p.read_text(encoding="utf-8"))["records"]:
            if r.get("parser_failed"):
                continue
            total += 1
            assert not r.get("intervention"), (
                f"{name} {r['id']} carries an intervention; the rule is no longer invisible to v1 and this "
                "pin needs rewriting rather than passing")
            d = gate.decide(gate.Requirement(observable=r.get("observable", "other"),
                                             granularity=r.get("granularity", "other"),
                                             regulatory_dependencies=tuple(r.get("dependencies") or ()),
                                             parser="replay"), mode=r.get("mode"))
            assert d.verdict == r.get("got"), (f"{name} {r['id']} ({r.get('framing')}): stored "
                                               f"{r.get('got')!r}, now {d.verdict!r}")
    assert total >= 300, f"only {total} stored records replayed; the pin has lost its corpus"
