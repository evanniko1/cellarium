"""H-17b — ONE read boundary. `rows(purpose) -> (rows, ctx)`, where the purpose decides the filters.

THE DRIFT THIS ENDS HAS ALREADY HAPPENED, MEASURED. Three readers grew their own filtering: `survey_corpus`
filtered on `reportable`, `differential` did not, and `rigor.disconfirm` neither filtered nor used
`design_key` — it keyed on `perturbation/condition`, which is NULL for timelines and 'basal' for propose-path
knockouts. Consequence: **`disconfirm`, the tool whose job is to CHALLENGE a claim, reported an interval 5.5x
NARROWER than `survey_corpus` for the same cell**, over crashed runs, under a key that can collide. A
disconfirmation tool more confident than the thing it checks is worse than no tool. `survey.analysis_rows`
fixed that for the comparison tools; this fixes the shape of the problem, which is that there is no one place
to ask for rows.

**PURPOSE IS MANDATORY AND IT IS NOT COSMETIC.** The four purposes return genuinely DIFFERENT row sets, and
using the wrong one silently answers a different question:

  * `analysis`  — deduped, reportable, live, narrowed to one comparability arm. The set you may quote a mean
                  from. It EXCLUDES crashed runs, so counting lethality here reports zero deaths.
  * `coverage`  — everything that exists, tombstones included. Counts what is there; never compares.
  * `audit`     — UN-deduped, because supersession needs the duplicate rows visible. Deduping here hides the
                  correction history the audit exists to read.
  * `lethality` — non-reportable INCLUDED, because collapse IS the phenotype. `WHERE reportable` deletes the
                  thing being measured.
  * `inventory` — the DENOMINATOR: every live design, regardless of whether a mean could be quoted from it.
                  What "have I covered the corpus?" is measured against.

A PURPOSE IS A CONTRACT, NOT ONLY A FILTER — and `inventory` is the case that forces the distinction.
It returns the SAME ROWS as `lethality`: deduped, live, reportability-agnostic. Two purposes over one row set
looks like the decoration this module exists to avoid, so the reason it is not: what differs is what the set
LICENSES. `lethality` may be asked whether a design collapses and may not be asked for a channel mean;
`inventory` may be COUNTED and may not be read at all — its rows exist to size a denominator. A caller that
takes `inventory` and starts reading channels has made a category error the row set cannot detect, and the
only place that can say so is the contract. `test_no_two_purposes_share_a_filter_set_AND_a_contract` pins
that they never collapse into genuine duplicates.

`ctx` names every filter applied, every count it changed, the invariants it enforces (`data/INVARIANTS.json`),
and — the field that matters most — **what this row set must NOT be used for**. A caller who reaches for the
wrong purpose gets an answer that looks right, which is why the boundary says so rather than assuming.

BUILT ON THE EXISTING PRIMITIVES, DELIBERATELY. Each purpose composes the function that already implements it
(`survey.analysis_rows`, `store.list_results`, `audit._rows`, `survey.lethality`'s row source) rather than
re-querying the parquet. A rewrite would make this a FIFTH read path with its own subtly different filters —
which is the defect, not the fix. The drift came from callers applying their own rules, not from the
primitives, so the boundary's job is to be the one place that chooses.
"""

from __future__ import annotations

PURPOSES: dict[str, dict] = {
    "analysis": {
        "summary": "deduped, reportable, live, one comparability arm — the set a mean may be quoted from",
        "filters": ("dedup", "reportable", "tombstones", "arm"),
        "invariants": ("INV-3", "INV-2", "INV-11"),
        "not_for": ("counting lethality or collapse — crashed runs are removed, so deaths read as zero; "
                    "auditing corrections — supersession is invisible once deduped"),
    },
    "coverage": {
        "summary": "everything indexed, tombstones included — counts what exists, never compares",
        "filters": ("dedup",),
        "invariants": ("INV-3", "INV-12"),
        "not_for": ("quoting a mean or running a test — this set mixes arms, crashed runs and tombstoned "
                    "runs, so any statistic over it describes no instrument"),
    },
    "audit": {
        "summary": "UN-deduped — supersession needs the duplicate rows visible",
        "filters": (),
        "invariants": ("INV-11",),
        "not_for": ("any count of runs or seeds — duplicates are present BY DESIGN here, and counting them "
                    "is how `wildtype/basal` was once reported at 34 seeds instead of 26"),
    },
    "lethality": {
        "summary": "non-reportable INCLUDED — collapse is the phenotype, not a data defect",
        "filters": ("dedup", "tombstones"),
        "invariants": ("INV-3",),
        "not_for": ("quoting a channel mean — a collapsed run's channels are garbage; this set is for asking "
                    "WHETHER a design collapses, not what its numbers were"),
    },
    "inventory": {
        "summary": ("every live design, reportability-agnostic — the DENOMINATOR of 'what fraction of the "
                    "corpus have I examined?'"),
        "filters": ("dedup", "tombstones"),
        "invariants": ("INV-12", "INV-6"),
        "not_for": ("reading ANY value off these rows. They are here to be COUNTED. The set deliberately "
                    "mixes arms, crashed runs and depths, because a denominator must include the designs you "
                    "did not examine — which is exactly what makes every number in it uninterpretable"),
    },
}


