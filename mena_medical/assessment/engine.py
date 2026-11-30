"""Deterministic assessment state machine.

* The engine consumes typed answers and returns the current node, escalation
  status and reasons, missing information and allowed next actions.
* Escalations take precedence over ordinary transitions and are sticky: later
  answers, reassessment and corrections never clear them. Only
  ``clear_escalation`` (explicit, reasoned, attributed and recorded in the
  audit log) can, and it refuses while the triggering condition still holds.
* A completed assessment is never reported as "safe" or "all clear".
* No language model participates in any transition.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..errors import (InvalidAnswerError, InvalidTransitionError, PathwayDefinitionError,
                      PathwayUnavailableError, TerminalStateError)
from .definition import UNKNOWN, Node, Pathway

STATUS_IN_PROGRESS = "in_progress"
STATUS_COMPLETE = "complete"
STATE_FORMAT = 1


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
        d = asdict(self)
        d["state_format"] = STATE_FORMAT
        return d

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "AssessmentState":
        if not isinstance(data, Mapping) or data.get("state_format") != STATE_FORMAT:
            raise InvalidTransitionError("Saved assessment state has an unsupported format.")
        fields = {k: copy.deepcopy(v) for k, v in data.items() if k != "state_format"}
        try:
            return cls(**fields)
        except TypeError as exc:
            raise InvalidTransitionError("Saved assessment state is malformed.") from exc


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
    allowed_actions: Tuple[str, ...]
    protocol_ids: Tuple[str, ...]
    is_synthetic: bool
    limitation_notice: Optional[str]


class AssessmentEngine:
    """Interprets validated ``Pathway`` objects. ``pathway_loader(pathway_id, version)``
    must return a validated Pathway or raise PathwayUnavailableError /
    PathwayDefinitionError (e.g. ``ContentRepository.get_pathway``)."""

    def __init__(self, pathway_loader: Callable[[str, str], Pathway]):
        self._load = pathway_loader
        self._cache: Dict[Tuple[str, str], Pathway] = {}

    # -- helpers -------------------------------------------------------------
    def pathway(self, pathway_id: str, version: str) -> Pathway:
        key = (pathway_id, version)
        if key not in self._cache:
            try:
                p = self._load(pathway_id, version)
            except (PathwayUnavailableError, PathwayDefinitionError):
                raise
            except Exception as exc:  # loader failures must not crash callers
                raise PathwayUnavailableError("The assessment pathway could not be loaded.") from exc
            if not isinstance(p, Pathway):
                raise PathwayUnavailableError("The assessment pathway could not be loaded.")
            self._cache[key] = p
        return self._cache[key]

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
        if answer == UNKNOWN and isinstance(answer, str):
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
    def _next_node(pathway: Pathway, node_id: str, answers: Mapping[str, Any]) -> str:
        for t in pathway.transitions_from(node_id):
            if t.when.evaluate(answers):
                return t.to_node
        # Unreachable for validated pathways (every question has a default).
        raise PathwayDefinitionError("No transition matched; the pathway definition is incomplete.")

    @staticmethod
    def _newly_triggered(pathway: Pathway, state: AssessmentState, answers: Mapping[str, Any]):
        return [e for e in pathway.escalations_by_priority()
                if e.escalation_id not in state.active_escalations and e.when.evaluate(answers)]

    def _replay(self, pathway: Pathway, answers: Mapping[str, Any]) -> Tuple[str, List[str]]:
        node_id, path = pathway.start, []
        for _ in range(len(pathway.nodes) + 1):
            node = pathway.nodes[node_id]
            if node.is_terminal or node_id not in answers:
                return node_id, path
            path.append(node_id)
            node_id = self._next_node(pathway, node_id, answers)
        raise PathwayDefinitionError("Pathway replay did not terminate.")

    @staticmethod
    def _status_for(pathway: Pathway, node_id: str) -> str:
        return STATUS_COMPLETE if pathway.nodes[node_id].is_terminal else STATUS_IN_PROGRESS

    def _apply_escalations(self, pathway: Pathway, state: AssessmentState) -> bool:
        newly = self._newly_triggered(pathway, state, state.answers)
        if not newly:
            return False
        for e in newly:
            state.active_escalations.append(e.escalation_id)
            self._audit(state, "escalation_triggered", escalation_id=e.escalation_id, reason=e.reason)
        state.current_node = newly[0].target  # highest priority wins
        state.status = self._status_for(pathway, state.current_node)
        return True

    # -- public API ----------------------------------------------------------
    def start(self, workflow_id: str, content_version: str) -> AssessmentState:
        pathway = self.pathway(workflow_id, content_version)
        state = AssessmentState(pathway.pathway_id, pathway.version, uuid.uuid4().hex, pathway.start)
        state.status = self._status_for(pathway, pathway.start)
        self._audit(state, "start")
        return state

    def submit(self, state: AssessmentState, question_id: str, answer: Any) -> AssessmentState:
        pathway = self.pathway(state.pathway_id, state.version)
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
            new.current_node = self._next_node(pathway, question_id, new.answers)
            new.status = self._status_for(pathway, new.current_node)
        return new

    def _change_answers(self, state: AssessmentState, changes: Mapping[str, Any], action: str,
                        **details: Any) -> AssessmentState:
        pathway = self.pathway(state.pathway_id, state.version)
        if not isinstance(changes, Mapping) or not changes:
            raise InvalidAnswerError("No observations were provided.")
        validated = {}
        for qid, ans in changes.items():
            node = pathway.nodes.get(qid)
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
            # Sticky: never navigate out of an escalated position implicitly.
            return new
        new.current_node, new.path = self._replay(pathway, new.answers)
        new.status = self._status_for(pathway, new.current_node)
        return new

    def reassess(self, state: AssessmentState, observations: Mapping[str, Any]) -> AssessmentState:
        """Record changed observations (the situation changed). Escalations are
        re-checked; active escalations remain."""
        return self._change_answers(state, observations, "reassess")

    def correct(self, state: AssessmentState, question_id: str, answer: Any, reason: str,
                actor: str) -> AssessmentState:
        """Audited correction of an earlier answer (it was recorded wrongly)."""
        if not isinstance(reason, str) or not reason.strip() or not isinstance(actor, str) or not actor.strip():
            raise InvalidTransitionError("A correction needs a reason and who made it.")
        if question_id not in state.answers:
            raise InvalidTransitionError("Only a previously answered question can be corrected.")
        return self._change_answers(state, {question_id: answer}, "correct", reason=reason, actor=actor)

    def clear_escalation(self, state: AssessmentState, escalation_id: str, reason: str,
                         actor: str) -> AssessmentState:
        """Explicit, audited removal of one escalation flag. Refused while the
        escalation's condition still holds for the recorded answers."""
        pathway = self.pathway(state.pathway_id, state.version)
        if not isinstance(reason, str) or not reason.strip() or not isinstance(actor, str) or not actor.strip():
            raise InvalidTransitionError("Clearing an escalation needs a reason and who made it.")
        if escalation_id not in state.active_escalations:
            raise InvalidTransitionError("That escalation is not active.")
        esc = next(e for e in pathway.escalations if e.escalation_id == escalation_id)
        if esc.when.evaluate(state.answers):
            raise InvalidTransitionError(
                "The escalation condition is still present. Correct the recorded answer first.")
        new = copy.deepcopy(state)
        new.active_escalations.remove(escalation_id)
        new.cleared_escalations.append(escalation_id)
        self._audit(new, "escalation_cleared", escalation_id=escalation_id, reason=reason, actor=actor)
        if not new.escalated:
            new.current_node, new.path = self._replay(pathway, new.answers)
            new.status = self._status_for(pathway, new.current_node)
        return new

    def reset(self, state: AssessmentState) -> AssessmentState:
        """Start a fresh session for the same pathway. The new session's audit
        log records what the previous session held, including escalations."""
        new = self.start(state.pathway_id, state.version)
        self._audit(new, "reset_from", previous_session=state.session_id,
                    previous_active_escalations=list(state.active_escalations),
                    previous_answer_count=len(state.answers))
        return new

    def evaluate(self, state: AssessmentState) -> Evaluation:
        pathway = self.pathway(state.pathway_id, state.version)
        node = pathway.nodes.get(state.current_node)
        if node is None:
            raise InvalidTransitionError("The assessment state refers to an unknown step.")
        missing = [q for q in state.path if state.answers.get(q) == UNKNOWN]
        if not node.is_terminal and state.current_node not in state.answers:
            missing.append(state.current_node)
        if node.is_terminal:
            actions = ["reassess", "correct", "reset"]
        else:
            actions = ["answer", "reassess", "reset"] + (["correct"] if state.answers else [])
        if state.escalated:
            actions.append("clear_escalation")
        reasons = tuple(e.reason for e in pathway.escalations if e.escalation_id in state.active_escalations)
        notice = None
        if node.is_terminal:
            notice = ("End of this pathway. This is not a confirmation that everything is fine."
                      + (" Some answers were unknown." if missing else ""))
        return Evaluation(
            pathway.pathway_id, pathway.version, node.node_id, node.node_type, node.prompt, node.answer_type,
            tuple((o.value, o.label) for o in node.options), node.allow_unknown, state.status, state.escalated,
            reasons, node.critical, tuple(missing), tuple(actions), node.protocol_ids, pathway.is_synthetic, notice)
