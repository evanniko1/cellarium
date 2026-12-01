"""D35: a deposited run carries no username.

The local image is named after its user (`<user>-wcm-code:latest`), and since 2026-08-24 every run's `executed.json`
recorded that tag verbatim, so every archive deposited to the public corpus carried the username, and so did the
manifest's `executed_image_tag` column. The packer left out only `sim.log`. The user is written as ${USER}.
"""
import io
import json
import re
import sys
import tarfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))

from cellarium import manifest, provenance, runner  # noqa: E402


def _as_user(monkeypatch, name):
    monkeypatch.setenv("USER", name)
    monkeypatch.setenv("USERNAME", name)


def test_the_local_user_becomes_a_placeholder_and_nothing_else_moves(monkeypatch):
    _as_user(monkeypatch, "alice")
    assert provenance.portable_image_tag("alice-wcm-code:latest") == "${USER}-wcm-code:latest"
    assert provenance.portable_image_tag("registry.io/alice-wcm-code:1") == "registry.io/${USER}-wcm-code:1"
    assert provenance.portable_image_tag("Alice-wcm-code:latest") == "${USER}-wcm-code:latest"
    assert provenance.portable_image_tag("malice-wcm-code:latest") == "malice-wcm-code:latest"   # not a word boundary
    assert provenance.portable_image_tag("covertlab/wcm-code:latest") == "covertlab/wcm-code:latest"
    assert provenance.portable_image_tag(None) is None and provenance.portable_image_tag("") == ""


def test_executed_json_is_written_with_the_placeholder(tmp_path, monkeypatch):
    _as_user(monkeypatch, "alice")
    monkeypatch.setattr(runner, "WCECOLI_DOCKER", "alice-wcm-code:latest")
    run_root = tmp_path / "wildtype_000000" / "000000"
    run_root.mkdir(parents=True)
    runner._capture_executed(run_root, "cellarium")
    rec = json.loads((run_root / "executed.json").read_text(encoding="utf-8"))
    assert rec["image_tag"] == "${USER}-wcm-code:latest"
    assert "alice" not in (run_root / "executed.json").read_text(encoding="utf-8")


def test_the_manifest_column_is_portable_for_runs_written_before_the_fix(tmp_path, monkeypatch):
    _as_user(monkeypatch, "alice")
    run_root = tmp_path / "r" / "000000"
    run_root.mkdir(parents=True)
    (run_root / "executed.json").write_text(json.dumps({"image_tag": "alice-wcm-code:latest",
                                                        "image_digest": "sha256:abc"}), encoding="utf-8")
    assert manifest._executed_prov(run_root)["executed_image_tag"] == "${USER}-wcm-code:latest"


def test_a_packed_run_carries_no_username_in_any_member(tmp_path, monkeypatch):
    import hf_pack_upload
    _as_user(monkeypatch, "alice")
    rr = tmp_path / "wildtype_000000" / "000000"
    so = rr / "generation_000000" / "000000" / "simOut"
    so.mkdir(parents=True)
    (so / "data.bin").write_bytes(b"\x00\x01")
    (rr / "sim.log").write_text("ran as alice in C:/Users/alice", encoding="utf-8")
    (rr / "executed.json").write_text(json.dumps({"image_tag": "alice-wcm-code:latest", "image_digest": "sha256:abc",
                                                  "missing": []}, indent=2), encoding="utf-8")
    tarp = tmp_path / "out.tar.gz"
    hf_pack_upload.pack_run(rr, "cellarium/wildtype_000000/000000", tarp)
    with tarfile.open(tarp) as tf:
        names = tf.getnames()
        assert "cellarium/wildtype_000000/000000/executed.json" in names
        assert not any(n.endswith("sim.log") for n in names)                  # still left out (FAIL-1b)
        assert "cellarium/wildtype_000000/000000/generation_000000/000000/simOut/data.bin" in names
        packed = json.loads(tf.extractfile("cellarium/wildtype_000000/000000/executed.json").read())
        assert packed["image_tag"] == "${USER}-wcm-code:latest"
        assert packed["image_digest"] == "sha256:abc"                         # every other field kept
        for m in tf.getmembers():
            if m.isfile():
                assert b"alice" not in tf.extractfile(m).read(), m.name
    assert names.count("cellarium/wildtype_000000/000000/executed.json") == 1  # not packed twice
    assert io  # noqa: B018


