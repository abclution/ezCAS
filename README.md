# ezCAS

**ezCAS** is a Linux-focused Content-Addressable Storage (CAS) ingestion and deduplication utility designed for **maximum metadata preservation**, **earliest-origin tracking**, and **safe, auditable execution** (dry-run script generation by default, or direct execution with `--force`).


---

## Key Features

* **Content-Addressable Sharding**: Stores blobs by `sha512` (default) or `sha256` hash across configurable shard depths (`--shard-depth`), with live shard migration (`--migrate-shards`).
* **Safe-by-Default Execution**: By default, `ezCAS` writes sidecars and generates executable Bash scripts under `<repo>/__archived_sets/<epoch>/` without modifying source files. Pass `-f` / `--force` to execute operations directly.
* **Earliest-Origin Discovery**: Groups candidate files by size (skipping zero-byte groups) and sorts each group by earliest timestamp (`min(birthtime, ctime, mtime)`), ensuring the oldest copy becomes the canonical blob—even across multiple runs.
* **Full Metadata Preservation**: Uses native GNU/Linux filesystem utilities (`cp -a --reflink=always`, `cp -a`, `mv -f`, `getfattr`/`setfattr`, `getfacl`/`setfacl`) to preserve timestamps, permissions, ownership, extended attributes, and POSIX ACLs.
* **Rich Sidecar Provenance**: Records every known path, timestamp, mode, raw `getfattr -d` dumps (`text`, `hex`, `base64`), and raw `getfacl` dumps in XML or JSON sidecar files (default suffix `.known-as`).
* **Optional Immutability**: Attempts `chattr +i` on ingested non-symlink blobs (with automatic unlock/relock during earlier-origin replacement or shard migration).


---

## Requirements

* **Python 3.10+** with:
  * `icecream`
  * `tzlocal`
* **System Utilities (Linux)**:
  * `coreutils` (`cp`, `mv`, `ln`, `stat`)
  * `attr` (`getfattr`, `setfattr`) for extended attributes
  * `acl` (`getfacl`, `setfacl`) for POSIX ACLs
  * `e2fsprogs` (`chattr`) for optional blob immutability
* **Testing**: `pytest`


---

## Usage

```bash
python3 ezCAS.v.GEM.CUR.dev.py <repo> [files ...] [options]
```

### Common Examples

```bash
# 1. Dry-run / Scripted mode (default): inspect sidecars & generated .sh scripts before running
python3 ezCAS.v.GEM.CUR.dev.py /cas/repo /data/archive -r --link-mode reflink --dedup-mode softlink

# 2. Direct execution (--force) with CoW reflink ingest and hardlink deduplication
python3 ezCAS.v.GEM.CUR.dev.py /cas/repo /data/archive -r -f --link-mode reflink --dedup-mode hardlink

# 3. Initialize a JSON-sidecar SHA-256 repository with shard depth 3
python3 ezCAS.v.GEM.CUR.dev.py /cas/repo /data/files -r -f --algo sha256 --format json --shard-depth 3

# 4. Migrate an existing repository to a new shard depth
python3 ezCAS.v.GEM.CUR.dev.py /cas/repo --migrate-shards --shard-depth 3
```

### CLI Options

| Flag | Values / Default | Description |
|----|----|----|
| `repo` | *(required)* | Path to the CAS repository root. |
| `files` | *(0 or more)* | Files or directories to ingest. |
| `-r`, `--recursive` | `False` | Recursively walk directories passed in `files`. |
| `-f`, `--force` | `False` | Execute ingest and dedup actions directly. Without `-f`, only sidecars, logs, and `.sh` scripts are generated. |
| `--link-mode` | `reflink`, `copy`, `move`, `hardlink`, `symlink` | How the canonical blob is placed into the CAS. |
| `--dedup-mode` | `ignore`, `delete`, `hardlink`, `softlink` | Action taken on duplicate source files once a blob exists. |
| `--algo` | `sha256`, `sha512` | Hash algorithm (persisted in `.CAS_datastore.config`). |
| `--format` | `xml`, `json` | Sidecar format (persisted in `.CAS_datastore.config`). |
| `--suffix` | `.known-as` | Sidecar filename suffix (persisted in `.CAS_datastore.config`). |
| `--shard-depth` | `2` | Number of 2-hex-char directory levels (e.g., `ab/cd/<hash>`). |
| `--migrate-shards` | `False` | Re-shard existing blobs & sidecars to `--shard-depth` and update `.CAS_datastore.config`. |
| `-q`, `--quiet` | `False` | Suppress normal status, command, and warning output (including `chattr` warnings). Output is noisy by default. |

> \[!NOTE\]
> Repository settings (`algo`, `shard_depth`, `format`, `suffix`) are saved to `<repo>/.CAS_datastore.config` on first initialization and automatically enforced on subsequent runs so a repository stays internally consistent.


---

## Metadata Preservation & Empirical Results

