#!/usr/bin/env python3
"""
Comprehensive pytest validation suite for ezCAS.v.GEM.CUR.dev.py.

Run with:
    pytest -v tests/test_ezcas.py
"""

import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = WORKSPACE_ROOT / "ezCAS.v.GEM.CUR.dev.py"


def load_ezcas_module():
    spec = importlib.util.spec_from_file_location("ezcas_mod", SCRIPT_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ezcas = load_ezcas_module()


def run_cli(*args, cwd=None):
    """Run ezCAS.v.GEM.CUR.dev.py as a subprocess."""
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *map(str, args)],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def sha_of(data: bytes, algo: str = "sha512") -> str:
    return hashlib.new(algo, data).hexdigest()


def expected_blob_path(repo: Path, file_hash: str, depth: int = 2) -> Path:
    parts = [file_hash[i * 2 : i * 2 + 2] for i in range(depth)]
    return repo.joinpath(*parts, file_hash)


def make_file(path: Path, content: bytes, mtime: float | None = None, mode: int = 0o644) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    os.chmod(path, mode)
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


def execute_generated_scripts(repo: Path):
    """
    Execute generated .sh scripts under __archived_sets in canonical order:
    1) ingest
    2) duplicates-with-earlier-origin
    3) dedup
    """
    archived = repo / ezcas.logScriptPathName
    assert archived.is_dir(), "Expected __archived_sets directory to be created"
    epoch_dirs = sorted(p for p in archived.iterdir() if p.is_dir())
    assert epoch_dirs, "Expected at least one epoch directory under __archived_sets"

    for epoch_dir in epoch_dirs:
        ordered_scripts = []
        for phase in ("ingest", "duplicates-with-earlier-origin", "dedup"):
            phase_dir = epoch_dir / phase
            if phase_dir.is_dir():
                ordered_scripts.extend(sorted(phase_dir.rglob("*.sh")))

        for script in ordered_scripts:
            res = subprocess.run(
                ["bash", str(script)],
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == 0, (
                f"Generated script failed: {script}\n"
                f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
            )


# ==============================================================================
# 1. FULL MATRIX: link_mode (5) x dedup_mode (4) x execution_mode (2)
# ==============================================================================
LINK_MODES = ["reflink", "copy", "move", "hardlink", "symlink"]
DEDUP_MODES = ["ignore", "delete", "hardlink", "softlink"]


@pytest.mark.parametrize("link_mode", LINK_MODES)
@pytest.mark.parametrize("dedup_mode", DEDUP_MODES)
@pytest.mark.parametrize("force", [True, False], ids=["force", "scripted"])
def test_link_and_dedup_matrix(tmp_path: Path, link_mode: str, dedup_mode: str, force: bool):
    repo = tmp_path / "cas_repo"
    src_dir = tmp_path / "src"

    payload = f"payload-{link_mode}-{dedup_mode}-{force}".encode() * 64
    file_hash = sha_of(payload)
    blob = expected_blob_path(repo, file_hash, depth=2)
    sidecar = Path(f"{blob}.known-as")

    # A is older (canonical origin), B is newer (duplicate)
    file_a = make_file(src_dir / "a_older.bin", payload, mtime=1600000000.0)
    file_b = make_file(src_dir / "b_newer.bin", payload, mtime=1700000000.0)
    orig_a_ino = file_a.stat().st_ino

    cli_args = [
        repo,
        file_a,
        file_b,
        "--link-mode",
        link_mode,
        "--dedup-mode",
        dedup_mode,
        "--format",
        "json",
    ]
    if force:
        cli_args.append("--force")

    res = run_cli(*cli_args)
    assert res.returncode == 0, f"CLI failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}"

    # Sidecar must always exist after CLI run (both force & scripted)
    assert sidecar.is_file(), "Sidecar file should be created"
    sc_data = json.loads(sidecar.read_text(encoding="utf-8"))
    assert sc_data["hash"] == file_hash
    assert len(sc_data["instances"]) == 2

    if not force:
        # In scripted mode, nothing should be mutated yet
        assert not os.path.lexists(blob), "Blob should not exist before running generated scripts"
        assert file_a.is_file() and not file_a.is_symlink()
        assert file_b.is_file() and not file_b.is_symlink()
        # Now execute the generated scripts and verify parity with --force
        execute_generated_scripts(repo)

    # --- Verify canonical blob and file_a ---
    assert os.path.lexists(blob), "Blob must exist"
    if link_mode == "symlink":
        assert blob.is_symlink()
        assert Path(os.readlink(blob)) == file_a.resolve()
        assert file_a.is_file()
        assert blob.read_bytes() == payload
    elif link_mode == "move":
        assert file_a.is_symlink(), "Source A should become a symlink trace to blob in move mode"
        assert Path(os.readlink(file_a)) == blob.resolve()
        assert blob.is_file() and not blob.is_symlink()
        assert blob.stat().st_ino == orig_a_ino
        assert blob.read_bytes() == payload
    elif link_mode == "hardlink":
        assert file_a.is_file()
        assert blob.is_file() and not blob.is_symlink()
        assert blob.stat().st_ino == orig_a_ino
        assert file_a.stat().st_ino == blob.stat().st_ino
    else:  # reflink or copy
        assert file_a.is_file()
        assert blob.is_file() and not blob.is_symlink()
        assert blob.read_bytes() == payload
        assert blob.stat().st_ino != orig_a_ino

    # --- Verify duplicate file_b ---
    if dedup_mode == "ignore":
        assert file_b.is_file() and not file_b.is_symlink()
        assert file_b.read_bytes() == payload
    elif dedup_mode == "delete":
        assert not os.path.lexists(file_b), "Duplicate B should be deleted"
    elif dedup_mode == "hardlink":
        assert os.path.lexists(file_b)
        assert os.lstat(file_b).st_ino == os.lstat(blob).st_ino
    elif dedup_mode == "softlink":
        assert file_b.is_symlink()
        assert Path(os.readlink(file_b)) == blob.resolve() or Path(os.readlink(file_b)) == blob
        assert file_b.read_bytes() == payload


# ==============================================================================
# 2. INPUT DISCOVERY & FILTERING SCENARIOS
# ==============================================================================
def test_directory_without_recursive_skips_dir(tmp_path: Path):
    repo = tmp_path / "repo"
    sub = tmp_path / "input_dir"
    f1 = make_file(sub / "inside.txt", b"hello world")

    res = run_cli(repo, sub, "--force")
    assert res.returncode == 0
    blob = expected_blob_path(repo, sha_of(b"hello world"))
    assert not blob.exists(), "Directory should not be ingested without -r/--recursive"
    assert f1.exists()


def test_directory_with_recursive_ingests_nested(tmp_path: Path):
    repo = tmp_path / "repo"
    sub = tmp_path / "input_dir"
    make_file(sub / "a.txt", b"file-a")
    make_file(sub / "nested" / "deep" / "b.txt", b"file-b")

    res = run_cli(repo, sub, "-r", "--force", "--link-mode", "copy")
    assert res.returncode == 0
    assert expected_blob_path(repo, sha_of(b"file-a")).is_file()
    assert expected_blob_path(repo, sha_of(b"file-b")).is_file()


def test_zero_byte_files_skipped_and_logged(tmp_path: Path):
    repo = tmp_path / "repo"
    z1 = make_file(tmp_path / "empty1.bin", b"")
    z2 = make_file(tmp_path / "empty2.bin", b"")
    non_empty = make_file(tmp_path / "real.bin", b"not empty")

    res = run_cli(repo, z1, z2, non_empty, "--force", "--link-mode", "copy")
    assert res.returncode == 0
    assert not expected_blob_path(repo, sha_of(b"")).exists()
    assert expected_blob_path(repo, sha_of(b"not empty")).is_file()

    skipped_logs = list((repo / ezcas.logScriptPathName).rglob("*skipped*.log"))
    assert skipped_logs, "Expected skipped log for zero-byte files"
    log_text = skipped_logs[0].read_text(encoding="utf-8")
    assert "empty1.bin" in log_text and "empty2.bin" in log_text


def test_symlink_inputs_are_skipped(tmp_path: Path):
    repo = tmp_path / "repo"
    target = make_file(tmp_path / "real.txt", b"symlink target content")
    sym = tmp_path / "link.txt"
    os.symlink(target, sym)

    res = run_cli(repo, sym, "--force", "--link-mode", "copy")
    assert res.returncode == 0
    assert not expected_blob_path(repo, sha_of(b"symlink target content")).exists()


def test_duplicate_cli_paths_normalized(tmp_path: Path):
    repo = tmp_path / "repo"
    f = make_file(tmp_path / "same.txt", b"dedup path test")
    rel_f = os.path.relpath(f, tmp_path)

    res = run_cli(repo, f, rel_f, "--force", "--link-mode", "copy", "--dedup-mode", "delete", cwd=tmp_path)
    assert res.returncode == 0
    # File must NOT be treated as a duplicate of itself and deleted!
    assert f.is_file()
    assert expected_blob_path(repo, sha_of(b"dedup path test")).is_file()


@pytest.mark.parametrize("force", [True, False], ids=["force", "scripted"])
def test_special_filenames_quoting(tmp_path: Path, force: bool):
    repo = tmp_path / "repo"
    src = tmp_path / "weird names"
    payload = b"special filename payload"
    f1 = make_file(src / "file with spaces & 'quotes' $var.txt", payload, mtime=1600000000.0)
    f2 = make_file(src / "ünîcödé \"double\" (copy).txt", payload, mtime=1700000000.0)

    args = [repo, f1, f2, "--link-mode", "copy", "--dedup-mode", "softlink"]
    if force:
        args.append("--force")

    res = run_cli(*args)
    assert res.returncode == 0, res.stderr
    if not force:
        execute_generated_scripts(repo)

    blob = expected_blob_path(repo, sha_of(payload))
    assert blob.is_file()
    assert f2.is_symlink()
    assert f2.read_bytes() == payload


# ==============================================================================
# 3. GROUPING, SORTING & MULTI-RUN EARLIER-ORIGIN SCENARIOS
# ==============================================================================
def test_same_size_different_content_no_false_dedup(tmp_path: Path):
    repo = tmp_path / "repo"
    f1 = make_file(tmp_path / "one.bin", b"AAAA1111")
    f2 = make_file(tmp_path / "two.bin", b"BBBB2222")

    res = run_cli(repo, f1, f2, "--force", "--link-mode", "copy", "--dedup-mode", "delete")
    assert res.returncode == 0
    assert expected_blob_path(repo, sha_of(b"AAAA1111")).is_file()
    assert expected_blob_path(repo, sha_of(b"BBBB2222")).is_file()
    assert f1.is_file() and f2.is_file()


def test_single_run_picks_earliest_file_as_origin(tmp_path: Path):
    repo = tmp_path / "repo"
    payload = b"earliest wins in single run"
    newer = make_file(tmp_path / "newer.bin", payload, mtime=1700000000.0)
    older = make_file(tmp_path / "older.bin", payload, mtime=1500000000.0)

    # Pass newer FIRST on CLI; sorting must still ingest older first
    res = run_cli(repo, newer, older, "--force", "--link-mode", "symlink", "--dedup-mode", "delete")
    assert res.returncode == 0
    blob = expected_blob_path(repo, sha_of(payload))
    assert blob.is_symlink()
    assert Path(os.readlink(blob)) == older.resolve()
    assert older.is_file()
    assert not newer.exists()


@pytest.mark.parametrize("link_mode", ["copy", "move", "hardlink", "symlink"])
@pytest.mark.parametrize("dedup_mode", ["ignore", "delete", "hardlink", "softlink"])
def test_multirun_earlier_origin_replacement(tmp_path: Path, link_mode: str, dedup_mode: str):
    repo = tmp_path / "repo"
    payload = f"earlier-origin-{link_mode}-{dedup_mode}".encode() * 32
    file_hash = sha_of(payload)
    blob = expected_blob_path(repo, file_hash)

    print(f"\n=== TEST DIR: {tmp_path} (link={link_mode}, dedup={dedup_mode}) ===")

    # Run 1: ingest newer file A
    file_a = make_file(tmp_path / "run1_newer.bin", payload, mtime=1700000000.0)
    print(f"[STEP 1] Created {file_a} (mtime=1700000000.0)")
    r1 = run_cli(repo, file_a, "--force", "--link-mode", link_mode, "--dedup-mode", dedup_mode, "--format", "json")
    print(f"[RUN 1 STDOUT]\n{r1.stdout.strip()}")
    assert r1.returncode == 0, r1.stderr
    assert os.path.lexists(blob)

    # Run 2: ingest older file C -> must trigger earlier-origin replacement safely
    file_c = make_file(tmp_path / "run2_older.bin", payload, mtime=1500000000.0)
    print(f"[STEP 2] Created {file_c} (mtime=1500000000.0)")
    r2 = run_cli(repo, file_c, "--force", "--link-mode", link_mode, "--dedup-mode", dedup_mode, "--format", "json")
    print(f"[RUN 2 STDOUT]\n{r2.stdout.strip()}")
    assert r2.returncode == 0, r2.stderr

    # Verify earlier-origin log was written
    origin_logs = list((repo / ezcas.logScriptPathName).rglob("*duplicates-with-earlier-origin*.log"))
    origin_scripts = list((repo / ezcas.logScriptPathName).rglob("*duplicates-with-earlier-origin*.sh"))
    print(f"[RESULT] blob={blob}")
    print(f"[RESULT] origin_logs={origin_logs}")
    print(f"[RESULT] origin_scripts={origin_scripts}")
    assert origin_logs, "Expected duplicates-with-earlier-origin log entry"

    # Blob must remain valid and readable (never dangling or circular!)
    assert os.path.lexists(blob)
    assert blob.read_bytes() == payload

    # Earlier-origin file_c is pruned from regular dedup (treated as new origin, not a duplicate)
    if link_mode == "symlink":
        assert blob.is_symlink()
        assert Path(os.readlink(blob)) == file_c.resolve()
        assert file_c.is_file() and not file_c.is_symlink()
    elif link_mode == "move":
        assert file_c.is_symlink()
        assert Path(os.readlink(file_c)) == blob.resolve()
    else:  # copy or hardlink
        assert file_c.is_file() and not file_c.is_symlink()


def test_unified_earlier_origin_log_and_script_for_multiple_blobs(tmp_path: Path):
    """Multiple earlier-origin blobs in one run must share a single unified log & script."""
    repo = tmp_path / "repo"
    p1 = b"first-blob-content" * 10
    p2 = b"second-blob-content" * 10

    a1 = make_file(tmp_path / "r1_a.bin", p1, mtime=1700000000.0)
    a2 = make_file(tmp_path / "r1_b.bin", p2, mtime=1700000000.0)
    r1 = run_cli(repo, a1, a2, "--force", "--link-mode", "copy")
    assert r1.returncode == 0, r1.stderr

    c1 = make_file(tmp_path / "r2_a_older.bin", p1, mtime=1500000000.0)
    c2 = make_file(tmp_path / "r2_b_older.bin", p2, mtime=1500000000.0)
    r2 = run_cli(repo, c1, c2, "--link-mode", "copy", "--dedup-mode", "delete")
    assert r2.returncode == 0, r2.stderr

    origin_dirs = [
        p
        for p in (repo / ezcas.logScriptPathName).rglob("duplicates-with-earlier-origin")
        if p.is_dir()
    ]
    assert len(origin_dirs) == 1
    origin_logs = list(origin_dirs[0].rglob("*.log"))
    origin_scripts = list(origin_dirs[0].rglob("*.sh"))
    assert len(origin_logs) == 1, f"Expected 1 unified log, found {origin_logs}"
    assert len(origin_scripts) == 1, f"Expected 1 unified script, found {origin_scripts}"
    # No per-hash subdirectories under duplicates-with-earlier-origin
    subdirs = [p for p in origin_dirs[0].iterdir() if p.is_dir()]
    assert subdirs == [], f"Unexpected per-hash subdirs: {subdirs}"


@pytest.mark.parametrize("dedup_first", [True, False], ids=["dedup_then_origin", "origin_then_dedup"])
def test_scripted_earlier_origin_pruned_from_dedup_order_independent(tmp_path: Path, dedup_first: bool):
    """
    In scripted mode, earlier-origin files are pruned from dedup so running dedup.sh
    before or after duplicates-with-earlier-origin.sh never deletes the earlier origin
    and never throws a missing-file error.
    """
    repo = tmp_path / "repo"
    payload = b"order-independent-earlier-origin-payload" * 16
    blob = expected_blob_path(repo, sha_of(payload))

    # Run 1 (forced): ingest newer file A
    file_a = make_file(tmp_path / "a_newer.bin", payload, mtime=1700000000.0)
    print(f"\n=== TEST DIR: {tmp_path} (dedup_first={dedup_first}) ===")
    print(f"[STEP 1] Created {file_a} (mtime=1700000000.0)")
    r1 = run_cli(repo, file_a, "--force", "--link-mode", "copy")
    print(f"[RUN 1 STDOUT]\n{r1.stdout.strip()}")
    assert r1.returncode == 0, r1.stderr

    # Run 2 (scripted): ingest older file C AND another newer duplicate D
    file_c = make_file(tmp_path / "c_older.bin", payload, mtime=1500000000.0)
    file_d = make_file(tmp_path / "d_newest.bin", payload, mtime=1750000000.0)
    print(f"[STEP 2] Created {file_c} (mtime=1500000000.0) and {file_d} (mtime=1750000000.0)")
    r2 = run_cli(repo, file_c, file_d, "--link-mode", "move", "--dedup-mode", "delete")
    print(f"[RUN 2 STDOUT]\n{r2.stdout.strip()}")
    assert r2.returncode == 0, r2.stderr

    origin_scripts = sorted((repo / ezcas.logScriptPathName).rglob("*duplicates-with-earlier-origin*.sh"))
    dedup_scripts = sorted((repo / ezcas.logScriptPathName).rglob("*__dedup.sh"))
    print(f"[SCRIPTS] origin_scripts={origin_scripts}")
    print(f"[SCRIPTS] dedup_scripts={dedup_scripts}")
    assert len(origin_scripts) == 1
    assert len(dedup_scripts) == 1

    # Ensure file_c is NOT in dedup.sh, while file_d IS
    dedup_text = dedup_scripts[0].read_text(encoding="utf-8")
    assert "c_older.bin" not in dedup_text
    assert "d_newest.bin" in dedup_text

    run_order = (
        [dedup_scripts[0], origin_scripts[0]]
        if dedup_first
        else [origin_scripts[0], dedup_scripts[0]]
    )
    for script in run_order:
        res = subprocess.run(["bash", str(script)], capture_output=True, text=True, check=False)
        assert res.returncode == 0, f"{script} failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}"

    # Verify final state: blob updated from file_c (moved + symlink trace left behind), file_d deleted
    assert blob.is_file()
    assert abs(blob.stat().st_mtime - 1500000000.0) < 1e-3
    assert file_c.is_symlink()
    assert Path(os.readlink(file_c)) == blob.resolve()
    assert not os.path.lexists(file_d)


def test_noisy_by_default_and_quiet_flag(tmp_path: Path):
    """Output should be noisy by default (including chattr warnings) and silent with -q/--quiet."""
    repo_noisy = tmp_path / "repo_noisy"
    repo_quiet = tmp_path / "repo_quiet"
    f1 = make_file(tmp_path / "f1.bin", b"noisy test payload")
    f2 = make_file(tmp_path / "f2.bin", b"quiet test payload")

    res_noisy = run_cli(repo_noisy, f1, "--force", "--link-mode", "copy")
    assert res_noisy.returncode == 0
    assert "[PROCESS]" in res_noisy.stdout
    assert "[INGEST]" in res_noisy.stdout
    # On tmpfs / non-root, chattr cannot silently fail anymore
    assert ("chattr" in res_noisy.stderr.lower()) or ("[IMMUTABLE]" in res_noisy.stdout)

    res_quiet = run_cli(repo_quiet, f2, "--force", "--link-mode", "copy", "--quiet")
    assert res_quiet.returncode == 0
    assert res_quiet.stdout == ""
    assert res_quiet.stderr == ""


def test_origin_time_key_priority_tiebreaking_and_ignores_atime():
    """
    Validates Option 2 priority-ordered tuple: (earliest, birthtime, mtime, ctime),
    ignoring atime and mapping None/0 to +inf.
    """
    k = ezcas.build_origin_time_key

    # 1. Earliest overall wins first
    a = {"timedate_earliest": 100.0, "timedate_birthtime": 300.0, "timedate_modified": 100.0, "timedate_creation": 300.0, "timedate_accessed": 999.0}
    b = {"timedate_earliest": 200.0, "timedate_birthtime": 200.0, "timedate_modified": 200.0, "timedate_creation": 200.0, "timedate_accessed": 1.0}
    assert k(a) < k(b)

    # 2. Same earliest -> earlier birthtime wins (and valid birthtime beats None)
    b1 = {"timedate_earliest": 100.0, "timedate_birthtime": 150.0, "timedate_modified": 100.0, "timedate_creation": 200.0}
    b2 = {"timedate_earliest": 100.0, "timedate_birthtime": 250.0, "timedate_modified": 100.0, "timedate_creation": 200.0}
    b_none = {"timedate_earliest": 100.0, "timedate_birthtime": None, "timedate_modified": 100.0, "timedate_creation": 200.0}
    assert k(b1) < k(b2) < k(b_none)

    # 3. Same earliest & birthtime -> earlier mtime wins
    m1 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 120.0, "timedate_creation": 200.0}
    m2 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 130.0, "timedate_creation": 150.0}
    assert k(m1) < k(m2)

    # 4. Same earliest, birthtime, mtime -> earlier ctime wins
    c1 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 100.0, "timedate_creation": 180.0}
    c2 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 100.0, "timedate_creation": 190.0}
    assert k(c1) < k(c2)

    # 5. atime is completely ignored
    at1 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 100.0, "timedate_creation": 100.0, "timedate_accessed": 5.0}
    at2 = {"timedate_earliest": 100.0, "timedate_birthtime": 100.0, "timedate_modified": 100.0, "timedate_creation": 100.0, "timedate_accessed": 999999.0}
    assert k(at1) == k(at2)


