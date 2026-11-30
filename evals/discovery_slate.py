"""The eight-candidate discovery slate, specified as data so it can be checked rather than believed.

WHY THIS IS A MODULE AND NOT A DOCUMENT. A slate written as prose decays: the mode a question needs, the
capability the registry declares for it and the columns a falsifier reads all live in code that moves, and the
Platform Map has already run ten versions ahead of the code once. Everything here that the repository can
verify is verified by `tests/test_discovery_slate.py` — that each spec's `mode` is a declared elongation model,
that its `capabilities` are registry keys, that the gate's verdict on its requirement is what the spec claims,
and that no spec is missing a falsifier. What the tests cannot check (whether the biology is interesting) is
left as prose and marked as judgement.

WHERE THESE CAME FROM. A pass over the simulator's own publication record (2026-11-30). Its successful genre is
not new biology but "the data do not cohere, and here is where": Macklin et al. 2020 reported that ribosome and
RNA-polymerase output cannot support measured doubling times; Choi & Covert 2023 that in vitro aminoacylation
kinetics are insufficient; Sun et al. 2024 that operon structure disagreed with the RNA-seq the model was
parameterised from. One clean forward prediction in seven years (Choi & Covert's ArgRS/CGG-codon feedback) is
the bar a novelty claim in this model has to clear, and saying so is part of the slate.

STRICTLY IN SILICO. Every spec is a simulation plan: designs the launch queue already accepts, listener columns
the model already writes, and a statistic over them. `lab_checkable` is a flag plus the NAME of the simulated
quantity a wet measurement would have to correspond to — nothing operational, by standing instruction.

REFERENCE DISCIPLINE. Each external reference carries its verification state. Seven of the eight were checked
against PubMed on 2026-11-30 by fetching the record and reading the abstract, and the claim attributed to each
is the abstract's own. One (`C6`) could not be found and is marked `unverified`; its spec does not rest on the
claim.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

# Cost model: the corpus audit's measured 13.0 min per generation, serial, and the parallel-6 ceiling this
# machine actually sustains. Quoted as runs x generations so a reader can re-derive it.
MIN_PER_GENERATION = 13.0
PARALLELISM = 6


@dataclass(frozen=True)
class Reference:
    """One external result a spec is measured against, with how its identifier was checked."""

    doi: str
    what_it_reports: str                  # the claim, taken from the record's own abstract
    verified: str                         # "pubmed 2026-11-30" | "unverified"
    pmid: str = ""


@dataclass(frozen=True)
class Spec:
    """One candidate, complete enough to launch and to refute."""

    id: str
    title: str
    plain: str                            # exactly what it asks and what the answer would mean, in two sentences
    seed_question: str                    # the BLIND question the Council is given: no simulated result in it
    mode: str                             # the elongation model it is asked in
    capabilities: tuple[str, ...]         # registry keys the readouts need; () when the registry declares none
    expected_gate: str                    # answer | refuse | propose, as the registry stands today
    designs: tuple[str, ...]              # launch-queue design strings
    seeds: int
    generations: int
    readouts: tuple[str, ...]             # the listener columns the falsifier reads
    falsifier: str                        # what observation refutes it, registered BEFORE any run
    establishes: str
    does_not_establish: str
    reference: Reference | None
    lab_checkable: bool
    lab_quantity: str                     # the NAME of the simulated quantity a measurement would correspond to
    existing_runs: str                    # what can be read before any new simulation
    runs_already_local: int               # of `n_runs`, how many already exist with raw on this machine
    rank: str                             # judgement: run_now | hold | later, with the reason in `why_rank`
    why_rank: str
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def n_runs(self) -> int:
        return len(self.designs) * self.seeds

    @property
    def new_runs(self) -> int:
        """What this spec COSTS, which is not what it needs. C1 needs twenty-four runs and all twenty-four are
        already on disk, so its first pass is a read; quoting `n_runs` as the cost would have been a
        four-figure overstatement of the cheapest candidate on the slate."""
        return max(0, self.n_runs - self.runs_already_local)

    @property
    def hours_at_parallel(self) -> float:
        serial_min = self.new_runs * self.generations * MIN_PER_GENERATION
        return round(serial_min / 60.0 / PARALLELISM, 1)


SLATE: tuple[Spec, ...] = (
    Spec(
        id="C1",
        title="Transcriptional attenuation as a second response layer to a charging shortfall",
        plain=("The model carries a second feedback from tRNA charging to gene expression that is not ppGpp — "
               "charged-tRNA concentration sets a transcription stop probability for seven tRNA families, "
               "about thirty genes — and it has been switched on in every run we have ever made without one "
               "result reading it. This asks how hard that layer pushes when charging falls, which is the "
               "direct downstream consequence of our only open lead and costs no simulation time to look at "
               "first."),
        seed_question=(
            "When charged tRNA for one amino acid becomes scarce, how strongly does transcriptional "
            "attenuation of that amino acid's own biosynthetic operons respond, and does the response scale "
            "with the size of the shortfall? Ask it of one elongation model at a time, reading the "
            "attenuation probability and the count of attenuated transcripts per gene, under synthetase "
            "limitation by graded knockdown rather than amino-acid starvation."),
        mode="kinetic",
        capabilities=(),
        expected_gate="answer",
        designs=("graded_gene_knockout/KO:leuS#expr:0.75", "graded_gene_knockout/KO:leuS#expr:0.50",
                 "graded_gene_knockout/KO:leuS#expr:0.25", "wildtype/basal"),
        seeds=6,
        generations=3,
        readouts=("TranscriptElongationListener/attenuation_probability",
                  "TranscriptElongationListener/counts_attenuated",
                  "trna_charged_fraction_per_isoacceptor"),
        falsifier=("Refuted if the attenuated genes' attenuation probability has a fitted slope against "
                   "knockdown level indistinguishable from zero (|t| < 2 across six seeds) while the same "
                   "runs' charged fraction falls — the layer is then inert in this model, whatever the "
                   "organism does. Also refuted as a SECOND layer if its slope is explained by the ppGpp "
                   "channel in the same runs."),
        establishes=("Whether a represented, always-on feedback that no result has read responds to a "
                     "charging shortfall in this model, and how steeply."),
        does_not_establish=("Nothing about the division of labour with ppGpp: that comparison needs "
                            "per-isoacceptor charging AND ppGpp dynamics, which no single elongation model "
                            "has. The two modes must be reported as two experiments, never pooled."),
        reference=None,
        lab_checkable=True,
        lab_quantity="attenuation probability at an amino-acid biosynthetic operon",
        existing_runs=("The columns are in S1's twenty-four kinetic runs, whose raw is on this machine. The "
                       "first pass is a read, not a simulation."),
        runs_already_local=24,
        rank="run_now",
        why_rank=("Live, unread, downstream of the only open lead, and free to start. The curators also "
                  "recorded attenuation links REMOVED 'for more stable growth with amino acid supply' in a "
                  "companion table — a calibration decision overriding a documented mechanism, which belongs "
                  "in the capability registry whatever the biology turns out to be."),
        notes=("No capability record declares attenuation, so the gate admits it under the ignorance rule "
               "with a note. A record should be written either way — absence of a declaration is not "
               "absence of a mechanism.",),
    ),
    Spec(
        id="C2",
        title="Do the model's expression–fitness curves have the measured shapes?",
        plain=("Hawkins et al. titrated most essential genes in E. coli and found the expression-to-fitness "
               "relationship varies from linear to bimodal but is similar within a pathway. This asks whether "
               "the model reproduces those SHAPES — not the values, which would be calibration — across a "
               "panel of genes it was never fitted to shape-wise."),
        seed_question=(
            "Across several essential genes, what shape does the relationship between a gene's expression "
            "level and the cell's growth rate take when expression is lowered in graded steps, and is the "
            "shape shared by genes in the same pathway? Ask it of the steady-state model by graded knockdown "
            "at four expression levels per gene, reading growth rate."),
        mode="steady_state",
        capabilities=("knockout_of_a_multi_transcription_unit_gene",),
        expected_gate="answer",
        # THE PANEL IS NAMED, and the reason is a costing error caught on 2026-11-30: the first version
        # wrote `KO:<gene>` four times and reported twelve runs, which was twelve runs PER GENE -- the real
        # figure for a six-gene panel is seventy-two. A placeholder in a design list is a cost estimate that
        # silently divides by the size of the panel.
        designs=tuple(f"graded_gene_knockout/KO:{g}#expr:{lvl}"
                      for g in ("pgi", "tpiA", "ppc", "serA", "metF", "lysA")
                      for lvl in ("0.75", "0.50", "0.25", "0.10")),
        seeds=3,
        generations=3,
        readouts=("growth_rate", "dry_mass", "division_rate"),
        falsifier=("Refuted if the fitted shape class (linear / threshold / bimodal) agrees with the "
                   "published class for fewer than half the genes in the panel, at three seeds per level, "
                   "with the panel fixed before any run. A shape is assigned by the better of a linear and a "
                   "threshold fit on each gene's four-level series, declared in advance."),
        establishes=("Whether the model's expression–fitness geometry matches a large, recent, directly "
                     "comparable measurement for genes whose curves were never fitted."),
        does_not_establish=("Not fitness: the readout is growth rate in isolation, and the reference measures "
                            "competitive fitness in a pool. And a knockdown here is not a CRISPRi knockdown — "
                            "CRISPRi silences downstream operon members, so the comparison needs the D33 "
                            "knockout-footprint accounting to be honest about what was lowered."),
        reference=Reference("10.1016/j.cels.2020.09.009",
                            "expression-fitness relationships of most essential genes in E. coli and B. "
                            "subtilis 'vary widely from linear to bimodal but are similar within pathways'",
                            "pubmed 2026-11-30", "33080209"),
        lab_checkable=True,
        lab_quantity="growth rate as a function of a single gene's expression level",
        existing_runs="None at graded levels for a gene panel; the corpus holds full knockouts, not titrations.",
        runs_already_local=0,
        rank="run_now",
        why_rank=("The only candidate with a large, recent, directly comparable external dataset and a "
                  "calibration-insensitive readout. Shapes survive a scale error; values do not."),
    ),
    Spec(
        id="C3",
        title="Is the growth drift across generations the model's or the perturbation's?",
        plain=("Every result we have rests on three- or four-generation runs, and if the model's growth drifts "
               "down over generations by itself then part of every perturbation effect we have reported is the "
               "baseline moving. This asks for the unperturbed drift, with enough generations and seeds to "
               "separate it from the perturbation."),
        seed_question=(
            "In an unperturbed cell in a constant medium, does mean growth rate change from one generation to "
            "the next over eight generations, and how much does that change vary between lineages? Ask it of "
            "the steady-state model, reading growth rate per generation."),
        mode="steady_state",
        capabilities=(),
        expected_gate="answer",
        designs=("wildtype/basal#gens:8", "gene_knockout/KO:pgi#gens:8"),
        seeds=8,
        generations=8,
        readouts=("growth_rate", "per_generation.growth", "division_rate"),
        falsifier=("Refuted as a MODEL artefact if the unperturbed per-generation growth slope is "
                   "indistinguishable from zero across eight seeds (|t| < 2). Confirmed as one if the "
                   "unperturbed slope is non-zero and of the same sign and order as the perturbed arm's — in "
                   "which case every multi-generation effect in the corpus needs the drift subtracted."),
        establishes=("The size of the baseline drift under our own run length, which is the denominator of "
                     "every multi-generation comparison we have published."),
        does_not_establish=("Not novelty. Wei & Lin have already reported an eight-generation decline with "
                            "substantial heterogeneity in this same simulator, so this is a replication that "
                            "fixes OUR baseline, not a discovery."),
        reference=Reference("10.1093/bib/bbag344",
                            "two independent eight-generation knockout cohorts in an E. coli whole-cell model "
                            "'exhibited an overall decline in mean growth with substantial heterogeneity'; "
                            "cross-medium correlations were weak",
                            "pubmed 2026-11-30", "42946396"),
        lab_checkable=False,
        lab_quantity="per-generation growth rate of a single lineage",
        existing_runs=("Partially readable now: the corpus holds per-generation growth for every run, but "
                       "almost all are three or four generations, which is too short to fit a slope."),
        runs_already_local=0,
        rank="run_now",
        why_rank=("Methods-critical rather than novel, and the cheapest insurance against a systematic error "
                  "in results we have already reported. The reference also uses Welch's t across generations, "
                  "so our statistic is comparable to theirs by construction."),
        notes=("The same paper benchmarks single-gene knockouts in this simulator against experiment with an "
               "explicit temperature correction — relevant to BV-12's reconciliation independently of C3.",),
    ),
    Spec(
        id="C4",
        title="Does the model reproduce the robust / sensitive split among synonymous codons?",
        plain=("Subramaniam et al. found that when an amino acid's supply falls, its synonymous codons split "
               "into robust and sensitive classes — up to a hundredfold apart — and that the split is driven "
               "by competition between tRNA isoacceptors for charging, not by tRNA abundance or codon usage. "
               "Our kinetic mode contains exactly those ingredients and was never fitted to that result, so "
               "it is the one candidate where the model could predict a published ranking it has not seen."),
        seed_question=(
            "When the supply of one amino acid falls, do the codons read by that amino acid's tRNAs slow down "
            "by the same amount, or do they separate into a hierarchy? If they separate, is the ordering "
            "explained by which isoacceptor reads each codon, or by how abundant each tRNA is? Ask it of the "
            "kinetic elongation model under synthetase limitation by graded knockdown."),
        mode="kinetic",
        capabilities=("codon_level_elongation", "per_isoacceptor_trna_charging"),
        expected_gate="answer",
        designs=("graded_gene_knockout/KO:leuS#expr:0.50", "graded_gene_knockout/KO:argS#expr:0.50",
                 "wildtype/basal"),
        seeds=6,
        generations=3,
        readouts=("codon_level_elongation_rate", "trna_charged_fraction_per_isoacceptor",
                  "RibosomeData/n_ribosomes_on_partial_mRNA"),
        falsifier=("Refuted if the synonymous codons of the limited amino acid show no reproducible ordering "
                   "— the rank correlation between seeds below 0.5 — or if the ordering is better explained "
                   "by tRNA abundance than by isoacceptor identity, which is the opposite of the published "
                   "mechanism and would be a disagreement worth reporting in its own right."),
        establishes=("Whether a mechanism the model implements, and was not tuned to, reproduces a measured "
                     "hierarchy — the only genuinely predictive test on this slate."),
        does_not_establish=("Nothing while the kinetic wild type is unstable: that mode's reference has a "
                            "different amino-acid family nearly uncharged from seed to seed, so a hierarchy "
                            "measured against it is not interpretable. Choi & Covert also own part of this "
                            "ground, and the overlap has to be stated."),
        reference=Reference("10.1073/pnas.1211077110",
                            "reduced cognate amino acid supply 'splits codon families into a hierarchy of "
                            "robust and sensitive synonymous codons', up to 100-fold apart, and the hierarchy "
                            "is 'not determined by usual rules associated with tRNA abundance and codon "
                            "usage' but by 'competition among tRNA isoacceptors for aminoacylation'",
                            "pubmed 2026-11-30", "23277573"),
        lab_checkable=True,
        lab_quantity="per-codon translation elongation rate under amino-acid limitation",
        existing_runs="Codon-level columns exist in the kinetic runs on disk; the ordering has never been read.",
        runs_already_local=0,
        rank="hold",
        why_rank=("The best candidate on the slate ONCE the kinetic amino-acid supply defect is fixed, and "
                  "uninterpretable until then. Held, not dropped."),
    ),
    Spec(
        id="C5",
        title="Does proportional synthesis of complex members survive a perturbation?",
        plain=("Li et al. showed that members of a protein complex are synthesised in proportion to their "
               "stoichiometry, and this model is parameterised from those very measurements — so agreement in "
               "an unperturbed cell is consistency, not prediction. This asks whether the proportionality "
               "HOLDS when the cell is pushed, which is the part that is out of sample."),
        seed_question=(
            "Are the members of a protein complex still synthesised in proportion to their stoichiometry when "
            "the cell is perturbed, or does the ratio drift? Ask it of the steady-state model, comparing an "
            "unperturbed cell with one under a nutrient downshift and one with a gene knocked out, reading "
            "per-protein synthesis and counts for the members of named complexes."),
        mode="steady_state",
        capabilities=("nutrient_shift_timelines",),
        expected_gate="answer",
        designs=("wildtype/basal", "timeline/0 minimal_plus_amino_acids, 1200 minimal",
                 "gene_knockout/KO:pgi"),
        seeds=4,
        generations=3,
        readouts=("species_panel", "MonomerCounts", "RibosomeData/actual_prob_translation_per_transcript"),
        falsifier=("Refuted if the member-to-member synthesis ratios of the chosen complexes stay within the "
                   "unperturbed seed-to-seed spread in every perturbed arm — proportionality then survives, "
                   "and the model says the constraint is robust. Confirmed as a drift only if a ratio moves "
                   "beyond that spread in at least two of four seeds in the same direction."),
        establishes="Whether a fitted constraint is maintained outside the regime it was fitted in.",
        does_not_establish=("Nothing from the unperturbed arm, which is a consistency check against the "
                            "model's own input. Only the perturbed arms are out of sample, and the complexes "
                            "must be fixed in advance to keep it that way."),
        reference=Reference("10.1016/j.cell.2014.02.033",
                            "'Members of multiprotein complexes are made in precise proportion to their "
                            "stoichiometry, whereas components of functional modules are produced "
                            "differentially according to their hierarchical role'",
                            "pubmed 2026-11-30", "24766808"),
        lab_checkable=True,
        lab_quantity="per-protein synthesis rate for the members of one complex",
        existing_runs=("Readable now for the unperturbed and downshift arms from the species panel, which is "
                       "the cheap way to find out whether the effect is large enough to be worth seeds."),
        runs_already_local=4,
        rank="later",
        why_rank=("Honest but narrow: the headline case is circular by construction, and only the perturbed "
                  "arms carry weight."),
    ),
    Spec(
        id="C6",
        title="Heterologous-expression burden, and whether lowering ppGpp relieves it",
        plain=("Expressing a protein the cell does not need costs growth, and there is a published report "
                "that draining ppGpp recovers much of that cost. This asks whether the model shows the same "
                "relief, which would exercise a declared capability our corpus has no runs for."),
        seed_question=(
            "When a cell is made to produce a large amount of a protein it does not need, how much growth "
            "does it lose, and does holding the alarmone ppGpp below its normal level give any of that growth "
            "back? Ask it of the steady-state model, where ppGpp is dynamic and can also be clamped, reading "
            "growth rate and ppGpp concentration."),
        mode="steady_state",
        capabilities=("ppgpp_stringent_response",),
        expected_gate="answer",
        designs=("ppgpp_conc/basal|ppGpp:0.6x", "ppgpp_conc/basal|ppGpp:1.0x", "wildtype/basal"),
        seeds=4,
        generations=3,
        readouts=("growth_rate", "ppgpp_conc", "ribosome_conc", "protein_mass"),
        falsifier=("Refuted if the growth cost of the burden is the same with ppGpp clamped low as with it "
                   "free, within the seed spread. The clamp arm must also be validated as holding: a clamp "
                   "that did not hold is a defective run, not a null result."),
        establishes=("Whether this model routes an expression burden through the alarmone at all, which is a "
                     "mechanism question independent of the published magnitude."),
        does_not_establish=("Not the published comparison. The model has no translational fidelity cost and "
                            "no construct to express, so the burden has to be imposed by a proxy, and a "
                            "disagreement would most likely be the known representation gap again rather "
                            "than biology. Four of our seeds have already gone through ppGpp and two "
                            "refutations traced back to the same machinery."),
        reference=Reference("10.1038/s41467-022-34647-1",
                            "reported to recover a large growth defect from heterologous expression by "
                            "draining ppGpp — NOT CONFIRMED: this identifier returned no record on PubMed on "
                            "2026-11-30, and the spec does not rest on the claim",
                            "unverified"),
        lab_checkable=True,
        lab_quantity="growth rate under a clamped alarmone concentration",
        existing_runs="Four ppGpp-clamp runs exist at 0.6x and 1.6x; none with an expression burden.",
        runs_already_local=4,
        rank="later",
        why_rank=("The slate is already over-concentrated on ppGpp — three of four discovery seeds went "
                  "through it, and both refutations traced to the same absent mechanism. Another ppGpp "
                  "question most likely returns the same answer in new clothes. The reference is also "
                  "unverified."),
    ),
    Spec(
        id="C7",
        title="Does single-cell noise have the measured structure?",
        plain=("Taniguchi et al. found that protein counts across single E. coli cells follow a gamma "
               "distribution and that, for any one gene, a cell's protein and mRNA counts are uncorrelated. "
               "This asks whether the model's seed-to-seed variation has the same two properties, which is a "
               "structural test that does not depend on getting any single number right."),
        seed_question=(
            "Across many genetically identical cells in the same medium, what shape does the distribution of "
            "a protein's copy number take, and is a cell's protein count for a gene related to its transcript "
            "count for the same gene? Ask it of the steady-state model, reading per-protein and per-transcript "
            "counts per seed."),
        mode="steady_state",
        capabilities=(),
        expected_gate="answer",
        designs=("wildtype/basal",),
        seeds=30,
        generations=3,
        readouts=("MonomerCounts", "RNACounts", "species_panel"),
        falsifier=("Refuted if a gamma fit to the across-seed protein-count distribution is rejected for most "
                   "of the panel, or if the per-gene protein/transcript correlation is strong (|r| > 0.5) "
                   "where the measurement says there is none. Both are shape claims, so neither needs the "
                   "model's absolute abundances to be right."),
        establishes="Whether the model's cell-to-cell variation is the right KIND of variation.",
        does_not_establish=("Not an independent test: this dataset is already in the model's validation set, "
                            "so part of the agreement is fitted. And thirty seeds of one design is the most "
                            "expensive row on this slate for the least novel claim."),
        reference=Reference("10.1126/science.1188308",
                            "'almost all protein number distributions can be described by the gamma "
                            "distribution', and 'a single cell's protein and mRNA copy numbers for any given "
                            "gene are uncorrelated'",
                            "pubmed 2026-11-30", "20671182"),
        lab_checkable=True,
        lab_quantity="per-cell protein copy number distribution for one gene",
        existing_runs=("Twenty-two wildtype/basal seeds have local raw, which is already enough for a first "
                       "look at the correlation half before committing to thirty."),
        runs_already_local=22,
        rank="later",
        why_rank=("Partly fitted, and the seed count is large. Worth a free first pass on the existing "
                  "twenty-two seeds; not worth a campaign ahead of C1 to C3."),
        notes=("Ahn-Horst et al. reported regular single-cell fluctuations in amino-acid concentrations in "
               "this model that the population averages hide, and left them unexplained — a ready-made lead "
               "if this candidate is ever promoted.",),
    ),
    Spec(
        id="C8",
        title="Does free RNA polymerase track growth rate as the partitioning model infers?",
        plain=("Klumpp & Hwa built a partitioning model that infers how much RNA polymerase is free at each "
               "growth rate, and used it to separate real promoter regulation from changes in polymerase "
               "availability. This asks whether this model's own polymerase accounting agrees, across the "
               "growth rates our corpus already spans."),
        seed_question=(
            "How does the amount of RNA polymerase that is not engaged in transcription change as growth rate "
            "changes between media, and does the share engaged on ribosomal RNA move with it? Ask it of the "
            "steady-state model across media that differ in growth rate, reading polymerase engagement and "
            "ribosomal RNA synthesis."),
        mode="steady_state",
        capabilities=(),
        expected_gate="answer",
        designs=("wildtype/basal", "condition/acetate", "condition/succinate",
                 "timeline/0 minimal, 1200 minimal_plus_amino_acids"),
        seeds=3,
        generations=3,
        readouts=("RnapData/active_rnap_counts", "RnapData/rna_init_event",
                  "RNACounts/rRNA_counts", "growth_rate"),
        falsifier=("Refuted if the free-polymerase fraction inferred from the model's own counts does not "
                   "change monotonically with growth rate across the media, or if its direction is opposite "
                   "to the partitioning model's — the latter being the more interesting outcome, since it "
                   "would say the model's transcription budget is allocated on a different principle."),
        establishes="How this model allocates its transcription budget as growth rate changes.",
        does_not_establish=("Not new ground. Macklin et al. already reported this model's polymerase output "
                            "as insufficient to support measured doubling times, so a disagreement here is "
                            "quantifying a known problem rather than finding one."),
        reference=Reference("10.1073/pnas.0804953105",
                            "a partitioning model of cellular RNA polymerase that deduces the free RNAP "
                            "concentration at different growth rates and lets growth-rate-dependent promoter "
                            "regulation be separated from changes in free RNAP",
                            "pubmed 2026-11-30", "19073937"),
        lab_checkable=True,
        lab_quantity="fraction of RNA polymerase not engaged in transcription",
        existing_runs=("Almost all of it: the corpus holds reportable steady-state runs in every medium "
                       "named here, so this is a read before it is a campaign."),
        runs_already_local=9,
        rank="later",
        why_rank=("Known-problem territory, but the cheapest candidate on the slate — the runs exist. Worth "
                  "doing as a read whenever there is a gap, not as a campaign."),
    ),
)

BY_ID = {s.id: s for s in SLATE}

# The judgement, kept separate from the data so it can be disagreed with. Unchanged from the 2026-11-30 pass
# except that C1's first pass is now known to be free.
RECOMMENDATION = {
    "run_now": ("C1", "C2", "C3"),
    "hold": ("C4",),
    "later": ("C5", "C6", "C7", "C8"),
    "why": ("The slate was over-concentrated on ppGpp: three of four discovery seeds went through it and both "
            "refutations traced back to the same absent mechanism, so another ppGpp question most likely "
            "returns the same answer in new clothes. C1 is live, unread, downstream of the only open lead and "
            "free to start; C2 has the only large, recent, directly comparable external dataset with a "
            "calibration-insensitive readout; C3 moves the baseline under everything already reported. C4 "
            "becomes the best candidate here the moment the kinetic amino-acid supply defect is fixed."),
    "bar": ("One clean forward prediction in this simulator's seven-year publication record (Choi & Covert's "
            "ArgRS/CGG-codon feedback). A novelty claim has to clear that, and the genre that works is a "
            "model-versus-organism disagreement with the representation gap named."),
}


def summary() -> list[dict]:
    """One flat row per spec: what a reader needs to choose between them."""
    return [{"id": s.id, "title": s.title, "mode": s.mode, "rank": s.rank,
             "runs": s.n_runs, "new_runs": s.new_runs, "generations": s.generations,
             "hours_at_parallel_6": s.hours_at_parallel,
             "capabilities": list(s.capabilities), "expected_gate": s.expected_gate,
             "reference": s.reference.doi if s.reference else None,
             "reference_verified": s.reference.verified if s.reference else None,
             "lab_checkable": s.lab_checkable}
            for s in SLATE]


def requirement(s: Spec):
    """The spec's gate requirement, so `expected_gate` is checkable rather than asserted."""
    from cellarium import gate
    readouts = tuple(gate.Readout(quantity=q, observable=o, granularity=g)
                     for q, o, g in _READOUT_CLASSES[s.id])
    return gate.Requirement(entity=s.title, intervention=s.designs[0], readouts=readouts,
                            raw_question=s.seed_question, parser="slate")


# The (quantity, observable, granularity) triples each spec's readouts fall into, in the gate's controlled
# vocabulary. Written out rather than inferred from the column names: the mapping is the claim being checked.
_READOUT_CLASSES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "C1": (("attenuation probability per attenuated gene", "other", "per_gene"),
           ("charged fraction per isoacceptor", "trna_charging", "per_isoacceptor")),
    "C2": (("growth rate at each expression level", "gene_knockout", "per_gene"),),
    "C3": (("growth rate per generation", "other", "aggregate"),),
    "C4": (("elongation rate per codon", "elongation", "per_codon"),
           ("charged fraction per isoacceptor", "trna_charging", "per_isoacceptor")),
    "C5": (("per-protein synthesis for complex members", "other", "per_gene"),
           ("growth rate after the shift", "media_response", "aggregate")),
    "C6": (("growth rate under a ppGpp clamp", "ppgpp", "aggregate"),),
    "C7": (("protein copy number distribution", "other", "per_gene"),),
    "C8": (("polymerase engagement against growth rate", "other", "aggregate"),),
}
