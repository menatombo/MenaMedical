"""Pathway definitions: parsing, validation and the typed predicate language.

Authoring format: JSON objects as documented in
``knowledge/schema/assessment-pathway.schema.json``. This module is the
authoritative validator; the JSON Schema file is published documentation.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from ..errors import PathwayDefinitionError

UNKNOWN = "unknown"  # reserved answer meaning "not known / not sure"
ANSWER_TYPES = ("choice", "boolean", "integer")
NODE_TYPES = ("question", "terminal")
_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_PATHWAY_ID = re.compile(r"^[a-z][a-z0-9_.\-]{0,127}$")
MAX_PREDICATE_DEPTH = 8
MAX_NODES = 500
MAX_TEXT = 2000

_TOP_KEYS = {"pathway_id", "version", "title", "content_class", "is_synthetic", "start",
             "nodes", "transitions", "escalations", "notes"}
_TOP_REQUIRED = _TOP_KEYS - {"notes"}
_QUESTION_KEYS = {"id", "type", "prompt", "answer_type", "options", "allow_unknown", "min", "max", "critical"}
_TERMINAL_KEYS = {"id", "type", "prompt", "critical", "protocol_ids"}
_OPTION_KEYS = {"value", "label"}
_TRANSITION_KEYS = {"from", "priority", "when", "to"}
# ``clearance`` is required: every condition must declare its own clearance
# policy explicitly; there is no implicit default and a missing value rejects
# the whole pathway (fail closed). ``dismissal`` is optional and defaults to the
# conservative "not_permitted".
_ESCALATION_KEYS = {"id", "priority", "when", "target", "reason", "on_unknown", "clearance"}
_ESCALATION_OPTIONAL = {"dismissal"}


# ---------------------------------------------------------------------------
# Predicates: explicit three-valued (Kleene) logic
# ---------------------------------------------------------------------------
class Truth(enum.Enum):
    """Result of evaluating a predicate. UNKNOWN means the answers needed to
    decide are missing or were recorded as "unknown". UNKNOWN is never
    treated as TRUE (and, unlike a Boolean, negating it stays UNKNOWN)."""

    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"

    def __bool__(self):  # pragma: no cover - guard against accidental truthiness
        raise TypeError("Truth values must be compared explicitly (e.g. is Truth.TRUE).")


T, F, U = Truth.TRUE, Truth.FALSE, Truth.UNKNOWN


def t_not(a: Truth) -> Truth:
    return F if a is T else T if a is F else U


def t_and(values) -> Truth:
    values = list(values)
    if any(v is F for v in values):
        return F
    if any(v is U for v in values):
        return U
    return T


def t_or(values) -> Truth:
    values = list(values)
    if any(v is T for v in values):
        return T
    if any(v is U for v in values):
        return U
    return F


def _of(flag: bool) -> Truth:
    return T if flag else F


@dataclass(frozen=True)
class Predicate:
    op: str
    question: Optional[str] = None
    value: Any = None
    values: Tuple[Any, ...] = ()
    children: Tuple["Predicate", ...] = ()

    def evaluate3(self, answers: Mapping[str, Any]) -> Truth:
        result = _EVALUATORS[self.op](self, answers)
        if not isinstance(result, Truth):  # defensive: evaluators must return Truth
            raise PathwayDefinitionError("Predicate evaluation produced an invalid value.")
        return result

    def holds(self, answers: Mapping[str, Any]) -> bool:
        """True only when the predicate is definitely TRUE."""
        return self.evaluate3(answers) is T

    def questions(self) -> Tuple[str, ...]:
        found = [self.question] if self.question else []
        for c in self.children:
            found.extend(c.questions())
        return tuple(dict.fromkeys(found))


def _known(answers: Mapping[str, Any], qid: str) -> Tuple[bool, Any]:
    if qid not in answers:
        return False, None
    value = answers[qid]
    if isinstance(value, str) and value == UNKNOWN:
        return False, None
    return True, value


def _same(a: Any, b: Any) -> bool:
    # Strict typed equality: True must not equal 1.
    return type(a) is type(b) and a == b


def _compare(p, answers, test) -> Truth:
    ok, v = _known(answers, p.question)
    if not ok:
        return U  # missing or "unknown" answers can never decide a comparison
    return _of(test(v))


_EVALUATORS: Dict[str, Callable[[Predicate, Mapping[str, Any]], Truth]] = {
    "always": lambda p, a: T,
    "eq": lambda p, a: _compare(p, a, lambda v: _same(v, p.value)),
    "neq": lambda p, a: _compare(p, a, lambda v: not _same(v, p.value)),
    "in": lambda p, a: _compare(p, a, lambda v: any(_same(v, x) for x in p.values)),
    "gte": lambda p, a: _compare(p, a, lambda v: v >= p.value),
    "lte": lambda p, a: _compare(p, a, lambda v: v <= p.value),
    # Data-availability predicates are two-valued by design: whether an answer
    # was given (or was explicitly "unknown") is itself always known.
    "answered": lambda p, a: _of(_known(a, p.question)[0]),
    "unknown": lambda p, a: _of(p.question in a and isinstance(a[p.question], str) and a[p.question] == UNKNOWN),
    "all": lambda p, a: t_and(c.evaluate3(a) for c in p.children),
    "any": lambda p, a: t_or(c.evaluate3(a) for c in p.children),
    "not": lambda p, a: t_not(p.children[0].evaluate3(a)),
}
ALLOWED_OPERATORS = frozenset(_EVALUATORS)
ESCALATION_ON_UNKNOWN = ("escalate", "flag")
# Per-condition clearance policy (never a global or user-facing setting).
#   auto_on_correction  - the engine may clear the escalation when a correction of an
#                         erroneous input makes its condition definitely FALSE; explicit
#                         resolution is allowed when the condition is FALSE.
#   not_auto_clearable  - neither correction nor resolution clears it; it stays for the
#                         session unless a protocol-defined dismissal policy exists.
CLEARANCE_AUTO = "auto_on_correction"
CLEARANCE_NOT_AUTO = "not_auto_clearable"
CLEARANCE_POLICIES = (CLEARANCE_AUTO, CLEARANCE_NOT_AUTO)
# Dismissal policy: "not_permitted" (default) or "protocol_defined". A protocol-defined
# dismissal needs separate clinical validation, so only synthetic pathways may declare it.
DISMISSAL_NOT_PERMITTED = "not_permitted"
DISMISSAL_PROTOCOL = "protocol_defined"
DISMISSAL_POLICIES = (DISMISSAL_NOT_PERMITTED, DISMISSAL_PROTOCOL)


# ---------------------------------------------------------------------------
# Definition model
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Option:
    value: str
    label: str


@dataclass(frozen=True)
class Node:
    node_id: str
    node_type: str
    prompt: str
    answer_type: Optional[str] = None
    options: Tuple[Option, ...] = ()
    allow_unknown: bool = False
    minimum: Optional[int] = None
    maximum: Optional[int] = None
    critical: bool = False
    protocol_ids: Tuple[str, ...] = ()

    @property
    def is_terminal(self) -> bool:
        return self.node_type == "terminal"

    def option_values(self) -> Tuple[str, ...]:
        return tuple(o.value for o in self.options)


@dataclass(frozen=True)
class Transition:
    from_node: str
    priority: int
    when: Predicate
    to_node: str
    when_raw: Any = field(compare=False, default=None)


@dataclass(frozen=True)
class Escalation:
    escalation_id: str
    priority: int
    when: Predicate
    target: str
    reason: str
    on_unknown: str = "flag"
    when_raw: Any = field(compare=False, default=None)
    clearance: str = CLEARANCE_NOT_AUTO
    dismissal: str = DISMISSAL_NOT_PERMITTED

    @property
    def auto_clearable(self) -> bool:
        return self.clearance == CLEARANCE_AUTO


@dataclass(frozen=True)
class Pathway:
    pathway_id: str
    version: str
    title: str
    content_class: str
    is_synthetic: bool
    start: str
    nodes: Dict[str, Node]
    transitions: Tuple[Transition, ...]
    escalations: Tuple[Escalation, ...]

    def transitions_from(self, node_id: str) -> List[Transition]:
        return sorted((t for t in self.transitions if t.from_node == node_id),
                      key=lambda t: t.priority, reverse=True)

    def escalations_by_priority(self) -> List[Escalation]:
        return sorted(self.escalations, key=lambda e: e.priority, reverse=True)


# ---------------------------------------------------------------------------
# Parsing and validation
# ---------------------------------------------------------------------------
class _Problems:
    def __init__(self):
        self.items: List[str] = []

    def add(self, msg: str) -> None:
        self.items.append(msg)


def _key(v: Any) -> Optional[str]:
    """Return v if it can safely be used as an identifier/dict key, else None.
    Every definition-supplied value is passed through this before any dict or
    set lookup, so malformed values (lists, dicts, None, numbers) produce a
    PathwayDefinitionError instead of a TypeError."""
    return v if isinstance(v, str) else None


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _text(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip()) and len(v) <= MAX_TEXT


def _check_value(node: Node, value: Any, where: str, problems: _Problems) -> None:
    if node.answer_type == "choice":
        if not isinstance(value, str) or value not in node.option_values():
            problems.add(f"{where}: value is not an option of question '{node.node_id}'.")
    elif node.answer_type == "boolean":
        if not isinstance(value, bool):
            problems.add(f"{where}: boolean question '{node.node_id}' needs a true/false value.")
    elif node.answer_type == "integer":
        if not _is_int(value):
            problems.add(f"{where}: integer question '{node.node_id}' needs an integer value.")
        elif not (node.minimum <= value <= node.maximum):
            problems.add(f"{where}: value outside the declared range of '{node.node_id}'.")


def _parse_predicate(raw: Any, nodes: Dict[str, Node], where: str, problems: _Problems,
                     depth: int = 0) -> Optional[Predicate]:
    if depth > MAX_PREDICATE_DEPTH:
        problems.add(f"{where}: predicate nesting is too deep.")
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("op"), str):
        problems.add(f"{where}: predicate must be an object with an 'op'.")
        return None
    op = raw["op"]
    if op not in ALLOWED_OPERATORS:
        problems.add(f"{where}: operator '{op}' is not allowed.")
        return None
    allowed_keys = {
        "always": {"op"},
        "eq": {"op", "question", "value"}, "neq": {"op", "question", "value"},
        "gte": {"op", "question", "value"}, "lte": {"op", "question", "value"},
        "in": {"op", "question", "values"},
        "answered": {"op", "question"}, "unknown": {"op", "question"},
        "all": {"op", "of"}, "any": {"op", "of"}, "not": {"op", "of"},
    }[op]
    extra = set(raw) - allowed_keys
    missing = allowed_keys - set(raw)
    if extra:
        problems.add(f"{where}: unexpected predicate fields {sorted(extra)}.")
        return None
    if missing:
        problems.add(f"{where}: missing predicate fields {sorted(missing)}.")
        return None
    if op == "always":
        return Predicate("always")
    if op in ("all", "any", "not"):
        of = raw["of"]
        if not isinstance(of, list) or not of or (op == "not" and len(of) != 1):
            problems.add(f"{where}: '{op}' needs {'exactly one' if op == 'not' else 'a non-empty list of'} predicate(s).")
            return None
        children = []
        for i, child in enumerate(of):
            if isinstance(child, dict) and child.get("op") == "always":
                problems.add(f"{where}.of[{i}]: 'always' may not be nested.")
                return None
            c = _parse_predicate(child, nodes, f"{where}.of[{i}]", problems, depth + 1)
            if c is None:
                return None
            children.append(c)
        return Predicate(op, children=tuple(children))
    qid = _key(raw["question"])
    node = nodes.get(qid) if qid is not None else None
    if node is None or node.node_type != "question":
        problems.add(f"{where}: predicate refers to an unknown question.")
        return None
    if op == "answered":
        return Predicate(op, question=qid)
    if op == "unknown":
        if not node.allow_unknown:
            problems.add(f"{where}: 'unknown' used on question '{qid}' that does not allow unknown.")
            return None
        return Predicate(op, question=qid)
    if op in ("gte", "lte"):
        if node.answer_type != "integer":
            problems.add(f"{where}: '{op}' is only valid for integer questions.")
            return None
    if op == "in":
        values = raw["values"]
        if not isinstance(values, list) or not values:
            problems.add(f"{where}: 'in' needs a non-empty list of values.")
            return None
        before = len(problems.items)
        for v in values:
            _check_value(node, v, where, problems)
        if len(problems.items) != before:
            return None
        return Predicate(op, question=qid, values=tuple(values))
    before = len(problems.items)
    _check_value(node, raw["value"], where, problems)
    if len(problems.items) != before:
        return None
    return Predicate(op, question=qid, value=raw["value"])


def _parse_node(raw: Any, i: int, problems: _Problems) -> Optional[Node]:
    where = f"nodes[{i}]"
    if not isinstance(raw, dict):
        problems.add(f"{where}: must be an object.")
        return None
    ntype = raw.get("type")
    if ntype not in NODE_TYPES:
        problems.add(f"{where}: type must be 'question' or 'terminal'.")
        return None
    allowed = _QUESTION_KEYS if ntype == "question" else _TERMINAL_KEYS
    extra = set(raw) - allowed
    if extra:
        problems.add(f"{where}: unknown fields {sorted(extra)}.")
        return None
    nid = raw.get("id")
    if not isinstance(nid, str) or not _ID.match(nid):
        problems.add(f"{where}: id must match {_ID.pattern}.")
        return None
    if not _text(raw.get("prompt")):
        problems.add(f"{where}: prompt must be non-empty text.")
        return None
    critical = raw.get("critical", False)
    if not isinstance(critical, bool):
        problems.add(f"{where}: critical must be a boolean.")
        return None
    if ntype == "terminal":
        pids = raw.get("protocol_ids", [])
        if not isinstance(pids, list) or not all(isinstance(p, str) and p for p in pids):
            problems.add(f"{where}: protocol_ids must be a list of strings.")
            return None
        return Node(nid, "terminal", raw["prompt"], critical=critical, protocol_ids=tuple(pids))
    atype = raw.get("answer_type")
    if atype not in ANSWER_TYPES:
        problems.add(f"{where}: answer_type must be one of {ANSWER_TYPES}.")
        return None
    allow_unknown = raw.get("allow_unknown", False)
    if not isinstance(allow_unknown, bool):
        problems.add(f"{where}: allow_unknown must be a boolean.")
        return None
    options: List[Option] = []
    minimum = maximum = None
    if atype == "choice":
        raw_opts = raw.get("options")
        if not isinstance(raw_opts, list) or len(raw_opts) < 2:
            problems.add(f"{where}: choice questions need at least two options.")
            return None
        seen = set()
        for j, o in enumerate(raw_opts):
            if not isinstance(o, dict) or set(o) != _OPTION_KEYS or not _text(o.get("label")) \
                    or not isinstance(o.get("value"), str) or not _ID.match(o["value"]):
                problems.add(f"{where}.options[{j}]: needs 'value' (identifier) and 'label'.")
                return None
            if o["value"] == UNKNOWN:
                problems.add(f"{where}.options[{j}]: '{UNKNOWN}' is reserved; use allow_unknown.")
                return None
            if o["value"] in seen:
                problems.add(f"{where}.options[{j}]: duplicate option value.")
                return None
            seen.add(o["value"])
            options.append(Option(o["value"], o["label"]))
        if "min" in raw or "max" in raw:
            problems.add(f"{where}: min/max are only valid for integer questions.")
            return None
    else:
        if "options" in raw:
            problems.add(f"{where}: options are only valid for choice questions.")
            return None
        if atype == "integer":
            minimum, maximum = raw.get("min"), raw.get("max")
            if not (_is_int(minimum) and _is_int(maximum) and minimum <= maximum):
                problems.add(f"{where}: integer questions need integer min <= max.")
                return None
        elif "min" in raw or "max" in raw:
            problems.add(f"{where}: min/max are only valid for integer questions.")
            return None
    return Node(nid, "question", raw["prompt"], atype, tuple(options), allow_unknown, minimum, maximum, critical)


def parse_pathway(raw: Any) -> Pathway:
    """Parse and fully validate a pathway definition. Raises PathwayDefinitionError
    listing every problem found."""
    problems = _Problems()
    if not isinstance(raw, dict):
        raise PathwayDefinitionError("Pathway definition must be a JSON object.")
    if not all(isinstance(k, str) for k in raw):
        raise PathwayDefinitionError("Invalid pathway definition.", ["field names must be strings."])
    extra = set(raw) - _TOP_KEYS
    missing = _TOP_REQUIRED - set(raw)
    if extra:
        problems.add(f"unknown top-level fields {sorted(extra)}.")
    if missing:
        problems.add(f"missing top-level fields {sorted(missing)}.")
    if problems.items:
        raise PathwayDefinitionError("Invalid pathway definition.", problems.items)

    if not isinstance(raw["pathway_id"], str) or not _PATHWAY_ID.match(raw["pathway_id"]):
        problems.add("pathway_id is not a valid identifier.")
    if not _text(raw["version"]):
        problems.add("version must be non-empty text.")
    if not _text(raw["title"]):
        problems.add("title must be non-empty text.")
    if raw["content_class"] not in ("synthetic", "clinical") or not isinstance(raw["is_synthetic"], bool) \
            or (raw["content_class"] == "synthetic") != raw["is_synthetic"]:
        problems.add("content_class and is_synthetic must agree ('synthetic' with true, 'clinical' with false).")
    for key in ("nodes", "transitions", "escalations"):
        if not isinstance(raw[key], list):
            problems.add(f"{key} must be a list.")
    if problems.items:
        raise PathwayDefinitionError("Invalid pathway definition.", problems.items)
    if not raw["nodes"] or len(raw["nodes"]) > MAX_NODES:
        raise PathwayDefinitionError("Invalid pathway definition.", [f"nodes must contain 1..{MAX_NODES} entries."])

    nodes: Dict[str, Node] = {}
    for i, rn in enumerate(raw["nodes"]):
        node = _parse_node(rn, i, problems)
        if node is None:
            continue
        if node.node_id in nodes:
            problems.add(f"nodes[{i}]: duplicate node id '{node.node_id}'.")
            continue
        nodes[node.node_id] = node
    if problems.items:
        raise PathwayDefinitionError("Invalid pathway definition.", problems.items)
    if _key(raw["start"]) is None or raw["start"] not in nodes:
        problems.add("start refers to an unknown node.")
    if not any(n.is_terminal for n in nodes.values()):
        problems.add("pathway has no terminal node.")

    transitions: List[Transition] = []
    for i, rt in enumerate(raw["transitions"]):
        where = f"transitions[{i}]"
        if not isinstance(rt, dict) or set(rt) != _TRANSITION_KEYS:
            problems.add(f"{where}: needs exactly {sorted(_TRANSITION_KEYS)}.")
            continue
        fk, tk = _key(rt["from"]), _key(rt["to"])
        src = nodes.get(fk) if fk is not None else None
        dst = nodes.get(tk) if tk is not None else None
        if src is None or dst is None:
            problems.add(f"{where}: refers to an unknown node.")
            continue
        if src.is_terminal:
            problems.add(f"{where}: terminal node '{src.node_id}' cannot have outgoing transitions.")
            continue
        if not _is_int(rt["priority"]):
            problems.add(f"{where}: priority must be an integer.")
            continue
        if src.critical and not dst.critical:
            problems.add(f"{where}: a critical node may only lead to critical nodes.")
            continue
        pred = _parse_predicate(rt["when"], nodes, f"{where}.when", problems)
        if pred is None:
            continue
        transitions.append(Transition(src.node_id, rt["priority"], pred, dst.node_id, rt["when"]))

    for nid, node in nodes.items():
        if node.is_terminal:
            continue
        outgoing = [t for t in transitions if t.from_node == nid]
        prios = [t.priority for t in outgoing]
        if len(prios) != len(set(prios)):
            problems.add(f"question '{nid}' has transitions with duplicate priorities.")
        defaults = [t for t in outgoing if t.when.op == "always"]
        if len(defaults) != 1:
            problems.add(f"question '{nid}' needs exactly one default ('always') transition.")
        elif outgoing and defaults[0].priority != min(prios):
            problems.add(f"question '{nid}': the default transition must have the lowest priority.")

    escalations: List[Escalation] = []
    esc_ids, esc_prios = set(), set()
    for i, re_ in enumerate(raw["escalations"]):
        where = f"escalations[{i}]"
        if isinstance(re_, dict) and "clearance" not in re_:
            problems.add(f"{where}: clearance is required and must be declared explicitly as one of "
                         f"{CLEARANCE_POLICIES} (there is no default).")
            continue
        if (not isinstance(re_, dict) or not _ESCALATION_KEYS <= set(re_)
                or set(re_) - _ESCALATION_KEYS - _ESCALATION_OPTIONAL):
            problems.add(f"{where}: needs exactly {sorted(_ESCALATION_KEYS)} plus optional "
                         f"{sorted(_ESCALATION_OPTIONAL)}.")
            continue
        clearance = re_["clearance"]
        if _key(clearance) not in CLEARANCE_POLICIES:
            problems.add(f"{where}: clearance must be one of {CLEARANCE_POLICIES}.")
            continue
        dismissal = re_.get("dismissal", DISMISSAL_NOT_PERMITTED)
        if _key(dismissal) not in DISMISSAL_POLICIES:
            problems.add(f"{where}: dismissal must be one of {DISMISSAL_POLICIES}.")
            continue
        if dismissal == DISMISSAL_PROTOCOL and raw.get("is_synthetic") is not True:
            problems.add(f"{where}: a protocol-defined dismissal requires separate clinical validation and is "
                         "not accepted for non-synthetic content.")
            continue
        if not isinstance(re_["id"], str) or not _ID.match(re_["id"]) or re_["id"] in esc_ids:
            problems.add(f"{where}: id must be a unique identifier.")
            continue
        if not _is_int(re_["priority"]) or re_["priority"] in esc_prios:
            problems.add(f"{where}: priority must be a unique integer.")
            continue
        target_key = _key(re_["target"])
        target = nodes.get(target_key) if target_key is not None else None
        if target is None or not target.critical:
            problems.add(f"{where}: target must be an existing node marked critical.")
            continue
        if not _text(re_["reason"]):
            problems.add(f"{where}: reason must be non-empty text.")
            continue
        if _key(re_["on_unknown"]) not in ESCALATION_ON_UNKNOWN:
            problems.add(f"{where}: on_unknown must be one of {ESCALATION_ON_UNKNOWN} (decided by clinical reviewers).")
            continue
        if isinstance(re_["when"], dict) and re_["when"].get("op") == "always":
            problems.add(f"{where}: an escalation cannot be unconditional.")
            continue
        pred = _parse_predicate(re_["when"], nodes, f"{where}.when", problems)
        if pred is None:
            continue
        esc_ids.add(re_["id"])
        esc_prios.add(re_["priority"])
        escalations.append(Escalation(re_["id"], re_["priority"], pred, target.node_id, re_["reason"],
                                      re_["on_unknown"], re_["when"], clearance, dismissal))

    if problems.items:
        raise PathwayDefinitionError("Invalid pathway definition.", problems.items)

    # Reachability (transitions plus escalation jumps) and acyclicity (transitions).
    edges: Dict[str, List[str]] = {nid: [] for nid in nodes}
    for t in transitions:
        edges[t.from_node].append(t.to_node)
    reachable, stack = set(), [raw["start"]] + [e.target for e in escalations]
    while stack:
        n = stack.pop()
        if n in reachable:
            continue
        reachable.add(n)
        stack.extend(edges[n])
    unreachable = sorted(set(nodes) - reachable)
    if unreachable:
        problems.add(f"unreachable nodes: {unreachable}.")
    white, grey, black = 0, 1, 2
    colour = {n: white for n in nodes}

    def visit(n: str) -> bool:
        colour[n] = grey
        for m in edges[n]:
            if colour[m] == grey or (colour[m] == white and visit(m)):
                return True
        colour[n] = black
        return False

    if any(colour[n] == white and visit(n) for n in nodes):
        problems.add("transitions contain a cycle; pathways must terminate.")
    if problems.items:
        raise PathwayDefinitionError("Invalid pathway definition.", problems.items)

    return Pathway(raw["pathway_id"], raw["version"], raw["title"], raw["content_class"], raw["is_synthetic"],
                   raw["start"], nodes, tuple(transitions), tuple(escalations))