def test_same_mtime_tiebreak_by_earlier_ctime_triggers_earlier_origin(tmp_path: Path):
    """
    Simulates cp -a copy vs original: both files share the exact same mtime (2018),
    but original was created earlier (earlier ctime/birthtime). Run 1 ingests the
    newer copy; Run 2 ingests the original -> must trigger duplicates-with-earlier-origin.
    """
    import time

    repo = tmp_path / "repo"
    payload = b"same-mtime-tiebreak-payload" * 16
    shared_mtime = 1514764800.0  # 2018-01-01 00:00:00 UTC

    # Create original first, then wait briefly so copy gets a strictly later ctime/birthtime
    orig = make_file(tmp_path / "original.bin", payload, mtime=shared_mtime)
    time.sleep(0.05)
    copy_later = make_file(tmp_path / "copied_later.bin", payload, mtime=shared_mtime)
    assert orig.stat().st_ctime < copy_later.stat().st_ctime

    # Run 1: ingest the later copy
    r1 = run_cli(repo, copy_later, "--force", "--link-mode", "copy", "--format", "json")
    assert r1.returncode == 0, r1.stderr

    # Run 2: ingest the earlier original (same mtime, earlier ctime/birthtime)
    r2 = run_cli(repo, orig, "--force", "--link-mode", "copy", "--format", "json")
    assert r2.returncode == 0, r2.stderr
    assert "[ORIGIN]" in r2.stdout

    origin_logs = list((repo / ezcas.logScriptPathName).rglob("*duplicates-with-earlier-origin*.log"))
    assert len(origin_logs) == 1


