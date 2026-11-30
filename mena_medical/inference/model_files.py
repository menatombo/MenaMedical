"""Read-only inspection of local model files (no loading, no network).

Reads at most the first few bytes of a file to distinguish a real GGUF file
from a Git LFS pointer or something else."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

GGUF_MAGIC = b"GGUF"
LFS_POINTER_PREFIX = b"version https://git-lfs.github.com/spec/v1"
MIN_REAL_MODEL_BYTES = 1024 * 1024


@dataclass(frozen=True)
class ModelFileReport:
    path: Path
    exists: bool
    size_bytes: int = 0
    is_lfs_pointer: bool = False
    is_gguf: bool = False
    gguf_version: Optional[int] = None
    tensor_count: Optional[int] = None
    metadata_kv_count: Optional[int] = None
    problem: Optional[str] = None

    @property
    def looks_usable(self) -> bool:
        return self.exists and self.is_gguf and not self.is_lfs_pointer and self.size_bytes >= MIN_REAL_MODEL_BYTES


def inspect_model_file(path: Path) -> ModelFileReport:
    path = Path(path)
    if not path.is_file():
        return ModelFileReport(path, False, problem="Model file not found.")
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            head = fh.read(64)
    except OSError:
        return ModelFileReport(path, True, problem="Model file could not be read.")
    if head.startswith(LFS_POINTER_PREFIX):
        return ModelFileReport(path, True, size, is_lfs_pointer=True,
                               problem="File is a Git LFS pointer, not model weights.")
    if not head.startswith(GGUF_MAGIC) or len(head) < 24:
        return ModelFileReport(path, True, size, problem="File is not a GGUF model.")
    version, tensors, kvs = struct.unpack_from("<IQQ", head, 4)
    problem = None if size >= MIN_REAL_MODEL_BYTES else "GGUF file is too small to contain model weights."
    return ModelFileReport(path, True, size, False, True, version, tensors, kvs, problem)