# ------------------------------------------------------------------------------------------------------------
# The read-site REGISTRY — intent, which no scanner can derive.
# ------------------------------------------------------------------------------------------------------------
# `read_sites()` answers WHERE the corpus is read. It cannot answer WHY, and the why is what decides whether a
# site should move onto this boundary. That judgement is declared here.
#
# WHY A REGISTRY IS NOT ENOUGH ON ITS OWN, stated because it is the objection this design has to answer. A
# registry is a DECLARATION, and this codebase's standing rule is that a declaration nobody verifies is a
# comment — `capability.probe()` greps the checkout, `INVARIANTS.json`'s probe codes are grepped out of
# `integrity_check`, `test_registry.unclassified_tools()` trips CI on a new tool. A registry of read sites
# fails the same way and worse: an unregistered new call site makes it UNDER-count, silently, while reading as
# complete. The text-search counter it replaces at least over-counted, which is loud.
#
# So the registry is paired with `registry_reconciliation()`, checked BOTH ways: every DETECTED site must be
# registered (catches new code), and every REGISTERED site must still exist (catches stale entries). The
# detector stays the authority on completeness; the registry is the authority on intent.
#
# WHAT THIS STILL CANNOT CATCH, so nobody reads it as more than it is:
#   * a MISCLASSIFIED site — registering a purpose-shaped read as a `lookup` silences the test and no
#     mechanical check can tell; only review can. There is a test that asserts this limit rather than hiding it.
#   * a call reached dynamically (`getattr(store, name)()`) — invisible to the syntax tree.
#   * a NEW read path that avoids these functions entirely, e.g. a fresh `read_parquet` in a new module. The
#     detector counts those; nothing yet FORBIDS one. Only a lint rule (banned call + allowlist) closes that,
#     which is a separate change with a CI dependency.
KINDS = ("lookup", "purpose_shaped", "primitive", "blocked", "migrated")

