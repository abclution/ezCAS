#!/usr/bin/env python3
# v ezCAS.v.GEM.0.1.002.py
# ruff:  noqa: F401 UP012 EXE005
import argparse
import ast
import base64
import datetime
import errno
import functools
import hashlib
import inspect
import json
import os
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import xml.etree.ElementTree as XmlTree
from datetime import date
from pathlib import Path

from icecream import ic
from tzlocal import get_localzone

###########################################################################################################################################
# ~ TODO
# * DONE - REMOVE AGAIN ANY ENCODE/DECODE OF METADATA DUMPS
# * DONE -ADJUST ALGORITHM FOR INSTANCES TO INCLUDE MORE METADATA,
# *   - edited to use meta-path meta timedate_earliest-and--size
#! Rename ingest into more appropriate terminology, example (entry, catalog,filed, entered, stored, archived
#! Adjust logging and output for readability)
###########################################################################################################################################

###########################################################################################################################################

# DEBUG = True
DEBUG = True

QUIET = False
# QUIET = True

CONFIG_FILE = ".CAS_datastore.config"
CAS_IGNORE_FILE = ".CASignore"
CAS_immutability_enabled = True

logScriptPathName = ".__ARCHIVED_SETS-LOGS-&-SCRIPTS"
###########################################################################################################################################


###########################################################################################################################################
def emit(message, stream=None, quiet=None):
    """Print status/warning output unless quiet mode is enabled."""
    is_quiet = QUIET if quiet is None else bool(quiet)
    if not is_quiet:
        print(message, file=stream or sys.stdout)


###########################################################################################################################################

###########################################################################################################################################
if DEBUG:
    ic.enable()
    ic.configureOutput(prefix="IC | ", includeContext=True)
else:
    ic.disable()
###########################################################################################################################################

###########################################################################################################################################
# Usage:


# ==============================================================================
# DEBUGGING OPTIONS:
#
# Option 1: Decorator (@trace)
#   Place `@trace` directly above any function definition:
#     @trace
#     def my_function(x):
#         ...
#
# Option 2: Direct call (dbug())
#   Call `dbug()` anywhere inside a function:
#     def my_function():
#         dbug()
#         ...
#   (Compatible with legacy: iterating `for _ in dbug(): pass` also works harmlessly)
#    ic()  # Prints: DEBUG| ezCAS.v.GEM.CURRENT.py:85 in get_TS_ISO()


# ==============================================================================
# print(f"CHECK: {dbug_out}")

# ic(dbug_out)


