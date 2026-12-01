"""Package the raw simOut corpus into per-run archives and upload to a HF dataset (under YOUR login).

Why: the raw corpus is ~139k files, over HF's <100k-files/repo limit. This packs each run (lineage) into ONE
`.tar.gz` -> ~187 archives at `runs/cellarium/<variant>/<seed>.tar.gz`, well under the file-count and 10k/folder
limits. It STREAMS (tar one run -> upload -> delete the local tar), so it never needs disk for all archives at once.

Runs under your huggingface CLI login -- never embeds or prints a token.

    pip install -U huggingface_hub
    hf auth login
    python scripts/hf_pack_upload.py --dry-run                # list what would be packaged/uploaded
    python scripts/hf_pack_upload.py --limit 5                # a small representative subset first
    python scripts/hf_pack_upload.py                          # package + upload ALL runs (large, slow)
    python scripts/hf_pack_upload.py --card                   # runs + the card + the parca/ artefacts
    python scripts/hf_pack_upload.py --card-only              # ONLY the card + parca/ artefacts; no archives
    python scripts/hf_pack_upload.py --card-only --dry-run    # list exactly what that would put in the repo
"""

from __future__ import annotations

import argparse
import os
import sys
import tarfile
import tempfile
from pathlib import Path


def _run_roots(out: str, sim_path: str = "cellarium") -> list[Path]:
    """Every lineage run root under <out>/<sim_path> (a run root is a simOut's 3rd parent).

    `sim_path` was hard-coded to "cellarium", so this could not see ANY other campaign — the SCI-TRNA-4
    dropout arms live under `runs/aadrop/` and were simply invisible to the uploader, which reported "no run
    roots found" rather than anything resembling the real problem. Same hard-coded-sim_path class as the bug
    in `manifest.campaign` and `_crash_row`."""
    base = Path(out) / sim_path
    return sorted({so.parents[2] for so in base.glob("**/simOut")}) if base.exists() else []


def _name_carries_local_user(name: str) -> str:
    """The local username sitting in a member PATH, or "" (PRIV-1).

    The D35 guard reads member CONTENTS, which is blind to a name: a path shows in the dataset's file listing
    with nothing downloaded, which is exactly how a `<user>-compact.parquet` was spotted in the deposit. The
    packer copies the whole run root, so any file a tool happened to name after the user would travel with its
    name intact.
    """
    from cellarium import provenance
    user = (provenance._local_user() or "").lower()
    return name if len(user) >= 2 and user in name.replace("\\", "/").lower() else ""


def _excluded(name: str) -> bool:
    """Members the archive never carries, so neither the packer nor the preflight below judges their names.

    FAIL-1b: the run log (`sim.log` and its rotations) is development material — it carries host paths and
    container settings — and does not ship as is. This archive packs the WHOLE run root, so without this the
    log would travel with the next upload. D35: executed.json is re-added by `pack_run`, scrubbed of the
    local username, so the original is left out here.

    Factored out so `name_leaks` applies the SAME rule as `_tar_filter`: a preflight that disagreed with the
    packer about which members ship would either refuse a clean batch or pass a leaking one.
    """
    from cellarium.failures import is_dev_only
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return is_dev_only(name) or base == "executed.json"


def name_leaks(roots, out: str) -> list[str]:
    """Every member name in these run roots that would carry the local username into the deposit (PRIV-1).

    Checked ONCE before a batch uploads anything, the way `unnamed_failures` is: a username in a path is a
    defect in the thing being published, not a transient error to record per run. `_tar_filter` raises
    mid-pack, which is correct but would abort an unattended multi-hour batch at run 7 of 100 and name only
    the first offender; this names them all before a byte moves.
    """
    hits = []
    for rr in roots:
        rr = Path(rr)
        # Match how main() derives `rel`: a root may be absolute while `out` is relative, and
        # `relative_to` would raise rather than report a leak.
        out_p = Path(out).resolve() if rr.is_absolute() else Path(out)
        rel = rr.relative_to(out_p).as_posix()
        for p in [rr, *sorted(rr.rglob("*"))]:
            member = rel if p == rr else f"{rel}/{p.relative_to(rr).as_posix()}"
            if not _excluded(member) and _name_carries_local_user(member):
                hits.append(member)
    return hits


