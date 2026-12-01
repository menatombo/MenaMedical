"""Deterministic assessment state machine.

* Predicates are three-valued (see ``definition.Truth``). A transition is
  taken only when its predicate is definitely TRUE; an UNKNOWN predicate is
  skipped (recorded as missing information) and evaluation falls through to
  lower-priority branches and ultimately the mandatory default branch.
* Escalations take precedence over ordinary transitions and are sticky. An
  escalation whose predicate is UNKNOWN triggers only if its definition says
  ``on_unknown: "escalate"`` (a clinical-review decision); with ``"flag"`` it
  is reported as an unresolved check.
* Four distinct, separately audited operations (never interchangeable):
  - correction of an erroneous input (``request_correction``): a separate
    ``correct`` event; the engine re-evaluates and may clear an escalation
    (``escalation_cleared_by_correction``) only if the reason code says the
    input was erroneous, the condition's own ``clearance`` policy is
    ``auto_on_correction``, the condition refers to a corrected question and it
    is now definitely FALSE;
  - resolution of a previously valid finding (``resolve_escalation``): explicit,
    refused while the condition is TRUE or UNKNOWN and for not-auto-clearable
    conditions (``escalation_resolved``);
  - acknowledgment (``acknowledge_escalation``): records that the escalation was
    seen and **never** clears it (``escalation_acknowledged``);
  - dismissal (``dismiss_escalation``): only where the condition itself declares
    a protocol-defined dismissal policy (``escalation_dismissed``). No UI path and
    no global setting can reach or weaken it.
  Original answers and escalation events always remain in the audit history.
  Unknown, missing or retracted answers never count as negative findings. If
  re-evaluation fails, only ``correction_failed`` is recorded and escalation state
  is unchanged.
* Actors are structured (``audit.Actor``); today only an unauthenticated local
  operator exists and the audit trail is not verified identity. Reasons are
  structured codes; no free text is stored.
* Pathway versions are re-checked on every operation. A withdrawn or
  superseded version blocks progression; the session keeps its escalation
  flags and must be restarted on the current release (see
  docs/CLINICAL_CONTENT_GOVERNANCE.md §5a).
* Restored states are fully validated (``restore``) before use.
* A completed assessment is never reported as "safe" or "all clear".
* No language model participates in any transition.
"""

from __future__ import annotations

import copy
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..errors import (InvalidAnswerError, InvalidTransitionError, PathwayDefinitionError, PathwayNotCurrentError,
                      PathwayUnavailableError, StateValidationError, TerminalStateError)
from .audit import (ERRONEOUS_INPUT_REASONS, REASON_CODES, RESOLUTION_REASONS, Actor, check_reason_code)
from .definition import DISMISSAL_PROTOCOL, UNKNOWN, Escalation, Node, Pathway, Truth

STATUS_IN_PROGRESS = "in_progress"
STATUS_COMPLETE = "complete"
STATE_FORMAT = 2  # 2: structured actors, reason codes, four escalation operations

CONTENT_ACTIVE = "active"
CONTENT_WITHDRAWN = "withdrawn"
CONTENT_SUPERSEDED = "superseded"
CONTENT_MISSING = "missing"

