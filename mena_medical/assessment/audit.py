"""Audit vocabulary shared by the engine, the UI and session storage.

* ``Actor`` is a structured, extensible identity. The only kind supported
  today is ``unauthenticated_local_operator``: whoever is using this computer.
  It is a label, not a verified person. The audit trail does **not**
  establish verified human identity. Future kinds (for example an
  authenticated clinician) can be added to ``ACTOR_KINDS`` together with the
  verification metadata they need; no authentication infrastructure exists yet.
* Correction and escalation reasons are structured codes. No free text is
  collected, to avoid gathering personal information that the assessment does
  not need.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict

from ..errors import InvalidTransitionError

ACTOR_UNAUTHENTICATED_LOCAL = "unauthenticated_local_operator"
ACTOR_KINDS = (ACTOR_UNAUTHENTICATED_LOCAL,)
MAX_ACTOR_LABEL = 100

REASON_ACCIDENTAL_SELECTION = "accidental_selection"
REASON_MISUNDERSTOOD_QUESTION = "misunderstood_question"
REASON_INCORRECT_INFORMATION = "incorrect_information"
REASON_NEWLY_AVAILABLE = "newly_available_information"
REASON_CHANGED_CIRCUMSTANCES = "changed_circumstances"
REASON_OTHER = "other_unspecified"
REASON_CODES = (REASON_ACCIDENTAL_SELECTION, REASON_MISUNDERSTOOD_QUESTION, REASON_INCORRECT_INFORMATION,
                REASON_NEWLY_AVAILABLE, REASON_CHANGED_CIRCUMSTANCES, REASON_OTHER)
REASON_LABELS = {
    REASON_ACCIDENTAL_SELECTION: "Accidental selection",
    REASON_MISUNDERSTOOD_QUESTION: "Misunderstood question",
    REASON_INCORRECT_INFORMATION: "Incorrect information",
    REASON_NEWLY_AVAILABLE: "Newly available information",
    REASON_CHANGED_CIRCUMSTANCES: "Changed circumstances",
    REASON_OTHER: "Other or unspecified",
}
# Codes that mean the recorded input was *erroneous*. Only these allow a
# correction to clear an auto-clearable escalation. The other codes describe a
# previously valid answer whose situation changed: that is resolution, a
# separate explicit operation, so the escalation stays.
ERRONEOUS_INPUT_REASONS = (REASON_ACCIDENTAL_SELECTION, REASON_MISUNDERSTOOD_QUESTION, REASON_INCORRECT_INFORMATION)
RESOLUTION_REASONS = (REASON_NEWLY_AVAILABLE, REASON_CHANGED_CIRCUMSTANCES, REASON_OTHER)

IDENTITY_NOTICE = ("Actions are recorded as an unauthenticated local operator. The audit trail does not "
                   "verify who used the app.")


@dataclass(frozen=True)
class Actor:
    kind: str
    label: str
    verified: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "label": self.label, "verified": self.verified}

    @classmethod
    def from_value(cls, value: Any) -> "Actor":
        if isinstance(value, Actor):
            value = value.to_dict()
        if not isinstance(value, dict) or set(value) != {"kind", "label", "verified"}:
            raise InvalidTransitionError("An action needs a structured actor (kind, label, verified).")
        kind, label, verified = value["kind"], value["label"], value["verified"]
        if kind not in ACTOR_KINDS:
            raise InvalidTransitionError("Unsupported actor kind.")
        if not isinstance(label, str) or not label.strip() or len(label) > MAX_ACTOR_LABEL:
            raise InvalidTransitionError("The actor label must be short, non-empty text.")
        if verified is not False:
            # No authentication exists, so no actor can claim to be verified.
            raise InvalidTransitionError("An unauthenticated local operator cannot be marked verified.")
        return cls(kind, label, False)


LOCAL_OPERATOR = Actor(ACTOR_UNAUTHENTICATED_LOCAL, "local operator (unauthenticated)")


def check_reason_code(code: Any, allowed=REASON_CODES) -> str:
    if not isinstance(code, str) or code not in allowed:
        raise InvalidTransitionError("Choose one of the listed reasons.")
    return code
