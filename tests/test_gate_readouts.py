"""D39: the gate judges the readouts a turn REQUESTS, not every mechanism its text mentions.

WHAT WENT WRONG. `gate.parse` collapses a whole turn into one requirement, and `regulatory_dependencies` is a
reading of the whole text. That is right for a single question and wrong for a turn that asks for several
quantities and names its own limits, which is what every read-back is: S1's read-back asks for leucine
isoacceptor charged fractions, their fitted slopes, a t statistic and a verdict -- all representable under the
kinetic model -- and then states, as a limit the agent must respect, that the relA control which would equalise
the feedback is not expressible in that mode. The parser read the limit as a dependency, the deterministic
lookup correctly found `ppgpp_stringent_response` absent under kinetic, and the gate refused a turn that asked
for nothing the model cannot compute. Twenty-three of twenty-five canonical questions parked the same way.

WHAT THE FIX IS NOT. It is not a way to talk past a refusal. The parser still never returns a verdict: it
reports which quantities the turn asks to be REPORTED, which is reading comprehension, and every one of them
goes through the same table lookup as before. A turn whose only readout is unrepresentable is refused exactly
as it was. What changes is a turn that asks for five things of which four are representable: it is admitted for
those four, the fifth is named, and the fifth's capability is kept OUT of the admission -- so if a tool reads it
anyway, `effect.verify` marks the result `wider_than_admitted`. The narrowing is enforced, not promised.

STRICTLY ADDITIVE. A requirement with no readouts decides byte-identically to before, because the readout
branch is not entered. That is what keeps held-out gate set v1 able to measure the four GATE-8b corrections,
which are still deliberately unwired.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from cellarium import gate  # noqa: E402

KINETIC, STEADY = "kinetic", "steady_state"

# The literals these tests compare against, so a registry change that moves them fails here loudly rather than
# quietly agreeing with itself. Checked 2026-11-30: ppGpp holds in steady state only; per-isoacceptor charging
# in kinetic only; so no single mode has both, which is the whole reason the narrowing case exists.
CHARGING = "per_isoacceptor_trna_charging"
PPGPP = "ppgpp_stringent_response"


def ro(observable: str, granularity: str, deps: tuple[str, ...] = (), quantity: str = "") -> gate.Readout:
    return gate.Readout(observable=observable, granularity=granularity, regulatory_dependencies=deps,
                        quantity=quantity or f"{observable} at {granularity}")


def req(*readouts: gate.Readout, deps: tuple[str, ...] = (), observable: str = "other",
        granularity: str = "other") -> gate.Requirement:
    return gate.Requirement(observable=observable, granularity=granularity, regulatory_dependencies=deps,
                            readouts=tuple(readouts), raw_question="test turn", parser="manual")


# ---------------------------------------------------------------------------------------------------------
# the mode literals the rest of the file rests on
# ---------------------------------------------------------------------------------------------------------

def test_the_two_capabilities_this_file_depends_on_live_in_different_modes():
    """If this ever stops being true, every narrowing test below is vacuous and must be re-derived."""
    assert gate.representable(CHARGING, KINETIC) is True
    assert gate.representable(CHARGING, STEADY) is False
    assert gate.representable(PPGPP, STEADY) is True
    assert gate.representable(PPGPP, KINETIC) is False


# ---------------------------------------------------------------------------------------------------------
# 1. a limit the turn states is not a readout the turn requests
# ---------------------------------------------------------------------------------------------------------

def test_a_dependency_named_only_at_the_top_level_is_recorded_and_not_required():
    """The S1 read-back, reduced to its shape: one representable readout, and ppGpp named in the text only.

    The top-level `regulatory_dependencies` is the whole-text reading. With readouts present it is reported and
    not required -- otherwise a sentence saying "the ppGpp control is not expressible here" would make ppGpp a
    requirement of a turn that asks for charged fractions.
    """
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor"), deps=("stringent_response",)), mode=KINETIC)
    assert d.verdict == "answer", d.reason
    assert PPGPP not in d.required_capabilities
    assert CHARGING in d.required_capabilities
    assert any("stringent_response" in n for n in d.notes), d.notes


def test_the_same_turn_without_readouts_is_still_refused():
    """The before picture, pinned: the old path is unchanged, so held-out set v1 still measures what it did."""
    d = gate.decide(gate.Requirement(observable="trna_charging", granularity="per_isoacceptor",
                                     regulatory_dependencies=("stringent_response",), parser="manual"),
                    mode=KINETIC)
    assert d.verdict == "refuse"
    assert d.blocking == (PPGPP,)


# ---------------------------------------------------------------------------------------------------------
# 2. narrowing, and the admission that enforces it
# ---------------------------------------------------------------------------------------------------------

def test_one_unrepresentable_readout_among_several_narrows_and_does_not_refuse():
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor"),
                        ro("elongation", "aggregate"),
                        ro("ppgpp", "aggregate")), mode=KINETIC)
    assert d.verdict == "answer", d.reason
    assert d.blocking == (PPGPP,)
    assert [r["quantity"] for r in d.refused_readouts] == ["ppgpp at aggregate"]
    assert len(d.admitted_readouts) == 2
    assert any("ppgpp" in n for n in d.notes), d.notes


def test_a_refused_readouts_capability_is_kept_out_of_the_admission():
    """The narrowing has to be enforceable downstream or it is a promise. `effect.verify` marks a read whose
    capability is not in `required_capabilities`, so keeping the refused key out is what does the work."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor"), ro("ppgpp", "aggregate")), mode=KINETIC)
    assert CHARGING in d.required_capabilities
    assert PPGPP not in d.required_capabilities


