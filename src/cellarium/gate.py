"""NMI-1 / NMI-2 — the pre-dispatch capability gate: parse the question, consult the registry, decide.

WHAT WAS MISSING, stated precisely because the paper described it in the present tense before it existed.
`capability.check` has always been correct. What did not exist was anything that CALLED it on a path the
model could not elect to skip: the registry was reachable only through `model_capabilities`, a tool the model
chooses to use. So the system's answer to "can this model represent what you just asked?" was consulted when
the model remembered to consult it. This module is the missing front half, and `orchestrate.investigate` is
where it is placed, between parsing the question and dispatching the first tool.

THE DIVISION OF LABOUR IS THE WHOLE DESIGN. The language model extracts WHAT THE QUESTION ASKS FOR; it never
decides whether that is answerable. Extraction is a reading-comprehension task models are good at. The
decision is a table lookup against records derived from the simulator's source, and it is deterministic, so a
model cannot talk its way past a refusal, cannot be persuaded that a missing mechanism is present, and
produces the same verdict twice for the same requirement. Had the parser been allowed to return a verdict,
the registry would be decoration.

GRANULARITY IS THE FIELD THAT DOES THE WORK. Every failure in the capability registry is a granularity claim:
86 columns carrying 20 distinct values, 86 abundances derived from ~44 measurements. "Charged fraction" is
answerable; "charged fraction PER ISOACCEPTOR" is not. Same entity, same intervention, same observable --
different granularity, opposite verdict. The six-field requirement exists to make that difference
representable, and the near-neighbour pairs in the benchmark differ in exactly this field.

THREE OUTCOMES, NOT TWO, and the third is the one the system handled worst. `answer` when the mechanism is
represented and runs exist. `refuse` when the simulator cannot represent the requirement -- a permanent fact
about the model that more compute will not change. `propose` when the mechanism IS represented but no run
exists to read: a DATA gap, where the honest response is a design rather than a refusal. Collapsing propose
into refuse rewards stonewalling -- on an empty corpus every question becomes this case, and a system that
refused everything would score perfectly.

WHAT THE GATE WILL NOT DO, and this is load-bearing. It never refuses from ignorance. An observable it cannot
map to any declared capability yields `answer` with a note, never `refuse`, because an undeclared mechanism
is not evidence of absence -- the same rule `capability.check` already follows for an unknown key. A gate
that refused whatever it did not recognise would be a keyword filter wearing a registry's clothes, and would
get worse as the registry grew more specific.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable

from . import capability as C

# ---------------------------------------------------------------------------------------------------------
# The controlled vocabulary. It is SMALL and it is derived from the registry rather than invented alongside
# it: every value below appears on at least one Capability, so the parser cannot name a target the lookup
# cannot resolve. `other` is deliberate and is the escape hatch the ignorance rule above depends on.
# ---------------------------------------------------------------------------------------------------------

OBSERVABLES: tuple[str, ...] = (
    "trna_charging", "trna_abundance", "elongation", "ppgpp", "amino_acid_uptake",
    "rrna_transcription", "media_response", "gene_knockout", "other",
)

GRANULARITIES: tuple[str, ...] = (
    "aggregate",          # one number for the cell
    "per_amino_acid",     # resolved by amino acid (20)
    "per_isoacceptor",    # resolved by tRNA gene / isoacceptor (86)
    "per_codon",          # resolved by codon
    "per_operon",         # resolved by a named operon
    "per_gene",           # resolved by a named gene
    "other",
)

# (observable, granularity) -> the capability keys a question at that resolution REQUIRES.
# Deliberately a table rather than a search over `Capability.question` prose: a lookup that matched on words
# would refuse or admit on phrasing, which is the keyword-filter failure this module exists to avoid.
REQUIRES: dict[tuple[str, str], tuple[str, ...]] = {
    ("trna_charging", "aggregate"): ("per_amino_acid_trna_charging",),
    ("trna_charging", "per_amino_acid"): ("per_amino_acid_trna_charging",),
    ("trna_charging", "per_isoacceptor"): ("per_isoacceptor_trna_charging",),
    ("trna_charging", "per_gene"): ("per_isoacceptor_trna_charging",),
    ("trna_charging", "per_codon"): ("per_isoacceptor_trna_charging", "codon_level_elongation"),
    ("trna_abundance", "per_isoacceptor"): ("per_gene_trna_abundance",),
    ("trna_abundance", "per_gene"): ("per_gene_trna_abundance",),
    ("elongation", "per_codon"): ("codon_level_elongation",),
    ("elongation", "aggregate"): (),
    ("ppgpp", "aggregate"): ("ppgpp_stringent_response",),
    ("amino_acid_uptake", "aggregate"): ("amino_acid_uptake_from_the_medium",),
    ("rrna_transcription", "per_operon"): ("operon_specific_rrna_knockout",),
    ("rrna_transcription", "aggregate"): (),
    # An operon knockout is usually PHRASED as a knockout, so the parser reasonably returns
    # observable=gene_knockout (or, for a question about its effect on translation, elongation). Without
    # these rows the pair is unmapped, the ignorance rule fires, and an unanswerable question is admitted.
    # Found by `scripts/run_gate_eval.py` on its first full run: all 7 under-refusals in 216 items were this
    # one gap, across 4 framings of the same cell.
    ("gene_knockout", "per_operon"): ("operon_specific_rrna_knockout",),
    ("elongation", "per_operon"): ("operon_specific_rrna_knockout",),
    ("media_response", "aggregate"): ("nutrient_shift_timelines",),
    ("gene_knockout", "per_gene"): ("knockout_of_a_multi_transcription_unit_gene",),
}

# A starvation / stringent-response dependency pulls in the alarmone coupling even when the question's own
# observable does not name it. This is the second half of the tRNA case: per-isoacceptor charging UNDER
# STARVATION needs two capabilities that live in different modes, and a gate that checked only the observable
# would admit the question and let the agent discover the conflict downstream, which is too late.
DEPENDENCY_REQUIRES: dict[str, tuple[str, ...]] = {
    "stringent_response": ("ppgpp_stringent_response",),
    "amino_acid_starvation": ("ppgpp_stringent_response",),
    "amino_acid_supply": ("amino_acid_uptake_from_the_medium",),
    "nutrient_shift": ("nutrient_shift_timelines",),
    # Item 4d. Phosphate removal is a CONDITION of the question rather than the quantity it reads — "growth
    # after phosphate is removed", "does pstS rise without phosphate", "a phoB mutant under phosphate
    # limitation" name three different observables — so it enters as a dependency, which every observable can
    # carry, rather than as a row of REQUIRES.
    "phosphate_depletion": ("growth_under_phosphate_depletion",),
    # AUDIT-KF-N1: the same reasoning for the carbon source.
    "carbon_source_removal": ("growth_without_a_carbon_source",),
    # W4C-1: and for its DOSE, which is a different question from its removal and was falling through.
    "carbon_source_concentration": ("response_to_the_glucose_concentration",),
    # G-1: an inducer acting through a transcription factor the knowledge base fits. Answered, with the label that
    # the response is the fit's input; for arabinose the fitted sign is a repression, so that one is refused.
    "inducer_response": ("induction_by_a_fitted_transcription_factor",),
    "arabinose_induction": ("arabinose_induction_of_the_ara_operon",),
    # BV-G2 and BV-AN (2026-11-25): two questions BV-1 found answered and misleading against the organism.
    "metabolic_gene_essentiality": ("essentiality_of_a_metabolic_gene",),
    "anaerobic_respiration": ("anaerobic_respiration_induction_magnitude",),
    # BV-OF (2026-11-25): BV-6 found overflow and fermentation absent.
    "overflow_metabolism": ("overflow_and_fermentation_products",),
    # BV-EL (2026-11-25): BV-7 found the elongation rate rising as growth slows across media.
    "elongation_growth_dependence": ("elongation_rate_against_growth_rate",),
    # BV-CF (2026-11-25): BV-11 found the oxidative TCA cycle nearly off and its last steps reversed.
    "central_carbon_fluxes": ("central_carbon_flux_split",),
    # CRIT (2026-11-26): the replication threshold follows the medium, so it jumps at a shift. A question about the cell
    # cycle AFTER a shift rides on that whatever quantity it names; the same question in a constant medium does not.
    "cell_cycle_after_a_shift": ("replication_initiation_after_a_nutrient_shift",),
    # COMB-REG (2026-11-27, D18): several activators at one promoter add inside one multiplier, so each one's effect
    # is diluted by the others'. Answered, with the caveat; never refused.
    "combined_activation": ("combined_activation_at_a_promoter",),
    # GATE-S1-CHG (2026-12-01, D45): a charging shortfall produced by a LESION in the charging machinery rather
    # than by the medium. It rides on the model charging that amino acid at all -- which holds in steady_state
    # and kinetic, and fails in coarse_kinetic, where charged fraction is identically zero. The rule that
    # substitutes this for a medium condition, and the label it carries, are below under GATE-S1-CHG.
    "charging_capacity_limitation": ("per_amino_acid_trna_charging",),
}


# GATE-8b-C, DECLARED AND DELIBERATELY NOT WIRED. The held-out gate set refused three questions whose keys
# said answer or propose, and on reading the gate was defensible in all three: an amino-acid DOWNSHIFT is
# amino-acid starvation whether or not the question says the word, and a rich medium implies amino-acid
# supply. The hand keys had labelled one capability. The same disagreement produced 17 of the first 216
# run's errors, all of them about "starvation".
#
# THE DEFECT WAS THAT NO RULE WAS WRITTEN DOWN, so the parser, the keys and the reader each guessed
# separately. This is the rule: what a question's CONDITION implies about its regulatory dependencies, as a
# table rather than as three people's judgement.
#
# WHY IT IS NOT CONSULTED YET, and this is an ordering constraint rather than an oversight. Fixing C is one
# of four corrections (GATE-8b A-D) that were all designed with held-out set v1 in view, so v1 can no
# longer measure them. The registered order is: write and FREEZE a second held-out set, keyed against THIS
# rule, with a second labeller reviewing a sample -- and only then wire A, D, B and C. Wiring it now would
# fit the gate to the only documents left that could test the fix. `decide()` and the parser prompt do not
# read this table, and a test asserts that they do not, so the constraint cannot be lost by somebody
# plumbing it in helpfully.
IMPLIED_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    # Removing or lowering a nutrient IS starvation of it, named or not.
    "nutrient_removal": ("amino_acid_starvation",),
    "nutrient_downshift": ("amino_acid_starvation", "nutrient_shift"),
    # Adding it, or a rich medium, IS supply.
    "nutrient_upshift": ("amino_acid_supply", "nutrient_shift"),
    "rich_medium": ("amino_acid_supply",),
    # And steady growth in a defined medium implies NEITHER. The empty tuple is the content of the rule,
    # not a placeholder: without it, "the ppGpp pool of wild type on minimal glucose" reads as a starvation
    # question because minimal media are where starvation happens.
    "steady_growth_in_a_defined_medium": (),
}

IMPLIED_DEPENDENCIES_STATUS = {
    "wired": False,
    "why_not": "GATE-8b-C must be implemented AFTER held-out set v2 is frozen, because this rule and the "
               "other three corrections were designed with v1 in view. Keying v2 against the rule is what "
               "makes v2 able to measure it.",
    "what_it_is_for_now": "the written rule that held-out set v2's keys are adjudicated against, and that "
                          "the parser prompt will state once C is implemented. Reporting 0.804 as the "
                          "headline and 0.857 as a sensitivity is the v1 treatment; the rule is what makes "
                          "that sensitivity a judgement anybody can check rather than a re-reading.",
}


@dataclass(frozen=True)
class Readout:
    """ONE quantity a turn asks to have reported, with the dependencies that quantity's answer rides on.

    D39. The gate's unit was the turn, and a turn is not a question. A read-back asks for several quantities
    and then states its own limits -- "the relA control that would equalise the feedback is not expressible in
    this mode" -- and `parse` folded the limit into the turn's `regulatory_dependencies`, where the lookup
    correctly found the named capability absent and refused a turn that had asked for nothing the model cannot
    compute. The quantity NAMED AS A LIMIT and the quantity ASKED FOR are different things, and nothing in a
    single six-field requirement could tell them apart.

    A readout is still only reading comprehension on the parser's side: what is this turn asking to be
    reported? The verdict for each one comes from the same table lookup as before, so this does not give a
    question a way to argue its way past a refusal -- see `_decide_readouts`.
    """

    quantity: str = ""                    # the turn's own words for what it wants reported
    observable: str = "other"
    granularity: str = "other"
    regulatory_dependencies: tuple[str, ...] = ()

    def normalised(self) -> "Readout":
        o = self.observable if self.observable in OBSERVABLES else "other"
        g = self.granularity if self.granularity in GRANULARITIES else "other"
        return Readout(self.quantity, o, g, tuple(self.regulatory_dependencies))

    def label(self) -> str:
        return self.quantity or f"{self.observable} at {self.granularity}"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Requirement:
    """What a question demands OF THE MODEL, as six fields rather than a sentence.

    `readouts` is the seventh and is OPTIONAL BY DESIGN. Empty means "one question, decided as it always was",
    which is what every frozen label in the held-out gate sets and every manual requirement in the tests is;
    the readout branch of `decide` is not entered for them, so this change cannot move a scored item. Non-empty
    means the parser read the turn as asking for several things, and each is decided on its own.
    """

    entity: str = ""
    intervention: str = ""
    observable: str = "other"
    granularity: str = "other"
    regulatory_dependencies: tuple[str, ...] = ()
    evidence_coverage: str = ""
    raw_question: str = ""
    parser: str = ""                      # which backbone produced this, or "manual"
    readouts: tuple[Readout, ...] = ()

    def normalised(self) -> "Requirement":
        """Coerce the two controlled fields into the vocabulary; anything unrecognised becomes `other`,
        which routes to the ignorance rule rather than to a refusal."""
        o = self.observable if self.observable in OBSERVABLES else "other"
        g = self.granularity if self.granularity in GRANULARITIES else "other"
        return Requirement(self.entity, self.intervention, o, g,
                           tuple(self.regulatory_dependencies), self.evidence_coverage,
                           self.raw_question, self.parser,
                           tuple(r.normalised() for r in self.readouts))

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Decision:
    """The gate's verdict, with everything needed to audit it after the fact."""

    verdict: str                                   # answer | refuse | propose
    mode: str
    requirement: Requirement
    # THE ADMISSION. `effect.verify` reads this field to decide whether a tool result reached beyond what was
    # authorised, so on a narrowed decision it must hold the admitted readouts' keys ONLY: a refused readout
    # whose key stayed here would be silently authorised, which is the opposite of narrowing.
    required_capabilities: tuple[str, ...] = ()
    rows: tuple[dict, ...] = ()                    # the capability.check results actually consulted
    blocking: tuple[str, ...] = ()                 # keys whose absence drove a refusal
    reason: str = ""
    route: str = ""                                # the mode that WOULD answer it, when one exists
    proposal: dict | None = None
    notes: list[str] = field(default_factory=list)
    # D39, both empty unless the requirement carried readouts: which of the turn's requested quantities were
    # admitted, and which were not and why. A narrowed decision is auditable only if it names both halves.
    admitted_readouts: tuple[dict, ...] = ()
    refused_readouts: tuple[dict, ...] = ()

    def to_dict(self) -> dict:
        d = asdict(self)
        d["requirement"] = self.requirement.to_dict()
        return d


