"""Pure-Python, engine-decoupled project store and per-project cache management.

Zero Qt imports and zero engine/DSP/ML imports (stdlib only).
`config` and `db` are lazy-imported exclusively inside `default_store()`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any, Callable
import uuid

log = logging.getLogger("dotsengine.projects")

PROJECT_SCHEMA_VERSION = 1
_TEMP_PREFIX = ".tmp-"
_SAFE_ID_RE = re.compile(r"^[a-z0-9_-]+$")
_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")
_SAFE_SHA_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_HASH_CHUNK_BYTES = 1024 * 1024


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a compact human-readable string."""
    value = max(0, int(num_bytes))
    if value < 1024:
        return f"{value} B"
    for unit in ("KB", "MB", "GB", "TB"):
        value_f = value / 1024.0
        if value_f < 1024.0 or unit == "TB":
            if value_f >= 100.0:
                return f"{value_f:.0f} {unit}"
            if value_f >= 10.0:
                return f"{value_f:.1f} {unit}"
            return f"{value_f:.2f} {unit}"
        value = value_f  # type: ignore[assignment]
    return f"{int(num_bytes)} B"


def slugify_project_name(name: str) -> str:
    """Return a short lowercase ASCII slug derived from a project name."""
    raw = str(name or "").strip().lower()
    slug = _NON_SLUG_RE.sub("-", raw).strip("-")
    if not slug:
        return "project"
    return slug[:40].strip("-") or "project"


def safe_project_id(project_id: str) -> str:
    """Validate and return a safe project ID (only lowercase [a-z0-9_-])."""
    pid = str(project_id or "").strip()
    if not pid or ".." in pid or "/" in pid or "\\" in pid or not _SAFE_ID_RE.match(pid):
        raise ValueError(f"Unsafe or invalid project id: {project_id!r}")
    return pid


def _safe_sha(sha: str) -> str:
    s = str(sha or "").strip()
    if not s or ".." in s or "/" in s or "\\" in s or not _SAFE_SHA_RE.match(s):
        return ""
    return s