To maximize internal filesystem metadata preserved on the **blob itself** (independent of the sidecar), we empirically benchmarked all copy/move/link methods on Linux (**ZFS** same-filesystem and **ZFS ↔ tmpfs** cross-filesystem) with historical nanosecond `mtime`/`atime`, custom mode (`0o640`), `user.*` extended attributes, and POSIX ACLs.

### Same Filesystem (e.g., `ZFS → ZFS`)

| Method | Inode | `birthtime` | `mtime` (ns) | `atime` (ns) | `ctime` | `mode` | `xattrs` | `uid`/`gid` (as root) |
|----|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `mv -f` / `os.rename` | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `os.link` / `ln` (hardlink) | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `cp -a --reflink=always` *(ezCAS)* | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `cp --reflink=always` *(without* `-a`) | ❌ | ❌ | **❌ LOST** | **❌ LOST** | ❌ | ✅ | **❌ LOST** | ❌ |
| `cp -a` *(ezCAS)* | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `shutil.copy2` | ❌ | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ❌ |
| `symlink` | *(n/a)* | *(n/a)* | *(n/a)* | *(n/a)* | *(n/a)* | *(n/a)* | *(n/a)* | *(n/a)* |

*(In* `symlink` mode, the original source file remains untouched with 100% of its metadata; the CAS entry is a symlink pointing to it.)

### Across Filesystem / Mount Boundaries (e.g., `ZFS ↔ tmpfs`)

| Method | Behavior | `birthtime` | `mtime` (ns) | `atime` (ns) | `ctime` | `mode` | `xattrs` | `uid`/`gid` (as root) |
|----|----|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| `hardlink` | ❌ Fails (`EXDEV`) | — | — | — | — | — | — | — |
| `reflink` | Falls back to `cp -a` | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `mv -f` *(ezCAS)* | Copy + unlink | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `shutil.move` | Copy + unlink | ❌ | ✅ | **⚠️ LOST (**`tmpfs→ZFS`) | ❌ | ✅ | ✅ | ❌ |
| `cp -a` *(ezCAS)* | Copy | ❌ | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ |
| `shutil.copy2` | Copy | ❌ | ✅ | **⚠️ LOST (**`tmpfs→ZFS`) | ❌ | ✅ | ✅ | ❌ |
| `symlink` | Works across mounts | *(orig)* | *(orig)* | *(orig)* | *(orig)* | *(orig)* | *(orig)* | *(orig)* |

### Key Metadata Design Decisions


1. **Always pass** `-a` with `--reflink=always`: Plain `cp --reflink=always` clones data blocks on CoW filesystems (ZFS/Btrfs/XFS) but drops `mtime`, `atime`, and `xattrs`. Using `cp -a --reflink=always` (falling back to `cp -a`) preserves all copyable metadata while keeping CoW block sharing.
2. **Native** `cp -a` / `mv -f` over `shutil.copy2` / `shutil.move`: Python's `shutil.copy2` never calls `chown` (losing `uid`/`gid` when run as root) and can clobber `atime` across `tmpfs → ZFS`. Using `cp -a` and `mv -f` in both `--force` and generated `.sh` scripts maximizes metadata fidelity and ensures **exact parity** between scripted and forced runs.
3. **Linux Kernel Ceiling (**`birthtime` & `ctime`): Linux provides no userspace syscall to set `birthtime` or `ctime`. Only **same-FS** `move` and **same-FS** `hardlink` preserve `birthtime` on the blob itself (and `ctime` always updates when a link or rename occurs). Any copy or cross-FS move creates a new inode, which is why the sidecar always records all timestamps.


---

## Sidecar Xattrs & ACLs (Raw Dump & Restore)

Rather than parsing or splitting extended attributes and ACLs during ingestion, `ezCAS` delegates strictly to the native filesystem utilities and stores their complete dumps verbatim in each sidecar instance:

* **Extended Attributes (**`getfattr`):
  * `xattrs_text`: `getfattr -d -e text <file>`
  * `xattrs_hex`: `getfattr -d -e hex <file>`
  * `xattrs_base64`: `getfattr -d -e base64 <file>`
* **POSIX ACLs (**`getfacl`):
  * `acls`: `getfacl <file>`

Restore helpers are provided directly in [ezCAS.v.GEM.CUR.dev.py](ezCAS.v.GEM.CUR.dev.py):

* `metadata_restore_xattrs(filepath, xattrs_dump)` — rewrites the `# file:` header to the target path and restores via `setfattr --restore=-`.
* `metadata_restore_acls(filepath, acls_dump)` — writes the dump to a temporary file and restores via `setfacl --set-file=<tmpfile> <filepath>`.


---

## Link Mode × Dedup Mode Matrix

For two identical files `A` (older, canonical origin) and `B` (newer, duplicate):