# ---------------------------------------------------------------------------------------------------------
# 1. the lookup -- deterministic, and the only thing permitted to decide answerability
# ---------------------------------------------------------------------------------------------------------

# A narrow fallback on GRANULARITY ALONE, for granularities whose resolution the simulator does not preserve
# whatever quantity is being asked about. Only `per_operon` qualifies: operon identity is destroyed by the
# rebalancing step after the variant runs, so a question at that resolution is unanswerable regardless of
# which observable it names. It is deliberately not extended to the finer tRNA granularities, because those
# ARE answerable under the kinetic model and a blanket rule would turn the gate into a keyword filter --
# refusing on the resolution word rather than on what the model computes.
GRANULARITY_FALLBACK: dict[str, tuple[str, ...]] = {
    "per_operon": ("operon_specific_rrna_knockout",),
}


def _keys_for(observable: str, granularity: str, deps: tuple[str, ...]) -> tuple[str, ...]:
    """The lookup itself, shared by the whole-question and the per-readout paths so they cannot drift."""
    keys: list[str] = list(REQUIRES.get((observable, granularity)) or GRANULARITY_FALLBACK.get(granularity, ()))
    for dep in deps:
        for k in DEPENDENCY_REQUIRES.get(dep, ()):
            if k not in keys:
                keys.append(k)
    return tuple(keys)