def trace(func):
    """Decorator to log function execution if DEBUG is True."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if DEBUG:
            caller = inspect.stack()[1].function
            print(f"[DEBUG] {caller}()                  [CALLER] ")
            print(f"[DEBUG] {func.__name__}()             [STARTING] ")
            # If you want to see arguments:
            print("[DEBUG] [ARGUMENTS]")
            print(f"[DEBUG] args: {args}, kwargs: {kwargs}")
            print("[DEBUG] ---------------------------------")

        return func(*args, **kwargs)

    return wrapper


###########################################################################################################################################


###########################################################################################################################################
def dbug(enabled=None):
    """Option 2: Direct helper to print current function and caller.

    Can be called directly:
        dbug()
    Or used in loops:
        for _ in dbug(): pass
    """
    is_active = DEBUG if enabled is None else bool(enabled)
    if is_active:
        stack = inspect.stack()
        current_fn = stack[1].function if len(stack) > 1 else "<unknown>"
        caller_fn = stack[2].function if len(stack) > 2 else "<module>"
        print(f"[D.BUG] -> Entering {current_fn}() [called from {caller_fn}()]")
    return ()  # Returns an empty tuple so existing 'for i in dbug(): exec(i)' won't crash or run bad strings

    # #######################
    # for i in dbug(DEBUG):
    #     exec(i)
    # #######################


###########################################################################################################################################


###########################################################################################################################################
@trace
def TS_get_FMT_ISO():

    TimeStampISOandLocalTZ = f"{datetime.datetime.now().isoformat(sep='t', timespec='seconds').replace('t', '_T').replace(':', '.')}"
    return f"{TimeStampISOandLocalTZ}"


###########################################################################################################################################


###########################################################################################################################################
@trace
def DS_get_FMT_ISO():

    DateStampToday = f"{date.today().isoformat()}"

    return f"{DateStampToday}"


###########################################################################################################################################


###########################################################################################################################################
@trace
def get_TS_epoch():

    TimeStamp_Epoch = int(time.time())
    return f"{TimeStamp_Epoch}"


###########################################################################################################################################

###########################################################################################################################################

# TS_ScriptStart = datetime.datetime.now()
TS_ScriptStart = datetime.datetime.now(tz=get_localzone())
TS_ScriptStart_Epoch = get_TS_epoch()
TS_ScriptStart_DS_ISO = DS_get_FMT_ISO()
TS_ScriptStart_ISO = TS_get_FMT_ISO()
TS_ScriptStart_Full = f"{TS_ScriptStart_Epoch}_{TS_ScriptStart_ISO}"
###########################################################################################################################################


###########################################################################################################################################
@trace
def atomic_write(target_path, content, is_bytes=False):

    dirname = os.path.dirname(target_path)
    mode = "wb" if is_bytes else "w"
    with tempfile.NamedTemporaryFile(mode, dir=dirname, delete=False) as tf:
        tf.write(content)
        temp_name = tf.name
    os.replace(temp_name, target_path)


###########################################################################################################################################


###########################################################################################################################################
@trace
def log_and_script(action_type, commands, log_message, repo_root):

    safe_action_name = action_type.replace("//", "__").replace("/", "_")
    log_file = Path(f"{repo_root}/{logScriptPathName}/{TS_ScriptStart_Epoch}/{action_type}/{TS_ScriptStart_ISO}__{safe_action_name}.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)

    script_file = Path(f"{repo_root}/{logScriptPathName}/{TS_ScriptStart_Epoch}/{action_type}/{TS_ScriptStart_ISO}__{safe_action_name}.sh")
    script_file.parent.mkdir(parents=True, exist_ok=True)

    if not os.path.exists(log_file):
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(f"[{TS_get_FMT_ISO()}]\n\n")

    with open(log_file, "a", encoding="utf-8") as f:
        f.write(f"{log_message}\n")

    if commands:
        if not os.path.exists(script_file):
            with open(script_file, "a", encoding="utf-8") as f:
                f.write("#!/usr/bin/env bash\nset -euo pipefail\n")
                f.write(f"# [{TS_get_FMT_ISO()}]\n\n")
                os.chmod(script_file, 0o755)

        with open(script_file, "a", encoding="utf-8") as f:
            for cmd in commands:
                f.writelines(f"{cmd}\n")


###########################################################################################################################################


###########################################################################################################################################
@trace
def calculate_hash(filepath, algo="sha512"):

    h = hashlib.new(algo)
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


###########################################################################################################################################


###########################################################################################################################################
@trace
def get_shard_dir(repo_root, file_hash, shard_depth):

    depth = max(0, min(shard_depth, len(file_hash) // 2))
    path_components = [file_hash[i * 2 : i * 2 + 2] for i in range(depth)]
    return os.path.join(repo_root, *path_components)


###########################################################################################################################################


###########################################################################################################################################
@trace
def get_file_timestamps(filepath, st=None):
    """
    Extracts all available timestamp and date metadata fields from a file
    (birthtime/creation time, modification time, change time, access time)
    and determines the earliest timestamp.

    Args:
        filepath (str or Path): Path to the target file.
        st (os.stat_result, optional): Pre-existing stat result if available.

    Returns:
        dict: Dictionary containing 'mtime', 'ctime', 'atime', 'birthtime', and 'earliest_time'.
    """
    if st is None:
        try:
            st = os.stat(filepath)
        except OSError:
            return {
                "mtime": 0.0,
                "ctime": 0.0,
                "atime": 0.0,
                "birthtime": None,
                "earliest_time": 0.0,
            }

    mtime = float(st.st_mtime)
    ctime = float(getattr(st, "st_ctime", st.st_mtime))
    atime = float(getattr(st, "st_atime", st.st_mtime))
    birthtime = None

    if hasattr(st, "st_birthtime"):
        try:
            b = float(st.st_birthtime)
            if b > 0:
                birthtime = b
        except (AttributeError, ValueError, TypeError):
            pass

    if birthtime is None and sys.platform.startswith("linux"):
        try:
            res = subprocess.run(
                ["stat", "-c", "%W", str(filepath)],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode == 0:
                val = res.stdout.strip()
                if val.isdigit() and int(val) > 0:
                    birthtime = float(val)
        except Exception:
            pass

    candidate_times = [t for t in (birthtime, ctime, mtime) if t is not None and t > 0]
    earliest_time = min(candidate_times) if candidate_times else mtime

    return {
        "mtime": mtime,
        "ctime": ctime,
        "atime": atime,
        "birthtime": birthtime,
        "earliest_time": earliest_time,
    }


def build_origin_time_key(meta_or_ts):
    """
    Build a priority-ordered comparison tuple for earliest-origin selection:
        (earliest_time, birthtime, mtime, ctime)

    Ignores atime. Missing or non-positive timestamps map to +inf so valid
    timestamps win tie-breakers. Supports both sidecar/metadata_extract dicts
    and get_file_timestamps dicts.
    """

    def _valid(val):
        if val is None:
            return float("inf")
        try:
            f = float(val)
            return f if f > 0 else float("inf")
        except (TypeError, ValueError):
            return float("inf")

    birthtime = _valid(meta_or_ts.get("timedate_birthtime") if "timedate_birthtime" in meta_or_ts else meta_or_ts.get("birthtime"))
    mtime = _valid(meta_or_ts.get("timedate_modified") if "timedate_modified" in meta_or_ts else meta_or_ts.get("mtime"))
    ctime = _valid(meta_or_ts.get("timedate_creation") if "timedate_creation" in meta_or_ts else meta_or_ts.get("ctime"))
    earliest = _valid(meta_or_ts.get("timedate_earliest") if "timedate_earliest" in meta_or_ts else meta_or_ts.get("earliest_time"))
    if earliest == float("inf"):
        earliest = min(birthtime, mtime, ctime)
    return (earliest, birthtime, mtime, ctime)


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_extract_xattrs(filepath, encoding="text"):
    """
    Extracts and returns the raw extended attributes dump of a file using
    the system 'getfattr' utility with --dump and -e (--encoding).

    Uses UTF-8 decoding with errors='replace' so binary/non-UTF-8 attribute
    values never abort a run with UnicodeDecodeError.

    Args:
        filepath (str or Path): The path to the file.
        encoding (str): Encoding format ('text', 'hex', or 'base64').

    Returns:
        str: Raw stdout dump from getfattr, or empty string if unavailable/none.
    """
    try:
        res = subprocess.run(
            ["getfattr", "--dump", "-e", str(encoding), str(filepath)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
    except Exception as exc:
        emit(
            f"[WARN] Failed extracting xattrs ({encoding}) for {filepath}: {exc}",
            stream=sys.stderr,
        )
    return ""


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_restore_xattrs(filepath, xattrs_dump):
    """
    Restores extended attributes to a target file from a raw 'getfattr -d' dump
    using 'setfattr --restore=-'.

    Args:
        filepath (str or Path): Target file path to restore xattrs onto.
        xattrs_dump (str): Raw dump text previously captured by getfattr -d.

    Returns:
        bool: True if restore succeeded or dump was empty, False otherwise.
    """
    if not xattrs_dump or not xattrs_dump.strip():
        return True
    lines = xattrs_dump.splitlines()
    rewritten = []
    header_replaced = False
    for line in lines:
        if not header_replaced and line.startswith("# file:"):
            rewritten.append(f"# file: {filepath}")
            header_replaced = True
        else:
            rewritten.append(line)
    if not header_replaced:
        rewritten.insert(0, f"# file: {filepath}")
    payload = "\n".join(rewritten) + "\n"
    try:
        res = subprocess.run(
            ["setfattr", "--restore=-"],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_extract_acls(filepath):
    """
    Extracts and returns the raw POSIX ACL dump of a file using 'getfacl'.

    Args:
        filepath (str or Path): The path to the file.

    Returns:
        str: Raw stdout dump from getfacl, or empty string if unavailable.
    """
    try:
        res = subprocess.run(
            ["getfacl", str(filepath)],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
    except Exception as exc:
        emit(
            f"[WARN] Failed extracting ACLs for {filepath}: {exc}",
            stream=sys.stderr,
        )
    return ""


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_restore_acls(filepath, acls_dump):
    """
    Restores POSIX ACLs to a target file from a raw 'getfacl' dump using
    'setfacl --set-file=<tmpfile> <filepath>'.

    Args:
        filepath (str or Path): Target file path to restore ACLs onto.
        acls_dump (str): Raw dump text previously captured by getfacl.

    Returns:
        bool: True if restore succeeded or dump was empty, False otherwise.
    """
    if not acls_dump or not acls_dump.strip():
        return True
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as tf:
            tf.write(acls_dump)
            temp_name = tf.name
        res = subprocess.run(
            ["setfacl", f"--set-file={temp_name}", str(filepath)],
            capture_output=True,
            text=True,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        if temp_name and os.path.exists(temp_name):
            try:
                os.remove(temp_name)
            except OSError:
                pass


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_extract(filepath):

    st = os.stat(filepath)
    ts = get_file_timestamps(filepath, st)
    ic(ts)
    meta = {
        "filename": os.path.basename(filepath),
        "path": os.path.abspath(filepath),
        "entry_date_ISO": DS_get_FMT_ISO(),
        "entry_timedate_ISO": TS_get_FMT_ISO(),
        "entry_timedate_EPOCH": get_TS_epoch(),
        "size": st.st_size,
        "timedate_accessed": ts["atime"],
        "timedate_birthtime": ts["birthtime"],
        "timedate_creation": ts["ctime"],
        "timedate_earliest": ts["earliest_time"],
        "timedate_modified": ts["mtime"],
        "mode": st.st_mode,
        "xattrs_base64": metadata_extract_xattrs(filepath, encoding="base64"),
        "xattrs_hex": metadata_extract_xattrs(filepath, encoding="hex"),
        "xattrs_text": metadata_extract_xattrs(filepath, encoding="text"),
        "acls": metadata_extract_acls(filepath),
    }
    ic(meta)
    return meta


###########################################################################################################################################


###########################################################################################################################################
@trace
def set_immutability(filepath, enable=True, quiet=None):
    if CAS_immutability_enabled:
        flag = "+i" if enable else "-i"
        if not sys.platform.startswith("linux"):
            return False

        last_err = ""
        for cmd in (
            ["chattr", flag, str(filepath)],
            ["sudo", "-n", "chattr", flag, str(filepath)],
        ):
            try:
                res = subprocess.run(
                    cmd,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0:
                    emit(f"[IMMUTABLE] : {' '.join(cmd)} \n", quiet=quiet)
                    return True
                last_err = (res.stderr or res.stdout or "").strip()
            except FileNotFoundError:
                last_err = f"{cmd[0]}: command not found"
                continue

        emit(
            f"\n[WARN] Could not apply immutability (chattr {flag}) to {filepath}: {last_err or 'permission denied or unsupported filesystem'} (note: chattr requires root/sudo privileges)",
            stream=sys.stderr,
            quiet=quiet,
        )
    return False


###########################################################################################################################################
@trace
def perform_link(src, dst, mode, quiet=None):

    if mode == "reflink":
        try:
            res = subprocess.run(
                ["cp", "-a", "--reflink=always", str(src), str(dst)],
                check=True,
                capture_output=True,
                text=True,
            )
            emit(f"\n[LINK:reflink] {src} -> {dst}", quiet=quiet)
            return True
        except subprocess.CalledProcessError as exc:
            err = (exc.stderr or exc.stdout or "").strip()
            emit(
                f"[WARN] Reflink failed for {src} -> {dst} ({err}); falling back to cp -a",
                stream=sys.stderr,
                quiet=quiet,
            )
            try:
                subprocess.run(
                    ["cp", "-a", str(src), str(dst)],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                emit(f"[LINK:copy-fallback] {src} -> {dst}", quiet=quiet)
                return True
            except (subprocess.CalledProcessError, FileNotFoundError) as exc2:
                emit(
                    f"[WARN] cp -a fallback failed ({exc2}); using shutil.copy2",
                    stream=sys.stderr,
                    quiet=quiet,
                )
                shutil.copy2(src, dst)
                return True
        except FileNotFoundError:
            emit(
                f"[WARN] cp not found; using shutil.copy2 for {src} -> {dst}",
                stream=sys.stderr,
                quiet=quiet,
            )
            shutil.copy2(src, dst)
            return True
    elif mode == "copy":
        try:
            subprocess.run(
                ["cp", "-a", str(src), str(dst)],
                check=True,
                capture_output=True,
                text=True,
            )
            emit(f"[LINK:copy] {src} -> {dst}", quiet=quiet)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            emit(
                f"[WARN] cp -a failed ({exc}); using shutil.copy2 for {src} -> {dst}",
                stream=sys.stderr,
                quiet=quiet,
            )
            shutil.copy2(src, dst)
            return True
    elif mode == "move":
        abs_dst = os.path.abspath(dst)
        try:
            subprocess.run(
                ["mv", "-f", str(src), str(dst)],
                check=True,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
            )
            emit(f"[LINK:move] {src} -> {dst}", quiet=quiet)
        except (subprocess.CalledProcessError, FileNotFoundError) as exc:
            emit(
                f"[WARN] mv -f failed ({exc}); using shutil.move for {src} -> {dst}",
                stream=sys.stderr,
                quiet=quiet,
            )
            shutil.move(src, dst)

        # Leave behind a symlink trace ONLY if the move succeeded (dst exists and src is gone)
        if os.path.exists(dst) and not os.path.lexists(src):
            os.symlink(abs_dst, src)
            emit(
                f"[LINK:move-trace] Symlink created: {src} -> {abs_dst}",
                quiet=quiet,
            )
        else:
            emit(
                f"[WARN] Skipping post-move symlink trace for {src}: dst_exists={os.path.exists(dst)}, src_exists={os.path.lexists(src)}",
                stream=sys.stderr,
                quiet=quiet,
            )
        return True
    elif mode == "hardlink":
        if os.path.lexists(dst):
            if os.path.exists(dst) and os.path.samefile(src, dst):
                emit(f"[LINK:hardlink] {src} already linked to {dst}", quiet=quiet)
                return True
            os.unlink(dst)
        os.link(src, dst)
        emit(f"[LINK:hardlink] {src} -> {dst}", quiet=quiet)
        return True
    elif mode == "symlink":
        if os.path.lexists(dst):
            os.unlink(dst)
        os.symlink(os.path.abspath(src), dst)
        emit(f"[LINK:symlink] {dst} -> {os.path.abspath(src)}", quiet=quiet)
        return True
    return False


###########################################################################################################################################


###########################################################################################################################################
@trace
def load_or_init_config(repo_root, args):

    os.makedirs(repo_root, exist_ok=True)
    cfg_path = os.path.join(repo_root, CONFIG_FILE)
    if os.path.exists(cfg_path):
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg
    cfg = {
        "algo": args.algo,
        "shard_depth": args.shard_depth,
        "format": args.format,
        "suffix": args.suffix,
    }
    atomic_write(cfg_path, json.dumps(cfg, indent=2))
    return cfg


###########################################################################################################################################


###########################################################################################################################################
@trace
def shards_migrate(repo_root, new_depth, fmt, suffix):

    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d != logScriptPathName]
        for file in files:
            if file.endswith(suffix) or file == CONFIG_FILE:
                continue
            old_path = os.path.join(root, file)
            file_hash = file
            new_dir = get_shard_dir(repo_root, file_hash, new_depth)
            os.makedirs(new_dir, exist_ok=True)
            new_path = os.path.join(new_dir, file)
            if old_path != new_path:
                set_immutability(old_path, False)
                os.rename(old_path, new_path)
                set_immutability(new_path, True)
                old_sidecar = f"{old_path}{suffix}"
                new_sidecar = f"{new_path}{suffix}"
                if os.path.exists(old_sidecar):
                    os.rename(old_sidecar, new_sidecar)


###########################################################################################################################################


###########################################################################################################################################
@trace
def ingest_file(src, repo_root, cfg, args, registered_blobs=None):

    ic(src)
    ic(repo_root)
    ic(cfg)
    ic(args)
    ic(registered_blobs)
    # ic(src, repo_root, cfg, args, registered_blobs=None)

    if not os.path.isfile(src) or os.path.islink(src):
        return
    meta = metadata_extract(src)
    if meta["size"] == 0:
        emit(f"[SKIP] {src} (filesize is 0 bytes)")

        log_and_script(
            "skipped",
            [],
            f"Skipped zero size file: {src}",
            repo_root,
        )
        return

    file_hash = calculate_hash(src, cfg["algo"])
    shard_dir = get_shard_dir(repo_root, file_hash, cfg["shard_depth"])
    os.makedirs(shard_dir, exist_ok=True)
    blob_path = os.path.join(shard_dir, file_hash)
    sidecar_path = f"{blob_path}{cfg['suffix']}"
    inst_id = hashlib.new(
        cfg["algo"],
        f"{meta['path']}_{meta['timedate_earliest']}_{meta['size']}".encode("utf-8"),
    ).hexdigest()

    if False:
        pass
    else:
        emit(f"[PROCESS] {src} ({meta['size']} bytes)")
        sidecar_data = sidecar_read(sidecar_path, cfg["format"]) or {
            "hash": file_hash,
            "algorithm": cfg["algo"],
            "instances": {},
        }

        quoted_src = shlex.quote(src)
        quoted_blob = shlex.quote(blob_path)
        quoted_shard = shlex.quote(shard_dir)
        quoted_abs_src = shlex.quote(os.path.abspath(src))
        quoted_abs_blob = shlex.quote(os.path.abspath(blob_path))
        force = getattr(args, "force", False)
        quiet = getattr(args, "quiet", QUIET)

        def chattr_shell_cmd(flag):
            if quiet:
                return f"chattr {flag} {quoted_blob} 2>/dev/null || sudo -n chattr {flag} {quoted_blob} 2>/dev/null || true"
            return f"chattr {flag} {quoted_blob} || sudo -n chattr {flag} {quoted_blob} || echo {shlex.quote(f'[WARN] chattr {flag} failed on {blob_path} (requires root/sudo or supported FS)')} >&2"

        is_registered = registered_blobs is not None and file_hash in registered_blobs
        blob_exists = os.path.lexists(blob_path) or is_registered

        if not blob_exists:
            sidecar_data["instances"][inst_id] = meta
            if registered_blobs is not None:
                registered_blobs.add(file_hash)

            cmds = [f"mkdir -p {quoted_shard}"]
            if args.link_mode == "reflink":
                if quiet:
                    cmds.append(f"cp -a --reflink=always {quoted_src} {quoted_blob} 2>/dev/null || cp -a {quoted_src} {quoted_blob}")
                else:
                    cmds.append(f"cp -a --reflink=always {quoted_src} {quoted_blob} || cp -a {quoted_src} {quoted_blob}")
            elif args.link_mode == "copy":
                cmds.append(f"cp -a {quoted_src} {quoted_blob}")
            elif args.link_mode == "move":
                # Move first, then leave behind a symlink trace ONLY if the move succeeded and the blob exists
                cmds.append(f"mv -f {quoted_src} {quoted_blob} && [ -e {quoted_blob} ] && ln -s {quoted_abs_blob} {quoted_abs_src}")
            elif args.link_mode == "hardlink":
                cmds.append(f"ln {quoted_src} {quoted_blob}")
            elif args.link_mode == "symlink":
                cmds.append(f"ln -s {quoted_abs_src} {quoted_blob}")

            if args.link_mode != "symlink":
                cmds.append(chattr_shell_cmd("+i"))

            sidecar_write(sidecar_path, sidecar_data, cfg["format"])
            ingest_msg = f"Ingested new blob: {file_hash} from {src}" + (" [FORCED]" if force else " [SCRIPTED]")
            emit(f"[INGEST] {ingest_msg}")
            log_and_script(
                "ingest",
                cmds,
                ingest_msg,
                repo_root,
            )
            if force:
                perform_link(src, blob_path, args.link_mode)
                if args.link_mode != "symlink":
                    set_immutability(blob_path, True)
        else:
            existing_origin_key = None
            if sidecar_data and "instances" in sidecar_data:
                inst_keys = [build_origin_time_key(inst) for inst in sidecar_data["instances"].values()]
                if inst_keys:
                    existing_origin_key = min(inst_keys)
            if existing_origin_key is None and os.path.exists(blob_path):
                existing_origin_key = build_origin_time_key(get_file_timestamps(blob_path))
            new_origin_key = build_origin_time_key(meta)
            if existing_origin_key is None:
                existing_origin_key = new_origin_key

            sidecar_data["instances"][inst_id] = meta

            replaced_origin = False
            if new_origin_key < existing_origin_key:
                replaced_origin = True
                origin_cmds = []
                # ~ [LINK MODE: SYMLINK]
                if args.link_mode != "symlink":
                    origin_cmds.append(chattr_shell_cmd("-i"))

                # ~ [LINK MODE: REFLINK ]
                if args.link_mode == "reflink":
                    if quiet:
                        origin_cmds.append(f"cp -a --reflink=always {quoted_src} {quoted_blob} 2>/dev/null || cp -a {quoted_src} {quoted_blob}")
                    else:
                        origin_cmds.append(f"cp -a --reflink=always {quoted_src} {quoted_blob} || cp -a {quoted_src} {quoted_blob}")

                # ~ [LINK MODE: COPY ]
                elif args.link_mode == "copy":
                    origin_cmds.append(f"cp -a {quoted_src} {quoted_blob}")

                # ~ [LINK MODE: MOVE ]
                elif args.link_mode == "move":
                    origin_cmds.append(f"mv -f {quoted_src} {quoted_blob} && [ -e {quoted_blob} ] && ln -s {quoted_abs_blob} {quoted_abs_src}")

                # ~ [LINK MODE: HARDLINK ]
                elif args.link_mode == "hardlink":
                    origin_cmds.append(f"ln -f {quoted_src} {quoted_blob}")

                # ~ [LINK MODE: SYMLINK ]
                elif args.link_mode == "symlink":
                    origin_cmds.append(f"ln -sf {quoted_abs_src} {quoted_blob}")

                # ~ [LINK POST ACTIONS: SET IMMUTABLE ALL EXCEPT DURING LINKMODE SYMLINK  ]
                if args.link_mode != "symlink":
                    origin_cmds.append(chattr_shell_cmd("+i"))

                # ~ [LINK POST ACTIONS:
                origin_msg = (
                    f"Updated origin for\n{file_hash} with\n {src}\n"
                    f"  -[existing key (earliest, birth, mtime, ctime): {existing_origin_key}]\n"
                    f"  -[new key      (earliest, birth, mtime, ctime): {new_origin_key}]"
                )
                emit(f"[ORIGIN] Updated earliest origin for {file_hash} <- {src} ({new_origin_key} < {existing_origin_key})")
                log_and_script(
                    "duplicates-with-earlier-origin",
                    origin_cmds,
                    origin_msg,
                    repo_root,
                )
                if force:
                    if args.link_mode != "symlink":
                        set_immutability(blob_path, False)
                    perform_link(src, blob_path, args.link_mode)
                    if args.link_mode != "symlink":
                        set_immutability(blob_path, True)
            else:
                emit(f"[ORIGIN:keep] Keeping existing origin for {file_hash} (existing={existing_origin_key} <= new={new_origin_key} for {src})")

            sidecar_write(sidecar_path, sidecar_data, cfg["format"])
            if replaced_origin:
                skip_msg = f"Pruned {src} from dedup: promoted to earliest origin for {file_hash}"
                emit(f"[DEDUP:skip] {skip_msg}")
                log_and_script(
                    "dedup",
                    [],
                    skip_msg,
                    repo_root,
                )
            else:
                handle_dedup(src, blob_path, args, repo_root)
        return file_hash


###########################################################################################################################################
@trace
def handle_dedup(src, blob_path, args, repo_root):

    mode = args.dedup_mode
    force = getattr(args, "force", False)
    quoted_src = shlex.quote(src)
    abs_blob = os.path.abspath(blob_path)
    quoted_blob = shlex.quote(abs_blob)
    cmds = []

    if os.path.exists(src) and os.path.exists(blob_path):
        try:
            if os.path.samefile(src, blob_path):
                msg = f"Skipped dedup for {src}: already references CAS blob {blob_path}"
                emit(f"[DEDUP:skip] {msg}")
                log_and_script(
                    "dedup",
                    [],
                    msg,
                    repo_root,
                )
                return
        except OSError as exc:
            emit(f"[WARN] samefile check failed for {src}: {exc}", stream=sys.stderr)

    if mode == "ignore":
        msg = f"Duplicate found for {src}. Action: Ignore"
        emit(f"[DEDUP:ignore] {msg}")
        log_and_script("dedup", [], msg, repo_root)
    elif mode == "delete":
        cmds.append(f"if [ -e {quoted_blob} ]; then rm -vf {quoted_src}; else echo {shlex.quote(f'[ERROR] CAS blob missing ({abs_blob}), refusing to delete {src}')} >&2; fi")
        msg = f"Duplicate found for {src}. Action: Delete" + (" [FORCED]" if force else " [SCRIPTED]")
        emit(f"[DEDUP:delete] {msg}")
        log_and_script("dedup", cmds, msg, repo_root)
        if force:
            if not os.path.exists(blob_path):
                err_msg = f"CAS blob missing ({abs_blob}), refusing to delete {src}"
                emit(f"[ERROR] {err_msg}", stream=sys.stderr)
                log_and_script("errors", [], err_msg, repo_root)
                return
            try:
                if os.path.lexists(src):
                    os.remove(src)
            except OSError as exc:
                emit(f"[WARN] Failed to delete {src}: {exc}", stream=sys.stderr)
    elif mode == "hardlink":
        cmds.append(f"if [ -e {quoted_blob} ]; then ln -vf {quoted_blob} {quoted_src}; else echo {shlex.quote(f'[ERROR] CAS blob missing ({abs_blob}), refusing to hardlink {src}')} >&2; fi")
        msg = f"Duplicate found for {src}. Action: Hardlink" + (" [FORCED]" if force else " [SCRIPTED]")
        emit(f"[DEDUP:hardlink] {msg}")
        log_and_script("dedup", cmds, msg, repo_root)
        if force:
            if not os.path.exists(blob_path):
                err_msg = f"CAS blob missing ({abs_blob}), refusing to hardlink {src}"
                emit(f"[ERROR] {err_msg}", stream=sys.stderr)
                log_and_script("errors", [], err_msg, repo_root)
                return
            try:
                if os.path.lexists(src):
                    os.remove(src)
                os.link(blob_path, src)
            except OSError as exc:
                emit(
                    f"[WARN] Failed to hardlink {src} -> {blob_path}: {exc}",
                    stream=sys.stderr,
                )
    elif mode == "softlink":
        cmds.append(f"if [ -e {quoted_blob} ]; then ln -sfn {quoted_blob} {quoted_src}; else echo {shlex.quote(f'[ERROR] CAS blob missing ({abs_blob}), refusing to softlink {src}')} >&2; fi")
        msg = f"Duplicate found for {src}. Action: Softlink" + (" [FORCED]" if force else " [SCRIPTED]")
        emit(f"[DEDUP:softlink] {msg}")
        log_and_script("dedup", cmds, msg, repo_root)
        if force:
            if not os.path.exists(blob_path):
                err_msg = f"CAS blob missing ({abs_blob}), refusing to softlink {src}"
                emit(f"[ERROR] {err_msg}", stream=sys.stderr)
                log_and_script("errors", [], err_msg, repo_root)
                return
            try:
                if os.path.lexists(src):
                    os.remove(src)
                os.symlink(abs_blob, src)
            except OSError as exc:
                emit(
                    f"[WARN] Failed to softlink {src} -> {abs_blob}: {exc}",
                    stream=sys.stderr,
                )


###########################################################################################################################################


###########################################################################################################################################
@trace
def sidecar_write(sidecar_path, data, fmt="json"):

    if fmt == "json":
        ic(data)
        content = json.dumps(data, indent=2)
        atomic_write(sidecar_path, content, is_bytes=False)
    else:
        root = XmlTree.Element("entry")
        XmlTree.SubElement(root, "hash").text = data.get("hash", "")
        XmlTree.SubElement(root, "algorithm").text = data.get("algorithm", "")
        known_as = XmlTree.SubElement(root, "known_as")
        for inst_id, inst in data.get("instances", {}).items():
            inst_el = XmlTree.SubElement(known_as, "instance", id=inst_id)
            for k, v in inst.items():
                if isinstance(v, dict):
                    x_el = XmlTree.SubElement(inst_el, k)
                    for xk, xv in v.items():
                        XmlTree.SubElement(x_el, "xattr", name=xk).text = str(xv) if xv is not None else ""
                else:
                    XmlTree.SubElement(inst_el, k).text = "" if v is None else str(v)
        tree = XmlTree.ElementTree(root)
        XmlTree.indent(tree, space="  ")
        dirname = os.path.dirname(sidecar_path)
        with tempfile.NamedTemporaryFile("wb", dir=dirname, delete=False) as tf:
            tree.write(tf, encoding="utf-8", xml_declaration=True)
            temp_name = tf.name
        os.replace(temp_name, sidecar_path)


###########################################################################################################################################


###########################################################################################################################################
@trace
def sidecar_read(sidecar_path, fmt="json"):
    """
    Reads a Sidecar JSON or XML file.

    Parameters:
    - sidecar_path (str): The file system path to the Sidecar file.
    - fmt (str): The format of the Sidecar file, either 'json' or 'xml'.

    Returns:
    - dict: A dictionary containing the parsed data from the Sidecar file.
            If the file does not exist, returns None.
    """

    if not os.path.exists(sidecar_path):
        return None
    if fmt == "json":
        with open(sidecar_path, "r", encoding="utf-8") as f:
            return json.load(f)

    else:
        tree = XmlTree.parse(sidecar_path)
        root = tree.getroot()
        data = {
            "hash": root.findtext("hash", ""),
            "algorithm": root.findtext("algorithm", ""),
            "instances": {},
        }
        known_as = root.find("known_as")
        if known_as is not None:
            for inst in known_as.findall("instance"):
                inst_id = inst.get("id")
                inst_data = {}
                for child in inst:
                    if len(child.findall("xattr")) > 0:
                        inst_data[child.tag] = {x.get("name"): x.text for x in child.findall("xattr")}
                    elif child.tag in ("size", "mode"):
                        inst_data[child.tag] = int(child.text)
                    elif child.tag in (
                        "mtime",
                        "ctime",
                        "atime",
                        "birthtime",
                        "earliest_time",
                        "timedate_accessed",
                        "timedate_birthtime",
                        "timedate_creation",
                        "timedate_earliest",
                        "timedate_modified",
                    ):
                        if child.text is None or child.text in ("", "None"):
                            inst_data[child.tag] = None
                        else:
                            inst_data[child.tag] = float(child.text)
                    else:
                        inst_data[child.tag] = child.text or ""
                data["instances"][inst_id] = inst_data
        return data


###########################################################################################################################################


###########################################################################################################################################
@trace
def parse_user_choices():

    parser = argparse.ArgumentParser(description="ezCAS Storage Utility")
    parser.add_argument("repo", help="Path to CAS Repository")
    parser.add_argument("files", nargs="*", help="Files to ingest")
    parser.add_argument("-r", "--recursive", action="store_true", help="Recursive ingestion")
    parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Execute ingestion and dedup actions directly; by default only logs and creates ingest script",
    )
    parser.add_argument("--algo", choices=["sha256", "sha512"], default="sha512")
    parser.add_argument("--format", choices=["xml", "json"], default="xml")
    parser.add_argument("--suffix", default=".known-as")
    parser.add_argument(
        "--link-mode",
        choices=["reflink", "hardlink", "symlink", "copy", "move"],
        default="reflink",
    )
    parser.add_argument(
        "--dedup-mode",
        choices=["ignore", "delete", "hardlink", "softlink"],
        default="ignore",
    )
    parser.add_argument("--shard-depth", type=int, default=2)
    parser.add_argument("--migrate-shards", action="store_true")
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress normal status, command, and warning output across all modules",
    )
    parser.add_argument(
        "--resume",
        metavar="EPOCH_OR_LATEST",
        default=None,
        help="Resume an interrupted run by epoch ID or 'latest' (reuses its epoch logs/scripts and skips completed files)",
    )
    return parser.parse_args()


###########################################################################################################################################


###########################################################################################################################################
@trace
def get_safe_size(filepath):

    try:
        return os.path.getsize(filepath)
    except OSError:
        return 0


###########################################################################################################################################


###########################################################################################################################################
@trace
def group_and_sort_targets(targets, repo_root=None):
    """
    Groups target files by identical filesize and sorts the groups by size.
    Within each identical filesize group, files are sorted by their earliest
    timestamp (earliest created/modified first).
    Zero-byte filegroups are identified and skipped with appropriate logging.

    Args:
        targets (iterable): Iterable of file paths to group and sort.
        repo_root (str, optional): CAS repository root path for logging skipped files.

    Returns:
        list of tuple: A list of (filesize, list_of_filepaths) sorted by filesize ascending,
                       with files in each group sorted earliest timestamp first.
    """
    size_groups = {}
    for t in targets:
        if not os.path.isfile(t) or os.path.islink(t):
            continue
        sz = get_safe_size(t)
        size_groups.setdefault(sz, []).append(t)

    # Skip zero-byte filegroup
    if 0 in size_groups:
        zero_files = size_groups.pop(0)
        emit(f"[SKIP] Skipping {len(zero_files)} zero-byte file(s) in zero-size group")
        if repo_root:
            log_and_script(
                "skipped",
                [],
                f"Skipped zero size filegroup ({len(zero_files)} files):\n" + "\n".join(zero_files),
                repo_root,
            )

    def get_safe_origin_key(filepath):
        return build_origin_time_key(get_file_timestamps(filepath))

    sorted_groups = []
    for sz in sorted(size_groups.keys()):
        files = size_groups[sz]
        files.sort(key=get_safe_origin_key)
        sorted_groups.append((sz, files))

    return sorted_groups


###########################################################################################################################################


###########################################################################################################################################
def checkpoint_dir(repo_root, epoch=None):
    ep = TS_ScriptStart_Epoch if epoch is None else str(epoch)
    d = Path(repo_root) / logScriptPathName / ep
    d.mkdir(parents=True, exist_ok=True)
    return d


def checkpoint_write_manifest(repo_root, targets, args):
    d = checkpoint_dir(repo_root)
    manifest = {
        "epoch": TS_ScriptStart_Epoch,
        "iso": TS_ScriptStart_ISO,
        "link_mode": args.link_mode,
        "dedup_mode": args.dedup_mode,
        "force": bool(args.force),
        "targets": list(targets),
    }
    atomic_write(str(d / "manifest.json"), json.dumps(manifest, indent=2))


def checkpoint_append(repo_root, filepath, status, file_hash=None, error=None):
    d = checkpoint_dir(repo_root)
    record = {"path": filepath, "status": status}
    if file_hash:
        record["hash"] = file_hash
    if error:
        record["error"] = error
    with open(d / "completed.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def resolve_resume_epoch_dir(repo_root, resume_arg):
    base = Path(repo_root) / logScriptPathName
    if not base.is_dir():
        raise FileNotFoundError(f"No archived run directory found at {base}")
    if resume_arg == "latest":
        epoch_dirs = sorted(
            (p for p in base.iterdir() if p.is_dir() and p.name.isdigit()),
            key=lambda p: int(p.name),
        )
        if not epoch_dirs:
            raise FileNotFoundError(f"No previous epoch directories found under {base}")
        return epoch_dirs[-1]
    target_dir = base / str(resume_arg)
    if not target_dir.is_dir():
        raise FileNotFoundError(f"Epoch directory not found: {target_dir}")
    return target_dir


def load_resume_state(epoch_dir):
    """
    Loads manifest + completed checkpoint state from an epoch directory.
    Falls back to parsing legacy sorted-target-files / ingest / dedup / skipped
    logs if manifest.json does not exist (for runs interrupted before checkpointing).
    """
    manifest_path = epoch_dir / "manifest.json"
    completed_path = epoch_dir / "completed.jsonl"

    completed_paths = set()
    registered_blobs = set()
    manifest = None

    if manifest_path.is_file():
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        if completed_path.is_file():
            with open(completed_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("status") in ("ok", "skipped") and rec.get("path"):
                        completed_paths.add(rec["path"])
                    if rec.get("hash"):
                        registered_blobs.add(rec["hash"])
        return {
            "epoch": str(manifest.get("epoch", epoch_dir.name)),
            "iso": manifest.get("iso") or TS_ScriptStart_ISO,
            "targets": list(manifest.get("targets", [])),
            "completed_paths": completed_paths,
            "registered_blobs": registered_blobs,
            "link_mode": manifest.get("link_mode"),
            "dedup_mode": manifest.get("dedup_mode"),
            "force": manifest.get("force"),
        }

    # Legacy fallback: parse sorted-target-files and action logs in O(lines) time
    emit(f"[RESUME] No manifest.json in {epoch_dir}; parsing legacy logs...")
    targets = []
    iso = TS_ScriptStart_ISO
    sorted_logs = sorted((epoch_dir / "sorted-target-files").glob("*.log")) if (epoch_dir / "sorted-target-files").is_dir() else []
    if sorted_logs:
        log_name = sorted_logs[0].name
        if "__" in log_name:
            iso = log_name.split("__", 1)[0]
        for line in sorted_logs[0].read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s.startswith("[") and s.endswith("]") and ("'" in s or '"' in s):
                try:
                    parsed = ast.literal_eval(s)
                    if isinstance(parsed, list):
                        targets = [str(x) for x in parsed]
                except (SyntaxError, ValueError):
                    pass

    target_set = set(targets)
    emit(f"[RESUME] Loaded {len(targets)} target(s) from sorted-target-files; scanning phase logs...")

    def _mark_if_target(candidate):
        p = candidate.strip()
        if p in target_set:
            completed_paths.add(p)

    for phase in ("ingest", "dedup", "duplicates-with-earlier-origin", "skipped"):
        phase_dir = epoch_dir / phase
        if not phase_dir.is_dir():
            continue
        for lf in phase_dir.rglob("*.log"):
            with open(lf, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s:
                        continue
                    if phase == "ingest" and "Ingested new blob:" in s:
                        parts = s.split("Ingested new blob:", 1)[1].strip().split(" from ", 1)
                        if parts:
                            registered_blobs.add(parts[0].strip())
                        if len(parts) == 2:
                            p = parts[1].replace(" [FORCED]", "").replace(" [SCRIPTED]", "").strip()
                            _mark_if_target(p)
                    elif phase == "dedup":
                        if s.startswith("Duplicate found for ") and ". Action:" in s:
                            _mark_if_target(s[len("Duplicate found for ") :].split(". Action:", 1)[0])
                        elif s.startswith("Skipped dedup for ") and ": " in s:
                            _mark_if_target(s[len("Skipped dedup for ") :].split(": ", 1)[0])
                        elif s.startswith("Pruned ") and " from dedup:" in s:
                            _mark_if_target(s[len("Pruned ") :].split(" from dedup:", 1)[0])
                    elif phase == "duplicates-with-earlier-origin":
                        _mark_if_target(s)
                    elif phase == "skipped":
                        if s.startswith("Skipped zero size file: "):
                            _mark_if_target(s[len("Skipped zero size file: ") :])
                        else:
                            _mark_if_target(s)

    return {
        "epoch": epoch_dir.name,
        "iso": iso,
        "targets": targets,
        "completed_paths": completed_paths,
        "registered_blobs": registered_blobs,
        "link_mode": None,
        "dedup_mode": None,
        "force": None,
    }


@trace
def ingest_file_group(file_group, repo_root, cfg, args, registered_blobs=None):
    """
    Processes a group of files sharing identical filesize together,
    ordered by earliest timestamp first to optimize deduplication
    and discovery/storage of the earliest created file.

    Each file is isolated in a try/except block so an unexpected error on one
    file is logged to 'errors' and never aborts the rest of the run.
    """
    if not file_group:
        return

    log_and_script(
        "identical-filesize-group",
        [],
        f"Processing group with size {get_safe_size(file_group[0])} bytes ({len(file_group)} files):\n" + "\n".join(file_group),
        repo_root,
    )

    for target in file_group:
        try:
            file_hash = ingest_file(target, repo_root, cfg, args, registered_blobs=registered_blobs)
            checkpoint_append(
                repo_root,
                target,
                "ok" if file_hash else "skipped",
                file_hash=file_hash,
            )
        except Exception as exc:
            tb = traceback.format_exc()
            err_msg = f"Error processing {target}: {exc}\n{tb}"
            emit(f"[ERROR] Failed processing {target}: {exc}", stream=sys.stderr)
            log_and_script("errors", [], err_msg, repo_root)
            checkpoint_append(repo_root, target, "error", error=str(exc))


###########################################################################################################################################


###########################################################################################################################################
@trace
def main():
    global QUIET, TS_ScriptStart_Epoch, TS_ScriptStart_ISO

    args = parse_user_choices()
    QUIET = bool(args.quiet)
    cfg = load_or_init_config(args.repo, args)

    if args.migrate_shards:
        emit(f"[MIGRATE] Migrating shards in {args.repo} to depth {args.shard_depth}")
        shards_migrate(args.repo, args.shard_depth, args.format, args.suffix)
        cfg["shard_depth"] = args.shard_depth
        atomic_write(os.path.join(args.repo, CONFIG_FILE), json.dumps(cfg, indent=2))
        return

    if args.resume:
        epoch_dir = resolve_resume_epoch_dir(args.repo, args.resume)
        state = load_resume_state(epoch_dir)
        TS_ScriptStart_Epoch = state["epoch"]
        TS_ScriptStart_ISO = state["iso"]
        if state["link_mode"] is not None:
            args.link_mode = state["link_mode"]
        if state["dedup_mode"] is not None:
            args.dedup_mode = state["dedup_mode"]
        if state["force"] is not None:
            args.force = state["force"]

        completed = state["completed_paths"]
        remaining = [t for t in state["targets"] if t not in completed and os.path.isfile(t)]
        registered_blobs = set(state["registered_blobs"])

        emit(f"[RESUME] Resuming epoch {TS_ScriptStart_Epoch}: {len(completed)} completed, {len(remaining)} remaining")
        if not remaining:
            emit("[RESUME] Nothing left to process.")
            return

        # Preserve remaining order grouped by size
        grouped_targets = group_and_sort_targets(remaining, repo_root=args.repo)
        for size, file_group in grouped_targets:
            ingest_file_group(file_group, args.repo, cfg, args, registered_blobs=registered_blobs)
        return

    targets = set()
    for f in args.files:
        abs_f = os.path.abspath(f)
        if os.path.isdir(abs_f) and args.recursive:
            for root, dirs, filenames in os.walk(abs_f):
                if CAS_IGNORE_FILE in filenames or os.path.exists(os.path.join(root, CAS_IGNORE_FILE)):
                    marker = os.path.join(root, CAS_IGNORE_FILE)
                    msg = f"Skipped directory recursively due to {CAS_IGNORE_FILE}: {root} ({marker})"
                    emit(f"[SKIP:ignore] {msg}")
                    log_and_script("skipped", [], msg, args.repo)
                    dirs[:] = []
                    continue
                for fn in filenames:
                    targets.add(os.path.abspath(os.path.join(root, fn)))
        elif os.path.isfile(abs_f):
            if os.path.basename(abs_f) == CAS_IGNORE_FILE:
                msg = f"Skipped {CAS_IGNORE_FILE} marker file: {abs_f}"
                emit(f"[SKIP:ignore] {msg}")
                log_and_script("skipped", [], msg, args.repo)
                continue
            targets.add(abs_f)

    # Group and sort target files:
    # 1. Group targets having identical filesize
    # 2. Skip zero-byte filegroups
    # 3. Sort filegroups by filesize, and within each group sort earliest-first
    grouped_targets = group_and_sort_targets(targets, repo_root=args.repo)

    all_sorted_targets = []
    for _, file_group in grouped_targets:
        all_sorted_targets.extend(file_group)

    log_and_script(
        "sorted-target-files",
        [],
        f"{all_sorted_targets}",
        args.repo,
    )
    checkpoint_write_manifest(args.repo, all_sorted_targets, args)

    # Shared set to track blobs registered in current ingestion session
    registered_blobs = set()

    for size, file_group in grouped_targets:
        ingest_file_group(file_group, args.repo, cfg, args, registered_blobs=registered_blobs)


###########################################################################################################################################

###########################################################################################################################################
if __name__ == "__main__":
    main()