READ_SITE_REGISTRY: dict[str, dict] = {
    # --- LOOKUPS: "which row is this?", not "which rows may I use?". A purpose filter in front of a lookup
    # would HIDE the row being looked up — `data_availability` for a crashed run's id must still find it.
    "src/cellarium/conformance.py::raw_backed_designs": {
        "kind": "lookup", "why": ("asks which designs have raw simOut ON THIS MACHINE, so a conformance sweep "
                                  "probes a design whose data is present rather than one already pruned to "
                                  "HuggingFace. It must see every row, crashed and non-reportable included: a "
                                  "purpose filter would shrink the candidate set and could leave the absence "
                                  "sweeps with nothing to take away, which is the exact silent pass this "
                                  "function was added to prevent.")},
    "src/cellarium/differential.py::_design_run_roots": {
        "kind": "lookup", "why": "resolves a design to its run directories; must see every row, crashed included"},
    "src/cellarium/differential.py::_qc_excluded": {
        "kind": "lookup", "why": ("asks whether a design absent from the comparable set is absent from the CORPUS "
                                  "or merely has no reportable run, so a refusal can name the quality-control "
                                  "verdict instead of claiming the design does not exist. It must see the "
                                  "non-reportable rows by construction — a purpose filter would hide exactly "
                                  "the rows it exists to find — and it returns verdict strings, never a channel "
                                  "value")},
    "src/cellarium/hf.py::_design_seeds": {
        "kind": "lookup", "why": "resolves a design label or a result_id to its rows"},
    "src/cellarium/hf.py::data_availability": {
        "kind": "lookup", "why": "finds one row by id to report what is downloadable; filtering could hide it"},
    "src/cellarium/raw.py::seed_runs": {
        "kind": "lookup", "why": "resolves a design to its seeds on disk"},
    "src/cellarium/trna.py::_resolve": {
        "kind": "lookup", "why": ("resolves a result id to its row's design key and STORED elongation model (D31); "
                                  "a filtered set could hide the id, and the model it reads is what the charging "
                                  "table must be labelled with")},
    "src/cellarium/survey.py::arm_miss": {
        "kind": "lookup", "why": ("asks whether a design absent from the CURRENT arm exists in another one, so a "
                                  "caller can report an arm mismatch instead of absence. Reads both the narrowed "
                                  "and the widened set by construction; returns no channel value")},
    "src/cellarium/survey.py::arm_for": {
        "kind": "lookup", "why": ("asks which comparability arm holds every design a comparison names, so the "
                                  "comparison reads that arm. Reads the widened set to locate designs; returns "
                                  "an arm key, never a channel value")},
    "src/cellarium/tools.py::_resolve_result": {
        "kind": "lookup", "why": "resolves a user-supplied id or label to a row"},
    "src/cellarium/tools.py::_run_label": {
        "kind": "lookup", "why": ("resolves a run id to its label for display; a filtered set would render a "
                                  "real run as unknown rather than as filtered out")},
    "src/cellarium/tools.py::run_experiment": {
        "kind": "lookup", "why": "checks whether a proposed design already has runs before launching"},
    "src/cellarium/tools.py::segment_means": {
        "kind": "lookup", "why": "resolves a design_or_id argument; a shift run may legitimately be non-reportable"},
    "src/cellarium/tools.py::read_series": {
        "kind": "lookup", "why": "label search for a user-supplied key"},

    # --- THE BLIND SPOT the widened scan found. The detector scanned only `src/cellarium/`, so it reported a
    # COMPLETE read surface while never looking at the web app or the scripts.
    "apps/server.py::results_list": {
        "kind": "lookup",
        "why": ("the Corpus Browser's row source: it hands the UI every deduped live row to DISPLAY, and a "
                "browser that hid crashed runs would misrepresent the corpus as healthier than it is. Closest "
                "purpose is `inventory` (count, do not read), but the UI does read the fields — it just does "
                "not compute over them. Left as a display lookup rather than forcing a contract that does not "
                "fit, and recorded so the next person sees the judgement rather than an omission")},
    "scripts/conditional_essentiality_screen.py::_analysis_arm": {
        "kind": "lookup",
        "why": ("asks ONE question of the read boundary — which (kb_sha256, operons, elongation_model) did "
                "`analysis_rows` actually select — so that a gene absent from the analysis set can be "
                "reported as 'in a different arm' rather than as 'missing'. It reads no channel and "
                "computes over no row; it inspects the ARM of the rows the boundary already returned. It "
                "exists because the previous version of that explanation was guessed from a projection "
                "that does not carry kb_sha256 at all, and was wrong")},
    "scripts/conditional_essentiality_screen.py::corpus_state": {
        "kind": "lookup",
        "why": ("SCI-3 Stage 1 asks ONE question per gene — does a whole-cell verdict already exist, and in "
                "what state — so that an FBA screen can say which cells are free to check and which would "
                "cost days of compute. It is a presence check across three mutually exclusive views "
                "(`analysis` for reportable rows, the lethality view for designs that collapse, and the raw "
                "row list for rows that exist but carry no arm key), and that spread is the point rather "
                "than an accident: a single purpose would answer 'absent' for two of the three, which is "
                "exactly the silent absence this screen exists to avoid. It computes over no row and quotes "
                "no mean — the numbers it reports come from the lethality view's own summary")},
    "scripts/tool_conformance.py::main": {
        "kind": "lookup",
        "why": ("picks one design and one reference to call every tool with, so the conformance sweeps have a "
                "plausible argument for each. It reads no channel and reports no number about the biology; the "
                "rows only supply names. A filtered set is the right one here precisely because the sweep "
                "should exercise the tools on the designs an analysis would actually reach")},
    "evals/bv_r1_two_component.py::_roots": {
        "kind": "lookup",
        "why": ("picks the QC-clean runs of one design whose raw output is on this machine, to read a protein "
                "through the reader before and after the BV-R1 correction. It filters on qc itself and reads no "
                "channel from the rows; the numbers come from the reader")},
    "evals/bv6_overflow.py::_runs": {
        "kind": "purpose_shaped",
        "why": ("the biological tests BV-6, 7, 9, 10 and 11 select the QC-clean steady-state runs of the corpus fit "
                "for named designs, with raw output on this machine, through survey.analysis_rows (the analysis "
                "boundary, so its QC, dedup and reportable rules apply), and take each run's growth_rate from the "
                "row as the x-axis; the quantities tested come from the reader. Not a lookup: it reads a channel")},
    "scripts/ab_score.py::main": {
        "kind": "lookup",
        "why": ("asks whether a gene has any runs at all before scoring a question, via the tool form; a "
                "presence check, not a measurement, and filtering would turn 'crashed' into 'absent'")},

    # --- DECIDED, NOT MIGRATED.
    "src/cellarium/segments.py::repair": {
        "kind": "lookup",
        "why": ("a maintenance WRITE path over live timeline rows. Its filter set matches `lethality` and "
                "`inventory`, but both contracts are wrong for it — `inventory` says the rows may not be read "
                "and repair reads them. A third contract over one filter set is the signal that filter and "
                "contract may want to be two dimensions; adding a sixth purpose for one internal function is "
                "how a boundary becomes a taxonomy nobody reads. Revisit if a second repair-like caller appears")},
}