def test_idempotent_rerun_hardlink_does_not_destroy_source(tmp_path: Path):
    repo = tmp_path / "repo"
    payload = b"idempotent hardlink rerun"
    f1 = make_file(tmp_path / "f1.bin", payload, mtime=1600000000.0)

    r1 = run_cli(repo, f1, "--force", "--link-mode", "hardlink", "--dedup-mode", "delete")
    assert r1.returncode == 0
    # Re-run on the same file with dedup=delete -> samefile guard must protect f1!
    r2 = run_cli(repo, f1, "--force", "--link-mode", "hardlink", "--dedup-mode", "delete")
    assert r2.returncode == 0
    assert f1.is_file()
    assert expected_blob_path(repo, sha_of(payload)).is_file()


# ==============================================================================
# 4. METADATA, XATTRS (getfattr/setfattr) & ACLS (getfacl/setfacl)
# ==============================================================================
@pytest.mark.parametrize("fmt", ["xml", "json"])
def test_xattrs_and_acls_sidecar_and_restore(tmp_path: Path, fmt: str):
    """
    Validates raw getfattr -d -e {text,hex,base64} and getfacl dumps in sidecars
    (both XML and JSON round-trip) and restoring them via setfattr / setfacl.
    """
    # Use a temporary directory on the workspace filesystem (ZFS) so xattrs & ACLs are supported
    zfs_tmp = Path(tempfile.mkdtemp(prefix=".pytest_ezcas_xattr_", dir=WORKSPACE_ROOT))
    try:
        repo = zfs_tmp / "repo"
        src = make_file(zfs_tmp / "meta_src.dat", b"metadata xattr acl payload", mtime=1580612645.5, mode=0o640)

        # Set extended attribute using setfattr
        set_x = subprocess.run(
            ["setfattr", "-n", "user.ezcas_tag", "-v", "val_123", str(src)],
            capture_output=True,
            text=True,
        )
        has_xattr = set_x.returncode == 0

        # Set POSIX ACL using setfacl
        set_a = subprocess.run(
            ["setfacl", "-m", "u:nobody:r--", str(src)],
            capture_output=True,
            text=True,
        )
        has_acl = set_a.returncode == 0

        res = run_cli(repo, src, "--force", "--link-mode", "reflink", "--format", fmt)
        assert res.returncode == 0, res.stderr

        file_hash = sha_of(b"metadata xattr acl payload")
        blob = expected_blob_path(repo, file_hash)
        sidecar = Path(f"{blob}.known-as")
        assert blob.is_file()
        assert sidecar.is_file()

        # Verify blob preserved mtime & mode (regression check for cp -a --reflink=always!)
        assert stat.S_IMODE(blob.stat().st_mode) == 0o640
        assert abs(blob.stat().st_mtime - 1580612645.5) < 1e-3

        # Read back sidecar via ezcas.sidecar_read
        parsed = ezcas.sidecar_read(str(sidecar), fmt=fmt)
        assert parsed is not None
        assert len(parsed["instances"]) == 1
        inst = next(iter(parsed["instances"].values()))

        assert isinstance(inst["xattrs_text"], str)
        assert isinstance(inst["xattrs_hex"], str)
        assert isinstance(inst["xattrs_base64"], str)
        assert isinstance(inst["acls"], str)

        if has_xattr:
            assert "user.ezcas_tag" in inst["xattrs_text"]
            assert "user.ezcas_tag" in inst["xattrs_hex"]
            assert "user.ezcas_tag" in inst["xattrs_base64"]

            # Test restore onto a brand new file
            restored = make_file(zfs_tmp / "restored_xattr.dat", b"dummy")
            assert ezcas.metadata_restore_xattrs(restored, inst["xattrs_text"]) is True
            check_x = ezcas.metadata_extract_xattrs(restored, encoding="text")
            assert "user.ezcas_tag" in check_x and "val_123" in check_x

        if has_acl:
            assert "user:nobody:r--" in inst["acls"]
            restored_acl = make_file(zfs_tmp / "restored_acl.dat", b"dummy")
            assert ezcas.metadata_restore_acls(restored_acl, inst["acls"]) is True
            check_a = ezcas.metadata_extract_acls(restored_acl)
            assert "user:nobody:r--" in check_a
    finally:
        shutil.rmtree(zfs_tmp, ignore_errors=True)


