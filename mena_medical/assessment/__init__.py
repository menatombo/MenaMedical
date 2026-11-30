"""Deterministic branching assessment engine (foundation).

Only declarative pathway definitions are interpreted. There is no eval, no
code execution, no SQL fragments and no model-generated rules: predicates are
limited to the allowlisted operators in ``definition.ALLOWED_OPERATORS``.
"""

from .definition import ALLOWED_OPERATORS, UNKNOWN, Pathway, parse_pathway  # noqa: F401
from .engine import AssessmentEngine, AssessmentState, Evaluation  # noqa: F401