DIRECT_KINDS = ("primitive", "maintenance", "bespoke_projection", "aggregate")

# A DIRECT `read_parquet` bypasses every rule in data/INVARIANTS.json, so each one is declared here with what
# it is. Most are the implementation layer the boundary composes -- routing those through it would be circular
# -- but classifying them is what makes that claim checkable rather than assumed, and doing it surfaced two
# sites that are neither primitive nor maintenance.
DIRECT_READ_REGISTRY: dict[str, dict] = {
    # --- PRIMITIVES: the row sources `hygiene.rows()` composes. They cannot route through the boundary; they
    # ARE it.
    "src/cellarium/store.py::<module>": {"kind": "primitive", "why": "the FROM clause behind store.list_results, which the coverage / inventory / lethality purposes compose"},
    "src/cellarium/survey.py::_deduped_rows": {"kind": "primitive", "why": "the row source behind analysis_rows, which the `analysis` purpose composes"},
    "src/cellarium/survey.py::_leth_rows": {"kind": "primitive", "why": "the per-generation QC projection the lethality view needs; a column set no other reader uses"},
    "src/cellarium/audit.py::_rows": {"kind": "primitive", "why": "the UN-deduped row source the `audit` purpose composes; supersession needs the duplicate rows visible"},
    "src/cellarium/corpus_schema.py::_rows": {"kind": "primitive", "why": "reads the three ARM_KEYS columns store.list_results does not project, for arm accounting"},

    "scripts/reconcile_corpus_counts.py::index_counts": {
        "kind": "aggregate",
        "why": ("NMI-4b counts what the index HOLDS, which is a different question from what may be compared, "
                "so it must see every row INCLUDING crashed and superseded ones. The headline finding is that "
                "369 rows carry 333 DISTINCT run ids and the 36 duplicates are repeated crashes; a deduped or "
                "reportable-only view returns the number the committed documents already had wrong. It quotes "
                "no channel mean, compares nothing, and emits only counts")},

    # --- MAINTENANCE: the write and repair layer. It operates ON the manifest, so it must see it unfiltered.
    "src/cellarium/manifest.py::compact": {"kind": "maintenance", "why": "rewrites shards; must read every row including the ones a purpose would filter out"},
    "src/cellarium/manifest.py::prune": {"kind": "maintenance", "why": "removes shards; operates on the files themselves, not on a row view"},
    "src/cellarium/manifest.py::drop_run": {"kind": "maintenance", "why": "writes a tombstone; needs the row it is about to withdraw, which no live purpose returns"},
    "src/cellarium/manifest.py::quarantine_tombstones": {"kind": "maintenance", "why": "moves tombstoned rows to the dropped shard; reads exactly what the purposes hide"},
    "src/cellarium/manifest.py::dropped_rows": {"kind": "maintenance", "why": "reads the quarantined shard directly, which no purpose reaches by design"},
    "src/cellarium/manifest.py::manifest_columns": {"kind": "maintenance", "why": "schema introspection over the raw parquet; a row view cannot answer which columns exist"},
    "src/cellarium/manifest.py::shard_outcome": {"kind": "maintenance", "why": "counts rows in ONE named shard to tell a total campaign failure from a success; a purpose view spans every shard and filters, which is exactly what this must not do"},
    "src/cellarium/manifest.py::integrity_check": {"kind": "maintenance", "why": "two targeted probe queries (D10 provenance, D11 partition columns) over columns the row projection omits"},
    "src/cellarium/manifest.py::backfill_condition": {"kind": "maintenance", "why": "reads every row to rewrite one column; a filtered view would silently skip rows"},
    "src/cellarium/manifest.py::backfill_elongation_model": {"kind": "maintenance", "why": "a backfill must see rows a purpose would filter out, or it skips them silently"},
    "src/cellarium/manifest.py::backfill_graded_dose": {"kind": "maintenance", "why": "a backfill must see rows a purpose would filter out, or it skips them silently"},
    "src/cellarium/manifest.py::backfill_kb_provenance": {"kind": "maintenance", "why": "a backfill must see rows a purpose would filter out, or it skips them silently"},
    "src/cellarium/manifest.py::backfill_parca_ts": {"kind": "maintenance", "why": "a backfill must see rows a purpose would filter out, or it skips them silently"},
    "src/cellarium/manifest.py::backfill_timeline_identity": {"kind": "maintenance", "why": "a backfill must see rows a purpose would filter out, or it skips them silently"},

    # --- AGGREGATES: the count happens in SQL. Materialising every row in Python to count it would be worse.
    "scripts/bv_batch.py::_wire": {
        "kind": "bespoke_projection",
        "why": ("the biological-test batch driver's existence check (the user's rule: never re-run a run that "
                "exists): simout_path, generations and qc over EVERY row, crashed ones included, because a crashed "
                "run on disk is not 'absent'. No purpose projects simout_path for all rows, and it computes nothing. Candidate "
                "for a columns= argument on rows()")},
    "scripts/well4cell_condition_labels.py::main": {
        "kind": "bespoke_projection",
        "why": ("J-2b's dataset release candidate lists the DISTINCT conditions of the well4cell index (the published "
                "dataset's own parquet, not the Cellarium manifest) to label each one. It reads one column of a "
                "different store, so no manifest purpose covers it; a columns= reader over the dataset's index would let it stop "
                "being one")},
    "evals/crit_threshold.py::_well4cell": {
        "kind": "aggregate",
        "why": ("CRIT's evidence (D17): median division time and the share of early divisions by birth medium, fitted "
                "condition and kind of shift, as a GROUP BY over the well4cell rc2 index. That is the published "
                "dataset's own parquet, not the Cellarium manifest, so no manifest purpose covers it. It counts and "
                "takes medians in SQL and reads no Cellarium run")},
    "scripts/parca_fits.py::_manifest_rows": {
        "kind": "bespoke_projection",
        "why": ("the ParCa fits registry counts the runs made on each knowledge base: kb_sha256 and "
                "elongation_model over EVERY row, crashed ones included, because a crashed run still used the fit. "
                "A count by key; it reads no channel. Candidate for a columns= argument on rows()")},
    "evals/bv12_feba.py::_scored_rows": {
        "kind": "bespoke_projection",
        "why": ("BV-12's pre-registered score reads each knockout run's growth at generation 2 from its per-generation "
                "record, over every corpus-fit row that is not an integrity failure: the analysis boundary drops "
                "translation-collapsed knockouts (lysA, serA, proC) as non-reportable, and their collapse IS the fitness "
                "phenotype. Candidate for a columns= argument on rows() with a qc set")},
    "evals/bv12_feba.py::existing_runs": {
        "kind": "bespoke_projection",
        "why": ("BV-12's pre-registration records which (gene, carbon source) arms already have runs, so none is "
                "re-run: design, timeline, seed, generations and arm over every row. A presence check; it reads no "
                "channel. Candidate for a columns= argument on rows()")},
    "src/cellarium/manifest.py::count_runs": {"kind": "aggregate", "why": "COUNT(*) in SQL; pulling every row into Python to count them would be strictly worse"},
    "src/cellarium/manifest.py::corpus_elongation_modes": {"kind": "aggregate", "why": "GROUP BY over the elongation column; an aggregate, not a row read"},
    "src/cellarium/operons.py::_measure_corpus": {"kind": "aggregate", "why": "GROUP BY operons in SQL; materialising every row to count them would be worse"},

    # --- BESPOKE PROJECTIONS: the finding this registry surfaced. NOT primitives and NOT maintenance -- they
    # are ordinary readers that go direct because the boundary's row sets do not carry the columns they need.
    # Each re-implements DEDUP_QUALIFY and `_mark_dropped` BY HAND, which is precisely the duplicated
    # filtering that produced the measured 5.5x `disconfirm` drift. Closing it means either widening the
    # boundary's projection or giving `rows()` a `columns=` argument -- both real changes, so they are
    # recorded here rather than done quietly at the end of an unrelated batch.
    "src/cellarium/miase.py::_rows": {"kind": "bespoke_projection", "why": "needs `media_segments`, which no purpose projects, so it re-implements dedup and tombstone marking by hand. Candidate for a columns= argument on rows()"},
    "src/cellarium/similarity.py::_sim_rows": {"kind": "bespoke_projection", "why": "needs `growth_rate` and `species_panel`; same story, dedup and tombstone marking re-implemented by hand. Candidate for a columns= argument on rows()"},

    # --- AGGREGATE: reads the corpus AS A WHOLE, deliberately unfiltered, to describe it rather than to draw
    # a conclusion from it. A purpose would defeat the point: this one has to see the rows every purpose
    # excludes, because deciding what to re-run means counting the crashed knockouts and the tombstoned rows
    # too. It draws no scientific claim from any row, which is what separates it from a bespoke projection.
    "scripts/corpus_audit.py::_rows": {"kind": "aggregate", "why": "CORPUS-REBUILD-1 step 1. Must see every row unfiltered — the campaign scope depends on crashed and non-reportable rows as much as on analysis rows — and makes no claim about the biology, only about what the corpus contains"},
}