# ==============================================================================
# 5. CONFIG PERSISTENCE, ALGORITHMS, FORMATS & SHARD MIGRATION
# ==============================================================================
@pytest.mark.parametrize("algo", ["sha256", "sha512"])
@pytest.mark.parametrize("depth", [0, 1, 2, 3])
def test_algo_and_shard_depth(tmp_path: Path, algo: str, depth: int):
    repo = tmp_path / "repo"
    payload = f"algo-{algo}-depth-{depth}".encode()
    f = make_file(tmp_path / "sample.bin", payload)

    res = run_cli(repo, f, "--force", "--algo", algo, "--shard-depth", str(depth), "--link-mode", "copy")
    assert res.returncode == 0
    blob = expected_blob_path(repo, sha_of(payload, algo), depth=depth)
    assert blob.is_file()


def test_config_persists_across_runs(tmp_path: Path):
    repo = tmp_path / "repo"
    f1 = make_file(tmp_path / "f1.bin", b"first")
    f2 = make_file(tmp_path / "f2.bin", b"second")

    # Init repo with sha256, json, depth 1, custom suffix
    r1 = run_cli(
        repo, f1, "--force", "--algo", "sha256", "--format", "json", "--shard-depth", "1", "--suffix", ".meta", "--link-mode", "copy"
    )
    assert r1.returncode == 0

    # Second run passes default flags -> existing config must win
    r2 = run_cli(repo, f2, "--force", "--link-mode", "copy")
    assert r2.returncode == 0
    blob2 = expected_blob_path(repo, sha_of(b"second", "sha256"), depth=1)
    assert blob2.is_file()
    assert Path(f"{blob2}.meta").is_file()