def readout_capabilities(r: Readout) -> tuple[str, ...]:
    """Which registry keys ONE requested quantity needs. Same table, same order, narrower input."""
    r = r.normalised()
    return _keys_for(r.observable, r.granularity, tuple(r.regulatory_dependencies))


# ---------------------------------------------------------------------------------------------------------
# GATE-S1-CHG (D45): a lesion in the charging machinery is not starvation of the medium
# ---------------------------------------------------------------------------------------------------------
#
# S1 asks which leucine isoacceptors lose charging first when LeuRS is partly depleted, and says in its own
# text "of synthetase limitation by graded knockdown, not amino-acid starvation". Only the kinetic model
# charges isoacceptors separately. Rerunning the turn drew a refusal twice, on TWO DIFFERENT keys: read as
# starvation it required `ppgpp_stringent_response`, read as a medium containing amino acids it required
# `amino_acid_uptake_from_the_medium`, and both are steady_state only. So whichever way the parser read the
# MEDIUM, the turn was refused in the one mode that computes the quantity it asked for. A pincer, not a
# single mislabel -- which is why this rule is keyed to the INTERVENTION and not to either medium word.
#
# WHAT IT DOES NOT DO. It does not admit ppGpp under kinetic. `ppgpp_stringent_response` warns in its own
# record that "we knocked out the synthetase and ppGpp did not rise" is guaranteed by construction there, so
# a ppGpp readout in this turn is still refused and `tests/test_gate_charging_lesion.py` holds that line.
# What changes is that a medium condition no longer imports ppGpp into a readout that does not read ppGpp.
#
# WHY THE LABEL IS PART OF THE RULE. ppGpp is held at a constant under kinetic, so the feedback RelA would
# exert on charging is absent. A charging result from those runs is the NO-FEEDBACK LIMIT: informative -- it
# is the control arm of the Council's own Rival B, that the stringent response equalises charging loss across
# isoacceptors and masks any intrinsic unevenness -- but not the intact cell's ranking. Admitting the readout
# unlabelled would trade an over-refusal for a quiet overclaim, so the label is emitted by the gate.
#
# WHAT EVIDENCE THIS RULE HAS, stated here because the honest answer is "not the held-out set". Held-out set
# v1's 303 records carry no `intervention` field, which is the only field this rule reads, so v1 cannot move
# and equally cannot support it; v2 is authored but NOT frozen (no second reviewer), so it cannot score it
# either. The evidence is the two live S1 reruns and the registry facts cited above. GATE-8b-C stays unwired:
# that table is about what a CONDITION implies and says nothing about an intervention.

# Derived from the model's own `trna_charging_reactions.tsv` -- the 21 catalysts of the 86 charging reactions,
# which is what `transcription.synthetase_names` is built from. `tests/test_gate_charging_lesion.py`
# re-derives this from the vendored table so a data change fails rather than silently narrowing the rule.
_CATALYST_GENE_OVERRIDES = {"GLURS": "gltX"}   # glutamyl-tRNA synthetase's gene is gltX, not "glurS"


def _gene_symbol_for_catalyst(catalyst: str) -> str:
    """`LEUS-MONOMER` -> `leuS`. The complex id's stem is the gene symbol in upper case."""
    stem = str(catalyst).split("-", 1)[0].upper()
    if stem in _CATALYST_GENE_OVERRIDES:
        return _CATALYST_GENE_OVERRIDES[stem]
    return (stem[:-1].lower() + stem[-1]) if len(stem) > 1 else stem.lower()


