"""Codec seam for stored session payloads.

Every byte string the session store writes for a session (event payloads and
the state snapshot) passes through a codec. The only codec in this prototype is
``NullCodec``: it does **not** protect data and exists for synthetic
development data only. It is refused for any non-synthetic content gate.

A future protecting codec must use a vetted, standard authenticated-encryption
construction from a maintained library, with a key protected by the operating
system (for example a data key wrapped with Windows DPAPI). No cryptographic
algorithm is implemented here. Note the limits documented in
``docs/SESSION_PERSISTENCE.md``: a payload codec does not protect SQLite
metadata, journals, WAL or temporary files, so a clinical build would need
full-database or full-disk protection as well.
"""

from __future__ import annotations

from typing import Protocol

from ..errors import SessionStoreIncompatibleError


class SessionCodec(Protocol):
    name: str
    protects_data: bool

    def encode(self, plaintext: bytes) -> bytes: ...

    def decode(self, stored: bytes) -> bytes: ...


class NullCodec:
    """Identity codec for synthetic development data. Provides no confidentiality."""

    name = "none-synthetic-dev"
    protects_data = False

    def encode(self, plaintext: bytes) -> bytes:
        if not isinstance(plaintext, bytes):
            raise TypeError("codec input must be bytes")
        return plaintext

    def decode(self, stored: bytes) -> bytes:
        if not isinstance(stored, bytes):
            raise TypeError("codec input must be bytes")
        return stored


NULL_CODEC = NullCodec()


def check_codec_for_content(codec: SessionCodec, content_class: str) -> None:
    """Refuse a non-protecting codec for anything other than synthetic content."""
    if content_class != "synthetic" and not getattr(codec, "protects_data", False):
        raise SessionStoreIncompatibleError(
            "Session persistence for non-synthetic content requires a protecting codec, which this build does not have.")