def test_migrate_shards_moves_blobs_and_skips_archived_sets(tmp_path: Path):
    repo = tmp_path / "repo"
    payload = b"migrate shard test payload"
    f = make_file(tmp_path / "f.bin", payload)

    r1 = run_cli(repo, f, "--force", "--shard-depth", "1", "--link-mode", "copy")
    assert r1.returncode == 0
    file_hash = sha_of(payload)
    old_blob = expected_blob_path(repo, file_hash, depth=1)
    assert old_blob.is_file()

    archived_before = sorted(p.relative_to(repo) for p in (repo / ezcas.logScriptPathName).rglob("*") if p.is_file())
    assert archived_before

    # Migrate from depth 1 -> depth 3
    r2 = run_cli(repo, "--migrate-shards", "--shard-depth", "3")
    assert r2.returncode == 0

    new_blob = expected_blob_path(repo, file_hash, depth=3)
    assert new_blob.is_file()
    assert Path(f"{new_blob}.known-as").is_file()
    assert not old_blob.exists()

    # __archived_sets files must be completely untouched
    archived_after = sorted(p.relative_to(repo) for p in (repo / ezcas.logScriptPathName).rglob("*") if p.is_file())
    assert archived_after == archived_before

    cfg = json.loads((repo / ".CAS_datastore.config").read_text(encoding="utf-8"))
    assert cfg["shard_depth"] == 3