def _hash_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(_HASH_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _is_within(child: Path, root: Path) -> bool:
    try:
        child_res = child.resolve()
        root_res = root.resolve()
    except OSError:
        return False
    return child_res != root_res and root_res in child_res.parents


@dataclass
class Project:
    id: str
    name: str
    audio_path: str = ""
    song_sha: str = ""
    model_name: str = ""
    dynamic_stems: bool = True
    notes: str = ""
    created_at: str = ""
    updated_at: str = ""
    state: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": PROJECT_SCHEMA_VERSION,
            "id": safe_project_id(self.id),
            "name": str(self.name),
            "audio_path": str(self.audio_path or ""),
            "song_sha": str(self.song_sha or ""),
            "model_name": str(self.model_name or ""),
            "dynamic_stems": bool(self.dynamic_stems),
            "notes": str(self.notes or ""),
            "created_at": str(self.created_at or ""),
            "updated_at": str(self.updated_at or ""),
            "state": dict(self.state) if isinstance(self.state, dict) else {},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Project:
        if not isinstance(data, dict):
            raise ValueError("Project data must be a JSON object")
        pid = safe_project_id(str(data.get("id") or ""))
        name = str(data.get("name") or "").strip() or pid
        state = data.get("state")
        if not isinstance(state, dict):
            state = {}
        return cls(
            id=pid,
            name=name,
            audio_path=str(data.get("audio_path") or ""),
            song_sha=_safe_sha(str(data.get("song_sha") or "")),
            model_name=str(data.get("model_name") or ""),
            dynamic_stems=bool(data.get("dynamic_stems", True)),
            notes=str(data.get("notes") or ""),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            state=dict(state),
        )


@dataclass(frozen=True)
class ProjectCacheInfo:
    project_id: str
    song_sha: str
    directories: tuple[Path, ...]
    total_bytes: int
    file_count: int
    models: tuple[str, ...]

    @property
    def has_cache(self) -> bool:
        return bool(self.directories)


@dataclass(frozen=True)
class CacheDeleteResult:
    project_id: str
    song_sha: str
    removed_dirs: int
    freed_bytes: int
    db_rows_deleted: int
    errors: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.errors


class ProjectStore:
    """File-backed store for DotsEngine projects and per-project local cache cleanup."""

    def __init__(
        self,
        projects_dir: Path | str,
        cache_root: Path | str,
        *,
        db_delete_fn: Callable[[str], int] | None = None,
        db_lookup_hashes_fn: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.projects_dir = Path(projects_dir)
        self.cache_root = Path(cache_root)
        self._db_delete_fn = db_delete_fn
        self._db_lookup_hashes_fn = db_lookup_hashes_fn

    def _project_path(self, project_id: str) -> Path:
        pid = safe_project_id(project_id)
        return self.projects_dir / f"{pid}.json"

    def _write_atomic(self, target: Path, payload: dict[str, Any]) -> None:
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.projects_dir / f"{_TEMP_PREFIX}{target.stem}-{uuid.uuid4().hex[:8]}.json"
        data = json.dumps(payload, indent=2, sort_keys=False)
        try:
            tmp_path.write_text(data, encoding="utf-8")
            os.replace(tmp_path, target)
        except Exception:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass
            raise

    def list_projects(self) -> list[Project]:
        if not self.projects_dir.is_dir():
            return []
        found: list[Project] = []
        for entry in self.projects_dir.iterdir():
            if not entry.is_file() or entry.suffix.lower() != ".json":
                continue
            if entry.name.startswith(_TEMP_PREFIX):
                continue
            try:
                raw = json.loads(entry.read_text(encoding="utf-8"))
                found.append(Project.from_dict(raw))
            except Exception:
                log.warning("skipping unreadable project file: %s", entry, exc_info=True)
        found.sort(key=lambda p: p.name.lower())
        found.sort(key=lambda p: p.updated_at or p.created_at or "", reverse=True)
        return found

    def get_project(self, project_id: str) -> Project | None:
        try:
            path = self._project_path(project_id)
        except ValueError:
            return None
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return Project.from_dict(raw)
        except Exception:
            log.warning("failed to read project file: %s", path, exc_info=True)
            return None

    def create_project(
        self,
        name: str,
        *,
        audio_path: str = "",
        song_sha: str = "",
        model_name: str = "",
        dynamic_stems: bool = True,
        notes: str = "",
        state: dict[str, Any] | None = None,
    ) -> Project:
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("Project name cannot be blank")
        slug = slugify_project_name(clean_name)
        pid = f"{slug}-{uuid.uuid4().hex[:8]}"
        while self._project_path(pid).exists():
            pid = f"{slug}-{uuid.uuid4().hex[:8]}"
        now = _utc_now_iso()
        project = Project(
            id=pid,
            name=clean_name,
            audio_path=str(audio_path or ""),
            song_sha=_safe_sha(song_sha),
            model_name=str(model_name or ""),
            dynamic_stems=bool(dynamic_stems),
            notes=str(notes or ""),
            created_at=now,
            updated_at=now,
            state=dict(state) if isinstance(state, dict) else {},
        )
        self._write_atomic(self._project_path(project.id), project.to_dict())
        return project

    def save_project(self, project: Project, *, touch: bool = True) -> Project:
        pid = safe_project_id(project.id)
        project.id = pid
        if not project.created_at:
            project.created_at = _utc_now_iso()
        if touch or not project.updated_at:
            project.updated_at = _utc_now_iso()
        project.song_sha = _safe_sha(project.song_sha)
        self._write_atomic(self._project_path(pid), project.to_dict())
        return project

    def rename_project(self, project_id: str, new_name: str) -> Project:
        clean_name = str(new_name or "").strip()
        if not clean_name:
            raise ValueError("Project name cannot be blank")
        project = self.get_project(project_id)
        if project is None:
            raise FileNotFoundError(f"Project not found: {project_id!r}")
        project.name = clean_name
        return self.save_project(project, touch=True)

    def delete_project(
        self,
        project_id: str,
        *,
        delete_cache: bool = False,
    ) -> tuple[bool, CacheDeleteResult | None]:
        pid = safe_project_id(project_id)
        project = self.get_project(pid)
        cache_result: CacheDeleteResult | None = None
        if delete_cache and project is not None:
            cache_result = self.delete_project_cache(project, hash_file_if_needed=True)
        path = self._project_path(pid)
        if not path.is_file():
            return False, cache_result
        path.unlink()
        return True, cache_result

    def projects_sharing_sha(self, song_sha: str, *, exclude_id: str = "") -> list[Project]:
        target = _safe_sha(song_sha)
        if not target:
            return []
        shared: list[Project] = []
        for proj in self.list_projects():
            if exclude_id and proj.id == exclude_id:
                continue
            shas = self.resolve_project_shas(proj, hash_file_if_needed=False)
            if target in shas:
                shared.append(proj)
        return shared

    def resolve_project_shas(
        self,
        project: Project,
        *,
        hash_file_if_needed: bool = False,
    ) -> list[str]:
        shas: list[str] = []
        seen: set[str] = set()

        def _add(raw: Any) -> None:
            s = _safe_sha(str(raw or ""))
            if s and s not in seen:
                seen.add(s)
                shas.append(s)

        _add(project.song_sha)
        known = project.state.get("known_shas") if isinstance(project.state, dict) else None
        if isinstance(known, (list, tuple, set)):
            for item in known:
                _add(item)

        if not shas and project.audio_path and self._db_lookup_hashes_fn is not None:
            try:
                for item in self._db_lookup_hashes_fn(project.audio_path) or ():
                    _add(item)
            except Exception:
                log.warning("db hash lookup failed for %s", project.audio_path, exc_info=True)

        if not shas and hash_file_if_needed and project.audio_path:
            audio = Path(project.audio_path)
            if audio.is_file():
                try:
                    _add(_hash_file_sha256(audio))
                except OSError:
                    log.warning("failed to hash audio file %s", audio, exc_info=True)

        return shas

    def _dir_size_and_count(self, directory: Path) -> tuple[int, int]:
        total_bytes = 0
        file_count = 0
        for root, _dirs, files in os.walk(directory, followlinks=False):
            root_path = Path(root)
            for fname in files:
                fpath = root_path / fname
                try:
                    if fpath.is_symlink():
                        continue
                    total_bytes += fpath.stat().st_size
                    file_count += 1
                except OSError:
                    continue
        return total_bytes, file_count

    def inspect_cache(
        self,
        project: Project,
        *,
        hash_file_if_needed: bool = False,
    ) -> ProjectCacheInfo:
        shas = self.resolve_project_shas(project, hash_file_if_needed=hash_file_if_needed)
        primary_sha = shas[0] if shas else ""
        if not shas or not self.cache_root.is_dir():
            return ProjectCacheInfo(
                project_id=project.id,
                song_sha=primary_sha,
                directories=(),
                total_bytes=0,
                file_count=0,
                models=(),
            )

        matched_dirs: list[Path] = []
        matched_set: set[Path] = set()
        models_seen: list[str] = []
        models_set: set[str] = set()

        for model_dir in sorted(self.cache_root.iterdir(), key=lambda p: p.name):
            if not model_dir.is_dir() or model_dir.is_symlink():
                continue
            if not _is_within(model_dir, self.cache_root):
                continue

            model_matched = False
            for sha in shas:
                candidates: list[Path] = [model_dir / sha]
                for inc in sorted(model_dir.glob(f"{sha}.incomplete-*")):
                    candidates.append(inc)
                if len(sha) >= 16:
                    for tmp in sorted(model_dir.glob(f"{_TEMP_PREFIX}{sha[:16]}-*")):
                        candidates.append(tmp)
                for cand in candidates:
                    if not cand.exists() or cand.is_symlink() or not cand.is_dir():
                        continue
                    if not _is_within(cand, self.cache_root):
                        continue
                    try:
                        resolved = cand.resolve()
                    except OSError:
                        continue
                    if resolved in matched_set:
                        continue
                    matched_set.add(resolved)
                    matched_dirs.append(cand)
                    model_matched = True

            if model_matched and model_dir.name not in models_set:
                models_set.add(model_dir.name)
                models_seen.append(model_dir.name)

        total_bytes = 0
        file_count = 0
        for d in matched_dirs:
            b, c = self._dir_size_and_count(d)
            total_bytes += b
            file_count += c

        return ProjectCacheInfo(
            project_id=project.id,
            song_sha=primary_sha,
            directories=tuple(matched_dirs),
            total_bytes=total_bytes,
            file_count=file_count,
            models=tuple(models_seen),
        )

    def delete_project_cache(
        self,
        project: Project,
        *,
        hash_file_if_needed: bool = True,
    ) -> CacheDeleteResult:
        shas = self.resolve_project_shas(project, hash_file_if_needed=hash_file_if_needed)
        if shas and not project.song_sha:
            lookup_proj = Project(
                id=project.id,
                name=project.name,
                audio_path=project.audio_path,
                song_sha=shas[0],
                model_name=project.model_name,
                dynamic_stems=project.dynamic_stems,
                notes=project.notes,
                created_at=project.created_at,
                updated_at=project.updated_at,
                state=dict(project.state, known_shas=list(shas)),
            )
            info = self.inspect_cache(lookup_proj, hash_file_if_needed=False)
        else:
            info = self.inspect_cache(project, hash_file_if_needed=False)

        removed_dirs = 0
        freed_bytes = 0
        errors: list[str] = []

        for d in info.directories:
            if d.is_symlink() or not _is_within(d, self.cache_root):
                errors.append(f"Refused to remove unsafe path: {d}")
                continue
            dir_bytes, _ = self._dir_size_and_count(d)
            try:
                shutil.rmtree(d)
                removed_dirs += 1
                freed_bytes += dir_bytes
            except OSError as exc:
                errors.append(f"Could not remove {d}: {exc}")

        db_rows_deleted = 0
        if self._db_delete_fn is not None:
            for sha in shas:
                try:
                    db_rows_deleted += int(self._db_delete_fn(sha) or 0)
                except Exception as exc:
                    errors.append(f"Could not delete DB records for {sha[:12]}: {exc}")

        return CacheDeleteResult(
            project_id=project.id,
            song_sha=shas[0] if shas else "",
            removed_dirs=removed_dirs,
            freed_bytes=freed_bytes,
            db_rows_deleted=db_rows_deleted,
            errors=tuple(errors),
        )


def default_store() -> ProjectStore:
    """Build a ProjectStore wired to the default desktop config and SQLite DB."""
    import config
    import db

    return ProjectStore(
        config.PROJECTS_DIR,
        config.CACHE_ROOT,
        db_delete_fn=db.delete_song_records,
        db_lookup_hashes_fn=db.find_song_hashes_by_path,
    )