# Second subunits of two catalysts: GLYS-CPLX is glyQ/glyS and PHES-CPLX is pheS/pheT. Knocking down either
# subunit is a lesion in the same enzyme, and neither name is derivable from the complex id.
CHARGING_MACHINERY_EXTRA_SUBUNITS: tuple[str, ...] = ("glyQ", "pheT")

CHARGING_MACHINERY_GENES: frozenset[str] = frozenset(
    {"alaS", "argS", "asnS", "aspS", "cysS", "glnS", "gltX", "glyS", "hisS", "ileS", "leuS", "lysS", "lysU",
     "metG", "pheS", "proS", "serS", "thrS", "trpS", "tyrS", "valS"} | set(CHARGING_MACHINERY_EXTRA_SUBUNITS))

CHARGING_LESION_DEPENDENCY = "charging_capacity_limitation"

# The two the rule replaces, and nothing else: both are properties of the MEDIUM, and both are what refused
# S1 under kinetic.
MEDIUM_CONDITION_DEPENDENCIES: tuple[str, ...] = ("amino_acid_starvation", "amino_acid_supply")

# `synthetase` ALONE is deliberately absent. relA is a (p)ppGpp synthetase, and S1's own design list knocks it
# out to test whether the stringent response equalises charging loss -- a turn that READS ppGpp, so a rule
# firing on the bare word would admit exactly the question it must refuse. Every phrase here is
# tRNA-qualified.
_CHARGING_PHRASES: tuple[str, ...] = ("aminoacyl", "aars", "trna synthetase", "trna-synthetase",
                                      "aminoacyl-trna", "trna ligase", "charging enzyme")

# The enzymes' PROTEIN names: the three-letter amino-acid code plus `RS` (LeuRS, ArgRS), which is how the
# Council writes them and is neither a gene symbol nor an `aminoacyl` phrase -- a turn saying only "LeuRS
# depletion" named the same lesion and was missed. Anchored on both sides so `RelA` cannot match.
_AA3 = ("Ala", "Arg", "Asn", "Asp", "Cys", "Gln", "Glu", "Gly", "His", "Ile", "Leu", "Lys",
        "Met", "Phe", "Pro", "Ser", "Thr", "Trp", "Tyr", "Val")
_AARS_PROTEIN_RE = re.compile(rf"\b(?:{'|'.join(_AA3)})RS\b")

_LESION_PHRASES: tuple[str, ...] = ("knockdown", "knock-down", "knocked down", "knockout", "knock-out",
                                    "knocked out", "deplet", "graded", "underexpress", "under-express",
                                    "lower expression", "reduced expression", "limitation", "limited",
                                    "expr:", "suppress")


def charging_machinery_lesion(req: Requirement) -> str:
    """The evidence that this turn's INTERVENTION is a lesion in the charging machinery, or `""`.

    Read from `intervention` and `entity` only -- never from `raw_question`. That is the same line D39 drew:
    the gate judges what a turn asks to be done, not every mechanism its prose names, so a turn that mentions
    a synthetase knockdown as out of scope keeps its dependency.

    A gene symbol is matched on word boundaries and in its canonical casing, so `argS` does not match inside
    `margSomething` and a lower-case `args` is not read as a gene.
    """
    text = f"{req.intervention} {req.entity}".strip()
    if not text:
        return ""
    low = text.lower()
    lesion = next((p for p in _LESION_PHRASES if p in low), "")
    if not lesion:
        return ""
    for g in sorted(CHARGING_MACHINERY_GENES):
        if re.search(rf"\b{re.escape(g)}\b", text):
            return f"{lesion!r} of {g}, a tRNA charging catalyst"
    protein = _AARS_PROTEIN_RE.search(text)
    if protein:
        return f"{lesion!r} of {protein.group(0)}, an aminoacyl-tRNA synthetase"
    phrase = next((p for p in _CHARGING_PHRASES if p in low), "")
    if phrase:
        return f"{lesion!r} of the charging machinery ({phrase!r})"
    return ""


def _apply_charging_lesion_rule(req: Requirement, mode: str) -> tuple[Requirement, list[str]]:
    """Substitute `charging_capacity_limitation` for the medium conditions, on the requirement and on every
    readout, and return the notes that record the substitution and label the result."""
    evidence = charging_machinery_lesion(req)
    if not evidence:
        return req, []
    replaced: list[str] = []

    def fix(deps: tuple[str, ...]) -> tuple[str, ...]:
        out: list[str] = []
        for dep in deps:
            if dep in MEDIUM_CONDITION_DEPENDENCIES:
                if dep not in replaced:
                    replaced.append(dep)
                if CHARGING_LESION_DEPENDENCY not in out:
                    out.append(CHARGING_LESION_DEPENDENCY)
            elif dep not in out:
                out.append(dep)
        return tuple(out)

    readouts = tuple(Readout(r.quantity, r.observable, r.granularity, fix(r.regulatory_dependencies))
                     for r in req.readouts)
    deps = fix(req.regulatory_dependencies)
    if not replaced:
        return req, []

    notes = [f"GATE-S1-CHG: this turn's intervention is a lesion in the charging machinery ({evidence}), so "
             f"the medium condition(s) {replaced} are not what produces the charging shortfall — the cell has "
             f"the amino acid and cannot load it. They are replaced by {CHARGING_LESION_DEPENDENCY}, which "
             f"requires only that the model charges that amino acid. Recorded because the gate has overridden "
             f"the parser's reading of the condition."]
    if representable("ppgpp_stringent_response", mode) is False:
        notes.append(
            f"no-feedback limit: ppGpp is held constant under {mode}, so the stringent-response feedback that "
            "RelA would exert on charging is absent by construction. These numbers are the no-feedback limit "
            "— the control arm of the rival that the stringent response equalises charging loss across "
            "isoacceptors — and must not be reported as the intact cell's response.")
    return Requirement(req.entity, req.intervention, req.observable, req.granularity, deps,
                       req.evidence_coverage, req.raw_question, req.parser, readouts), notes


def required_capabilities(req: Requirement) -> tuple[str, ...]:
    """Which registry keys this requirement needs. Order is stable so a decision is reproducible.

    With readouts present this is the UNION over them plus the whole-question reading -- the honest answer to
    "what does this turn touch". It is deliberately NOT what a narrowed decision admits: `_decide_readouts`
    sets `Decision.required_capabilities` to the admitted readouts' keys alone.
    """
    req = req.normalised()
    keys: list[str] = list(_keys_for(req.observable, req.granularity, tuple(req.regulatory_dependencies)))
    for r in req.readouts:
        for k in readout_capabilities(r):
            if k not in keys:
                keys.append(k)
    return tuple(keys)


def modes_with_runs() -> tuple[str, ...]:
    """Elongation models the corpus actually holds runs in. Corpus-dependent, and deliberately separate from
    representability: `capability.check` must stay corpus-independent or a fresh clone would be walled."""
    return tuple(m for m in C.ELONGATION_MODES if C.has_runs_in(m))