def registry_reconciliation() -> dict:
    """Detected vs registered, BOTH ways. This is what makes the registry trustworthy rather than a comment."""
    found = read_sites()
    detected = {f"{x['file']}::{x['function']}" for x in found["consumer_sites"]}
    detected_direct = {f"{x['file']}::{x['function']}" for x in found["direct_sites"]}
    registered = set(READ_SITE_REGISTRY)
    registered_direct = set(DIRECT_READ_REGISTRY)
    unregistered = sorted((detected - registered) | (detected_direct - registered_direct))
    stale = sorted((registered - detected) | (registered_direct - detected_direct))
    bad_kind = sorted([k for k, v in READ_SITE_REGISTRY.items() if v.get("kind") not in KINDS]
                      + [k for k, v in DIRECT_READ_REGISTRY.items() if v.get("kind") not in DIRECT_KINDS])
    no_reason = sorted([k for k, v in READ_SITE_REGISTRY.items() if not str(v.get("why") or "").strip()]
                       + [k for k, v in DIRECT_READ_REGISTRY.items()
                          if not str(v.get("why") or "").strip()])
    return {
        "ok": not (unregistered or stale or bad_kind or no_reason),
        "n_detected": len(detected) + len(detected_direct),
        "n_registered": len(registered) + len(registered_direct),
        "n_consumer_sites": len(detected), "n_direct_sites": len(detected_direct),
        "unregistered": unregistered, "stale": stale,
        "invalid_kind": bad_kind, "missing_reason": no_reason,
        "by_kind": {k: sorted(n for n, v in READ_SITE_REGISTRY.items() if v.get("kind") == k)
                    for k in KINDS},
        "direct_by_kind": {k: sorted(n for n, v in DIRECT_READ_REGISTRY.items()
                                     if v.get("kind") == k) for k in DIRECT_KINDS},
        "cannot_catch": ("a MISCLASSIFIED site (registering a purpose-shaped read as a lookup silences this "
                         "check and only review can tell); a dynamically dispatched call; and a NEW read path "
                         "that avoids these functions entirely. Reconciliation proves the registry is "
                         "COMPLETE, not that it is RIGHT."),
    }


