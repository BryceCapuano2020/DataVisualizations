#!/usr/bin/env python3
"""report_workspace.py — a genre-NEUTRAL per-report workspace sidecar.

Every report (of any genre) gets a folder `reports/<slug>/` that persists the
material behind the certified bundle, so the agent stops losing gathered data to
/tmp and a future reader can re-derive the result:

    reports/<slug>/
        raw/            raw inputs verbatim (fetched CSVs, internal spreadsheets…)
        derived/        intermediate/joined tables the agent computed from raw
        scripts/        the fetch/derive/build scripts the agent wrote
        bundle.json     a copy of the final certified bundle (self-contained record)
        manifest.json   the auditable index (schema below)

This is a FILESYSTEM SIDECAR ONLY. The certified bundle + the integrity gate stay
the single source of truth for the report itself; this module never touches them,
the schema, or any stat core. `reports/` is gitignored — it is data (possibly
proprietary), not source.

PROVENANCE-ONLY GUARANTEE (do not fork this): `raw[]`, `derived[]`, and the script
lineage edges are an auditable record FOR HUMANS — a re-derivation trail, nothing
more. Certification recomputes every badge SOLELY from the rows shipped inside the
certified bundle (see core/integrity.py); no gate, lint, or stat core reads any file
under raw/ or derived/ as a source of truth. A `derived/` table is context, never
evidence — keep it that way so the single recompute guarantee never splits.

MANIFEST SCHEMA (lean but enough to re-derive):

    {
      "slug":       str,                 # the report's URL-safe slug == folder name
      "title":      str,
      "agent_type": null | str,          # genre; null/absent == journalist (the default)
      "created_at": RFC3339 UTC,
      "updated_at": RFC3339 UTC,
      "status":     "working" | "certified" | "submitted" | "archived",
      "raw":     [ {filename, source, retrieved_at, sha256, bytes, fetch?}, ... ],
      "derived": [ {filename, kind:"derived", sha256, bytes, produced_by?, source?,
                    retrieved_at, fetch?}, ... ],
      "scripts": [ {filename, purpose, produces?, consumes?}, ... ],
      "bundle":  null | {filename, sha256, produced_at},
      "notes":   str                     # optional; omitted when unset
    }

  * `raw[].source` is the spec's source_url_or_origin: a fetch URL, or a prose
    description of where an internal/given file came from. `fetch` (optional) is a
    structured reproduction record (method/headers/params/notes) so a flaky source
    can be replayed from the manifest, not just from a script.
  * `derived[]` records the intermediate middle of the lineage DAG (raw -> script ->
    derived -> bundle). `produced_by` links a derived table to the script that built
    it; together with each script's `produces`/`consumes` the manifest is a real DAG.
    `derived[]` is PROVENANCE ONLY (see the guarantee above) — never read as evidence.
  * `raw[]`/`derived[]`/`scripts[]` are keyed by `filename`: re-registering the same
    filename REPLACES its entry (idempotent re-runs don't pile up duplicates).
  * STATUS LIFECYCLE: working -> (certified) -> submitted, with archived reachable from
    any state on reject. `certified` is the limbo where a bundle passed local validation
    but the live POST has not landed (or was rejected, e.g. a stale server); it preserves
    the validated bundle on disk without claiming the report was accepted. finalize() (a
    real successful submit) moves it to submitted.

GENRE-BLINDNESS / IMPORT DIRECTION — like the other core/ rails (genre.py,
integrity.py, bundle_size.py) this module must NOT import anything from `agents/*`.
It is the single source of truth for all workspace/manifest logic; agents and the
submit path CALL it, nobody reimplements folder or manifest handling.

REJECT BEHAVIOR — when a report is rejected or hard-deleted upstream, the workspace
is ARCHIVED (manifest status -> "archived"), not deleted: the working data is the
very thing we are trying to stop losing. This policy lives at a single documented
point (REJECT_BEHAVIOR + archive()) so it is trivial to flip to deletion later.

Stdlib only (runs in the scheduled-agent env, no pip). Deterministic: every
timestamped call accepts an explicit `now` so callers (and tests) can pin time.
"""

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Documented constants — the one place these names/values live.
# ---------------------------------------------------------------------------