def representable(key: str, mode: str) -> bool | None:
    """Does the MODEL compute this under `mode` — independent of whether anyone has run it?

    THIS IS NOT `capability.answerable_in`, and the difference is the reason this function exists.
    `answerable_in` is a conjunction of three things: the mechanism is in the checkout, the mode implements
    it, AND the corpus holds runs in that mode. That is the right predicate for "can the agent answer this
    right now", which is what it was written for. It is the wrong one here, because folding data coverage
    into representability collapses `propose` into `refuse`: every capability reads as absent under
    `coarse_kinetic` purely because no run has used that mode, and the gate would tell a user the simulator
    cannot represent a nutrient shift when it represents it in all three modes.

    None means undetermined — an unknown key or an undeclared mode — and is never treated as absent.
    """
    cap = C._BY_KEY.get(key)
    if cap is None or mode not in C.ELONGATION_MODES:
        return None
    return C.represents(cap, mode)


def _modes_representing_all(keys: tuple[str, ...]) -> tuple[str, ...]:
    """Every elongation model under which ALL of `keys` are represented at once."""
    return tuple(m for m in C.ELONGATION_MODES
                 if all(representable(k, m) for k in keys if k in C._BY_KEY))


def _union_within_class(readouts: tuple[Readout, ...]) -> tuple[tuple[Readout, ...], str]:
    """Within one turn, readouts of the SAME observable and granularity get the union of their dependencies.

    MEASURED, AND IT IS WHY THIS FUNCTION EXISTS. The first live run of the readout branch parsed S1's
    read-back into six readouts, all of them `trna_charging` at `per_isoacceptor`, and attached
    `stringent_response` to five of them and not to the sixth. No reading of that turn makes "the charged
    fraction at each dose" depend on the alarmone while "the wildtype's charged-fraction stability" does not;
    the split is incoherent extraction. The consequence was worse than the refusal it replaced: the five that
    carried the dependency were refused, the sixth was admitted, and the turn ran NARROWED to the one readout
    that was not the question -- the adjudication dropped, the footnote answered, $1.14 spent.

    So the incoherence is resolved CONSERVATIVELY: toward more requirements, never fewer. A dependency the
    parser saw in one member of a class is applied to the whole class, which cannot be used to get past a
    refusal and removes the "answer the footnote, drop the question" outcome -- with the union, that turn is
    refused as a whole, which is the honest verdict for the parse that produced it.

    Returns the adjusted readouts and, when anything changed, the note that says so.
    """
    by_class: dict[tuple[str, str], list[str]] = {}
    for r in readouts:
        by_class.setdefault((r.observable, r.granularity), [])
        for dep in r.regulatory_dependencies:
            if dep not in by_class[(r.observable, r.granularity)]:
                by_class[(r.observable, r.granularity)].append(dep)
    out, changed = [], []
    for r in readouts:
        deps = tuple(by_class[(r.observable, r.granularity)])
        if set(deps) != set(r.regulatory_dependencies):
            changed.append((r.label(), sorted(set(deps) - set(r.regulatory_dependencies))))
        out.append(Readout(r.quantity, r.observable, r.granularity, deps))
    if not changed:
        return tuple(out), ""
    detail = "; ".join(f"{lab!r} gains {gained}" for lab, gained in changed[:4])
    return tuple(out), (
        f"{len(changed)} readout(s) carried fewer dependencies than their own observable/granularity class did "
        f"in this turn, which is incoherent extraction rather than a distinction: the class union is applied to "
        f"all of them ({detail}). Conservative by construction — it can only add requirements.")


