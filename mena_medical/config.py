"""Settings loading and the content gate.

Fail-closed rules
-----------------
* A missing, empty, unreadable or malformed settings file yields defaults.
* The default (and any missing or unrecognised value) is SYNTHETIC-ONLY,
  development-labelled mode.
* Clinical content can be enabled only when ALL of the following hold:
  the build declares clinical support (``CLINICAL_CONTENT_SUPPORTED``, False in
  this prototype), ``content_channel`` is exactly the string ``"clinical"``,
  ``clinical_release_id`` is a non-empty string, and
  ``clinical_content_acknowledged`` is the JSON boolean ``true``.
* Environment variables cannot change the content channel.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import CLINICAL_CONTENT_SUPPORTED

CHANNEL_SYNTHETIC = "synthetic"
CHANNEL_CLINICAL = "clinical"

ALLOWED_SETTINGS = {
    "content_channel": str,
    "clinical_release_id": str,
    "clinical_content_acknowledged": bool,
    "data_dir": str,
    "font_scale": (int, float),
    "ai_assistant_enabled": bool,
    "session_persistence_enabled": bool,
    "session_retention_days": int,
}

# Session persistence is off by default (session-only). Enabling it here only
# *allows* it: the interactive app then asks for consent at every startup
# (decline is the default) and headless commands never save.
# Retention, approved by the technical lead: default 7 days, maximum 30 days.
# Out-of-range or non-integer values are rejected (warning) and the default is used.
DEFAULT_SESSION_RETENTION_DAYS = 7
MAX_SESSION_RETENTION_DAYS = 30  # no automatic indefinite retention

MAX_SETTINGS_BYTES = 64 * 1024


@dataclass(frozen=True)
class Settings:
    content_channel: str = CHANNEL_SYNTHETIC
    clinical_release_id: Optional[str] = None
    clinical_content_acknowledged: bool = False
    data_dir: Optional[str] = None
    font_scale: float = 1.0
    # Reserved. Local inference is not wired in this build; the value is read
    # only so that it can be reported, never to start a model.
    ai_assistant_enabled: bool = False
    session_persistence_enabled: bool = False
    session_retention_days: int = DEFAULT_SESSION_RETENTION_DAYS
    warnings: Tuple[str, ...] = field(default_factory=tuple)


def _read_json_object(path: Path, warnings: List[str]) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        if path.stat().st_size > MAX_SETTINGS_BYTES:
            warnings.append(f"Settings file {path.name} is too large and was ignored.")
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        warnings.append(f"Settings file {path.name} could not be read and was ignored.")
        return {}
    if not isinstance(data, dict):
        warnings.append(f"Settings file {path.name} is not a JSON object and was ignored.")
        return {}
    return data


def parse_settings(raw: Dict[str, Any], warnings: Optional[List[str]] = None) -> Settings:
    warnings = list(warnings or [])
    clean: Dict[str, Any] = {}
    for key, value in raw.items():
        if key.startswith("_"):
            continue  # comment keys such as "_comment"
        expected = ALLOWED_SETTINGS.get(key)
        if expected is None:
            warnings.append(f"Unknown setting '{key}' was ignored.")
            continue
        # bool is a subclass of int; never accept a bool where a number is wanted
        # and never accept a non-bool (e.g. the string "true") where a bool is wanted.
        if expected is bool:
            ok = isinstance(value, bool)
        elif expected is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        elif expected == (int, float):
            ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        else:
            ok = isinstance(value, expected)
        if not ok:
            warnings.append(f"Setting '{key}' has the wrong type and was ignored.")
            continue
        clean[key] = value

    channel = clean.get("content_channel", CHANNEL_SYNTHETIC)
    if channel not in (CHANNEL_SYNTHETIC, CHANNEL_CLINICAL):
        warnings.append("Unrecognised content_channel; using synthetic development content.")
        channel = CHANNEL_SYNTHETIC
    release = clean.get("clinical_release_id")
    if release is not None and not release.strip():
        release = None
    scale = float(clean.get("font_scale", 1.0))
    if not (0.75 <= scale <= 2.5):
        warnings.append("font_scale out of range (0.75-2.5); using 1.0.")
        scale = 1.0
    retention = clean.get("session_retention_days", DEFAULT_SESSION_RETENTION_DAYS)
    if not (1 <= retention <= MAX_SESSION_RETENTION_DAYS):
        warnings.append(f"session_retention_days out of range (1-{MAX_SESSION_RETENTION_DAYS}); "
                        f"using {DEFAULT_SESSION_RETENTION_DAYS}.")
        retention = DEFAULT_SESSION_RETENTION_DAYS
    return Settings(
        content_channel=channel,
        clinical_release_id=release,
        clinical_content_acknowledged=clean.get("clinical_content_acknowledged", False),
        data_dir=clean.get("data_dir"),
        font_scale=scale,
        ai_assistant_enabled=clean.get("ai_assistant_enabled", False),
        session_persistence_enabled=clean.get("session_persistence_enabled", False),
        session_retention_days=retention,
        warnings=tuple(warnings),
    )


def load_settings(settings_file: Path, local_settings_file: Optional[Path] = None) -> Settings:
    """Load ``settings.json`` then overlay ``settings.local.json``. Never raises."""
    warnings: List[str] = []
    merged = _read_json_object(Path(settings_file), warnings)
    if local_settings_file is not None:
        merged.update(_read_json_object(Path(local_settings_file), warnings))
    return parse_settings(merged, warnings)


@dataclass(frozen=True)
class ContentGate:
    """The single authority on which content class the application may read.

    The repository layer binds ``content_class`` from this object into every
    query, so a gate can only ever expose one class of content."""

    content_class: str
    clinical_release_id: Optional[str]
    reason: str

    @property
    def is_synthetic(self) -> bool:
        return self.content_class == CHANNEL_SYNTHETIC

    @property
    def development_labeling_required(self) -> bool:
        return self.is_synthetic

    @classmethod
    def synthetic(cls, reason: str = "Synthetic development fixtures only.") -> "ContentGate":
        return cls(CHANNEL_SYNTHETIC, None, reason)

    @classmethod
    def from_settings(
        cls, settings: Optional[Settings], clinical_supported: bool = CLINICAL_CONTENT_SUPPORTED
    ) -> "ContentGate":
        if settings is None:
            return cls.synthetic("No settings available; synthetic development mode.")
        if settings.content_channel != CHANNEL_CLINICAL:
            return cls.synthetic("Synthetic development mode (default).")
        if clinical_supported is not True:
            return cls.synthetic(
                "Clinical content was requested but this build does not support clinical "
                "content; synthetic development mode enforced."
            )
        if not settings.clinical_release_id:
            return cls.synthetic("Clinical content requested without a release id; synthetic mode enforced.")
        if settings.clinical_content_acknowledged is not True:
            return cls.synthetic(
                "Clinical content requested without explicit acknowledgement; synthetic mode enforced."
            )
        return cls(CHANNEL_CLINICAL, settings.clinical_release_id, "Approved clinical release pinned.")