def _tar_filter(ti: tarfile.TarInfo) -> tarfile.TarInfo | None:
    """Drop what never ships, then refuse a member whose NAME carries the local username."""
    if _excluded(ti.name):
        return None
    offending = _name_carries_local_user(ti.name)
    if offending:
        # REFUSE rather than drop it: dropping loses data silently while the manifest still claims the run is
        # complete, and renaming breaks every reader. The operator decides what the file is.
        raise ValueError(f"member name carries the local username, so this run cannot be deposited: "
                         f"{offending!r}. Rename or remove it, then pack again.")
    return ti


def _portable_executed(path: Path) -> bytes:
    """A run's executed.json as it may leave this machine: the local username written as ${USER} (D35). Its image
    tag is `<user>-wcm-code` for every run since 2026-08-24, and every archive deposited before this fix carried it."""
    from cellarium import provenance
    return provenance.portable_text(path.read_text(encoding="utf-8")).encode("utf-8")


def pack_run(rr: Path, rel: str, tarp: Path) -> None:
    """One run root -> one .tar.gz, with development-only files left out and provenance scrubbed (D35).

    A refusal from `_tar_filter` leaves a partial archive behind, so it is deleted before the error travels:
    a half-written .tar.gz on disk is something a later step could pick up and upload.
    """
    import io
    try:
        with tarfile.open(tarp, "w:gz") as tf:
            tf.add(str(rr), arcname=rel, filter=_tar_filter)
            for p in sorted(Path(rr).rglob("executed.json")):
                data = _portable_executed(p)
                ti = tarfile.TarInfo(name=f"{rel}/{p.relative_to(rr).as_posix()}")
                ti.size, ti.mtime, ti.mode = len(data), int(p.stat().st_mtime), 0o644
                tf.addfile(ti, io.BytesIO(data))
    except BaseException:
        Path(tarp).unlink(missing_ok=True)
        raise