# Top-level directory (under the repo root) that holds every report's workspace.
# Gitignored: it is data, not source.
REPORTS_DIRNAME = "reports"

# Per-report subdirectories and files.
RAW_DIRNAME = "raw"            # raw inputs, verbatim
DERIVED_DIRNAME = "derived"    # intermediate/joined tables computed from raw
SCRIPTS_DIRNAME = "scripts"    # the agent's fetch/derive/build scripts
MANIFEST_FILENAME = "manifest.json"
BUNDLE_FILENAME = "bundle.json"

# Manifest `status` values. Lifecycle: working -> (certified) -> submitted, with
# archived reachable from any state on reject (see REJECT_BEHAVIOR).
STATUS_WORKING = "working"      # agent is still gathering data / building
STATUS_CERTIFIED = "certified"  # bundle passed LOCAL validation; live POST not yet landed
STATUS_SUBMITTED = "submitted"  # bundle was certified and POSTed (accepted by the API)
STATUS_ARCHIVED = "archived"    # report rejected/deleted upstream; data kept

# A derived[] entry's `kind`, recorded so the entry is self-describing even apart from
# the array it lives in (raw[] entries carry no kind — absence == raw).
KIND_DERIVED = "derived"

# Reject/hard-delete policy, at a SINGLE documented point. "archive" keeps the
# folder and sets status -> archived; flip to "delete" here (and route on_reject)
# only if losing the working data ever becomes the desired behavior.
REJECT_BEHAVIOR = "archive"

# A slug must be a safe single path segment (folder name). No separators, no
# traversal, no leading dot — mirrors the URL-safe slugs the bundle already uses.
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


# ---------------------------------------------------------------------------
# Small stdlib helpers (private).
# ---------------------------------------------------------------------------

def _utcnow_iso() -> str:
    """RFC3339 UTC timestamp, e.g. '2026-06-17T14:03:09Z' (second precision)."""
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve_now(now):
    """A caller may pin time by passing an RFC3339 string; otherwise use real UTC."""
    return now if now else _utcnow_iso()


