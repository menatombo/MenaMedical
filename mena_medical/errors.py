"""Exception hierarchy. Messages are written to be safe to show to a user:
they never include stack traces, SQL, file contents or user-entered text."""


class MenaMedicalError(Exception):
    """Base class for all expected, handled application errors."""


class ConfigurationError(MenaMedicalError):
    """Configuration is invalid; callers fall back to safe defaults."""


class KnowledgeStoreError(MenaMedicalError):
    """The local knowledge database is missing, unreadable or inconsistent."""


class SchemaVersionError(KnowledgeStoreError):
    """The database schema is newer than this build understands, or migrations are inconsistent."""


class FixtureError(KnowledgeStoreError):
    """A fixture file is missing, malformed or not explicitly synthetic."""


class ContentGateError(MenaMedicalError):
    """An operation would mix or expose content outside the active content gate."""


class PathwayDefinitionError(MenaMedicalError):
    """An assessment pathway definition is malformed or fails validation."""

    def __init__(self, message, problems=None):
        super().__init__(message)
        self.problems = list(problems or [])


class PathwayUnavailableError(MenaMedicalError):
    """The requested assessment pathway does not exist in the active content gate."""


class AssessmentError(MenaMedicalError):
    """Base class for assessment session errors."""


class InvalidAnswerError(AssessmentError):
    """An answer does not match the question's declared type or options."""


class InvalidTransitionError(AssessmentError):
    """The requested action is not allowed from the current session state."""


class StateValidationError(InvalidTransitionError):
    """A saved/restored assessment state failed structural or semantic validation.
    The engine never partially trusts such a state."""


class PathwayNotCurrentError(InvalidTransitionError):
    """The session's pathway version was withdrawn or superseded; progression is blocked."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class TerminalStateError(InvalidTransitionError):
    """The session has reached a terminal node; only reset or audited actions are allowed."""


class SessionStoreError(MenaMedicalError):
    """Optional session persistence failed; the in-memory session is unaffected."""


class SessionStoreCorruptError(SessionStoreError):
    """The session store file or a stored session failed integrity checks. It is left untouched."""


class SessionStoreIncompatibleError(SessionStoreError):
    """The session store uses a storage format or codec this build does not understand."""


class InferenceUnavailableError(MenaMedicalError):
    """Optional local inference is not available."""