class UnknownPurpose(ValueError):
    """Raised rather than defaulted. A default purpose is how every caller ends up on `analysis` and lethality
    silently reads zero — the failure this boundary exists to prevent."""


def _ctx(purpose: str, counts: dict, refusals: list, extra: dict | None = None) -> dict:
    spec = PURPOSES[purpose]
    return {
        "purpose": purpose,
        "means": spec["summary"],
        "filters_applied": list(spec["filters"]),
        "counts": counts,
        "refusals": refusals,
        "invariants_enforced": list(spec["invariants"]),
        "NOT_for": spec["not_for"],
        "note": ("Every filter this row set carries is named above. If your question is not the one this "
                 "purpose answers, ask for a different purpose — the sets are genuinely different and the "
                 "wrong one returns a plausible number for a question you did not ask."),
        **(extra or {}),
    }


def rows(purpose: str, *, arm=None) -> tuple[list[dict], dict]:
    """Rows for ONE stated purpose, with the context describing exactly what was applied.

    `purpose` has no default on purpose. Raises `UnknownPurpose` for anything not in `PURPOSES`, listing
    them — a boundary that guesses what a caller meant is a boundary that reintroduces the drift.
    """
    if purpose not in PURPOSES:
        raise UnknownPurpose(
            f"unknown purpose {purpose!r}; the corpus is read for one of {sorted(PURPOSES)} and each returns a "
            f"different row set. There is no default: 'give me the rows' is not a question this corpus can "
            f"answer without knowing what they are for.")

    if purpose == "analysis":
        from . import survey
        out, channels = survey.analysis_rows(arm=arm)
        note = survey.last_arm_note() or {}
        refusals = []
        if note.get("arm"):
            refusals.append({"refusal": "would not pool across comparability arms",
                             "kept": note.get("rows_kept"), "excluded": note.get("rows_excluded"),
                             "why": note.get("why")})
        if note.get("arm_incomplete"):
            refusals.append({"refusal": "the chosen arm is not homogeneous",
                             "detail": note["arm_incomplete"]})
        # H-17e(ii). The medium is deliberately NOT part of arm identity -- two media are two experiments,
        # not two instruments, and filtering to one would refuse the comparison this corpus exists to
        # make. So this boundary does not narrow; it DISCLOSES, because the gap the item names is a
        # caller pooling these rows into one statistic with nothing anywhere saying it must not.
        from . import corpus_schema
        # ARM-2 (2026-11-30). The arm keys compare recorded values and cannot see a row whose provenance is
        # absent while its arm-mates' is recorded — and that is the case that pooled eight unreproducible
        # kinetic rows into S1's own reference. A DISCLOSURE for the same reason as the medium split: these
        # rows are returned, and what is refused is reading their silence as agreement.
        for u in corpus_schema.unrecorded_source_conflicts(out):
            refusals.append({"refusal": "would not read an unrecorded model source as agreement",
                             "arm": u["arm"], "columns": u["columns"],
                             "unrecorded": u["n_unrecorded"], "of_rows_in_arm": u["n_in_arm"],
                             "ids": u["unrecorded_ids"], "why": u["why"],
                             "note": ("a DISCLOSURE, not a filter. A high fraction means provenance recording "
                                      "began later than these runs; a low one means a minority whose "
                                      "instrument cannot be named.")})
        media = corpus_schema.medium_split(out)
        if media:
            refusals.append({"refusal": media["refused"], "media": media["media"],
                             "why": media["why"], "fix": media["fix"],
                             "note": "a DISCLOSURE, not a filter: these rows are returned and may be "
                                     "compared across media. The refusal is of averaging them together."})
        return out, _ctx(purpose, {"returned": len(out)}, refusals,
                         {"channels": channels, "arm": note.get("arm")})

    if purpose == "coverage":
        from . import store
        out = store.list_results(include_dropped=True)
        n_drop = sum(1 for r in out if r.get("dropped"))
        return out, _ctx(purpose, {"returned": len(out), "tombstoned_included": n_drop}, [],
                         {"tombstones": ("tombstoned rows are PRESENT and flagged `dropped`. They are a third "
                                         "population — excluded from ranking, kept in coverage — so a count "
                                         "here must say which of the three it counted.")})

    if purpose == "audit":
        from . import audit
        out = audit._rows()
        ids = {r.get("id") for r in out}
        return out, _ctx(purpose, {"returned": len(out), "distinct_ids": len(ids),
                                   "duplicate_rows": len(out) - len(ids)}, [],
                         {"why_un_deduped": ("`duplicate_rows` above is not a defect: an append-only corpus "
                                             "records a correction as a NEW row superseding an old one, and "
                                             "deduping here would hide exactly what an audit reads.")})

    from . import store, survey
    out = [r for r in store.list_results() if not r.get("dropped")]

    if purpose == "inventory":
        designs = {survey.design_key(r) for r in out}
        return out, _ctx(purpose, {"returned": len(out), "distinct_designs": len(designs)}, [],
                         {"denominator": sorted(designs),
                          "why_same_rows_as_lethality": (
                              "identical row SET, different CONTRACT. `lethality` may be asked whether a "
                              "design collapses; `inventory` may only be counted. Sharing a filter set is not "
                              "duplication when what the set licenses differs — and the licence is the part a "
                              "caller gets wrong.")})

    n_unreportable = sum(1 for r in out if not r.get("reportable"))
    return out, _ctx("lethality", {"returned": len(out), "non_reportable_kept": n_unreportable}, [],
                     {"why_non_reportable_kept": ("`WHERE reportable` deletes the lethality phenotype. A "
                                                  "design that divides and then collapses is exactly the "
                                                  "signal, and QC marks it unreportable.")})


