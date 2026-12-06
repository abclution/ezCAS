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
    archived = repo / "__archived_sets"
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
        assert not os.path.lexists(file_a), "Source A should be moved away in move mode"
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

    skipped_logs = list((repo / "__archived_sets").rglob("*skipped*.log"))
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

    # Run 1: ingest newer file A
    file_a = make_file(tmp_path / "run1_newer.bin", payload, mtime=1700000000.0)
    r1 = run_cli(repo, file_a, "--force", "--link-mode", link_mode, "--dedup-mode", dedup_mode, "--format", "json")
    assert r1.returncode == 0, r1.stderr
    assert os.path.lexists(blob)

    # Run 2: ingest older file C -> must trigger earlier-origin replacement safely
    file_c = make_file(tmp_path / "run2_older.bin", payload, mtime=1500000000.0)
    r2 = run_cli(repo, file_c, "--force", "--link-mode", link_mode, "--dedup-mode", dedup_mode, "--format", "json")
    assert r2.returncode == 0, r2.stderr

    # Verify earlier-origin log was written
    origin_logs = list((repo / "__archived_sets").rglob("*duplicates-with-earlier-origin*.log"))
    assert origin_logs, "Expected duplicates-with-earlier-origin log entry"

    # Blob must remain valid and readable (never dangling or circular!)
    assert os.path.lexists(blob)
    assert blob.read_bytes() == payload

    if link_mode == "symlink":
        # Blob now points to file_c; file_c MUST NOT have been deleted or turned into a circular link
        assert blob.is_symlink()
        assert Path(os.readlink(blob)) == file_c.resolve()
        assert file_c.is_file() and not file_c.is_symlink()
    elif link_mode == "move":
        if dedup_mode == "hardlink":
            assert file_c.is_file() and file_c.stat().st_ino == blob.stat().st_ino
        elif dedup_mode == "softlink":
            assert file_c.is_symlink() and file_c.read_bytes() == payload
        else:
            assert not os.path.lexists(file_c)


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

    archived_before = sorted(p.relative_to(repo) for p in (repo / "__archived_sets").rglob("*") if p.is_file())
    assert archived_before

    # Migrate from depth 1 -> depth 3
    r2 = run_cli(repo, "--migrate-shards", "--shard-depth", "3")
    assert r2.returncode == 0

    new_blob = expected_blob_path(repo, file_hash, depth=3)
    assert new_blob.is_file()
    assert Path(f"{new_blob}.known-as").is_file()
    assert not old_blob.exists()

    # __archived_sets files must be completely untouched
    archived_after = sorted(p.relative_to(repo) for p in (repo / "__archived_sets").rglob("*") if p.is_file())
    assert archived_after == archived_before

    cfg = json.loads((repo / ".CAS_datastore.config").read_text(encoding="utf-8"))
    assert cfg["shard_depth"] == 3