# ==============================================================================
# 6. .CASignore (.nomedia-style recursive folder exclusion)
# ==============================================================================
def test_casignore_in_root_skips_entire_tree(tmp_path: Path):
    repo = tmp_path / "repo"
    src = tmp_path / "ignored_root"
    make_file(src / ".CASignore", b"")
    make_file(src / "top.txt", b"should not be ingested")
    make_file(src / "sub" / "deep" / "nested.txt", b"also should not be ingested")

    res = run_cli(repo, src, "-r", "--force", "--link-mode", "copy")
    assert res.returncode == 0, res.stderr
    assert not expected_blob_path(repo, sha_of(b"should not be ingested")).exists()
    assert not expected_blob_path(repo, sha_of(b"also should not be ingested")).exists()


def test_casignore_in_subdir_skips_only_that_subtree(tmp_path: Path):
    repo = tmp_path / "repo"
    src = tmp_path / "mixed_tree"
    make_file(src / "public" / "keep.txt", b"keep-me-payload")
    make_file(src / "private" / ".CASignore", b"")
    make_file(src / "private" / "secret.txt", b"skip-me-payload")
    make_file(src / "private" / "nested" / "deep_secret.txt", b"skip-deep-payload")

    res = run_cli(repo, src, "-r", "--force", "--link-mode", "copy")
    assert res.returncode == 0, res.stderr

    assert expected_blob_path(repo, sha_of(b"keep-me-payload")).is_file()
    assert not expected_blob_path(repo, sha_of(b"skip-me-payload")).exists()
    assert not expected_blob_path(repo, sha_of(b"skip-deep-payload")).exists()


