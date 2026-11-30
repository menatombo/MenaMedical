"""Inference adapter interface and the unavailable-model implementation.

Design rules (see docs/ARCHITECTURE.md, "Optional local LLM integration"):
* Adapters return explanatory text only. They receive copies of approved
  passages and a read-only assessment summary; they hold no reference to the
  engine, the repository or the database, so they cannot alter assessment
  transitions, terminal states, escalation or content approval.
* The eventual implementation will manage a separately launched llama.cpp
  server bound to 127.0.0.1 (see scripts/start-llama-server.ps1). This build
  never starts a model or a server.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass
from typing import Optional, Tuple

from .model_files import ModelFileReport, inspect_model_file

STATE_UNAVAILABLE = "unavailable"
STATE_READY = "ready"


@dataclass(frozen=True)
class AIAvailability:
    state: str
    label: str
    detail: str
    model: Optional[ModelFileReport] = None

    @property
    def available(self) -> bool:
        return self.state == STATE_READY


@dataclass(frozen=True)
class ExplanationRequest:
    question: str
    passages: Tuple[Tuple[str, str], ...] = ()  # (record_id, approved text) copies
    assessment_summary: Optional[str] = None


@dataclass(frozen=True)
class ExplanationResult:
    ok: bool
    text: Optional[str]
    cited_record_ids: Tuple[str, ...] = ()
    is_model_generated: bool = True
    error: Optional[str] = None


class InferenceAdapter(abc.ABC):
    @abc.abstractmethod
    def availability(self) -> AIAvailability: ...

    @abc.abstractmethod
    def explain(self, request: ExplanationRequest) -> ExplanationResult: ...

    def shutdown(self) -> None:  # pragma: no cover - nothing to release by default
        return None


class UnavailableInferenceAdapter(InferenceAdapter):
    """Always unavailable. Used whenever a model, runtime or feature flag is
    missing, and unconditionally in this prototype build."""

    def __init__(self, detail: str, model: Optional[ModelFileReport] = None):
        self._availability = AIAvailability(STATE_UNAVAILABLE, "Optional AI assistant: unavailable", detail, model)

    def availability(self) -> AIAvailability:
        return self._availability

    def explain(self, request: ExplanationRequest) -> ExplanationResult:
        return ExplanationResult(False, None, (), True,
                                 "The optional AI assistant is unavailable. Reference content remains available.")


def build_inference_adapter(model_file, ai_requested: bool = False) -> InferenceAdapter:
    """Select an adapter. In this build the result is always unavailable; the
    model file is only inspected (header bytes) so the status is truthful."""
    report = inspect_model_file(model_file)
    if not report.exists:
        detail = "No local model file found. The app works without it."
    elif not report.looks_usable:
        detail = f"Local model file not usable: {report.problem}"
    else:
        gib = report.size_bytes / (1024 ** 3)
        detail = (f"Model file present ({gib:.1f} GiB GGUF v{report.gguf_version}), but local inference "
                  "is not enabled in this development build.")
    if ai_requested:
        detail += " (ai_assistant_enabled is ignored in this build.)"
    return UnavailableInferenceAdapter(detail, report)