def test_a_packed_run_carries_no_username_in_any_member_NAME(tmp_path, monkeypatch):
    """The test above reads member CONTENTS only. That is the same hole the PRIV-1 scrub's own detector
    records closing -- "member NAMES are text by definition and are checked without the run rule -- also a
    hole in the old check, which read contents only" -- so the guard against a future leak had the defect the
    cleanup had already found. A path is the most visible place a name can sit: it shows in the repo's file
    listing without downloading anything, which is how `<user>-compact.parquet` was spotted.
    """
    import hf_pack_upload
    _as_user(monkeypatch, "Alice")   # MIXED CASE on purpose: both .lower() calls load-bearing
    rr = tmp_path / "wildtype_000000" / "000000"
    so = rr / "generation_000000" / "000000" / "simOut"
    so.mkdir(parents=True)
    (so / "data.bin").write_bytes(b"\x00\x01")
    (rr / "executed.json").write_text(json.dumps({"image_tag": "Alice-wcm-code:latest", "missing": []}),
                                      encoding="utf-8")
    tarp = tmp_path / "out.tar.gz"

    # Case is pinned in both directions: the username arrives lower, mixed and upper, and a path is matched
    # case-insensitively, so dropping either `.lower()` leaves one of these three unguarded.
    for offender in ("alice-scratch.bin", "Alice_Notes.bin", "ALICE.bin"):
        (so / offender).write_bytes(b"\x00\x01")               # a name-only leak: the contents are clean
        with pytest.raises(ValueError, match=re.escape(offender)):
            hf_pack_upload.pack_run(rr, "cellarium/wildtype_000000/000000", tarp)
        assert not tarp.exists(), f"a partial archive survived the refusal on {offender} and could be uploaded"
        (so / offender).unlink()

    # A MIDDLE path component, which is the realistic case and the one a base-name-only check misses: the
    # archive prefix is caller-supplied, and tarfile never emits a member whose own base name is that
    # component, so every member carries the username while no member ends with it.
    with pytest.raises(ValueError, match="Alice-design"):
        hf_pack_upload.pack_run(rr, "cellarium/Alice-design/000000", tarp)
    assert not tarp.exists()

    # NOT A BLANKET REFUSAL: the same run packs once the offending file is gone, so the guard is keyed to the
    # name and not to something incidental about this fixture.
    hf_pack_upload.pack_run(rr, "cellarium/wildtype_000000/000000", tarp)
    with tarfile.open(tarp) as tf:
        names = tf.getnames()
    assert "cellarium/wildtype_000000/000000/generation_000000/000000/simOut/data.bin" in names
    assert not [n for n in names if "alice" in n.lower()]


def test_name_leaks_reports_a_leak_when_the_roots_are_absolute_and_out_is_relative(tmp_path, monkeypatch):
    """`main()` derives `rel` with `Path(out).resolve()` when a root is absolute, because that mix happens.
    `name_leaks` must do the same: `relative_to` would raise on the mismatch, and a preflight that throws
    where it should report is a preflight that gets caught and ignored.
    """
    import hf_pack_upload
    _as_user(monkeypatch, "Alice")
    rr = tmp_path / "runs" / "cellarium" / "wildtype_000000" / "000000"
    so = rr / "generation_000000" / "000000" / "simOut"
    so.mkdir(parents=True)
    (so / "alice-scratch.bin").write_bytes(b"\x00")
    monkeypatch.chdir(tmp_path)

    absolute = hf_pack_upload.name_leaks([rr.resolve()], "runs")           # absolute root, relative out
    relative = hf_pack_upload.name_leaks([Path("runs/cellarium/wildtype_000000/000000")], "runs")
    assert absolute and relative, "the preflight found no leak in a tree that plainly has one"
    assert absolute == relative, f"the two spellings of the same tree disagree: {absolute} vs {relative}"
    assert all(h.startswith("cellarium/wildtype_000000/000000") for h in absolute), absolute