def test_casignore_parent_does_not_block_directly_specified_subfolder(tmp_path: Path):
    """
    If Incoming/.CASignore exists:
      - Passing Incoming with -r skips both Incoming/FILE-IN-CAS and Incoming/FILE-IN-CAS-LATER.
      - Passing Incoming/FILE-IN-CAS directly evaluates it regardless of parent Incoming/.CASignore.
    """
    repo1 = tmp_path / "repo_from_parent"
    repo2 = tmp_path / "repo_from_direct_subdir"
    incoming = tmp_path / "Incoming"
    make_file(incoming / ".CASignore", b"")
    sub_a = incoming / "FILE-IN-CAS"
    sub_b = incoming / "FILE-IN-CAS-LATER"
    make_file(sub_a / "a.txt", b"payload-file-in-cas")
    make_file(sub_b / "b.txt", b"payload-file-in-cas-later")

    # Passing parent Incoming with -r skips both subfolders
    r1 = run_cli(repo1, incoming, "-r", "--force", "--link-mode", "copy")
    assert r1.returncode == 0, r1.stderr
    assert not expected_blob_path(repo1, sha_of(b"payload-file-in-cas")).exists()
    assert not expected_blob_path(repo1, sha_of(b"payload-file-in-cas-later")).exists()

    # Passing Incoming/FILE-IN-CAS directly evaluates it despite Incoming/.CASignore
    r2 = run_cli(repo2, sub_a, "-r", "--force", "--link-mode", "copy")
    assert r2.returncode == 0, r2.stderr
    assert expected_blob_path(repo2, sha_of(b"payload-file-in-cas")).is_file()
    assert not expected_blob_path(repo2, sha_of(b"payload-file-in-cas-later")).exists()


# ==============================================================================
# 7. RESILIENCE: BINARY XATTRS, BLOB-MISSING GUARDS, ERROR ISOLATION & --resume
# ==============================================================================
def test_binary_non_utf8_xattr_with_spaces_does_not_crash():
    """
    Reproduces the UnicodeDecodeError crash on binary/non-UTF-8 xattr bytes
    (e.g. 0xd1) and also verifies filenames with spaces work with getfattr.
    """
    zfs_tmp = Path(tempfile.mkdtemp(prefix=".pytest_ezcas_binxattr_", dir=WORKSPACE_ROOT))
    try:
        repo = zfs_tmp / "repo"
        payload = b"binary xattr test payload"
        src = make_file(zfs_tmp / "file with spaces.xmp", payload)
        try:
            os.setxattr(src, "user.binary_blob", b"\xd1\xfe\xff\x80invalid_utf8\x99")
        except OSError:
            pytest.skip("Filesystem does not support user.* xattrs")

        res = run_cli(repo, src, "--force", "--link-mode", "copy", "--format", "json")
        assert res.returncode == 0, f"Should not crash on binary xattr:\n{res.stderr}"

        blob = expected_blob_path(repo, sha_of(payload))
        sidecar = Path(f"{blob}.known-as")
        assert blob.is_file() and sidecar.is_file()
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        inst = next(iter(data["instances"].values()))
        assert "user.binary_blob" in inst["xattrs_hex"]
        assert "user.binary_blob" in inst["xattrs_base64"]
        assert "user.binary_blob" in inst["xattrs_text"]
    finally:
        shutil.rmtree(zfs_tmp, ignore_errors=True)


@pytest.mark.parametrize("dedup_mode", ["delete", "hardlink", "softlink"])
@pytest.mark.parametrize("force", [True, False], ids=["force", "scripted"])
def test_dedup_missing_blob_refuses_to_clobber_source(tmp_path: Path, dedup_mode: str, force: bool):
    """
    If the CAS blob does not exist (e.g. ingest failed or hasn't run yet),
    dedup must NOT delete src or overwrite src with a broken symlink.
    """
    repo = tmp_path / "repo"
    payload = f"guard-missing-blob-{dedup_mode}-{force}".encode()
    src_a = make_file(tmp_path / "a.bin", payload, mtime=1600000000.0)
    src_b = make_file(tmp_path / "b.bin", payload, mtime=1700000000.0)

    if force:
        # Call handle_dedup directly with a non-existent blob path
        missing_blob = repo / "00" / "00" / "nonexistent_blob_hash"
        args = type("Args", (), {"dedup_mode": dedup_mode, "force": True, "quiet": False})()
        ezcas.handle_dedup(str(src_b), str(missing_blob), args, str(repo))
        assert src_b.is_file() and not src_b.is_symlink()
        assert src_b.read_bytes() == payload
    else:
        # Run in scripted mode, then run ONLY dedup.sh (WITHOUT running ingest.sh!)
        res = run_cli(repo, src_a, src_b, "--link-mode", "move", "--dedup-mode", dedup_mode)
        assert res.returncode == 0, res.stderr
        dedup_scripts = list((repo / ezcas.logScriptPathName).rglob("*__dedup.sh"))
        assert len(dedup_scripts) == 1
        sh_res = subprocess.run(["bash", str(dedup_scripts[0])], capture_output=True, text=True)
        assert sh_res.returncode == 0
        assert "refusing to" in sh_res.stderr
        # src_b must still be completely intact!
        assert src_b.is_file() and not src_b.is_symlink()
        assert src_b.read_bytes() == payload