def test_every_readout_refused_refuses_the_turn():
    """Narrowing to nothing is a refusal. A turn that asks only for things the model cannot compute must not
    come back as an answer with every readout dropped."""
    d = gate.decide(req(ro("ppgpp", "aggregate"), ro("trna_abundance", "per_gene")), mode=KINETIC)
    assert d.verdict == "refuse"
    assert PPGPP in d.blocking
    assert d.admitted_readouts == ()
    assert d.reason


def test_a_turn_of_representable_readouts_in_a_mode_with_no_runs_proposes():
    """The third outcome survives the readout branch: represented everywhere, read nowhere.

    `nutrient_shift_timelines` is the capability to use here and the choice is not arbitrary: it is the only
    one of these that `coarse_kinetic` represents, so a readout needing it is representable in a mode with no
    runs, which is exactly the propose case. The first draft of this test used per-amino-acid charging, which
    `coarse_kinetic` does NOT represent, so it was testing narrowing while claiming to test propose.
    """
    assert gate.representable("nutrient_shift_timelines", "coarse_kinetic") is True
    assert "coarse_kinetic" not in gate.modes_with_runs()
    d = gate.decide(req(ro("media_response", "aggregate"), ro("elongation", "aggregate")),
                    mode="coarse_kinetic")
    assert d.verdict == "propose", (d.verdict, d.reason)
    assert d.proposal and d.proposal["elongation_model"] == "coarse_kinetic"
    assert d.refused_readouts == ()


def test_readouts_that_need_no_capability_answer_in_a_mode_with_no_runs():
    """The corner where the readout branch must match the single-question path rather than be tidier than it.

    `decide` returns `answer` for a requirement that needs no capability BEFORE it ever looks at run coverage,
    so a turn asking only for unmapped quantities is answered in any mode. The readout branch does the same,
    deliberately: proposing a run for a question the registry cannot characterise would be inventing a data
    gap out of ignorance.
    """
    d = gate.decide(req(ro("elongation", "aggregate"), ro("telepathy", "aggregate")), mode="coarse_kinetic")
    assert d.verdict == "answer", (d.verdict, d.reason)
    assert d.required_capabilities == ()


# ---------------------------------------------------------------------------------------------------------
# 2b. the measured failure of the first version: narrowing must not answer the footnote
# ---------------------------------------------------------------------------------------------------------