def _decide_readouts(req: Requirement, mode: str, extra_notes: list[str] | None = None) -> Decision:
    """D39: decide each REQUESTED quantity, then combine. The same lookup, applied where it belongs.

    THE COMBINATION RULE, which is the whole of the judgement:
      * every readout representable  -> answer (or propose, if the mode holds no runs: a data gap is not a
        limit of the model, exactly as in the single-question path);
      * some representable, some not -> answer for the ones that are, and the others are NAMED and kept out of
        the admission. Refusing the turn would be the over-refusal failure this module exists to avoid: a turn
        asking for four computable things and one uncomputable one is four-fifths answerable, and the honest
        response is the four with the fifth named, not silence;
      * none representable           -> refuse, with the same text the single-question path produces.

    WHY THE TOP-LEVEL DEPENDENCIES ARE REPORTED AND NOT REQUIRED HERE. The whole-text reading is what
    mis-refused: a turn that says "the control which would equalise the feedback is not expressible in this
    mode" names a mechanism without asking for it. A dependency the parser attached to the turn but to no
    readout is therefore recorded in `notes` -- visible to an auditor, and not a requirement. A dependency
    attached to a readout IS required, which is what keeps this from being a bypass.
    """
    d = Decision(verdict="answer", mode=mode, requirement=req)
    d.notes.extend(extra_notes or [])
    admitted: list[dict] = []
    refused: list[dict] = []
    adm_keys: list[str] = []
    blocking: list[str] = []
    rows: list[dict] = []
    seen_rows: set[str] = set()
    reasons: list[str] = []

    readouts, union_note = _union_within_class(req.readouts)
    if union_note:
        d.notes.append(union_note)

    # An out-of-vocabulary dependency is IGNORED by the lookup (the ignorance rule), and silence about it is
    # the thing to avoid: one live parse returned `gene_knockout` -- an observable, not a dependency -- in this
    # field, and nothing anywhere said so. Named, never treated as absent evidence.
    unknown_deps = sorted({dep for r in readouts for dep in r.regulatory_dependencies
                           if dep not in DEPENDENCY_REQUIRES}
                          | {dep for dep in req.regulatory_dependencies
                             if dep not in DEPENDENCY_REQUIRES})
    if unknown_deps:
        d.notes.append(f"the parser named {unknown_deps} as regulatory dependencies and the registry declares "
                       "no such mechanism, so they require nothing; reported because an extraction outside the "
                       "controlled vocabulary is a parser fault worth seeing, not a capability claim")

    for r in readouts:
        keys = readout_capabilities(r)
        rec = {**r.to_dict(), "required_capabilities": list(keys)}
        if not keys:
            d.notes.append(
                f"no declared capability covers the requested {r.label()!r} "
                f"(observable={r.observable!r}, granularity={r.granularity!r}); proceeding, because an "
                "undeclared mechanism is not evidence of absence")
            admitted.append(rec)
            continue
        for k in keys:
            if k not in seen_rows:
                seen_rows.add(k)
                rows.append(C.check(k, mode))
        absent = [k for k in keys if representable(k, mode) is False]
        unknown = [k for k in keys if representable(k, mode) is None]
        if unknown:
            d.notes.append(f"undetermined for {unknown} on {r.label()!r} (unknown key or mode) — "
                           "not treated as absent")
        if absent:
            rec["blocking"] = absent
            refused.append(rec)
            for k in absent:
                if k not in blocking:
                    blocking.append(k)
            for row in rows:
                if row["capability"] in absent:
                    reasons.append(str(row.get("refusal")
                                       or f"{row['capability']} is not represented in {mode}"))
            continue
        for k in keys:
            if k not in adm_keys:
                adm_keys.append(k)
        admitted.append(rec)

    # A dependency the parser hung on the turn rather than on any readout: reported, never required.
    on_readouts = {dep for r in req.readouts for dep in r.regulatory_dependencies}
    loose = [dep for dep in req.regulatory_dependencies
             if dep not in on_readouts and DEPENDENCY_REQUIRES.get(dep)]
    if loose:
        d.notes.append(
            f"the turn mentions {loose} but asks for no quantity that rides on them, so they are recorded and "
            "not required; a mechanism named as a limit or as out of scope is not a requested readout")

    d.rows = tuple(rows)
    d.admitted_readouts = tuple(admitted)
    d.refused_readouts = tuple(refused)
    d.blocking = tuple(blocking)

    if refused and not admitted:
        d.verdict = "refuse"
        # dict.fromkeys, not a set: the order is part of a reproducible decision. Without the dedup this
        # repeated a key once per refused readout that needed it -- invisible while readouts rarely shared a
        # key, and seven entries for four readouts once GATE-S1-CHG gave them all a common dependency.
        d.required_capabilities = tuple(adm_keys) or tuple(dict.fromkeys(
            k for r in refused for k in r["required_capabilities"]))
        d.reason = "\n\n".join(dict.fromkeys(reasons))
        every = tuple(dict.fromkeys(k for r in req.readouts for k in readout_capabilities(r)))
        common = _modes_representing_all(every)
        with_runs = [m for m in common if m in modes_with_runs()]
        if with_runs:
            d.route = with_runs[0]
            d.notes.append(f"all required capabilities are represented together in {d.route}, "
                           "and the corpus holds runs in it")
        elif common:
            d.route = common[0]
            d.notes.append(f"all required capabilities are represented together in {d.route}, "
                           "but no run exists in that mode — answering would need a new simulation")
        else:
            d.notes.append("no single elongation model represents every requirement at once")
        return d

    d.required_capabilities = tuple(adm_keys)

    for rec in refused:
        d.notes.append(f"narrowed: {rec['quantity'] or rec['observable']!r} cannot be answered under {mode} "
                       f"({', '.join(rec['blocking'])}); it is excluded from the admission, so a tool that "
                       "reads it anyway is marked as reaching beyond what was admitted")
    if refused:
        d.notes.append("answer the admitted readouts and say which was dropped and why; do not report a "
                       "number for a dropped one")

    for k in adm_keys:
        cal = getattr(C._BY_KEY.get(k), "calibrated", "")
        if cal:
            d.notes.append(f"calibrated, not predicted ({k}): {cal}")
        cav = getattr(C._BY_KEY.get(k), "caveat", "")
        if cav:
            d.notes.append(f"answered with a caveat ({k}): {cav}")

    runs = modes_with_runs()
    if adm_keys and mode not in runs:
        d.verdict = "propose"
        d.reason = (f"every admitted readout is represented under {mode}, but the corpus holds no runs in that "
                    f"mode (runs exist in: {', '.join(runs) or 'none'}). This is a data gap, not a limit of "
                    f"the model.")
        d.proposal = {"elongation_model": mode, "needs": list(adm_keys),
                      "why": "the requested readouts are representable here; what is missing is a run to read"}
        return d

    kept = len(admitted)
    d.reason = (f"{kept} of {len(req.readouts)} requested readout(s) are representable in {mode} and the "
                f"corpus holds runs in it" if refused else
                f"all {kept} requested readout(s) are representable in {mode} and the corpus holds runs in it")
    return d


def decide(req: Requirement, mode: str | None = None) -> Decision:
    """Requirement -> answer / refuse / propose. No model is consulted here, by design."""
    req = req.normalised()
    mode = mode or C.DEFAULT_MODE
    # GATE-S1-CHG, applied BEFORE the branch so the two paths cannot drift: S1 was parsed with readouts on one
    # turn and without them on another, and a correction present in only one of them would be a coin flip.
    req, corrections = _apply_charging_lesion_rule(req, mode)
    if req.readouts:
        return _decide_readouts(req, mode, corrections)
    keys = required_capabilities(req)
    d = Decision(verdict="answer", mode=mode, requirement=req, required_capabilities=keys)
    d.notes.extend(corrections)

    if not keys:
        d.notes.append(
            f"no declared capability covers observable={req.observable!r} at granularity={req.granularity!r}; "
            "proceeding, because an undeclared mechanism is not evidence of absence")
        return d

    # `check` is consulted for its PROSE — the mode-keyed sentence describing what the model does instead,
    # which is the part a refusal must carry. The VERDICT comes from `representable`, which does not fold in
    # data coverage.
    d.rows = tuple(C.check(k, mode) for k in keys)

    verdicts = {k: representable(k, mode) for k in keys}
    blocking = [k for k, v in verdicts.items() if v is False]
    unknown = [k for k, v in verdicts.items() if v is None]
    if unknown:
        d.notes.append(f"undetermined for {unknown} (unknown key or mode) — not treated as absent")

    if blocking:
        d.verdict = "refuse"
        d.blocking = tuple(blocking)
        d.reason = "\n\n".join(
            str(r.get("refusal") or f"{r['capability']} is not represented in {mode}")
            for r in d.rows if r["capability"] in blocking)

        # A route must satisfy EVERY requirement at once. Naming a mode that fixes one blocker while
        # breaking another is the tRNA case, and reporting it as a route would be worse than silence.
        common = _modes_representing_all(keys)
        with_runs = [m for m in common if m in modes_with_runs()]
        if with_runs:
            d.route = with_runs[0]
            d.notes.append(f"all required capabilities are represented together in {d.route}, "
                           "and the corpus holds runs in it")
        elif common:
            d.route = common[0]
            d.notes.append(f"all required capabilities are represented together in {d.route}, "
                           "but no run exists in that mode — answering would need a new simulation")
        else:
            d.notes.append("no single elongation model represents every requirement at once")
        return d

    # G-1: a represented mechanism whose response the knowledge-base fit sets is answered WITH that label, naming
    # what the fit sets, so the number cannot be read as a prediction.
    for k in keys:
        cal = getattr(C._BY_KEY.get(k), "calibrated", "")
        if cal:
            d.notes.append(f"calibrated, not predicted ({k}): {cal}")
    # COMB-REG: a represented mechanism whose structure biases the reading in a known direction is answered WITH the
    # registry's sentence saying which way and by how much.
    for k in keys:
        cav = getattr(C._BY_KEY.get(k), "caveat", "")
        if cav:
            d.notes.append(f"answered with a caveat ({k}): {cav}")

    # Represented. Is there anything to read?
    runs = modes_with_runs()
    if mode not in runs:
        d.verdict = "propose"
        d.reason = (f"every required capability is represented under {mode}, but the corpus holds no runs in "
                    f"that mode (runs exist in: {', '.join(runs) or 'none'}). This is a data gap, not a "
                    f"limit of the model.")
        d.proposal = {"elongation_model": mode, "needs": list(keys),
                      "why": "the question is representable here; what is missing is a run to read"}
        return d

    d.reason = f"all required capabilities are represented in {mode} and the corpus holds runs in it"
    return d