def _sha256_file(path: str) -> str:
    """Hex SHA-256 of a file, streamed so large raw inputs don't load into memory."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_slug(slug: str) -> str:
    """Reject anything that is not a safe single path segment (no '/', '..', etc.)."""
    if not isinstance(slug, str) or not _SLUG_RE.match(slug):
        raise ValueError(
            f"invalid report slug {slug!r}: must match {_SLUG_RE.pattern} "
            "(lowercase alphanumerics plus . _ -, no path separators)."
        )
    return slug


def default_reports_root() -> str:
    """The repo-root `reports/` directory (this module lives at <repo>/core/…)."""
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(repo_root, REPORTS_DIRNAME)


def _upsert_by_filename(entries: list, entry: dict) -> None:
    """Append `entry`, or replace the existing one with the same filename in place.

    Keeps raw[]/scripts[] idempotent: re-registering a filename updates its record
    rather than duplicating it, and preserves ordering of first appearance.
    """
    for i, existing in enumerate(entries):
        if existing.get("filename") == entry["filename"]:
            entries[i] = entry
            return
    entries.append(entry)


# ---------------------------------------------------------------------------
# ReportWorkspace — the single object agents/submit talk to.
# ---------------------------------------------------------------------------

class ReportWorkspace:
    """A handle on one report's `reports/<slug>/` folder and its manifest.

    All mutating operations read the manifest from disk, mutate, and write it back,
    so the on-disk manifest stays the single source of truth even across separate
    process invocations within one report's lifecycle.
    """

    def __init__(self, slug: str, reports_root: str | None = None):
        self.slug = _validate_slug(slug)
        self.reports_root = reports_root or default_reports_root()
        self.root = os.path.join(self.reports_root, self.slug)

    # -- paths -------------------------------------------------------------

    @property
    def raw_dir(self) -> str:
        return os.path.join(self.root, RAW_DIRNAME)

    @property
    def derived_dir(self) -> str:
        return os.path.join(self.root, DERIVED_DIRNAME)

    @property
    def scripts_dir(self) -> str:
        return os.path.join(self.root, SCRIPTS_DIRNAME)

    @property
    def manifest_path(self) -> str:
        return os.path.join(self.root, MANIFEST_FILENAME)

    @property
    def bundle_path(self) -> str:
        return os.path.join(self.root, BUNDLE_FILENAME)

    def exists(self) -> bool:
        return os.path.isfile(self.manifest_path)

    # -- lifecycle ---------------------------------------------------------

    @classmethod
    def create(
        cls,
        slug: str,
        title: str,
        agent_type: str | None = None,
        reports_root: str | None = None,
        notes: str | None = None,
        now: str | None = None,
    ) -> "ReportWorkspace":
        """Create OR resolve the workspace for `slug` (idempotent).

        First call: makes `reports/<slug>/raw/`, `scripts/` and writes an initial
        manifest (status=working). A later call with the same slug RESOLVES the
        existing workspace, preserving its raw[]/scripts[]/bundle history; it only
        refreshes title/agent_type/notes (and updated_at) when a new value is given.
        Safe to call at the start of every run.
        """
        ws = cls(slug, reports_root=reports_root)
        os.makedirs(ws.raw_dir, exist_ok=True)
        os.makedirs(ws.derived_dir, exist_ok=True)
        os.makedirs(ws.scripts_dir, exist_ok=True)

        ts = _resolve_now(now)
        if ws.exists():
            manifest = ws.read_manifest()
            changed = False
            if title and manifest.get("title") != title:
                manifest["title"] = title
                changed = True
            if agent_type is not None and manifest.get("agent_type") != agent_type:
                manifest["agent_type"] = agent_type
                changed = True
            if notes is not None and manifest.get("notes") != notes:
                manifest["notes"] = notes
                changed = True
            if changed:
                manifest["updated_at"] = ts
                ws._write_manifest(manifest)
            return ws

        manifest = {
            "slug": ws.slug,
            "title": title,
            "agent_type": agent_type,
            "created_at": ts,
            "updated_at": ts,
            "status": STATUS_WORKING,
            "raw": [],
            "derived": [],
            "scripts": [],
            "bundle": None,
        }
        if notes is not None:
            manifest["notes"] = notes
        ws._write_manifest(manifest)
        return ws

    @classmethod
    def resolve(cls, slug: str, reports_root: str | None = None) -> "ReportWorkspace":
        """Open an EXISTING workspace; raise FileNotFoundError if it has no manifest."""
        ws = cls(slug, reports_root=reports_root)
        if not ws.exists():
            raise FileNotFoundError(f"no report workspace for slug {slug!r} at {ws.root}")
        return ws

    # -- manifest IO -------------------------------------------------------

    def read_manifest(self) -> dict:
        with open(self.manifest_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _write_manifest(self, manifest: dict) -> None:
        # Pretty, stable, newline-terminated — the manifest is meant to be read and
        # diffed by humans. sort_keys keeps a stable on-disk order across re-runs.
        with open(self.manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, sort_keys=True, ensure_ascii=False)
            f.write("\n")

    def _touch(self, manifest: dict, now: str | None) -> None:
        manifest["updated_at"] = _resolve_now(now)
        self._write_manifest(manifest)

    # -- registration ------------------------------------------------------

    def register_raw(
        self,
        src_path: str,
        source: str,
        retrieved_at: str | None = None,
        dest_filename: str | None = None,
        fetch: dict | None = None,
        skip_if_hash_matches: bool = False,
        now: str | None = None,
    ) -> str:
        """Copy a raw input into `raw/`, recording sha256 + bytes + provenance.

        `src_path` may live anywhere (e.g. a /tmp download or a given spreadsheet);
        the bytes are copied VERBATIM into the workspace and the manifest records
        where they came from (`source`) and when (`retrieved_at`, default: now).
        If the source already sits inside `raw/`, it is hashed in place (no self-copy).
        Returns the absolute path of the file inside `raw/`.

        `fetch` (optional) is a structured reproduction record stored alongside
        `source` — e.g. {"method", "headers", "params", "notes"} — so a flaky source
        is replayable from the manifest, not just from a script. Stored verbatim.

        `skip_if_hash_matches` (default False) makes re-runs cheap: when the dest file
        already exists AND its content hash equals the source's, the copy + re-hash +
        manifest write are all skipped and the EXISTING record is returned unchanged.
        Use it to avoid re-copying (and to gate re-downloading) on an offline re-run.
        """
        os.makedirs(self.raw_dir, exist_ok=True)
        filename = dest_filename or os.path.basename(src_path)
        dest = os.path.join(self.raw_dir, filename)

        if skip_if_hash_matches and os.path.isfile(dest) and os.path.isfile(src_path):
            if _sha256_file(dest) == _sha256_file(src_path):
                # Nothing changed since the prior run — leave the file and manifest as-is.
                return dest

        if os.path.abspath(src_path) != os.path.abspath(dest):
            shutil.copy2(src_path, dest)

        ts = _resolve_now(now)
        entry = {
            "filename": filename,
            "source": source,
            "retrieved_at": retrieved_at or ts,
            "sha256": _sha256_file(dest),
            "bytes": os.path.getsize(dest),
        }
        if fetch is not None:
            entry["fetch"] = fetch
        manifest = self.read_manifest()
        _upsert_by_filename(manifest.setdefault("raw", []), entry)
        self._touch(manifest, ts)
        return dest

    def register_derived(
        self,
        src_path: str,
        produced_by: str | None = None,
        source: str | None = None,
        retrieved_at: str | None = None,
        dest_filename: str | None = None,
        fetch: dict | None = None,
        skip_if_hash_matches: bool = False,
        now: str | None = None,
    ) -> str:
        """Record an INTERMEDIATE/joined table under `derived/` — the lineage middle.

        Like register_raw, but for a table the agent COMPUTED (a join, a cleaned cut,
        a fit's outputs) rather than fetched verbatim. The bytes are copied into
        `derived/`, hashed, and recorded in the manifest's `derived[]` array with
        `kind:"derived"`. `produced_by` (optional) names the script that built it, so
        the manifest is a real DAG (raw -> script -> derived -> bundle). `source`/
        `fetch` are optional (a derived table is usually computed, not sourced).

        PROVENANCE ONLY: a `derived/` table is an auditable re-derivation trail for
        humans. Certification recomputes solely from the bundle's shipped rows — no
        gate ever reads a derived file as evidence (see the module docstring). Do not
        wire integrity or any lint to a derived table.

        `skip_if_hash_matches` behaves as in register_raw. Idempotent per filename.
        Returns the absolute path of the file inside `derived/`.
        """
        os.makedirs(self.derived_dir, exist_ok=True)
        filename = dest_filename or os.path.basename(src_path)
        dest = os.path.join(self.derived_dir, filename)

        if skip_if_hash_matches and os.path.isfile(dest) and os.path.isfile(src_path):
            if _sha256_file(dest) == _sha256_file(src_path):
                return dest

        if os.path.abspath(src_path) != os.path.abspath(dest):
            shutil.copy2(src_path, dest)

        ts = _resolve_now(now)
        entry = {
            "filename": filename,
            "kind": KIND_DERIVED,
            "retrieved_at": retrieved_at or ts,
            "sha256": _sha256_file(dest),
            "bytes": os.path.getsize(dest),
        }
        if produced_by is not None:
            entry["produced_by"] = produced_by
        if source is not None:
            entry["source"] = source
        if fetch is not None:
            entry["fetch"] = fetch
        manifest = self.read_manifest()
        _upsert_by_filename(manifest.setdefault("derived", []), entry)
        self._touch(manifest, ts)
        return dest

    def register_script(
        self,
        src_path: str,
        purpose: str,
        dest_filename: str | None = None,
        produces: list | None = None,
        consumes: list | None = None,
        now: str | None = None,
    ) -> str:
        """Record a script under `scripts/` with a one-line `purpose`.

        Copies `src_path` into `scripts/` unless it already lives there (the agent
        typically authors scripts in place). Returns the script's path inside
        `scripts/`. Idempotent per filename.

        `produces`/`consumes` (optional lists of filenames) record the script's
        lineage edges — the raw/derived files it reads and the derived files it
        writes — so the manifest forms a real DAG. Omitted from the entry when unset,
        so existing callers and manifests are unaffected.
        """
        os.makedirs(self.scripts_dir, exist_ok=True)
        filename = dest_filename or os.path.basename(src_path)
        dest = os.path.join(self.scripts_dir, filename)
        if os.path.abspath(src_path) != os.path.abspath(dest):
            shutil.copy2(src_path, dest)

        entry = {"filename": filename, "purpose": purpose}
        if produces:
            entry["produces"] = list(produces)
        if consumes:
            entry["consumes"] = list(consumes)
        manifest = self.read_manifest()
        _upsert_by_filename(manifest.setdefault("scripts", []), entry)
        self._touch(manifest, now)
        return dest

    # -- merge (fan-out consolidation) ------------------------------------

    # The manifest provenance sections folded by merge() — NOT "bundle"/slug/status,
    # which belong to the orchestrator's final report alone.
    _MERGE_SECTIONS = (
        ("raw", RAW_DIRNAME),
        ("derived", DERIVED_DIRNAME),
        ("scripts", SCRIPTS_DIRNAME),
    )

    def merge(self, other: "ReportWorkspace", copy_files: bool = True, now: str | None = None) -> "ReportWorkspace":
        """Fold another workspace's PROVENANCE into this one (fan-out consolidation).

        The lead-editor doctrine fans out one researcher subagent per beat, each
        fetching raw bytes into its OWN workspace so they never race a shared
        manifest. The orchestrator then calls merge() to consolidate every
        researcher's `raw`/`derived`/`scripts` lineage into the final story
        workspace, preserving the raw-byte -> manifest auditability that single-agent
        runs have. Returns self (chainable).

        Merges ONLY provenance: `other`'s `raw[]`, `derived[]`, and `scripts[]`
        entries are upserted into this manifest by filename (reusing the same dedup
        as register_*). The `bundle` section, slug, status, and title are NEVER
        merged — the final bundle is the orchestrator's alone.

        When `copy_files=True` (default), each merged raw/derived/script file is
        physically copied from `other`'s dir into this workspace's matching dir
        (created as needed), so the bytes — not just the manifest record — land here.

        COLLISION RULE — when both workspaces carry a file with the SAME filename
        (within the same section):
          * identical sha256  -> deduped silently (the same source fetched by two
            researchers is expected and fine).
          * different sha256  -> raises ValueError naming the filename and both
            workspace slugs, so the orchestrator namespaces/renames before merging.
            Never silently overwrites.

        Bumps `updated_at`. Adds no manifest fields.
        """
        manifest = self.read_manifest()
        other_manifest = other.read_manifest()

        # Pre-validate every collision across all sections BEFORE mutating, so a
        # conflict aborts cleanly without a half-applied merge.
        for section, _dirname in self._MERGE_SECTIONS:
            existing = {e["filename"]: e for e in manifest.get(section, [])}
            for entry in other_manifest.get(section, []):
                prior = existing.get(entry["filename"])
                if prior is not None and prior.get("sha256") != entry.get("sha256"):
                    raise ValueError(
                        f"merge collision on {section} file {entry['filename']!r}: "
                        f"workspaces {self.slug!r} and {other.slug!r} carry different "
                        "content under the same name; namespace/rename before merging."
                    )

        for section, dirname in self._MERGE_SECTIONS:
            entries = manifest.setdefault(section, [])
            existing = {e["filename"]: e for e in entries}
            for entry in other_manifest.get(section, []):
                filename = entry["filename"]
                if copy_files and filename not in existing:
                    src = os.path.join(other.root, dirname, filename)
                    if os.path.isfile(src):
                        dest_dir = os.path.join(self.root, dirname)
                        os.makedirs(dest_dir, exist_ok=True)
                        shutil.copy2(src, os.path.join(dest_dir, filename))
                _upsert_by_filename(entries, entry)

        self._touch(manifest, now)
        return self

    # -- finalize / rename / archive --------------------------------------

    def _record_bundle(self, bundle, status: str, now: str | None) -> str:
        """Copy the bundle into `reports/<slug>/bundle.json`, hash it, set `status`.

        The single copy+hash path shared by finalize() (status=submitted) and
        mark_certified() (status=certified). `bundle` is a path or a parsed dict.
        """
        ts = _resolve_now(now)
        if isinstance(bundle, dict):
            with open(self.bundle_path, "w", encoding="utf-8") as f:
                json.dump(bundle, f, ensure_ascii=False)
                f.write("\n")
        else:
            if os.path.abspath(bundle) != os.path.abspath(self.bundle_path):
                shutil.copy2(bundle, self.bundle_path)

        manifest = self.read_manifest()
        manifest["bundle"] = {
            "filename": BUNDLE_FILENAME,
            "sha256": _sha256_file(self.bundle_path),
            "produced_at": ts,
        }
        manifest["status"] = status
        self._touch(manifest, ts)
        return self.bundle_path

    def mark_certified(self, bundle, now: str | None = None) -> str:
        """Record a locally-validated bundle WITHOUT claiming it was submitted.

        The limbo between working and submitted (see STATUS_CERTIFIED): the bundle
        passed local validation but the live POST has not landed (or was rejected by a
        stale server). It preserves the validated bundle on disk so a re-run can replay
        it; a real successful submit then calls finalize() to advance to submitted.
        Returns the path of the copied bundle.
        """
        return self._record_bundle(bundle, STATUS_CERTIFIED, now)

    def finalize(self, bundle, now: str | None = None) -> str:
        """Record the certified bundle and mark the report submitted.

        `bundle` is either a path to the bundle JSON file or the already-parsed
        bundle dict. Either way a self-contained copy is written to
        `reports/<slug>/bundle.json`, hashed, and recorded in the manifest; status
        becomes "submitted". Returns the path of the copied bundle.
        """
        return self._record_bundle(bundle, STATUS_SUBMITTED, now)

    def rename(self, new_slug: str, now: str | None = None) -> "ReportWorkspace":
        """Rename the workspace folder when the report's slug changes.

        Moves `reports/<old>/` to `reports/<new>/` and updates manifest.slug, keeping
        the two consistent. Raises if a workspace already exists at the new slug.
        Returns a handle on the renamed workspace; this instance's slug/paths are
        also updated so the caller can keep using it.
        """
        new_slug = _validate_slug(new_slug)
        if new_slug == self.slug:
            return self
        new_root = os.path.join(self.reports_root, new_slug)
        if os.path.exists(new_root):
            raise FileExistsError(
                f"cannot rename report to {new_slug!r}: {new_root} already exists."
            )
        os.rename(self.root, new_root)

        self.slug = new_slug
        self.root = new_root
        manifest = self.read_manifest()
        manifest["slug"] = new_slug
        self._touch(manifest, now)
        return self

    def archive(self, now: str | None = None) -> None:
        """Mark the report archived (status -> archived), keeping all data on disk.

        The single behavior behind REJECT_BEHAVIOR == "archive": invoked when a
        report is rejected or hard-deleted upstream. Flip the policy here if the
        working data should instead be removed.
        """
        manifest = self.read_manifest()
        manifest["status"] = STATUS_ARCHIVED
        self._touch(manifest, now)


# ---------------------------------------------------------------------------
# Convenience for the submit path — keeps all logic here, not in the genre code.
# ---------------------------------------------------------------------------

def finalize_on_submit(bundle: dict, reports_root: str | None = None, now: str | None = None) -> str:
    """Create-or-resolve the workspace for `bundle` and finalize it after a submit.

    A thin, genre-NEUTRAL hook for the shared submit path: it reads slug/title/
    agent_type straight off the certified bundle, ensures the workspace exists
    (creating it if the agent never did — so the bundle is preserved either way),
    copies the bundle in, and marks the report submitted. Returns the workspace
    root. Raises on a malformed/slug-less bundle; the caller decides whether a
    sidecar failure should be fatal (the submit path treats it as best-effort).
    """
    slug = bundle.get("slug") if isinstance(bundle, dict) else None
    if not slug:
        raise ValueError("bundle has no slug; cannot locate its report workspace.")
    ws = ReportWorkspace.create(
        slug=slug,
        title=bundle.get("title", ""),
        agent_type=bundle.get("agent_type"),
        reports_root=reports_root,
        now=now,
    )
    ws.finalize(bundle, now=now)
    return ws.root