def test_a_dependency_on_one_member_of_a_class_applies_to_the_whole_class():
    """The live S1 read-back, reduced to its shape, on the parse that actually happened.

    Six readouts, all `trna_charging` at `per_isoacceptor`; `stringent_response` attached to five of them and
    not the sixth. The first version of the readout branch refused the five, admitted the sixth and ran the
    turn narrowed to the one readout that was not the question. With the class union the whole turn is refused,
    which is the honest verdict for that parse.
    """
    rs = [ro("trna_charging", "per_isoacceptor", ("stringent_response",), f"ask {i}") for i in range(5)]
    rs.append(ro("trna_charging", "per_isoacceptor", (), "the wildtype's own stability"))
    d = gate.decide(req(*rs), mode=KINETIC)
    assert d.verdict == "refuse", (d.verdict, [r["quantity"] for r in d.admitted_readouts])
    assert d.admitted_readouts == ()
    assert PPGPP in d.blocking
    assert any("incoherent extraction" in n for n in d.notes), d.notes


def test_the_union_never_removes_a_requirement():
    """Conservative by construction: the union may only add. A class whose members already agree is untouched,
    and a turn with two different classes keeps their dependencies apart."""
    same = gate.decide(req(ro("trna_charging", "per_isoacceptor"), ro("trna_charging", "per_isoacceptor")),
                       mode=KINETIC)
    assert same.verdict == "answer"
    assert not any("incoherent extraction" in n for n in same.notes)

    # two classes: ppGpp's dependency must not leak onto the charging readout
    mixed = gate.decide(req(ro("trna_charging", "per_isoacceptor"),
                            ro("media_response", "aggregate", ("nutrient_shift",))), mode=KINETIC)
    assert mixed.verdict == "answer", mixed.reason
    assert set(mixed.required_capabilities) == {CHARGING, "nutrient_shift_timelines"}


# ---------------------------------------------------------------------------------------------------------
# 3. the ignorance rule, per readout
# ---------------------------------------------------------------------------------------------------------

def test_an_unrecognised_readout_is_admitted_with_a_note_not_refused():
    """The rule the module is built on, now at readout grain: an undeclared mechanism is not evidence of
    absence. A readout the vocabulary cannot name must not drag the turn into a refusal."""
    d = gate.decide(req(ro("telepathy", "per_whisker"), ro("trna_charging", "per_isoacceptor")), mode=KINETIC)
    assert d.verdict == "answer"
    assert d.refused_readouts == ()
    assert any("no declared capability" in n for n in d.notes), d.notes


def test_a_dependency_outside_the_vocabulary_is_named_and_requires_nothing():
    """Seen live: one parse returned `gene_knockout` -- an observable -- in `regulatory_dependencies`. The
    lookup ignores it, which is right (never refuse from ignorance) and was silent, which is not."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", ("gene_knockout",))), mode=KINETIC)
    assert d.verdict == "answer"
    assert d.required_capabilities == (CHARGING,)
    assert any("gene_knockout" in n and "no such mechanism" in n for n in d.notes), d.notes


def test_a_readouts_own_dependency_is_required():
    """The other half of the top-level rule: a dependency attached to a readout the turn DOES ask for is a
    requirement of that readout. Dropping those would make the fix a bypass."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor", deps=("stringent_response",))), mode=KINETIC)
    assert d.verdict == "refuse"
    assert PPGPP in d.blocking


# ---------------------------------------------------------------------------------------------------------
# 4. the parser's half: it must be ASKED for readouts, and told to leave limits out
# ---------------------------------------------------------------------------------------------------------

def test_the_parse_tool_asks_for_the_requested_readouts():
    props = gate._PARSE_TOOL["input_schema"]["properties"]
    assert "readouts" in props, "the parser cannot report readouts it is never asked for"
    item = props["readouts"]["items"]["properties"]
    assert set(item) >= {"quantity", "observable", "granularity", "regulatory_dependencies"}
    assert item["observable"]["enum"] == list(gate.OBSERVABLES)
    assert item["granularity"]["enum"] == list(gate.GRANULARITIES)