MAX_AUDIT_EVENTS = 10000
RETRACT = None  # ``request_correction(..., answer=RETRACT)`` withdraws a recorded answer (it becomes missing)
CORRECTION_APPLIED = "applied"
CORRECTION_FAILED = "failed"
CORRECTION_BLOCKED = "blocked"
MAX_TEXT = 2000
_SESSION_ID = re.compile(r"^[0-9a-f]{32}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class PathwayStatus:
    state: str
    current_version: Optional[str] = None
    notice: str = ""

    @property
    def is_active(self) -> bool:
        return self.state == CONTENT_ACTIVE


ALWAYS_ACTIVE = PathwayStatus(CONTENT_ACTIVE)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
_STATE_KEYS = {"state_format", "pathway_id", "version", "session_id", "current_node", "status", "answers", "path",
               "active_escalations", "cleared_escalations", "audit"}
_ANSWER_VALUE = (str, bool, int)
_EVENT_KEYS = {
    "start": set(),
    "answer": {"question_id", "answer"},
    "transition_unresolved": {"from_node", "priority", "questions"},
    "escalation_triggered": {"escalation_id", "reason", "basis"},
    "reassess": {"changes", "previous"},
    "correct": {"changes", "previous", "reason_code", "actor"},
    "escalation_cleared_by_correction": {"escalation_id", "basis", "correction_seq"},
    "correction_reevaluated": {"correction_seq", "still_active", "cleared", "retained", "newly_triggered"},
    "correction_failed": {"question_id", "requested", "previous", "reason_code", "actor", "failure"},
    "escalation_resolved": {"escalation_id", "basis", "reason_code", "actor"},
    "escalation_acknowledged": {"escalation_id", "actor"},
    "escalation_dismissed": {"escalation_id", "policy", "reason_code", "actor"},
    "reset_from": {"previous_session", "previous_active_escalations", "previous_answer_count"},
    "restarted_from": {"previous_session", "previous_version", "previous_active_escalations",
                       "previous_escalation_reasons", "content_state"},
}


def _bad(msg: str) -> StateValidationError:
    return StateValidationError(f"Saved assessment state rejected: {msg}")


def _check_str(v: Any, name: str, allow_empty: bool = False) -> str:
    if not isinstance(v, str) or (not allow_empty and not v) or len(v) > MAX_TEXT:
        raise _bad(f"'{name}' must be a non-empty string.")
    return v


def _check_str_list(v: Any, name: str, unique: bool = False) -> List[str]:
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise _bad(f"'{name}' must be a list of strings.")
    if unique and len(set(v)) != len(v):
        raise _bad(f"'{name}' contains duplicates.")
    return list(v)


def _check_answer_value(v: Any, name: str) -> None:
    if not isinstance(v, _ANSWER_VALUE) or isinstance(v, float):
        raise _bad(f"'{name}' has an unsupported answer type.")


def _check_event(i: int, ev: Any) -> Dict[str, Any]:
    if not isinstance(ev, dict):
        raise _bad(f"audit[{i}] must be an object.")
    action = ev.get("action")
    if not isinstance(action, str) or action not in _EVENT_KEYS:
        raise _bad(f"audit[{i}] has an unknown action.")
    expected = {"seq", "at", "action"} | _EVENT_KEYS[action]
    if set(ev) != expected:
        raise _bad(f"audit[{i}] ({action}) has missing or unexpected fields.")
    if type(ev["seq"]) is not int or ev["seq"] != i + 1:
        raise _bad(f"audit[{i}] sequence number is wrong.")
    _check_str(ev["at"], f"audit[{i}].at")
    for key in ("question_id", "escalation_id", "reason", "previous_session", "previous_version",
                "from_node", "content_state"):
        if key in ev:
            _check_str(ev[key], f"audit[{i}].{key}")
    if "actor" in ev:
        try:
            Actor.from_value(ev["actor"])
        except InvalidTransitionError as exc:
            raise _bad(f"audit[{i}].actor is invalid.") from exc
    if "reason_code" in ev and ev["reason_code"] not in REASON_CODES:
        raise _bad(f"audit[{i}].reason_code is invalid.")
    if "policy" in ev and ev["policy"] != DISMISSAL_PROTOCOL:
        raise _bad(f"audit[{i}].policy is invalid.")
    allowed_basis = ("false",) if action in ("escalation_cleared_by_correction", "escalation_resolved") \
        else ("true", "unknown")
    if "basis" in ev and ev["basis"] not in allowed_basis:
        raise _bad(f"audit[{i}].basis is invalid.")
    if "correction_seq" in ev and (type(ev["correction_seq"]) is not int or not 1 <= ev["correction_seq"] <= i):
        raise _bad(f"audit[{i}].correction_seq is invalid.")
    if "failure" in ev and ev["failure"] not in (CORRECTION_FAILED, CORRECTION_BLOCKED):
        raise _bad(f"audit[{i}].failure is invalid.")
    for key in ("requested", "previous"):
        if action == "correction_failed" and ev.get(key) is not None:
            _check_answer_value(ev[key], f"audit[{i}].{key}")
    if "priority" in ev and type(ev["priority"]) is not int:
        raise _bad(f"audit[{i}].priority must be an integer.")
    if "previous_answer_count" in ev and type(ev["previous_answer_count"]) is not int:
        raise _bad(f"audit[{i}].previous_answer_count must be an integer.")
    for key in ("questions", "previous_active_escalations", "previous_escalation_reasons", "still_active",
                "cleared", "retained", "newly_triggered"):
        if key in ev:
            _check_str_list(ev[key], f"audit[{i}].{key}")
    if "answer" in ev:
        _check_answer_value(ev["answer"], f"audit[{i}].answer")
    for key in ("changes", "previous"):
        if key in ev and action != "correction_failed":
            if not isinstance(ev[key], dict) or not all(isinstance(k, str) for k in ev[key]):
                raise _bad(f"audit[{i}].{key} must be an object.")
            for k, v in ev[key].items():
                if v is not None:  # "previous" may record a question that had no answer
                    _check_answer_value(v, f"audit[{i}].{key}.{k}")
    return ev


@dataclass
class AssessmentState:
    pathway_id: str
    version: str
    session_id: str
    current_node: str
    status: str = STATUS_IN_PROGRESS
    answers: Dict[str, Any] = field(default_factory=dict)
    path: List[str] = field(default_factory=list)
    active_escalations: List[str] = field(default_factory=list)
    cleared_escalations: List[str] = field(default_factory=list)
    audit: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def escalated(self) -> bool:
        return bool(self.active_escalations)

    def to_dict(self) -> Dict[str, Any]:
        d = copy.deepcopy(asdict(self))
        d["state_format"] = STATE_FORMAT
        return d

    @classmethod
    def from_dict(cls, data: Any) -> "AssessmentState":
        """Structural validation only (exact keys and types of every field and
        event). Use ``AssessmentEngine.restore`` to also validate the state
        against its pathway before trusting it."""
        if not isinstance(data, Mapping):
            raise _bad("not an object.")
        keys = set(data)
        if keys != _STATE_KEYS:
            raise _bad(f"unexpected or missing fields {sorted(map(str, keys ^ _STATE_KEYS))}.")
        if type(data["state_format"]) is not int or data["state_format"] != STATE_FORMAT:
            raise _bad("unsupported format version.")
        pathway_id = _check_str(data["pathway_id"], "pathway_id")
        version = _check_str(data["version"], "version")
        session_id = data["session_id"]
        if not isinstance(session_id, str) or not _SESSION_ID.match(session_id):
            raise _bad("session_id is malformed.")
        current = _check_str(data["current_node"], "current_node")
        status = data["status"]
        if status not in (STATUS_IN_PROGRESS, STATUS_COMPLETE) or not isinstance(status, str):
            raise _bad("status is invalid.")
        answers = data["answers"]
        if not isinstance(answers, dict) or not all(isinstance(k, str) and k for k in answers):
            raise _bad("answers must be an object keyed by question id.")
        for k, v in answers.items():
            _check_answer_value(v, f"answers.{k}")
        path = _check_str_list(data["path"], "path", unique=True)
        active = _check_str_list(data["active_escalations"], "active_escalations", unique=True)
        cleared = _check_str_list(data["cleared_escalations"], "cleared_escalations")
        audit = data["audit"]
        if not isinstance(audit, list) or not audit or len(audit) > MAX_AUDIT_EVENTS:
            raise _bad("audit must be a non-empty list.")
        events = [copy.deepcopy(_check_event(i, ev)) for i, ev in enumerate(audit)]
        if events[0]["action"] != "start":
            raise _bad("audit must begin with 'start'.")
        return cls(pathway_id, version, session_id, current, status, dict(answers), path, active, cleared, events)


@dataclass(frozen=True)
class Evaluation:
    pathway_id: str
    version: str
    current_node: str
    node_type: str
    prompt: str
    answer_type: Optional[str]
    options: Tuple[Tuple[str, str], ...]
    allow_unknown: bool
    status: str
    escalated: bool
    escalation_reasons: Tuple[str, ...]
    at_critical_node: bool
    missing_information: Tuple[str, ...]
    unresolved_escalation_checks: Tuple[str, ...]
    allowed_actions: Tuple[str, ...]
    protocol_ids: Tuple[str, ...]
    is_synthetic: bool
    limitation_notice: Optional[str]
    content_status: str = CONTENT_ACTIVE
    content_notice: Optional[str] = None
    prior_session_escalations: Tuple[str, ...] = ()
    pathway_title: str = ""
    answer_min: Optional[int] = None
    answer_max: Optional[int] = None
    # Findings that may carry reference links: ("terminal", node_id) and ("escalation", escalation_id),
    # identified by stable ids only (never display strings).
    findings: Tuple[Tuple[str, str], ...] = ()
    acknowledged_escalations: Tuple[str, ...] = ()
    not_auto_clearable_escalations: Tuple[str, ...] = ()


@dataclass(frozen=True)
class CorrectionResult:
    """Outcome of ``AssessmentEngine.request_correction``. ``state`` is always
    the state to keep (on failure: the previous state plus a
    ``correction_failed`` audit event, with escalation state unchanged)."""

    state: "AssessmentState"
    outcome: str  # CORRECTION_APPLIED, CORRECTION_FAILED or CORRECTION_BLOCKED
    still_active: Tuple[str, ...] = ()
    cleared: Tuple[str, ...] = ()
    newly_triggered: Tuple[str, ...] = ()
    message: str = ""
    retained: Tuple[str, ...] = ()  # condition FALSE, but kept (policy or non-erroneous reason code)

    @property
    def applied(self) -> bool:
        return self.outcome == CORRECTION_APPLIED


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------
def recorded_escalations(events) -> List[str]:
    """Escalation ids triggered in an audit event list (read-only helper for
    displaying stored sessions; never used to change state)."""
    return [ev.get("escalation_id") for ev in events
            if isinstance(ev, dict) and ev.get("action") == "escalation_triggered"]


class AssessmentEngine:
    """Interprets validated ``Pathway`` objects.

    ``pathway_loader(pathway_id, version)`` returns a validated Pathway
    (including withdrawn/superseded versions, so old sessions can be validated
    and shown safely) or raises PathwayUnavailableError/PathwayDefinitionError.
    ``status_provider(pathway_id, version)`` returns a ``PathwayStatus``; it is
    consulted on every operation, so withdrawal is never hidden by the cache.
    Without a status provider every pathway is treated as active (tests only;
    ``AppServices`` always supplies ``ContentRepository.pathway_status``)."""

    def __init__(self, pathway_loader: Callable[[str, str], Pathway],
                 status_provider: Optional[Callable[[str, str], PathwayStatus]] = None):
        # Deliberately no global clearance/correction setting: clearance is a
        # per-condition property of the pathway definition.
        self._load = pathway_loader
        self._status = status_provider
        self._cache: Dict[Tuple[str, str], Pathway] = {}

    # -- cache and content status ----------------------------------------------
    def invalidate(self, pathway_id: Optional[str] = None, version: Optional[str] = None) -> int:
        """Drop cached definitions (all, one pathway, or one version). Call after
        any content release change, withdrawal or re-import. Returns the number
        of entries removed."""
        keys = [k for k in self._cache
                if (pathway_id is None or k[0] == pathway_id) and (version is None or k[1] == version)]
        for k in keys:
            del self._cache[k]
        return len(keys)

    def cached_keys(self) -> Tuple[Tuple[str, str], ...]:
        return tuple(self._cache)

    def content_status(self, pathway_id: str, version: str) -> PathwayStatus:
        if self._status is None:
            return ALWAYS_ACTIVE
        try:
            st = self._status(pathway_id, version)
        except Exception:  # an unknown status must never be treated as active
            return PathwayStatus(CONTENT_MISSING, None, "Content status could not be verified.")
        if not isinstance(st, PathwayStatus):
            return PathwayStatus(CONTENT_MISSING, None, "Content status could not be verified.")
        if not st.is_active:
            self.invalidate(pathway_id, version)
        return st

    def _require_current(self, pathway_id: str, version: str) -> None:
        st = self.content_status(pathway_id, version)
        if not st.is_active:
            raise PathwayNotCurrentError(
                st.notice or "This pathway version is no longer current. Start again on the current release.", st)

    def pathway(self, pathway_id: str, version: str) -> Pathway:
        if not isinstance(pathway_id, str) or not isinstance(version, str):
            raise PathwayUnavailableError("The assessment pathway could not be loaded.")
        key = (pathway_id, version)
        if key not in self._cache:
            try:
                p = self._load(pathway_id, version)
            except (PathwayUnavailableError, PathwayDefinitionError):
                raise
            except Exception as exc:  # loader failures must not crash callers
                raise PathwayUnavailableError("The assessment pathway could not be loaded.") from exc
            if not isinstance(p, Pathway) or (p.pathway_id, p.version) != key:
                raise PathwayUnavailableError("The assessment pathway could not be loaded.")
            self._cache[key] = p
        return self._cache[key]

    # -- helpers ---------------------------------------------------------------
    @staticmethod
    def _audit(state: AssessmentState, action: str, **details: Any) -> None:
        state.audit.append({"seq": len(state.audit) + 1, "at": _now(), "action": action, **details})

    @staticmethod
    def validate_answer(node: Node, answer: Any) -> Any:
        if node.node_type != "question":
            raise InvalidAnswerError("This step does not accept an answer.")
        if answer is None:
            hint = " Choose 'unknown' if it is not known." if node.allow_unknown else ""
            raise InvalidAnswerError("An answer is required." + hint)
        if isinstance(answer, str) and answer == UNKNOWN:
            if not node.allow_unknown:
                raise InvalidAnswerError("'unknown' is not an accepted answer for this question.")
            return UNKNOWN
        if node.answer_type == "choice":
            if not isinstance(answer, str) or answer not in node.option_values():
                raise InvalidAnswerError("That answer is not one of the listed options.")
        elif node.answer_type == "boolean":
            if not isinstance(answer, bool):
                raise InvalidAnswerError("This question needs a yes/no answer.")
        elif node.answer_type == "integer":
            if not isinstance(answer, int) or isinstance(answer, bool):
                raise InvalidAnswerError("This question needs a whole number.")
            if not (node.minimum <= answer <= node.maximum):
                raise InvalidAnswerError("That number is outside the accepted range.")
        return answer

    @staticmethod
    def _next_node(pathway: Pathway, node_id: str, answers: Mapping[str, Any]):
        """Return (next_node, unresolved) where unresolved lists the higher-priority
        transitions skipped because their predicate was UNKNOWN."""
        unresolved = []
        for t in pathway.transitions_from(node_id):
            result = t.when.evaluate3(answers)
            if result is Truth.TRUE:
                return t.to_node, unresolved
            if result is Truth.UNKNOWN:
                unresolved.append(t)
        # Unreachable for validated pathways (every question has a TRUE default).
        raise PathwayDefinitionError("No transition matched; the pathway definition is incomplete.")

    @staticmethod
    def _triggers(e: Escalation, answers: Mapping[str, Any]) -> Optional[str]:
        result = e.when.evaluate3(answers)
        if result is Truth.TRUE:
            return "true"
        if result is Truth.UNKNOWN and e.on_unknown == "escalate":
            return "unknown"
        return None

    @staticmethod
    def _dismissed(state: AssessmentState) -> set:
        return {ev["escalation_id"] for ev in state.audit if ev["action"] == "escalation_dismissed"}

    def _newly_triggered(self, pathway: Pathway, state: AssessmentState, answers: Mapping[str, Any]):
        out = []
        dismissed = self._dismissed(state)
        for e in pathway.escalations_by_priority():
            if e.escalation_id in state.active_escalations or e.escalation_id in dismissed:
                continue
            basis = self._triggers(e, answers)
            # An on_unknown="escalate" rule fires on UNKNOWN only once one of its
            # questions has actually been reached (answered, possibly "unknown").
            if basis == "unknown" and not any(q in answers for q in e.when.questions()):
                continue
            if basis:
                out.append((e, basis))
        return out

    def _replay(self, pathway: Pathway, answers: Mapping[str, Any]) -> Tuple[str, List[str]]:
        node_id, path = pathway.start, []
        for _ in range(len(pathway.nodes) + 1):
            node = pathway.nodes[node_id]
            if node.is_terminal or node_id not in answers:
                return node_id, path
            path.append(node_id)
            node_id, _ = self._next_node(pathway, node_id, answers)
        raise PathwayDefinitionError("Pathway replay did not terminate.")

    @staticmethod
    def _status_for(pathway: Pathway, node_id: str) -> str:
        return STATUS_COMPLETE if pathway.nodes[node_id].is_terminal else STATUS_IN_PROGRESS

    def _apply_escalations(self, pathway: Pathway, state: AssessmentState) -> bool:
        newly = self._newly_triggered(pathway, state, state.answers)
        if not newly:
            return False
        for e, basis in newly:
            state.active_escalations.append(e.escalation_id)
            self._audit(state, "escalation_triggered", escalation_id=e.escalation_id, reason=e.reason, basis=basis)
        state.current_node = newly[0][0].target  # highest priority wins
        state.status = self._status_for(pathway, state.current_node)
        return True

    def _advance(self, pathway: Pathway, state: AssessmentState, from_node: str) -> None:
        nxt, unresolved = self._next_node(pathway, from_node, state.answers)
        for t in unresolved:
            self._audit(state, "transition_unresolved", from_node=from_node, priority=t.priority,
                        questions=list(t.when.questions()))
        state.current_node = nxt
        state.status = self._status_for(pathway, nxt)

    @staticmethod
    def _check_qid(question_id: Any) -> str:
        if not isinstance(question_id, str) or not question_id:
            raise InvalidTransitionError("Unknown question.")
        return question_id

    # -- public API ------------------------------------------------------------
    def start(self, workflow_id: str, content_version: str) -> AssessmentState:
        self._require_current(workflow_id, content_version)
        pathway = self.pathway(workflow_id, content_version)
        state = AssessmentState(pathway.pathway_id, pathway.version, uuid.uuid4().hex, pathway.start)
        state.status = self._status_for(pathway, pathway.start)
        self._audit(state, "start")
        return state

    def submit(self, state: AssessmentState, question_id: str, answer: Any) -> AssessmentState:
        self._require_current(state.pathway_id, state.version)
        pathway = self.pathway(state.pathway_id, state.version)
        question_id = self._check_qid(question_id)
        if state.status == STATUS_COMPLETE:
            raise TerminalStateError("The assessment has reached an end point. Reset or reassess instead.")
        if question_id != state.current_node:
            raise InvalidTransitionError("Only the current question can be answered.")
        node = pathway.nodes.get(question_id)
        if node is None:
            raise InvalidTransitionError("Unknown question.")
        value = self.validate_answer(node, answer)
        new = copy.deepcopy(state)
        new.answers[question_id] = value
        new.path.append(question_id)
        self._audit(new, "answer", question_id=question_id, answer=value)
        if not self._apply_escalations(pathway, new):
            self._advance(pathway, new, question_id)
            if not new.escalated:
                # Answers recorded earlier for later questions (kept after a
                # correction or retraction moved the position back) still
                # apply: the position is always the replay of all answers,
                # exactly as restore() validates it.
                node_id, path = self._replay(pathway, new.answers)
                if (node_id, path) != (new.current_node, new.path):
                    new.current_node, new.path = node_id, path
                    new.status = self._status_for(pathway, node_id)
        return new

    def _change_answers(self, state: AssessmentState, changes: Mapping[str, Any], action: str,
                        **details: Any) -> AssessmentState:
        self._require_current(state.pathway_id, state.version)
        pathway = self.pathway(state.pathway_id, state.version)
        if not isinstance(changes, Mapping) or not changes:
            raise InvalidAnswerError("No observations were provided.")
        validated = {}
        for qid, ans in changes.items():
            node = pathway.nodes.get(qid) if isinstance(qid, str) else None
            if node is None or node.is_terminal:
                raise InvalidAnswerError("An observation refers to an unknown question.")
            validated[qid] = self.validate_answer(node, ans)
        new = copy.deepcopy(state)
        previous = {q: new.answers.get(q) for q in validated}
        new.answers.update(validated)
        self._audit(new, action, changes=validated, previous=previous, **details)
        if self._apply_escalations(pathway, new):
            return new
        if new.escalated:
            return new  # sticky: never navigate out of an escalated position implicitly
        new.current_node, new.path = self._replay(pathway, new.answers)
        new.status = self._status_for(pathway, new.current_node)
        return new

    def reassess(self, state: AssessmentState, observations: Mapping[str, Any]) -> AssessmentState:
        """Record changed observations (the situation changed). Escalations are
        re-checked; active escalations remain."""
        return self._change_answers(state, observations, "reassess")

    # -- 1. correction of an erroneous input ----------------------------------------
    def request_correction(self, state: AssessmentState, question_id: str, answer: Any, reason_code: str,
                           actor: Any) -> CorrectionResult:
        """Audited correction of a recorded answer, re-evaluated by this engine.

        Input problems (unknown reason code, invalid actor, a question never
        answered, an answer the question does not accept, an unchanged answer)
        raise and record nothing. Otherwise a ``CorrectionResult`` is returned;
        the original answer and escalation events are never modified:

        * applied: a ``correct`` event (prior and new values, reason code,
          actor, timestamp) is appended and the escalations are re-evaluated.
          An escalation is cleared (``escalation_cleared_by_correction``) only
          if (a) the reason code is an erroneous-input code, (b) the condition's
          clearance policy is ``auto_on_correction``, (c) its condition refers
          to the corrected question and (d) it is now definitely FALSE.
          Otherwise it stays active (listed as ``retained`` when only (a) or (b)
          prevented clearing). TRUE or UNKNOWN always keeps it.
        * blocked / failed: content not current, or re-evaluation raised. Only
          a ``correction_failed`` event is appended; nothing else changes.

        ``answer=RETRACT`` (None) withdraws the recorded answer (it becomes
        missing information)."""
        question_id = self._check_qid(question_id)
        reason_code = check_reason_code(reason_code)
        actor_d = Actor.from_value(actor).to_dict()
        if question_id not in state.answers:
            raise InvalidTransitionError("Only a previously answered question can be corrected.")
        previous = state.answers[question_id]
        try:
            self._require_current(state.pathway_id, state.version)
            pathway = self.pathway(state.pathway_id, state.version)
            node = pathway.nodes.get(question_id)
            if node is None or node.is_terminal:
                raise InvalidAnswerError("A correction refers to an unknown question.")
            value = RETRACT if answer is RETRACT else self.validate_answer(node, answer)
            if value is not RETRACT and type(value) is type(previous) and value == previous:
                raise InvalidAnswerError("The corrected answer is the same as the recorded answer.")
            new, still, cleared, retained, newly = self._apply_correction(
                pathway, state, question_id, value, previous, reason_code, actor_d)
        except InvalidAnswerError:
            raise
        except PathwayNotCurrentError as exc:
            return self._correction_failed(state, question_id, answer, previous, reason_code, actor_d,
                                           CORRECTION_BLOCKED, str(exc))
        except Exception:  # any re-evaluation failure must leave escalation state untouched
            return self._correction_failed(
                state, question_id, answer, previous, reason_code, actor_d, CORRECTION_FAILED,
                "The correction could not be re-evaluated. Nothing was changed; any active escalation remains.")
        if cleared and not new.escalated:
            msg = "Correction recorded. The engine re-evaluated the answers; no escalation condition remains."
        elif new.escalated:
            msg = "Correction recorded. An escalation still applies, so the escalation stays active."
        else:
            msg = "Correction recorded and re-evaluated."
        return CorrectionResult(new, CORRECTION_APPLIED, still, cleared, newly, msg, retained)

    def _apply_correction(self, pathway: Pathway, state: AssessmentState, question_id: str, value: Any,
                          previous: Any, reason_code: str, actor_d: Dict[str, Any]):
        new = copy.deepcopy(state)
        if value is RETRACT:
            del new.answers[question_id]
        else:
            new.answers[question_id] = value
        self._audit(new, "correct", changes={question_id: value}, previous={question_id: previous},
                    reason_code=reason_code, actor=actor_d)
        correction_seq = new.audit[-1]["seq"]
        by_id = {e.escalation_id: e for e in pathway.escalations}
        cleared: List[str] = []
        retained: List[str] = []
        erroneous = reason_code in ERRONEOUS_INPUT_REASONS
        for eid in list(new.active_escalations):
            esc = by_id[eid]  # KeyError -> failure path (state untouched)
            if question_id in esc.when.questions() and esc.when.evaluate3(new.answers) is Truth.FALSE:
                (cleared if (erroneous and esc.auto_clearable) else retained).append(eid)
        for eid in cleared:
            new.active_escalations.remove(eid)
            new.cleared_escalations.append(eid)
            self._audit(new, "escalation_cleared_by_correction", escalation_id=eid, basis="false",
                        correction_seq=correction_seq)
        newly = self._newly_triggered(pathway, new, new.answers)
        for e, basis in newly:
            new.active_escalations.append(e.escalation_id)
            self._audit(new, "escalation_triggered", escalation_id=e.escalation_id, reason=e.reason, basis=basis)
        if newly:
            new.current_node = newly[0][0].target
        elif not new.escalated:
            new.current_node, new.path = self._replay(pathway, new.answers)
        # else: still escalated -> stay in the critical section (sticky)
        new.path = [q for q in new.path if q in new.answers]  # a retracted answer leaves the path
        new.status = self._status_for(pathway, new.current_node)
        newly_ids = [e.escalation_id for e, _ in newly]
        still = tuple(e for e in new.active_escalations if e not in newly_ids)
        self._audit(new, "correction_reevaluated", correction_seq=correction_seq, still_active=list(still),
                    cleared=list(cleared), retained=list(retained), newly_triggered=newly_ids)
        self.restore(new.to_dict())  # post-condition: the result must pass full validation
        return new, still, tuple(cleared), tuple(retained), tuple(newly_ids)

    def _correction_failed(self, state: AssessmentState, question_id: str, requested: Any, previous: Any,
                           reason_code: str, actor_d: Dict[str, Any], failure: str, message: str) -> CorrectionResult:
        new = copy.deepcopy(state)
        if not isinstance(requested, _ANSWER_VALUE) or isinstance(requested, float) or (
                isinstance(requested, str) and len(requested) > 200):
            requested = None
        self._audit(new, "correction_failed", question_id=question_id, requested=requested, previous=previous,
                    reason_code=reason_code, actor=actor_d, failure=failure)
        return CorrectionResult(new, failure, tuple(state.active_escalations), (), (), message)

    # -- 2. resolution of a previously valid finding ---------------------------------
    def _active_escalation(self, pathway: Pathway, state: AssessmentState, escalation_id: Any) -> Escalation:
        if not isinstance(escalation_id, str) or escalation_id not in state.active_escalations:
            raise InvalidTransitionError("That escalation is not active.")
        return next(e for e in pathway.escalations if e.escalation_id == escalation_id)

    def _after_removal(self, pathway: Pathway, new: AssessmentState) -> None:
        if not new.escalated:
            new.current_node, new.path = self._replay(pathway, new.answers)
            new.status = self._status_for(pathway, new.current_node)

    def resolve_escalation(self, state: AssessmentState, escalation_id: str, reason_code: str,
                           actor: Any) -> AssessmentState:
        """Explicit resolution of a finding that was valid when recorded but
        whose condition is now definitely FALSE (e.g. after reassessment with
        new information). Refused while the condition is TRUE or UNKNOWN, and
        always refused for ``not_auto_clearable`` conditions."""
        reason_code = check_reason_code(reason_code, RESOLUTION_REASONS)
        actor_d = Actor.from_value(actor).to_dict()
        self._require_current(state.pathway_id, state.version)
        pathway = self.pathway(state.pathway_id, state.version)
        esc = self._active_escalation(pathway, state, escalation_id)
        if not esc.auto_clearable:
            raise InvalidTransitionError("This escalation cannot be resolved here; its condition is defined as not "
                                         "automatically clearable.")
        if esc.when.evaluate3(state.answers) is not Truth.FALSE:
            raise InvalidTransitionError("The escalation condition is still present or unresolved.")
        new = copy.deepcopy(state)
        new.active_escalations.remove(escalation_id)
        new.cleared_escalations.append(escalation_id)
        self._audit(new, "escalation_resolved", escalation_id=escalation_id, basis="false", reason_code=reason_code,
                    actor=actor_d)
        self._after_removal(pathway, new)
        return new

    # -- 3. acknowledgment (never clears) ---------------------------------------------
    def acknowledge_escalation(self, state: AssessmentState, escalation_id: str, actor: Any) -> AssessmentState:
        """Record that an active escalation was seen. The escalation stays active,
        with its banner, flags and position unchanged."""
        actor_d = Actor.from_value(actor).to_dict()
        pathway = self.pathway(state.pathway_id, state.version)
        self._active_escalation(pathway, state, escalation_id)
        new = copy.deepcopy(state)
        self._audit(new, "escalation_acknowledged", escalation_id=escalation_id, actor=actor_d)
        return new

    # -- 4. dismissal (protocol-defined only; engine API only) -----------------------
    def dismiss_escalation(self, state: AssessmentState, escalation_id: str, reason_code: str,
                           actor: Any) -> AssessmentState:
        """Dismiss an escalation only where its condition declares
        ``dismissal: protocol_defined`` (accepted for synthetic content only,
        pending separate clinical validation). There is no UI path to this."""
        reason_code = check_reason_code(reason_code)
        actor_d = Actor.from_value(actor).to_dict()
        self._require_current(state.pathway_id, state.version)
        pathway = self.pathway(state.pathway_id, state.version)
        esc = self._active_escalation(pathway, state, escalation_id)
        if esc.dismissal != DISMISSAL_PROTOCOL:
            raise InvalidTransitionError("This escalation has no protocol-defined dismissal policy.")
        new = copy.deepcopy(state)
        new.active_escalations.remove(escalation_id)
        new.cleared_escalations.append(escalation_id)
        self._audit(new, "escalation_dismissed", escalation_id=escalation_id, policy=DISMISSAL_PROTOCOL,
                    reason_code=reason_code, actor=actor_d)
        self._after_removal(pathway, new)
        return new

    def reset(self, state: AssessmentState) -> AssessmentState:
        """Start a fresh session for the same pathway version (must be current)."""
        new = self.start(state.pathway_id, state.version)
        self._audit(new, "reset_from", previous_session=state.session_id,
                    previous_active_escalations=list(state.active_escalations),
                    previous_answer_count=len(state.answers))
        return new

    def restart_on_current(self, state: AssessmentState) -> AssessmentState:
        """For a session whose version was superseded: start a new session on the
        current version, carrying the previous escalations as an audited notice."""
        st = self.content_status(state.pathway_id, state.version)
        if st.is_active:
            raise InvalidTransitionError("This session's pathway is still current; use reset instead.")
        if st.state != CONTENT_SUPERSEDED or not st.current_version:
            raise PathwayNotCurrentError(
                "This pathway was withdrawn and has no current replacement. Use the reference content "
                "and seek qualified help.", st)
        old = self.pathway(state.pathway_id, state.version)
        reasons = [e.reason for e in old.escalations if e.escalation_id in state.active_escalations]
        new = self.start(state.pathway_id, st.current_version)
        self._audit(new, "restarted_from", previous_session=state.session_id, previous_version=state.version,
                    previous_active_escalations=list(state.active_escalations),
                    previous_escalation_reasons=reasons, content_state=st.state)
        return new

    # -- restore ---------------------------------------------------------------
    def restore(self, data: Any) -> AssessmentState:
        """Fully validate a serialised state against its pathway. Raises
        StateValidationError; never returns a partially trusted state. The
        pathway's withdrawal status is not checked here (it is checked on the
        next submit/evaluate), so sessions on withdrawn content can still be
        restored, shown with a notice and restarted."""
        state = AssessmentState.from_dict(data)
        try:
            pathway = self.pathway(state.pathway_id, state.version)
        except (PathwayUnavailableError, PathwayDefinitionError) as exc:
            raise _bad("its pathway version is not available.") from exc
        nodes = pathway.nodes
        if state.current_node not in nodes:
            raise _bad("current_node is not part of the pathway.")
        if state.status != self._status_for(pathway, state.current_node):
            raise _bad("status does not match the current node.")
        for qid, value in state.answers.items():
            node = nodes.get(qid)
            if node is None or node.is_terminal:
                raise _bad(f"answer for unknown question '{qid}'.")
            try:
                if self.validate_answer(node, value) != value or type(value) is float:
                    raise _bad(f"answer for '{qid}' is invalid.")
            except InvalidAnswerError as exc:
                raise _bad(f"answer for '{qid}' is invalid.") from exc
        for qid in state.path:
            if qid not in nodes or nodes[qid].is_terminal or qid not in state.answers:
                raise _bad("path contains an unknown or unanswered step.")
        esc_ids = {e.escalation_id for e in pathway.escalations}
        if not set(state.active_escalations) <= esc_ids or not set(state.cleared_escalations) <= esc_ids:
            raise _bad("refers to an unknown escalation.")
        # Escalation flags must agree with the audit log.
        active: List[str] = []
        cleared: List[str] = []
        for ev in state.audit:
            if ev["action"] == "escalation_triggered":
                if ev["escalation_id"] not in esc_ids or ev["escalation_id"] in active:
                    raise _bad("audit log escalation events are inconsistent.")
                active.append(ev["escalation_id"])
            elif ev["action"] in ("escalation_cleared_by_correction", "escalation_resolved",
                                  "escalation_dismissed"):
                if ev["escalation_id"] not in active:
                    raise _bad("audit log clears an escalation that was not active.")
                esc = next(e for e in pathway.escalations if e.escalation_id == ev["escalation_id"])
                if ev["action"] != "escalation_dismissed" and not esc.auto_clearable:
                    raise _bad("audit log clears a not-auto-clearable escalation.")
                if ev["action"] == "escalation_dismissed" and esc.dismissal != DISMISSAL_PROTOCOL:
                    raise _bad("audit log dismisses an escalation without a dismissal policy.")
                active.remove(ev["escalation_id"])
                cleared.append(ev["escalation_id"])
            elif ev["action"] == "escalation_acknowledged":
                if ev["escalation_id"] not in active:
                    raise _bad("audit log acknowledges an escalation that was not active.")
            elif ev["action"] == "answer":
                q = nodes.get(ev["question_id"])
                if q is None or q.is_terminal:
                    raise _bad("audit log answers an unknown question.")
            elif ev["action"] == "start" and ev["seq"] != 1:
                raise _bad("audit log contains a second 'start'.")
        if active != state.active_escalations or cleared != state.cleared_escalations:
            raise _bad("escalation flags do not match the audit log.")
        # Recorded answers must equal the answers reconstructed from the log.
        logged: Dict[str, Any] = {}
        for ev in state.audit:
            if ev["action"] == "answer":
                logged[ev["question_id"]] = ev["answer"]
            elif ev["action"] in ("reassess", "correct"):
                for k, v in ev["changes"].items():
                    if v is None:
                        if ev["action"] != "correct":
                            raise _bad("only a correction may retract an answer.")
                        logged.pop(k, None)
                    else:
                        logged[k] = v
        if logged.keys() != state.answers.keys() or any(
                type(logged[k]) is not type(v) or logged[k] != v for k, v in state.answers.items()):
            raise _bad("answers do not match the audit log.")
        if state.escalated:
            if not nodes[state.current_node].critical:
                raise _bad("an escalated session must be at a critical step.")
        else:
            if self._newly_triggered(pathway, state, state.answers):
                raise _bad("an escalation condition holds but no escalation is recorded.")
            if (state.current_node, state.path) != self._replay(pathway, state.answers):
                raise _bad("current step and path are inconsistent with the recorded answers.")
        return state

    # -- evaluation ------------------------------------------------------------
    def evaluate(self, state: AssessmentState) -> Evaluation:
        pathway = self.pathway(state.pathway_id, state.version)
        node = pathway.nodes.get(state.current_node) if isinstance(state.current_node, str) else None
        if node is None:
            raise InvalidTransitionError("The assessment state refers to an unknown step.")
        st = self.content_status(state.pathway_id, state.version)
        reasons = tuple(e.reason for e in pathway.escalations if e.escalation_id in state.active_escalations)
        acked = tuple(dict.fromkeys(ev["escalation_id"] for ev in state.audit
                                    if ev["action"] == "escalation_acknowledged"
                                    and ev["escalation_id"] in state.active_escalations))
        not_auto = tuple(e.escalation_id for e in pathway.escalations
                         if e.escalation_id in state.active_escalations and not e.auto_clearable)
        prior = []
        for ev in state.audit:
            if ev["action"] in ("reset_from", "restarted_from"):
                prior.extend(ev["previous_active_escalations"])
        if not st.is_active:
            # Blocked: preserve escalation flags/reasons, show no superseded step content.
            actions = ("restart_on_current_release",) if (st.state == CONTENT_SUPERSEDED and st.current_version) \
                else ("end_session",)
            notice = st.notice or "This pathway version is no longer current."
            return Evaluation(
                pathway.pathway_id, pathway.version, node.node_id, node.node_type, notice, None, (), False,
                state.status, state.escalated, reasons, node.critical, (), (), actions, (), pathway.is_synthetic,
                "Progression is blocked because this content is no longer current.", st.state, notice,
                tuple(prior), pathway.title, acknowledged_escalations=acked,
                not_auto_clearable_escalations=not_auto)
        missing = [q for q in state.path if state.answers.get(q) == UNKNOWN]
        for ev in state.audit:
            if ev["action"] == "transition_unresolved":
                missing.extend(q for q in ev["questions"] if q not in state.answers or state.answers[q] == UNKNOWN)
        if not node.is_terminal and state.current_node not in state.answers:
            missing.append(state.current_node)
        unresolved = tuple(
            e.escalation_id for e in pathway.escalations
            if e.escalation_id not in state.active_escalations
            and e.when.evaluate3(state.answers) is Truth.UNKNOWN
            and any(state.answers.get(q) == UNKNOWN for q in e.when.questions()))
        if node.is_terminal:
            actions = ["reassess", "correct", "reset"]
        else:
            actions = ["answer", "reassess", "reset"] + (["correct"] if state.answers else [])
        if state.escalated:
            actions.append("acknowledge_escalation")
            if any(e.escalation_id in state.active_escalations and e.auto_clearable
                   and e.when.evaluate3(state.answers) is Truth.FALSE for e in pathway.escalations):
                actions.append("resolve_escalation")  # engine API only; not offered in the UI
        findings = self._findings(pathway, state, node)
        notice = None
        if node.is_terminal:
            notice = ("End of this pathway. This is not a confirmation that everything is fine."
                      + (" Some answers were unknown." if missing or unresolved else ""))
        return Evaluation(
            pathway.pathway_id, pathway.version, node.node_id, node.node_type, node.prompt, node.answer_type,
            tuple((o.value, o.label) for o in node.options), node.allow_unknown, state.status, state.escalated,
            reasons, node.critical, tuple(dict.fromkeys(missing)), unresolved, tuple(actions), node.protocol_ids,
            pathway.is_synthetic, notice, CONTENT_ACTIVE, None, tuple(prior), pathway.title,
            node.minimum, node.maximum, findings, acked, not_auto)

    @staticmethod
    def _findings(pathway: Pathway, state: AssessmentState, node: Node) -> Tuple[Tuple[str, str], ...]:
        out = [("escalation", e.escalation_id) for e in pathway.escalations_by_priority()
               if e.escalation_id in state.active_escalations]
        if node.is_terminal:
            out.append(("terminal", node.node_id))
        return tuple(out)