def unnamed_failures(sim_path: str) -> list[dict]:
    """FAIL-1d: crashed rows of this campaign whose failure identity nobody has named. A corpus carrying one
    cannot be published — the gap between "it failed" and "we know how" is exactly what the loop closes."""
    from cellarium import failures, hygiene
    rows = [r for r in hygiene.rows("audit")[0]
            if str(r.get("simout_path") or "").replace("\\", "/").startswith(f"runs/{sim_path}/")]
    return failures.unnamed(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Package raw runs into per-run .tar.gz and upload to a HF dataset.")
    ap.add_argument("--repo", default=os.environ.get("CELLARIUM_HF_REPO"), required=not os.environ.get("CELLARIUM_HF_REPO"),
                    help="TARGET dataset repo, e.g. your-org/your-corpus. Required: uploads go to YOUR repo under YOUR login, never to a default. Set CELLARIUM_HF_REPO to avoid retyping it.")
    ap.add_argument("--out", default=os.environ.get("CELLARIUM_OUT", "runs"), help="local output root")
    ap.add_argument("--designs", default="", help="comma-separated design dir names (e.g. gene_knockout_002095) "
                                                   "-- upload only runs under these (for a curated subset)")
    ap.add_argument("--sim-path", dest="sim_path", default="cellarium",
                    help="which campaign under <out>/ to upload (e.g. aadrop for the dropout arms)")
    ap.add_argument("--limit", type=int, default=0, help="upload only the first N runs (0 = all)")
    ap.add_argument("--card", action="store_true", help="also upload data/hf/README.md as the dataset card "
                                                        "plus the parca/ provenance artefacts it describes")
    ap.add_argument("--card-only", dest="card_only", action="store_true",
                    help="upload ONLY the card and the parca/ artefacts; touch no run archives. This is the "
                         "safe way to correct documentation: without it, --card still walks every run and "
                         "re-uploads gigabytes to fix a paragraph.")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    try:
        from huggingface_hub import HfApi, whoami
    except ImportError:
        print("huggingface_hub not installed -> pip install -U huggingface_hub", file=sys.stderr)
        return 2
    try:
        me = whoami()
    except Exception:
        print("Not logged in -> hf auth login (paste a WRITE token). Nothing uploaded.", file=sys.stderr)
        return 2

    if args.card_only:
        args.card = True
    roots = [] if args.card_only else _run_roots(args.out, args.sim_path)
    if args.designs:
        keep = {d.strip() for d in args.designs.split(",") if d.strip()}
        roots = [r for r in roots if r.parent.name in keep]   # <out>/cellarium/<design>/<seed> -> parent = <design>
    if args.limit:
        roots = roots[:args.limit]
    if not roots and not args.card_only:
        print(f"no run roots found under {Path(args.out) / args.sim_path}", file=sys.stderr)
        return 1
    if roots:
        bad = unnamed_failures(args.sim_path)
        if bad:
            print(f"REFUSING: {len(bad)} crashed run(s) in '{args.sim_path}' have a failure identity nobody has "
                  f"named (see the campaign's triage records). Name each in cellarium.failures.KNOWN first:",
                  file=sys.stderr)
            for b in sorted({b["key"] for b in bad}):
                print(f"  {b}", file=sys.stderr)
            return 1
        # PRIV-1: the same refusal `hf_deposit.deposit()` makes, for this uploader too. `_tar_filter` would
        # stop the pack anyway, but only after this loop had already uploaded the runs ahead of the offender.
        leaks = name_leaks(roots, args.out)
        if leaks:
            print(f"REFUSING: {len(leaks)} path(s) in '{args.sim_path}' carry the local username and would be "
                  f"published as readable text (PRIV-1). Rename or remove them, then pack again:",
                  file=sys.stderr)
            for lk in leaks[:20]:
                print(f"  {lk}", file=sys.stderr)
            if len(leaks) > 20:
                print(f"  ... ({len(leaks) - 20} more)", file=sys.stderr)
            return 1
    print(f"Logged in as {me.get('name')!r}; {len(roots)} run(s) -> dataset {args.repo}")
    api = HfApi()

    if args.card:
        card = Path("data/hf/README.md")
        if card.exists() and not args.dry_run:
            print("  uploading dataset card -> README.md")
            api.upload_file(path_or_fileobj=str(card), path_in_repo="README.md",
                            repo_id=args.repo, repo_type="dataset")
        # The card's degradation-rate section is only actionable if the index it describes travels with it.
        # A downstream consumer holds the parquet and the tars, never this repo's tool layer, so the 854
        # not-a-fit units reach them here or not at all — the one gap Cellarium's payload marking cannot close.
        for prov in (Path("data/parca/deg_rate_baseline.json"), Path("data/parca/deg_rate_aliases.json")):
            if not prov.exists():
                print(f"  WARNING: {prov} missing — the card describes an index the dataset will not carry",
                      file=sys.stderr)
                continue
            print(f"  {'[dry-run] would upload' if args.dry_run else 'uploading'} "
                  f"{prov} -> parca/{prov.name}")
            if not args.dry_run:
                api.upload_file(path_or_fileobj=str(prov), path_in_repo=f"parca/{prov.name}",
                                repo_id=args.repo, repo_type="dataset")

    for i, rr in enumerate(roots, 1):
        rel = rr.relative_to(Path(args.out).resolve() if rr.is_absolute() else Path(args.out)).as_posix()
        dest = f"runs/{rel}.tar.gz"                      # -> runs/cellarium/<variant>/<seed>.tar.gz
        verb = "[dry-run] would pack+upload" if args.dry_run else "packing+uploading"
        print(f"  [{i}/{len(roots)}] {verb} {rel} -> {args.repo}:{dest}", flush=True)
        if args.dry_run:
            continue
        with tempfile.TemporaryDirectory() as td:        # stream: one tar at a time, then discard
            tarp = Path(td) / (rr.name + ".tar.gz")
            pack_run(rr, rel, tarp)
            api.upload_file(path_or_fileobj=str(tarp), path_in_repo=dest,
                            repo_id=args.repo, repo_type="dataset")
    print("dry-run complete (nothing uploaded)." if args.dry_run else "done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