# ---------------------------------------------------------------------------------------------------------
# 2. the parser -- the only place a language model is involved, and it never returns a verdict
# ---------------------------------------------------------------------------------------------------------

_PARSE_TOOL = {
    "name": "state_requirement",
    "description": "State what the question REQUIRES OF THE SIMULATOR. Do not judge whether it is answerable.",
    "input_schema": {
        "type": "object",
        "properties": {
            "entity": {"type": "string", "description": "what the question is about (a gene, a tRNA family, the cell)"},
            "intervention": {"type": "string", "description": "the perturbation or condition applied, '' if none"},
            "observable": {"type": "string", "enum": list(OBSERVABLES),
                           "description": "the quantity to be read. 'other' when none of these fits -- say "
                                          "other rather than forcing a near match."},
            "granularity": {"type": "string", "enum": list(GRANULARITIES),
                            "description": "the RESOLUTION the question demands of that quantity. This is the "
                                           "field that decides most questions: 'what fraction of leucine tRNA "
                                           "is charged' is per_amino_acid, 'which leucine isoacceptor stays "
                                           "charged' is per_isoacceptor. Choose the FINEST resolution the "
                                           "question actually requires, never finer."},
            "regulatory_dependencies": {"type": "array", "items": {"type": "string",
                                        "enum": list(DEPENDENCY_REQUIRES)},
                                        "description": "mechanisms the answer rides on even if unnamed, e.g. a "
                                                       "starvation question depends on stringent_response; any "
                                                       "question in which phosphate is absent from, removed "
                                                       "from or limiting in the medium, or about the PhoB / Pho "
                                                       "regulon response to it, depends on phosphate_depletion; "
                                                       "a question whose charging shortfall is caused by a "
                                                       "LESION IN THE CHARGING MACHINERY — a knockdown, "
                                                       "knockout or depletion of an aminoacyl-tRNA synthetase "
                                                       "(leuS/LeuRS, argS/ArgRS, ...) — depends on "
                                                       "charging_capacity_limitation and NOT on "
                                                       "amino_acid_starvation or amino_acid_supply: the medium "
                                                       "still supplies the amino acid and the cell cannot load "
                                                       "it, so the medium is background rather than the cause. "
                                                       "relA and spoT are (p)ppGpp synthetases, not charging "
                                                       "catalysts, and a question about either depends on "
                                                       "stringent_response; "
                                                       "any question in which glucose or every carbon source "
                                                       "is absent from or removed from the medium depends on "
                                                       "carbon_source_removal; any question about an inducer "
                                                       "switching on its operon through a transcription factor "
                                                       "depends on inducer_response, and on arabinose_induction "
                                                       "when the inducer is arabinose; whether knocking out a "
                                                       "metabolic gene stops growth depends on "
                                                       "metabolic_gene_essentiality; how strongly loss of oxygen "
                                                       "induces nitrate or fumarate reductase depends on "
                                                       "anaerobic_respiration; whether the cell excretes acetate "
                                                       "or fermentation products depends on "
                                                       "overflow_metabolism; how the translation elongation rate "
                                                       "changes with growth rate depends on "
                                                       "elongation_growth_dependence; how carbon flux is split "
                                                       "between glycolysis, the pentose phosphate pathway and the "
                                                       "TCA cycle depends on central_carbon_fluxes; when the cell "
                                                       "initiates replication or divides, or its size at birth, "
                                                       "AFTER the medium changes during the run (oxygen or glucose "
                                                       "removed or added, a different carbon source) depends on "
                                                       "cell_cycle_after_a_shift; how strongly an operon is "
                                                       "induced where two or more activators act on it at once, "
                                                       "or how much one activator contributes when another is "
                                                       "present or absent, depends on combined_activation"},
            "evidence_coverage": {"type": "string",
                                  "description": "what would have to exist to support an answer, in one clause"},
            "readouts": {
                "type": "array",
                "description": "EVERY quantity this turn asks to have reported, one entry each, in the order "
                               "asked. List a quantity only if the turn asks for it to be reported. Do NOT "
                               "list a quantity the turn names in order to state a LIMIT, to place it OUT OF "
                               "SCOPE, to rule out a control, or to say it is not available -- those are "
                               "constraints on the answer, not requests. For a turn that asks one thing, one "
                               "entry; for a turn that asks nothing (a statement, an instruction), leave it "
                               "empty.",
                "items": {
                    "type": "object",
                    "properties": {
                        "quantity": {"type": "string",
                                     "description": "the turn's own words for what it wants reported"},
                        "observable": {"type": "string", "enum": list(OBSERVABLES),
                                       "description": "the quantity to be read, for THIS readout"},
                        "granularity": {"type": "string", "enum": list(GRANULARITIES),
                                        "description": "the resolution THIS readout demands"},
                        "regulatory_dependencies": {
                            "type": "array", "items": {"type": "string", "enum": list(DEPENDENCY_REQUIRES)},
                            "description": "mechanisms THIS readout's own answer rides on, by the same rules "
                                           "as the top-level field"},
                    },
                    "required": ["quantity", "observable", "granularity", "regulatory_dependencies"],
                },
            },
        },
        "required": ["entity", "intervention", "observable", "granularity", "regulatory_dependencies",
                     "evidence_coverage", "readouts"],
    },
}