def test_the_parser_is_told_that_a_stated_limit_is_not_a_readout():
    """The one instruction the S1 read-back needed. Pinned as text because it is the whole fix on the parser's
    side, and a prompt edit that drops it would otherwise be silent."""
    s = gate._PARSE_SYSTEM.lower()
    assert "readout" in s
    assert "limit" in s or "out of scope" in s


def test_the_parser_builds_readouts_from_its_reply():
    """End to end through `parse` with a stubbed client, so the wiring is exercised and not just the schema."""

    class _Block:
        type = "tool_use"
        input = {"entity": "leucine tRNA", "intervention": "leuS knockdown",
                 "observable": "trna_charging", "granularity": "per_isoacceptor",
                 "regulatory_dependencies": ["stringent_response"], "evidence_coverage": "kinetic runs",
                 "readouts": [{"quantity": "charged fraction per leucine isoacceptor",
                               "observable": "trna_charging", "granularity": "per_isoacceptor",
                               "regulatory_dependencies": []},
                              {"quantity": "fitted slope against knockdown level",
                               "observable": "trna_charging", "granularity": "per_isoacceptor",
                               "regulatory_dependencies": []}]}

    class _Resp:
        content = [_Block()]
        usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()

    class _Msgs:
        def create(self, **_):
            return _Resp()

    class _Client:
        messages = _Msgs()

    r = gate.parse("read these runs and adjudicate H1", client=_Client())
    assert len(r.readouts) == 2
    assert r.readouts[0].observable == "trna_charging"
    assert r.readouts[0].granularity == "per_isoacceptor"
    # and the whole-text dependency is kept on the requirement, where it is reported rather than required
    assert r.regulatory_dependencies == ("stringent_response",)
    assert gate.decide(r, mode=KINETIC).verdict == "answer"


# ---------------------------------------------------------------------------------------------------------
# 5. the published numbers, pinned against this change and the next one
# ---------------------------------------------------------------------------------------------------------

def test_no_stored_gate_eval_verdict_moves():
    """Every scored record replayed through today's `decide`, free and offline.

    A stored parse carries observable, granularity and dependencies and NO readouts, so the readout branch
    must not be entered for any of them. This is the check that keeps held-out gate set v1 able to measure the
    four GATE-8b corrections: if a change to `decide` moves one of these 303 verdicts, the 0.783 and 0.804 in
    the report stop describing the code and this test says so on the spot instead of at submission.
    """
    import json

    total = moved = 0
    for name in ("gate_eval_heldout.json", "gate_eval.json", "gate_eval_8framings.json"):
        p = REPO / "evals" / "results" / name
        if not p.exists():
            continue
        for r in json.loads(p.read_text(encoding="utf-8"))["records"]:
            if r.get("parser_failed"):
                continue
            total += 1
            d = gate.decide(gate.Requirement(observable=r.get("observable", "other"),
                                             granularity=r.get("granularity", "other"),
                                             regulatory_dependencies=tuple(r.get("dependencies") or ()),
                                             parser="replay"), mode=r.get("mode"))
            if d.verdict != r.get("got"):
                moved += 1
                assert False, (f"{name} {r['id']} ({r.get('framing')}): stored {r.get('got')!r}, "
                               f"now {d.verdict!r}")
    assert total >= 300, f"only {total} stored records replayed; the pin has lost its corpus"
    assert moved == 0


# ---------------------------------------------------------------------------------------------------------
# 6. the rendering a user sees
# ---------------------------------------------------------------------------------------------------------

def test_a_narrowed_admission_renders_nothing_because_it_does_not_stop_the_turn():
    """`render` is the text for a decision that STOPS the investigation. A narrowed answer does not stop it, so
    it must render empty -- otherwise the caller prints a refusal and runs nothing."""
    d = gate.decide(req(ro("trna_charging", "per_isoacceptor"), ro("ppgpp", "aggregate")), mode=KINETIC)
    assert gate.render(d) == ""


def test_a_fully_refused_turn_still_renders_its_refusal():
    d = gate.decide(req(ro("ppgpp", "aggregate")), mode=KINETIC)
    text = gate.render(d)
    assert "cannot represent" in text
    assert "steady_state" in text
