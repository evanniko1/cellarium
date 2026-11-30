"""ARM-2: does an August kinetic run reproduce byte-for-byte under today's model code, on the same fit?

The S2 precedent (evals/results/disc_s2_repro.json): compare generation 0 of the rerun with the corpus run, file
by file over the whole simOut tree, with wall-clock fields set aside, and report both verdicts — all bytes, and
bytes without wall clock. A pure byte comparison, so no container and no TableReader.

    python -I arm2_compare.py <repo> <out.json>
"""
import hashlib
import json
import re
import sys
from pathlib import Path

repo = Path(sys.argv[1])
out_f = Path(sys.argv[2])

PAIRS = {
    "argS_kinetic_s0": {
        "corpus": "runs_ko_argS_recheck/cellarium/gene_knockout_000644__elkinetic/000000/generation_000000",
        "rerun": "runs/kport5f19/gene_knockout_000644__elkinetic/000000/generation_000000",
        "corpus_model_sha256": "a4497e17+be37a355614ef9b8",
        "note": "August 28 rows: today's flag set, older model code",
    },
    "wildtype_kinetic_s1": {
        "corpus": "runs_rebuild_p1/cellarium/wildtype_184115__elkinetic/000001/generation_000000",
        "rerun": "runs/kport5f19/wildtype_184115__elkinetic/000001/generation_000000",
        "corpus_model_sha256": None,
        "note": "August 28 rebuild rows: model source unrecorded",
    },
    # POSITIVE CONTROL. Two DIFFERENT designs, same file layout. This pair must NOT reproduce. Without it the
    # comparison is an instrument that has never been made to fail: the first version of this script reported
    # 17 differences that were all EvaluationTime, because its wall-clock test read the seed directory instead
    # of the table name, and a bug in the other direction would have reported "reproduced" for everything.
    "CONTROL_argS_vs_wildtype": {
        "corpus": "runs/kport5f19/gene_knockout_000644__elkinetic/000000/generation_000000",
        "rerun": "runs/kport5f19/wildtype_184115__elkinetic/000001/generation_000000",
        "corpus_model_sha256": "a4497e17+eb4fbe6da1969316",
        "note": "control: a knockout against a wildtype, which must differ in listener columns",
        "must_differ": True,
    },
}

# Wall clock, set aside exactly as D26 does for the threshold panel's V1.
WALL_CLOCK_TABLES = {"EvaluationTime"}
WALL_CLOCK_ATTRS = {"Main/attributes.json": ("startTime", "endTime")}
RUNTIME_LINE = re.compile(rb"^ - Runtime: \d+:\d{2}:\d{2}$")


def files_of(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p for p in sorted(root.rglob("*")) if p.is_file()}


def without_wall_clock(rel: str, data: bytes):
    """The bytes that must agree, or None when the whole file is wall clock.

    The table name is a path COMPONENT, not the first one: a file sits at `<seed>/simOut/<table>/<column>`. The
    first version tested `rel.split("/")[0]`, which is the seed directory, so the wall-clock table was never
    excluded and every pair reported 17 spurious differences."""
    if WALL_CLOCK_TABLES & set(rel.split("/")):
        return None
    if rel.endswith("shell.log") or rel.endswith("sim.log"):
        return b"\n".join(l for l in data.split(b"\n") if not RUNTIME_LINE.match(l.rstrip(b"\r")))
    for name, keys in WALL_CLOCK_ATTRS.items():
        if rel.endswith(name):
            try:
                doc = json.loads(data.decode("utf-8"))
            except Exception:
                return data
            for k in keys:
                doc.pop(k, None)
            return json.dumps(doc, sort_keys=True).encode("utf-8")
    return data


def digest(b) -> str | None:
    return None if b is None else hashlib.sha256(b).hexdigest()


result = {"spec": "ARM-2 reproduction: is the August kinetic configuration today's?", "pairs": {}}
for key, spec in PAIRS.items():
    a_root, b_root = repo / spec["corpus"], repo / spec["rerun"]
    rec = {**spec, "corpus_exists": a_root.is_dir(), "rerun_exists": b_root.is_dir()}
    if not (rec["corpus_exists"] and rec["rerun_exists"]):
        rec["verdict"] = "unreadable: a run root is absent"
        result["pairs"][key] = rec
        continue
    a, b = files_of(a_root), files_of(b_root)
    shared = sorted(set(a) & set(b))
    rec.update(n_corpus_files=len(a), n_rerun_files=len(b), n_shared=len(shared),
               only_in_corpus=sorted(set(a) - set(b))[:20], only_in_rerun=sorted(set(b) - set(a))[:20])
    differ_all, differ_kept = [], []
    for rel in shared:
        da, db = a[rel].read_bytes(), b[rel].read_bytes()
        if da != db:
            differ_all.append(rel)
            ka, kb = without_wall_clock(rel, da), without_wall_clock(rel, db)
            if digest(ka) != digest(kb):
                differ_kept.append(rel)
    rec["differ_all_bytes"] = differ_all
    rec["differ_without_wall_clock"] = differ_kept
    rec["n_differ_all_bytes"] = len(differ_all)
    rec["n_differ_without_wall_clock"] = len(differ_kept)
    rec["tables_differing"] = sorted({r.split("/")[0] for r in differ_kept})
    if not differ_kept:
        rec["verdict"] = ("reproduced: every shared file agrees once wall-clock fields are set aside, so this "
                          "configuration IS today's and its rows may stay in the arm")
    else:
        rec["verdict"] = (f"NOT reproduced: {len(differ_kept)} shared file(s) differ beyond wall clock, so this "
                          f"configuration is not today's and its rows need their own label")
    result["pairs"][key] = rec

out_f.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
for k, r in result["pairs"].items():
    print(k, "|", r.get("n_shared"), "shared |", r.get("n_differ_all_bytes"), "differ |",
          r.get("n_differ_without_wall_clock"), "beyond wall clock |", r["verdict"][:60])
