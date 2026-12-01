"""Application service wiring and startup degradation logic.

Startup never requires a model, runtime, network or account. Failure order:
1. Open (or create) the database in the writable data dir and migrate it.
2. If that fails (read-only folder, damaged file, newer schema), use an
   in-memory database rebuilt from the shipped fixtures. Damaged files are
   left untouched for inspection, never deleted.
3. If fixtures or migrations themselves are missing or invalid, the app still
   starts and reports that reference content is unavailable.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from typing import List, Optional

from . import APP_NAME, APP_VERSION, BUILD_KIND
from .assessment.engine import AssessmentEngine
from .config import ContentGate, Settings, load_settings
from .content.repository import ContentRepository
from .db.connection import MEMORY, open_database
from .db.fixtures import load_synthetic_fixtures
from .db.migrations import migrate
from .errors import MenaMedicalError, SessionStoreError
from .inference.adapter import InferenceAdapter, build_inference_adapter
from .paths import AppPaths


@dataclass
class StatusReport:
    reference_ready: bool = False
    reference_detail: str = "Not started."
    database_location: str = "none"  # "file", "memory" or "none"
    search_mode: str = "none"
    content_class: str = "synthetic"
    development_build: bool = True
    warnings: List[str] = field(default_factory=list)
    session_persistence: str = "Session persistence: off (sessions are kept only in memory)."

    def summary(self) -> str:
        if not self.reference_ready:
            return f"Reference: unavailable \u2014 {self.reference_detail}"
        where = "temporary in-memory copy" if self.database_location == "memory" else "local database"
        search = "full-text search" if self.search_mode == "fts5" else "basic search"
        label = "synthetic test content" if self.content_class == "synthetic" else "approved content"
        return f"Reference: ready ({label}, {search}, {where})"


class AppServices:
    def __init__(self, paths: AppPaths, settings: Settings, gate: ContentGate,
                 conn: Optional[sqlite3.Connection], repository: Optional[ContentRepository],
                 engine: Optional[AssessmentEngine], inference: InferenceAdapter, status: StatusReport):
        self.paths = paths
        self.settings = settings
        self.gate = gate
        self.conn = conn
        self.repository = repository
        self.engine = engine
        self.inference = inference
        self.status = status
        self.app_name = APP_NAME
        self.app_version = APP_VERSION
        self.build_kind = BUILD_KIND
        self.session_store = None  # created only after config *and* on-screen opt-in

    # -- optional session persistence (off by default) ------------------------------
    @property
    def session_persistence_allowed(self) -> bool:
        """True only if config allows it and assessments are available. Allowing
        is not enabling: the operator must still opt in on screen."""
        return bool(self.settings.session_persistence_enabled and self.engine is not None
                    and self.repository is not None)

    def _open_session_store(self, create: bool):
        from .sessions import SessionStore
        return SessionStore.open(self.paths.session_database_file, self.engine,
                                 self.repository.pathway_definition_sha256, content_class=self.gate.content_class,
                                 retention_days=self.settings.session_retention_days, create=create)

    def enable_session_persistence(self) -> str:
        """Called only after the on-screen opt-in. Returns a message; raises
        SessionStoreError (the session simply stays in memory)."""
        if not self.session_persistence_allowed:
            raise SessionStoreError("Session persistence is disabled in the configuration.")
        if self.session_store is None:
            self.session_store = self._open_session_store(create=True)
        return (f"Test sessions will be saved on this computer for up to {self.settings.session_retention_days} "
                "days, unless deleted sooner.")

    def disable_session_persistence(self) -> None:
        if self.session_store is not None:
            self.session_store.close()
            self.session_store = None

    def _housekeep_sessions(self) -> None:
        """Purge expired saved sessions at startup, even if persistence is now
        disabled in config, so nothing is retained indefinitely. Never creates a
        store; a damaged or incompatible store is reported and left untouched."""
        if self.engine is None or self.repository is None or not self.paths.session_database_file.exists():
            return
        try:
            store = self._open_session_store(create=False)
        except SessionStoreError as exc:
            self.status.warnings.append(f"Saved sessions are unavailable: {exc}")
            return
        try:
            removed = store.purge_expired()
            if removed:
                self.status.warnings.append(f"{removed} expired saved session(s) were deleted.")
        except SessionStoreError as exc:
            self.status.warnings.append(f"Saved sessions are unavailable: {exc}")
        finally:
            store.close()

    @classmethod
    def create(cls, paths: Optional[AppPaths] = None, settings: Optional[Settings] = None,
               use_fts: Optional[bool] = None, force_memory: bool = False) -> "AppServices":
        if paths is None:
            paths = AppPaths.discover()
        if settings is None:
            settings = load_settings(paths.settings_file, paths.local_settings_file)
        status = StatusReport(warnings=list(settings.warnings))
        if settings.data_dir and paths.data_dir_source == "default":
            # The settings file applies only when no explicit or environment override was given.
            paths = paths.with_data_dir(settings.data_dir)
        gate = ContentGate.from_settings(settings)
        status.content_class = gate.content_class
        status.development_build = gate.development_labeling_required
        if gate.reason and "enforced" in gate.reason:
            status.warnings.append(gate.reason)

        conn, location = None, "none"
        if not force_memory:
            try:
                conn = open_database(paths.database_file)
                migrate(conn, paths.migrations_dir)
                location = "file"
            except (MenaMedicalError, sqlite3.Error, OSError):
                if conn is not None:
                    conn.close()
                conn = None
                status.warnings.append(
                    "The local database could not be used; a temporary in-memory copy was built instead.")
        if conn is None:
            try:
                conn = open_database(MEMORY)
                migrate(conn, paths.migrations_dir)
                location = "memory"
            except (MenaMedicalError, sqlite3.Error, OSError):
                conn = None
                status.reference_detail = "the knowledge schema could not be prepared."

        repository = engine = None
        if conn is not None:
            try:
                if gate.is_synthetic:
                    load_synthetic_fixtures(conn, paths.reference_fixture_file, paths.pathway_fixture_file,
                                            links_file=paths.reference_link_fixture_file)
                repository = ContentRepository(conn, gate, use_fts=use_fts)
                repository.rebuild_search_index()
                engine = AssessmentEngine(repository.load_pathway_for_engine, repository.pathway_status)
                status.reference_ready = True
                status.reference_detail = "Reference content loaded."
                status.search_mode = repository.search_mode
                status.database_location = location
            except (MenaMedicalError, sqlite3.Error, OSError) as exc:
                repository = engine = None
                status.reference_detail = f"reference content could not be loaded ({type(exc).__name__})."
                status.database_location = location

        inference = build_inference_adapter(paths.default_model_file, settings.ai_assistant_enabled)
        if settings.session_persistence_enabled:
            status.session_persistence = (
                "Session persistence: allowed by configuration; off until the operator opts in on screen "
                f"(retention {settings.session_retention_days} days).")
        services = cls(paths, settings, gate, conn, repository, engine, inference, status)
        services._housekeep_sessions()
        return services

    def close(self) -> None:
        try:
            self.disable_session_persistence()
            self.inference.shutdown()
        finally:
            if self.conn is not None:
                self.conn.close()
                self.conn = None
