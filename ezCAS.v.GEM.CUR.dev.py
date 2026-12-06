#!/usr/bin/env python3
# v ezCAS.v.GEM.0.1.002.py
# ruff:  noqa: F401 UP012
import argparse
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
import xml.etree.ElementTree as XmlTree
from datetime import date
from pathlib import Path

from icecream import ic
from tzlocal import get_localzone

ic.disable()


# TS_ScriptStart = datetime.datetime.now()
TS_ScriptStart = datetime.datetime.now(tz=get_localzone())
# DEBUG = True
DEBUG = False
CONFIG_FILE = ".CAS_datastore.config"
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
TS_ScriptStart_Epoch = get_TS_epoch()
TS_ScriptStart_DS_ISO = DS_get_FMT_ISO()
TS_ScriptStart_ISO = TS_get_FMT_ISO()
TS_ScriptStart_Full = f"{TS_ScriptStart_Epoch}_{TS_ScriptStart_ISO}"
logScriptPathName = "__archived_sets"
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
    log_file = Path(
        f"{repo_root}/{logScriptPathName}/{TS_ScriptStart_Epoch}/{action_type}/{TS_ScriptStart_ISO}__{safe_action_name}.log"
    )
    log_file.parent.mkdir(parents=True, exist_ok=True)

    script_file = Path(
        f"{repo_root}/{logScriptPathName}/{TS_ScriptStart_Epoch}/{action_type}/{TS_ScriptStart_ISO}__{safe_action_name}.sh"
    )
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


###########################################################################################################################################