def test_no_tracked_manifest_shard_carries_this_machines_identity():
    """The 2026-09-02 fix (e8203b5) pseudonymised the distributed shards once, but the writer still stamps
    `getpass.getuser()` and `socket.gethostname()` into every new row and shard name. This guard fails if a shard
    carrying this machine's identity is ever committed. It can only catch the identity of the machine it runs on."""
    import getpass
    import socket
    import subprocess

    import duckdb
    import pytest
    try:
        tracked = subprocess.run(["git", "ls-files", "data/manifest"], cwd=REPO, capture_output=True, text=True,
                                 timeout=60).stdout.split()
    except Exception as exc:                      # no git: say so rather than pass silently
        pytest.skip(f"git unavailable: {exc}")
    shards = [t for t in tracked if t.endswith(".parquet")]
    assert shards, "no tracked manifest shard found; the guard would be vacuous"
    user, host = getpass.getuser().lower(), socket.gethostname().lower()
    assert not [t for t in tracked if user in t.lower()], "a tracked manifest file is named after the local user"
    # A tracked shard that is no longer ON DISK is a different fact from one that carries the name, and
    # reporting the second for the first is this repository's recurring defect. `manifest.quarantine_tombstones`
    # CONSOLIDATES: it rewrites every live shard into one, so tombstoning a row deletes the tracked shard that
    # held it from the working tree. Seen 2026-11-30, when eight drops removed `corpus-compact.parquet` and this
    # guard raised a duckdb IOException instead of saying so. The rows are not lost -- they are in the new
    # shard, which this guard checks like any other -- so the absent path is reported, not failed on.
    absent = [t for t in shards if not (REPO / t).exists()]
    present = [t for t in shards if (REPO / t).exists()]
    assert present, (f"every tracked manifest shard is missing from the working tree ({absent}); the guard "
                     f"would be vacuous. Consolidation removes a tracked shard — commit the new one or "
                     f"restore the old.")
    con = duckdb.connect()
    try:
        for t in present:
            cols = {r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{(REPO / t).as_posix()}')").fetchall()}
            for col, me in (("contributor", user), ("host", host)):
                if col not in cols:
                    continue
                vals = {str(v[0]).lower() for v in con.execute(
                    f"SELECT DISTINCT {col} FROM read_parquet('{(REPO / t).as_posix()}')").fetchall() if v[0]}
                assert me not in vals, f"{t} carries this machine's {col}"
    finally:
        con.close()


# ---------------------------------------------------------------------------------------------------------
# PRIV-1(d), 2026-11-30: the WRITER, not just the artefact it already wrote
# ---------------------------------------------------------------------------------------------------------

def test_the_contributor_and_host_stamps_are_pseudonyms():
    """e8203b5 pseudonymised the shipped shards and left the writer stamping `getpass.getuser()`, so 225 local
    rows and a public shard FILENAME carried the name again. A cleanup of the output of a writer that keeps
    regenerating the value is not a fix, so this pins the writer."""
    from cellarium import provenance
    user = provenance._local_user() or ""
    assert user, "this machine has no local user, so the guard cannot be exercised"
    for value in (provenance.contributor_id(), provenance.host_id()):
        assert user.lower() not in value.lower(), value
        assert value.split("-")[-1] != "", value
    # stable: a token that changed between calls would split one contributor into many
    assert provenance.contributor_id() == provenance.contributor_id()
    assert provenance.contributor_id("alice") != provenance.contributor_id("bob")
    assert provenance.contributor_id(None).endswith("unknown") or provenance.contributor_id(None)


def test_no_manifest_shard_name_is_built_from_the_local_username():
    """One function owns the shard filename, so a new write site cannot reintroduce the name. `getpass` is gone
    from the module entirely — the import included, because an unused import invites the next use."""
    import re

    from cellarium import manifest
    src = (REPO / "src" / "cellarium" / "manifest.py").read_text(encoding="utf-8")
    assert "getpass" not in src, "manifest.py reaches for getpass again"
    assert re.search(r"def _shard_owner", src), "the single owner of shard names is gone"
    user = (manifest._prov._local_user() or "").lower()
    assert user and user not in manifest._shard_owner().lower()


def test_no_local_manifest_shard_carries_the_username_in_its_name():
    """The public copy was `<user>-compact.parquet`; the local one that produced it is the thing to keep clean.

    `rglob`, not `glob`: the first version of this test globbed the top level only and missed eight files the
    tombstone quarantine had just written into `data/manifest/dropped/` with the username in their names --
    a directory that IS tracked. A guard that does not look where the writer writes is decoration."""
    from cellarium import manifest
    user = (manifest._prov._local_user() or "").lower()
    assert user, "no local user on this machine, so the guard cannot be exercised"
    named = [str(p.relative_to(manifest.MANIFEST_DIR)) for p in manifest.MANIFEST_DIR.rglob("*")
             if user in p.name.lower()]
    assert not named, f"manifest files still named after the local user: {named}"

def test_no_writer_stamps_this_machines_hostname_into_a_tracked_file():
    """PRIV-1, the general form. Two writers had already been caught stamping an identifier into an artefact
    that gets committed: the manifest's `contributor`/`host` columns, and `calibration._host_key`, which put
    the hostname into `data/calibration/resource_observations.json` — a TRACKED file, 418 times. Both were
    found only after the cleaned artefact had been re-dirtied, so this pins the WRITERS.

    `platform.node()` and `socket.gethostname()` are the two ways to reach the hostname. Nothing under
    `src/cellarium` may call either outside `provenance.py`, which is where the pseudonym is made.

    AST, NOT GREP, and that is not a stylistic preference. The first version of this guard searched each line
    for a regular expression, and the expression it ended up holding had a literal BACKSPACE byte where a word
    boundary was meant — put there by an escaping layer between the text I wrote and the file. It could not
    match anything. It passed while `calibration.py` called the hostname three lines below its own docstring,
    and it passed again when that call was deliberately mutated back in: an instrument that cannot fail.
    A parse also cannot be fooled by prose, which a line search was: the docstring above names both functions
    and calls neither.
    """
    import ast
    offenders = []
    for path in sorted((REPO / "src" / "cellarium").glob("*.py")):
        if path.name == "provenance.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            pair = (getattr(node.func.value, "id", None), node.func.attr)
            if pair in {("platform", "node"), ("socket", "gethostname")}:
                offenders.append(f"{path.name}:{node.lineno}: {pair[0]}.{pair[1]}()")
    assert not offenders, ("these reach for the hostname directly instead of `provenance.host_id()`:\n  "
                           + "\n  ".join(offenders))


def test_the_calibration_host_key_is_a_pseudonym():
    import platform

    from cellarium import calibration
    key = calibration._host_key()
    assert platform.node().lower() not in key.lower(), key
    assert key.startswith("host-") and key.endswith(platform.system())
    assert calibration._host_key() == key, "the key must be stable or every observation becomes its own machine"
