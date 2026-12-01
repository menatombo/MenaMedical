"""Application-relative path resolution.

Every resource is resolved from the application root (the folder that contains
the ``mena_medical`` package), never from the current working directory, a user
profile, or a developer machine path. Only the writable data directory can be
relocated, via ``MENA_MEDICAL_DATA_DIR`` or the ``data_dir`` setting.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

DATA_DIR_ENV = "MENA_MEDICAL_DATA_DIR"
DEFAULT_DB_FILENAME = "mena_medical_dev.sqlite3"
SESSION_DB_FILENAME = "sessions.sqlite3"


def default_app_root() -> Path:
    """Folder that contains the ``mena_medical`` package (``.../MenaMedical``)."""
    return Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class AppPaths:
    root: Path
    data_dir: Path
    data_dir_source: str = "default"  # "default", "explicit", "env" or "settings"

    # Read-only, shipped resources -------------------------------------------
    @property
    def package_dir(self) -> Path:
        return Path(__file__).resolve().parent

    @property
    def migrations_dir(self) -> Path:
        return self.package_dir / "db" / "migrations"

    @property
    def knowledge_dir(self) -> Path:
        return self.root / "knowledge"

    @property
    def fixtures_dir(self) -> Path:
        return self.knowledge_dir / "fixtures"

    @property
    def reference_fixture_file(self) -> Path:
        return self.fixtures_dir / "synthetic_reference_fixtures.json"

    @property
    def pathway_fixture_file(self) -> Path:
        return self.fixtures_dir / "synthetic_assessment_pathways.json"

    @property
    def reference_link_fixture_file(self) -> Path:
        return self.fixtures_dir / "synthetic_reference_links.json"

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "settings.json"

    @property
    def local_settings_file(self) -> Path:
        # Matches the existing .gitignore pattern ``config/*.local.*``.
        return self.config_dir / "settings.local.json"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def default_model_file(self) -> Path:
        return self.models_dir / "gpt-oss-20b-GGUF" / "gpt-oss-20b-MXFP4.gguf"

    @property
    def runtime_dir(self) -> Path:
        return self.root / "runtime"

    # Writable ----------------------------------------------------------------
    @property
    def database_file(self) -> Path:
        return self.data_dir / DEFAULT_DB_FILENAME

    @property
    def session_database_file(self) -> Path:
        """Optional, opt-in session store; separate from the knowledge database.
        Created only when session persistence is enabled in config *and* consent is
        given in the startup prompt of the interactive app."""
        return self.data_dir / SESSION_DB_FILENAME

    @classmethod
    def discover(
        cls,
        root: Optional[os.PathLike | str] = None,
        data_dir: Optional[os.PathLike | str] = None,
        env: Optional[Mapping[str, str]] = None,
    ) -> "AppPaths":
        """Resolve paths. Precedence for the data dir: explicit argument,
        ``MENA_MEDICAL_DATA_DIR`` environment variable, then ``<root>/data``.
        Relative data dirs are resolved against the app root, not the CWD."""
        env = os.environ if env is None else env
        app_root = Path(root).resolve() if root is not None else default_app_root()
        if data_dir is not None:
            chosen, source = data_dir, "explicit"
        elif env.get(DATA_DIR_ENV):
            chosen, source = env.get(DATA_DIR_ENV), "env"
        else:
            chosen, source = None, "default"
        if chosen is None:
            resolved_data = app_root / "data"
        else:
            p = Path(chosen).expanduser()
            resolved_data = p if p.is_absolute() else (app_root / p)
        return cls(root=app_root, data_dir=resolved_data.resolve(), data_dir_source=source)

    def with_data_dir(self, data_dir: os.PathLike | str, source: str = "settings") -> "AppPaths":
        p = Path(data_dir).expanduser()
        p = p if p.is_absolute() else (self.root / p)
        return AppPaths(root=self.root, data_dir=p.resolve(), data_dir_source=source)
