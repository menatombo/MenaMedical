"""Optional, opt-in local session persistence (off by default).

See ``docs/SESSION_PERSISTENCE.md``. Sessions are kept only in memory unless
persistence is enabled in config *and* the operator accepts the startup consent
prompt for that run (decline is the default).
"""

from .codec import NULL_CODEC, NullCodec, SessionCodec  # noqa: F401
from .store import (LOAD_BLOCKED, LOAD_CORRUPT, LOAD_OK, LOAD_PROTOCOL_MISMATCH, LoadResult,  # noqa: F401
                    SessionStore, SessionSummary)