def _rel(path, repo) -> str:
    """Repo-relative POSIX key.  alone collided the moment the scan widened past one directory —
    two modules can share a basename, and  says nothing about which one."""
    try:
        return path.resolve().relative_to(repo).as_posix()
    except Exception:
        return path.name


def _docstring_nodes(tree):
    """The string constants that are DOCSTRINGS, so a counter can skip them."""
    import ast
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None) or []
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                out.add(id(body[0].value))
    return out


def read_sites() -> dict:
    """The surface this boundary has to cover, counted from the SYNTAX TREE rather than by text search.

    The backlog names 7 modules issuing their own `read_parquet` and says out loud that "the true surface is
    larger than the 7 and was not enumerated". This enumerates it, so migration progress is measurable
    instead of asserted — the same discipline `invariants.coverage()` applies to the catalogue.

    WHY THIS IS NOT A REGEX ANY MORE. The first version searched the file TEXT for `list_results(` and
    counted three modules that consume nothing: the tool's name inside the agent's system prompt
    (`agent.py`), and the `def` lines of the two primitives themselves (`store.py`, `survey.py`). It reported
    15 consumer modules where there are 12. An instrument that over-counts reads as verification, which is
    the failure this whole file exists to end — so the instrument gets the same standard as the thing it
    measures.

    THE TWO THINGS COUNTED ARE DIFFERENT IN KIND, and that is why the implementation is hybrid rather than
    uniformly AST-based:

      * a CONSUMER is a Python function call — `store.list_results(...)` — so it is found as an `ast.Call`,
        which cannot be fooled by a comment, a docstring or prompt text, and yields the enclosing function
        name for free rather than by a second regex.
      * a DIRECT READ is not a Python call at all: `read_parquet('...')` is DuckDB SQL embedded in an
        f-string. No syntax tree will ever see it as a call, so it is found by inspecting string LITERALS —
        text search, but scoped to the nodes where SQL can actually live, with docstrings excluded.

    What this still cannot see: a dynamic call (`getattr(store, name)()`). There are none here, and saying so
    is part of the count.
    """
    import ast
    from pathlib import Path

    CONSUMER_FNS = {"list_results", "analysis_rows"}
    repo = Path(__file__).resolve().parents[2]
    # SCANNED DIRECTORIES — and the scope was a live blind spot, not a detail. This scanned only
    # `src/cellarium/` and therefore reported a COMPLETE read surface while never looking at the web app:
    # `apps/server.py` calls `store.list_results()` to feed the Corpus Browser, and `scripts/ab_score.py`
    # calls the tool form. An instrument that under-reports reads as verification, which is the failure this
    # whole module exists to end, so the scope is now the repo's own Python.
    #
    # `tests/` is excluded DELIBERATELY, not overlooked: a test that queries the parquet directly is
    # verifying it, which is the one legitimate reason to bypass every rule. `vendor/` and `model_overlay/`
    # are upstream wcEcoli source and not ours to govern.
    scan_dirs = [repo / "src" / "cellarium", repo / "apps", repo / "scripts", repo / "evals"]
    files = sorted({q for d in scan_dirs if d.is_dir() for q in d.rglob("*.py")})
    direct, consumers, sites, direct_sites = {}, {}, [], []
    unparsed = []
    for p in files:
        if p.name == "hygiene.py":
            continue
        try:
            src = p.read_text(encoding="utf-8")
            tree = ast.parse(src)
        except Exception as exc:
            unparsed.append({"file": _rel(p, repo), "error": f"{type(exc).__name__}: {exc}"})
            continue
        docstrings = _docstring_nodes(tree)

        # enclosing-function map, built once from the tree rather than by scanning backwards for `def`
        owner: dict = {}
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(fn):
                    owner.setdefault(id(sub), fn.name)

        n_direct = n_cons = 0
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docstrings and "read_parquet(" in node.value):
                n_direct += 1
                direct_sites.append({"file": _rel(p, repo), "function": owner.get(id(node), "<module>"),
                                     "line": node.lineno})
            elif isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else (f.id if isinstance(f, ast.Name) else "")
                if name in CONSUMER_FNS:
                    # `def list_results` in store.py calling itself is not a consumer; a call whose owner IS
                    # the function being called is the primitive, not a caller of it.
                    if owner.get(id(node)) == name:
                        continue
                    n_cons += 1
                    sites.append({"file": _rel(p, repo), "function": owner.get(id(node), "<module>"),
                                  "calls": name, "line": node.lineno})
        if n_direct:
            direct[_rel(p, repo)] = n_direct
        if n_cons:
            consumers[_rel(p, repo)] = n_cons

    return {
        "direct_read_parquet": direct, "n_direct_modules": len(direct),
        "downstream_consumers": consumers, "n_consumer_modules": len(consumers),
        "consumer_sites": sites,
        "direct_sites": direct_sites,
        "unparsed": unparsed,
        # The gap batch 2 recorded is CLOSED by the fifth purpose (`inventory`). Kept as an empty list rather
        # than deleted, because the next migration batch will find its own gaps and this is where they go.
        "unmigrated_needing_a_decision": [],
        "migrated": ["differential.matrix", "rigor.disconfirm", "launch.kb_dependents",
                     "reconcile.corpus_identifiers", "rigor.coverage", "trna.wildtype_null",
                     "resources._corpus_footprint", "manifest.integrity_check", "corpus_schema.fmt",
                     "manifest.reconcile_disk"],
        "counted_by": ("`ast.Call` for consumers; string literals for the SQL `read_parquet(`, which is not a "
                       "Python call and no syntax tree can see as one. Docstrings excluded; dynamic calls "
                       "(getattr) invisible, and there are none in this tree."),
        "note": ("A direct `read_parquet` bypasses every rule in `data/INVARIANTS.json`; a consumer of "
                 "`list_results`/`analysis_rows` gets the primitive's filters but chooses its own on top, "
                 "which is where the measured 5.5x `disconfirm` drift came from. Counted honestly the consumer "
                 "surface is the SMALLER one (7 modules against 8 that read the parquet directly) — the "
                 "opposite of what the text-search version reported. `migrated` lists the call "
                 "sites that now ask by PURPOSE; it is a small fraction of the surface above and is meant to "
                 "be read as such."),
    }