###########################################################################################################################################
@trace
def metadata_extract_xattrs(filepath, encoding="text"):
    """
    Extracts and returns the raw extended attributes dump of a file using
    the system 'getfattr' utility with -d (--dump) and -e (--encoding).

    Args:
        filepath (str or Path): The path to the file.
        encoding (str): Encoding format ('text', 'hex', or 'base64').

    Returns:
        str: Raw stdout dump from getfattr, or empty string if unavailable/none.
    """
    try:
        res = subprocess.run(
            ["getfattr", "-d", "-e", encoding, str(filepath)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return ""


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
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout
    except (OSError, subprocess.SubprocessError):
        pass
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
def set_immutability(filepath, enable=True):

    flag = "+i" if enable else "-i"
    if sys.platform.startswith("linux"):
        for cmd in (["chattr", flag, filepath], ["sudo", "-n", "chattr", flag, filepath]):
            try:
                res = subprocess.run(
                    cmd,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if res.returncode == 0:
                    return
            except FileNotFoundError:
                continue


###########################################################################################################################################
@trace
def perform_link(src, dst, mode):

    if mode == "reflink":
        try:
            subprocess.run(
                ["cp", "-a", "--reflink=always", src, dst],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except subprocess.CalledProcessError:
            try:
                subprocess.run(
                    ["cp", "-a", src, dst],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            except (subprocess.CalledProcessError, FileNotFoundError):
                shutil.copy2(src, dst)
                return True
        except FileNotFoundError:
            shutil.copy2(src, dst)
            return True
    elif mode == "copy":
        try:
            subprocess.run(
                ["cp", "-a", src, dst],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            shutil.copy2(src, dst)
            return True
    elif mode == "move":
        try:
            subprocess.run(
                ["mv", "-f", src, dst],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            shutil.move(src, dst)
            return True
    elif mode == "hardlink":
        if os.path.lexists(dst):
            if os.path.exists(dst) and os.path.samefile(src, dst):
                return True
            os.unlink(dst)
        os.link(src, dst)
        return True
    elif mode == "symlink":
        if os.path.lexists(dst):
            os.unlink(dst)
        os.symlink(os.path.abspath(src), dst)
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
    file_hash = calculate_hash(src, cfg["algo"])
    shard_dir = get_shard_dir(repo_root, file_hash, cfg["shard_depth"])
    os.makedirs(shard_dir, exist_ok=True)
    blob_path = os.path.join(shard_dir, file_hash)
    sidecar_path = f"{blob_path}{cfg['suffix']}"
    meta = metadata_extract(src)
    inst_id = hashlib.new(
        cfg["algo"],
        f"{meta['path']}_{meta['timedate_modified']}_{meta['size']}".encode("utf-8"),
    ).hexdigest()

    #    print(f"Processing: {src} - {meta["size"]} \n")

    if meta["size"] == 0:
        print(f"Skipping: {src} because filesize is {meta['size']} \n")

        log_and_script(
            "skipped",
            [],
            f"Skipped zero size file: {src}",
            repo_root,
        )
        return
    else:
        ic(print(f"Processing: {src} - {meta['size']} \n"))
        sidecar_data = sidecar_read(sidecar_path, cfg["format"]) or {
            "hash": file_hash,
            "algorithm": cfg["algo"],
            "instances": {},
        }

        quoted_src = shlex.quote(src)
        quoted_blob = shlex.quote(blob_path)
        quoted_shard = shlex.quote(shard_dir)
        quoted_abs_src = shlex.quote(os.path.abspath(src))
        force = getattr(args, "force", False)

        is_registered = registered_blobs is not None and file_hash in registered_blobs
        blob_exists = os.path.lexists(blob_path) or is_registered

        if not blob_exists:
            sidecar_data["instances"][inst_id] = meta
            if registered_blobs is not None:
                registered_blobs.add(file_hash)

            cmds = [f"mkdir -p {quoted_shard}"]
            if args.link_mode == "reflink":
                cmds.append(
                    f"cp -a --reflink=always {quoted_src} {quoted_blob} 2>/dev/null || cp -a {quoted_src} {quoted_blob}"
                )
            elif args.link_mode == "copy":
                cmds.append(f"cp -a {quoted_src} {quoted_blob}")
            elif args.link_mode == "move":
                cmds.append(f"mv -f {quoted_src} {quoted_blob}")
            elif args.link_mode == "hardlink":
                cmds.append(f"ln {quoted_src} {quoted_blob}")
            elif args.link_mode == "symlink":
                cmds.append(f"ln -s {quoted_abs_src} {quoted_blob}")

            if args.link_mode != "symlink":
                cmds.append(f"chattr +i {quoted_blob} 2>/dev/null || true")

            sidecar_write(sidecar_path, sidecar_data, cfg["format"])
            log_and_script(
                "ingest",
                cmds,
                f"Ingested new blob: {file_hash} from {src}"
                + (" [FORCED]" if force else " [SCRIPTED]"),
                repo_root,
            )
            if force:
                perform_link(src, blob_path, args.link_mode)
                if args.link_mode != "symlink":
                    set_immutability(blob_path, True)
        else:
            existing_earliest_time = None
            if sidecar_data and "instances" in sidecar_data:
                inst_times = []
                for inst in sidecar_data["instances"].values():
                    t = (
                        inst.get("timedate_earliest")
                        or inst.get("timedate_birthtime")
                        or inst.get("timedate_modified")
                        or inst.get("earliest_time")
                        or inst.get("birthtime")
                        or inst.get("mtime")
                    )
                    if t is not None:
                        try:
                            inst_times.append(float(t))
                        except (TypeError, ValueError):
                            pass
                if inst_times:
                    existing_earliest_time = min(inst_times)
            if existing_earliest_time is None and os.path.exists(blob_path):
                existing_earliest_time = get_file_timestamps(blob_path)["earliest_time"]
            new_file_earliest = meta.get("timedate_earliest", meta["timedate_modified"])
            if existing_earliest_time is None:
                existing_earliest_time = new_file_earliest

            sidecar_data["instances"][inst_id] = meta

            replaced_origin = False
            if new_file_earliest < existing_earliest_time:
                replaced_origin = True
                origin_cmds = []
                if args.link_mode != "symlink":
                    origin_cmds.append(f"chattr -i {quoted_blob} 2>/dev/null || true")
                if args.link_mode == "reflink":
                    origin_cmds.append(
                        f"cp -a --reflink=always {quoted_src} {quoted_blob} 2>/dev/null || cp -a {quoted_src} {quoted_blob}"
                    )
                elif args.link_mode == "copy":
                    origin_cmds.append(f"cp -a {quoted_src} {quoted_blob}")
                elif args.link_mode == "move":
                    origin_cmds.append(f"mv -f {quoted_src} {quoted_blob}")
                elif args.link_mode == "hardlink":
                    origin_cmds.append(f"ln -f {quoted_src} {quoted_blob}")
                elif args.link_mode == "symlink":
                    origin_cmds.append(f"ln -sf {quoted_abs_src} {quoted_blob}")
                if args.link_mode != "symlink":
                    origin_cmds.append(f"chattr +i {quoted_blob} 2>/dev/null || true")

                log_and_script(
                    f"duplicates-with-earlier-origin//{file_hash}",
                    origin_cmds,
                    f"Updated origin for\n{file_hash} with\n {src}\n  -[existing earliest: {existing_earliest_time}]\n  -[new file earliest: {new_file_earliest}] ",
                    repo_root,
                )
                if force:
                    if args.link_mode != "symlink":
                        set_immutability(blob_path, False)
                    perform_link(src, blob_path, args.link_mode)
                    if args.link_mode != "symlink":
                        set_immutability(blob_path, True)

            sidecar_write(sidecar_path, sidecar_data, cfg["format"])
            if replaced_origin and args.link_mode == "symlink":
                log_and_script(
                    "dedup",
                    [],
                    f"Skipped dedup for {src}: blob symlink now points to this file as earliest origin",
                    repo_root,
                )
            else:
                handle_dedup(src, blob_path, args, repo_root)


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
                log_and_script(
                    "dedup",
                    [],
                    f"Skipped dedup for {src}: already references CAS blob {blob_path}",
                    repo_root,
                )
                return
        except OSError:
            pass

    if mode == "ignore":
        log_and_script(
            "dedup", [], f"Duplicate found for {src}. Action: Ignore", repo_root
        )
    elif mode == "delete":
        cmds.append(f"rm -vf {quoted_src}")
        log_and_script(
            "dedup",
            cmds,
            f"Duplicate found for {src}. Action: Delete"
            + (" [FORCED]" if force else " [SCRIPTED]"),
            repo_root,
        )
        if force:
            try:
                if os.path.lexists(src):
                    os.remove(src)
            except OSError:
                pass
    elif mode == "hardlink":
        cmds.append(f"ln -vf {quoted_blob} {quoted_src}")
        log_and_script(
            "dedup",
            cmds,
            f"Duplicate found for {src}. Action: Hardlink"
            + (" [FORCED]" if force else " [SCRIPTED]"),
            repo_root,
        )
        if force:
            try:
                if os.path.lexists(src):
                    os.remove(src)
                os.link(blob_path, src)
            except OSError:
                pass
    elif mode == "softlink":
        cmds.append(f"ln -sf {quoted_blob} {quoted_src}")
        log_and_script(
            "dedup",
            cmds,
            f"Duplicate found for {src}. Action: Softlink"
            + (" [FORCED]" if force else " [SCRIPTED]"),
            repo_root,
        )
        if force:
            try:
                if os.path.lexists(src):
                    os.remove(src)
                os.symlink(abs_blob, src)
            except OSError:
                pass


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
                        XmlTree.SubElement(x_el, "xattr", name=xk).text = (
                            str(xv) if xv is not None else ""
                        )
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
                        inst_data[child.tag] = {
                            x.get("name"): x.text for x in child.findall("xattr")
                        }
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
    parser.add_argument(
        "-r", "--recursive", action="store_true", help="Recursive ingestion"
    )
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
        print(f"Skipping {len(zero_files)} zero-byte file(s) in zero-size group\n")
        if repo_root:
            log_and_script(
                "skipped",
                [],
                f"Skipped zero size filegroup ({len(zero_files)} files):\n"
                + "\n".join(zero_files),
                repo_root,
            )

    def get_safe_earliest_time(filepath):
        return get_file_timestamps(filepath)["earliest_time"]

    sorted_groups = []
    for sz in sorted(size_groups.keys()):
        files = size_groups[sz]
        files.sort(key=get_safe_earliest_time)
        sorted_groups.append((sz, files))

    return sorted_groups


###########################################################################################################################################


###########################################################################################################################################
@trace
def ingest_file_group(file_group, repo_root, cfg, args, registered_blobs=None):
    """
    Processes a group of files sharing identical filesize together,
    ordered by earliest timestamp first to optimize deduplication
    and discovery/storage of the earliest created file.

    Args:
        file_group (list): List of file paths with identical size, sorted earliest first.
        repo_root (str): CAS repository root.
        cfg (dict): CAS configuration dict.
        args (Namespace): CLI parsed arguments.
        registered_blobs (set, optional): Set of blob hashes seen/registered in current session.
    """
    if not file_group:
        return

    log_and_script(
        "identical-filesize-group",
        [],
        f"Processing group with size {get_safe_size(file_group[0])} bytes ({len(file_group)} files):\n"
        + "\n".join(file_group),
        repo_root,
    )

    for target in file_group:
        ingest_file(target, repo_root, cfg, args, registered_blobs=registered_blobs)


###########################################################################################################################################


###########################################################################################################################################
@trace
def main():

    args = parse_user_choices()
    cfg = load_or_init_config(args.repo, args)

    if args.migrate_shards:
        shards_migrate(args.repo, args.shard_depth, args.format, args.suffix)
        cfg["shard_depth"] = args.shard_depth
        atomic_write(os.path.join(args.repo, CONFIG_FILE), json.dumps(cfg, indent=2))
        return

    targets = set()
    for f in args.files:
        if os.path.isdir(f) and args.recursive:
            for root, _, filenames in os.walk(f):
                for fn in filenames:
                    targets.add(os.path.abspath(os.path.join(root, fn)))
        elif os.path.isfile(f):
            targets.add(os.path.abspath(f))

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

    # Shared set to track blobs registered in current ingestion session
    registered_blobs = set()

    for size, file_group in grouped_targets:
        ingest_file_group(
            file_group, args.repo, cfg, args, registered_blobs=registered_blobs
        )


###########################################################################################################################################

###########################################################################################################################################
if __name__ == "__main__":
    main()