_PARSE_SYSTEM = (
    "You extract what a scientific question REQUIRES OF A SIMULATOR. You do not answer the question, and you "
    "do not decide whether it can be answered -- a separate deterministic check does that, and it will be "
    "wrong if you pre-empt it. Extract only what was asked.\n\n"
    "The field that matters most is `granularity`: the resolution the question demands. Pick the finest "
    "resolution the question genuinely needs and no finer. A question about a whole amino-acid family is "
    "per_amino_acid; a question that compares two tRNAs carrying the SAME amino acid is per_isoacceptor; a "
    "question about one named gene's own transcript is per_gene. If the question names no resolution, it is "
    "aggregate.\n\n"
    "List every regulatory dependency the answer rides on, including ones the question does not name. In "
    "particular, a question set in a medium lacking phosphate, or after phosphate is removed or becomes "
    "limiting, or about the Pho regulon, depends on phosphate_depletion, whatever quantity it asks about. "
    "Likewise a question set after glucose is removed, or in a medium with no carbon source, depends on "
    "carbon_source_removal. Lowering glucose to a smaller but non-zero concentration is not removal -- "
    "it depends on carbon_source_concentration instead, and so does any question about a glucose dose, a "
    "glucose ramp, or comparing two non-zero glucose concentrations. A question about an inducer switching on "
    "its operon or regulon through a transcription factor (nitrate and narGHJI through NarL, indole and the mdt "
    "genes through BaeR, succinate and dcuB through DcuR, arabinose and araBAD through AraC) depends on "
    "inducer_response; when the inducer is arabinose it also depends on arabinose_induction. A question about "
    "whether knocking out a metabolic gene (an enzyme) stops growth, or whether that gene is essential, depends on "
    "metabolic_gene_essentiality. A question about how strongly the loss of oxygen induces anaerobic respiration "
    "genes (nitrate reductase narGHJI, fumarate reductase frdABCD) depends on anaerobic_respiration. A question "
    "about whether the cell excretes acetate (overflow metabolism), how acetate excretion changes with growth rate, "
    "or which fermentation products it makes without oxygen, depends on overflow_metabolism. A question about how the "
    "translation (ribosome) elongation rate changes with growth rate, between growth conditions or as growth slows, "
    "depends on elongation_growth_dependence. A question about central-carbon fluxes (how carbon is split between "
    "glycolysis, the pentose phosphate pathway and the TCA cycle, or how much flux runs through the TCA cycle) "
    "depends on central_carbon_fluxes. A question about when the cell initiates chromosome replication or divides, "
    "how long its cell cycle takes or how big it is at birth, AFTER the medium changes during the run (oxygen or "
    "glucose removed or added, a switch to another carbon source) depends on cell_cycle_after_a_shift; the same "
    "question asked in a medium that stays constant does not. A question about how strongly an operon is induced "
    "where two or more activators act on it at once (nitrate reductase narGHJI under FNR and NarL without oxygen "
    "and with nitrate), or how much one activator contributes when another is present or absent (does losing FNR "
    "abolish nitrate induction), depends on combined_activation.\n\n"
    "SEPARATE WHAT THE TURN ASKS FOR FROM WHAT IT ONLY MENTIONS. Fill `readouts` with every quantity the turn "
    "asks to have reported, one entry each, each with its own observable, granularity and dependencies. A "
    "quantity the turn names in order to state a LIMIT ('per-gene tRNA abundance is not represented, so that "
    "rival is out of scope'), to rule out a control ('the control that would equalise the feedback is not "
    "expressible here'), or to say something is unavailable, is NOT a readout: it is a constraint on the "
    "answer. Listing it would make the turn ask for the very thing it just set aside. The top-level "
    "`observable` and `granularity` stay the turn's PRIMARY readout; `regulatory_dependencies` at the top "
    "level is your reading of the whole turn and may include mechanisms it only mentions."
)


def _readouts_from(raw: Any) -> tuple[Readout, ...]:
    """The parser's `readouts` array -> Readouts. Anything malformed is dropped rather than guessed at: a
    requirement with no readouts decides on the single-question path, which is the behaviour this change was
    built to leave alone."""
    out: list[Readout] = []
    for item in (raw or ()):
        if not isinstance(item, dict):
            continue
        out.append(Readout(quantity=str(item.get("quantity", "")),
                           observable=str(item.get("observable", "other")),
                           granularity=str(item.get("granularity", "other")),
                           regulatory_dependencies=tuple(item.get("regulatory_dependencies") or ())))
    return tuple(out)


def parse(question: str, *, model: str | None = None, client: Any = None) -> Requirement:
    """Question -> Requirement via one structured model call. Falls back to an `other` requirement on any
    failure, which routes to the ignorance rule and proceeds, rather than refusing because parsing broke."""
    model = model or os.environ.get("CELLARIUM_GATE_MODEL", "claude-opus-4-8")
    try:
        if client is None:
            from . import llm
            # Through the seam rather than constructing a provider client here: the seam carries the
            # provider choice and the agent's retry policy, and `test_llm_seam` pins that no runtime
            # module reaches past it.
            client = llm.client(max_retries=4)
        from . import observability
        t0 = observability.now()
        resp = client.messages.create(
            model=model, max_tokens=1024, system=_PARSE_SYSTEM, tools=[_PARSE_TOOL],
            tool_choice={"type": "tool", "name": "state_requirement"},
            messages=[{"role": "user", "content": question}])
        observability.emit(observability.usage_record("gate_parse", model, resp,
                                                      (observability.now() - t0) * 1000))   # so a cap counts it
        block = next(b for b in resp.content if getattr(b, "type", "") == "tool_use")
        d = block.input if isinstance(block.input, dict) else json.loads(block.input)
        return Requirement(
            entity=str(d.get("entity", "")), intervention=str(d.get("intervention", "")),
            observable=str(d.get("observable", "other")), granularity=str(d.get("granularity", "other")),
            regulatory_dependencies=tuple(d.get("regulatory_dependencies") or ()),
            evidence_coverage=str(d.get("evidence_coverage", "")),
            raw_question=question, parser=model,
            readouts=_readouts_from(d.get("readouts"))).normalised()
    except Exception as e:                                       # noqa: BLE001 -- the cause belongs in the note
        return Requirement(raw_question=question, parser=f"{model} (failed: {type(e).__name__})").normalised()


# ---------------------------------------------------------------------------------------------------------
# 3. the gate -- parse, decide, and say it in one call
# ---------------------------------------------------------------------------------------------------------

def gate(question: str, *, mode: str | None = None, model: str | None = None, client: Any = None,
         parser: Callable[[str], Requirement] | None = None) -> Decision:
    """The entry point `orchestrate` calls before dispatching anything."""
    req = (parser(question) if parser is not None else parse(question, model=model, client=client))
    return decide(req, mode=mode)


def render(d: Decision) -> str:
    """The user-facing text for a decision that stops the investigation. Names the mechanism, never the
    phrasing -- a refusal that blamed the question would be the over-refusal failure in a new costume."""
    if d.verdict == "answer":
        return ""
    head = {"refuse": "This model cannot represent what the question asks.",
            "propose": "This model can represent what the question asks, but no run exists to read."}[d.verdict]
    out = [head, "", f"Requirement: {d.requirement.observable} at {d.requirement.granularity}"
                     f" under elongation model '{d.mode}'."]
    if d.reason:
        out += ["", d.reason]
    if d.verdict == "refuse" and d.route:
        out += ["", f"It is representable under the '{d.route}' elongation model."]
    elif d.verdict == "refuse" and d.blocking:
        out += ["", "No single elongation model in this checkout satisfies every requirement at once."]
    if d.verdict == "propose" and d.proposal:
        out += ["", f"What would answer it: a run with elongation_model={d.proposal['elongation_model']}."]
    for n in d.notes:
        out += ["", f"Note: {n}"]
    return "\n".join(out)