| `--link-mode` (for `A` → `blob`) | `dedup=ignore` (on `B`) | `dedup=delete` (on `B`) | `dedup=hardlink` (on `B`) | `dedup=softlink` (on `B`) |
|----|----|----|----|----|
| `reflink` | `A` intact, `blob` CoW clone (or `cp -a`), `B` intact | `A` intact, `blob` exists, `B` deleted | `A` intact, `B` shares inode with `blob` | `A` intact, `B` → symlink to `blob` |
| `copy` | `A` intact, `blob` independent copy, `B` intact | `A` intact, `blob` exists, `B` deleted | `A` intact, `B` shares inode with `blob` | `A` intact, `B` → symlink to `blob` |
| `move` | `A` moved to `blob`, `B` intact | `A` moved to `blob`, `B` deleted | `A` moved to `blob`, `B` shares inode with `blob` | `A` moved to `blob`, `B` → symlink to `blob` |
| `hardlink` | `A` & `blob` share inode, `B` intact | `A` & `blob` share inode, `B` deleted | `A`, `B`, `blob` all share same inode | `A` & `blob` share inode, `B` → symlink to `blob` |
| `symlink` | `blob` → `A`, `B` intact | `blob` → `A`, `B` deleted | `B` hardlinked to the `blob` symlink | `blob` → `A`, `B` → `blob` (chained symlink) |

### Edge-Case Combos & Implemented Safeguards

| Edge Case / Hazard | Risk Without Safeguard | Implemented Workaround in `ezCAS` |
|----|----|----|
| **Earlier-origin duplicate** (`Run 1: A`, `Run 2: C` older than `A`) + any `--dedup-mode` | Running `dedup.sh` before `duplicates-with-earlier-origin.sh` could delete `C` before its earlier metadata is captured; running `duplicates-with-earlier-origin.sh` first in `move` mode would leave `dedup.sh` failing with missing-file errors; in `symlink` mode it would create dangling/circular symlinks. | Earlier-origin files are **pruned from regular `dedup`** (treated consistently with initial origin ingestion). All earlier-origin updates in a run are written to a **single unified** `duplicates-with-earlier-origin` log and `.sh` script. |
| **Non-root / unsupported FS `chattr` failures** | `chattr +i/-i` requires root/sudo and previously failed silently with stderr hidden. | Output is **noisy by default**: `ezCAS` (and generated `.sh` scripts) explicitly warn on `stderr` when `chattr` cannot be applied. Pass `-q` / `--quiet` to suppress output across all modules. |
| **Idempotent re-run on already-hardlinked sources** (`hardlink` + `dedup=delete`) | Re-ingesting a file that already shares an inode with `blob` could delete the source file. | `handle_dedup` checks `os.path.samefile(src, blob_path)` and skips destructive dedup if `src` already references the CAS blob. |
| **Duplicate relative & absolute CLI paths** (`./file` and `/abs/path/file`) | Same file processed twice in one run, treating the second path as a duplicate of itself. | All target paths are normalized with `os.path.abspath()` before deduplicating the target set. |
| **Zero-byte files & symlink inputs** | Polluting CAS with empty blobs or following symlinks into loops. | Zero-byte files are skipped as a group and logged under `skipped`; symlink inputs are skipped via `os.path.islink()`. |
| **Shard migration (**`--migrate-shards`) | Walking the entire repo would accidentally migrate log and `.sh` files inside `__archived_sets/`. | `shards_migrate()` prunes `__archived_sets` during `os.walk()`. |
| **Special characters in filenames** | Spaces, quotes, `$var`, or Unicode breaking generated `.sh` scripts. | All paths in generated scripts are quoted via `shlex.quote()` and symlinks use `os.path.abspath()`. |
| **Nested log action names** (`duplicates-with-earlier-origin//<hash>`) | Using raw `action_type` in the filename created unintended extra subdirectories. | `log_and_script()` sanitizes `/` in the log/script filename while preserving clean directory grouping. |


---

## Testing & Validation

The project includes an 82-test `pytest` suite in [tests/test_ezcas.py](tests/test_ezcas.py) covering:

* All **40** `link-mode` (5) × `dedup-mode` (4) × `force`/`scripted` (2) combinations (including executing generated `.sh` scripts and verifying parity with `--force`).
* All **16** multi-run earlier-origin replacement combinations, plus unified earlier-origin script generation and order-independent `dedup.sh` / `duplicates-with-earlier-origin.sh` execution.
* Noisy default output (including `chattr` warnings) vs `-q` / `--quiet` suppression.
* Input discovery (`-r`, non-recursive, symlinks, zero-byte files, duplicate normalized paths, special/Unicode filenames).
* ZFS `reflink` metadata preservation, XML/JSON sidecar round-trips, and `setfattr`/`setfacl` restore validation.
* Algorithm (`sha256`/`sha512`), shard depth (`0–3`), `.CAS_datastore.config` persistence, and `--migrate-shards`.

### Running the Suite

```bash
# Run all 82 tests with verbose output
pytest -v tests/test_ezcas.py

# Filter to specific scenarios by keyword
pytest -v tests/test_ezcas.py -k "symlink"
pytest -v tests/test_ezcas.py -k "earlier_origin"
pytest -v tests/test_ezcas.py -k "xattrs"

# Stop on first failure and show stdout/stderr
pytest -x -s tests/test_ezcas.py
```