def test_per_file_error_isolation_logs_and_continues(tmp_path: Path, monkeypatch):
    """If one file raises an unexpected exception, it is logged to 'errors' and the next file still succeeds."""
    repo = tmp_path / "repo"
    f_bad = make_file(tmp_path / "bad.bin", b"bad-file-123")
    f_good = make_file(tmp_path / "good.bin", b"good-file-456")

    real_ingest = ezcas.ingest_file

    def flaky_ingest(src, *args, **kwargs):
        if Path(src).name == "bad.bin":
            raise RuntimeError("simulated I/O failure")
        return real_ingest(src, *args, **kwargs)

    monkeypatch.setattr(ezcas, "ingest_file", flaky_ingest)
    cfg = {"algo": "sha512", "shard_depth": 2, "format": "json", "suffix": ".known-as"}
    args = type("Args", (), {"link_mode": "copy", "dedup_mode": "ignore", "force": True, "quiet": True})()

    ezcas.ingest_file_group([str(f_bad), str(f_good)], str(repo), cfg, args, registered_blobs=set())

    # good.bin must still be ingested despite bad.bin failing
    assert expected_blob_path(repo, sha_of(b"good-file-456")).is_file()
    err_logs = list((repo / ezcas.logScriptPathName).rglob("*__errors.log"))
    assert err_logs, "Expected error log to be created"
    assert "simulated I/O failure" in err_logs[0].read_text(encoding="utf-8")


def test_resume_from_checkpoint_manifest_and_completed(tmp_path: Path):
    """--resume latest skips files already in completed.jsonl and processes remaining files in the same epoch."""
    repo = tmp_path / "repo"
    f1 = make_file(tmp_path / "f1.bin", b"resume-one")
    f2 = make_file(tmp_path / "f2.bin", b"resume-two")
    f3 = make_file(tmp_path / "f3.bin", b"resume-three")

    # Simulate an interrupted epoch where f1 finished, f2 errored, f3 never ran
    epoch = "1700000123"
    epoch_dir = repo / ezcas.logScriptPathName / epoch
    epoch_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "epoch": epoch,
        "iso": "2026-12-30_T12.00.00",
        "link_mode": "copy",
        "dedup_mode": "ignore",
        "force": True,
        "targets": [str(f1), str(f2), str(f3)],
    }
    (epoch_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (epoch_dir / "completed.jsonl").write_text(
        json.dumps({"path": str(f1), "status": "ok", "hash": sha_of(b"resume-one")}) + "\n"
        + json.dumps({"path": str(f2), "status": "error", "error": "transient"}) + "\n",
        encoding="utf-8",
    )

    res = run_cli(repo, "--resume", "latest")
    assert res.returncode == 0, res.stderr

    # f1 was skipped (already completed); f2 (previously errored) and f3 were processed!
    assert not expected_blob_path(repo, sha_of(b"resume-one")).exists()
    assert expected_blob_path(repo, sha_of(b"resume-two")).is_file()
    assert expected_blob_path(repo, sha_of(b"resume-three")).is_file()
    # Same epoch reused (no new epoch directory created)
    epoch_dirs = [p.name for p in (repo / ezcas.logScriptPathName).iterdir() if p.is_dir()]
    assert epoch_dirs == [epoch]


def test_resume_legacy_fallback_without_manifest(tmp_path: Path):
    """--resume <epoch> can recover from pre-checkpoint runs using sorted-target-files & ingest logs."""
    repo = tmp_path / "repo"
    f1 = make_file(tmp_path / "legacy1.bin", b"legacy-one")
    f2 = make_file(tmp_path / "legacy2.bin", b"legacy-two")

    epoch = "1700000456"
    epoch_dir = repo / ezcas.logScriptPathName / epoch
    (epoch_dir / "sorted-target-files").mkdir(parents=True, exist_ok=True)
    (epoch_dir / "ingest").mkdir(parents=True, exist_ok=True)

    (epoch_dir / "sorted-target-files" / "2026-12-30_T12.00.00__sorted-target-files.log").write_text(
        f"[2026-12-30_T12.00.00]\n\n{[str(f1), str(f2)]}\n",
        encoding="utf-8",
    )
    (epoch_dir / "ingest" / "2026-12-30_T12.00.00__ingest.log").write_text(
        f"[2026-12-30_T12.00.00]\n\nIngested new blob: {sha_of(b'legacy-one')} from {f1} [FORCED]\n",
        encoding="utf-8",
    )

    res = run_cli(repo, "--resume", epoch, "--force", "--link-mode", "copy")
    assert res.returncode == 0, res.stderr

    # f1 already in ingest log -> skipped; f2 processed!
    assert not expected_blob_path(repo, sha_of(b"legacy-one")).exists()
    assert expected_blob_path(repo, sha_of(b"legacy-two")).is_file()
