# Model manifest: gpt-oss-20b (GGUF, MXFP4)

| Field | Value |
|---|---|
| Source repo | https://huggingface.co/ggml-org/gpt-oss-20b-GGUF |
| Obtained by | `git clone` (GIT_LFS_SKIP_SMUDGE=1) + `git lfs pull --include gpt-oss-20b-MXFP4.gguf` |
| Repo commit | `41e8a94d15d62070b36cf4553a0250717ecf46b8` (2026-11-12 04:57 ET) |
| Upstream base model | https://huggingface.co/openai/gpt-oss-20b @ `6cee5e81ee83917806bbde320786a8fb61efebee` (per `.src_sha`) |
| File | `gpt-oss-20b-GGUF/gpt-oss-20b-MXFP4.gguf` |
| Size | 12,109,566,624 bytes (11.28 GiB) |
| SHA256 (computed) | `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901` |
| LFS oid sha256 | `27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901` (match) |
| License | Apache-2.0 (see `licenses/gpt-oss-20b-LICENSE.txt`, plus `licenses/gpt-oss-20b-USAGE_POLICY.txt`) |
| Verified | 2026-11-30, real file (not an LFS pointer, not a symlink/hardlink to any cache) |

Not downloaded (left as 134-135 byte LFS pointers in the clone): `eagle3-gpt-oss-20b-BF16.gguf`,
`eagle3-gpt-oss-20b-Q8_0.gguf` (optional speculative-decoding draft heads).

Disk note: Git LFS keeps a second copy in `.git\lfs\objects` (12,109,566,624 bytes), so the clone
uses about 24.2 GB. `git lfs prune` inside the clone can't drop the checked-out object; to reclaim
space you can delete `.git\lfs\objects` after verifying the checksum (re-run `git lfs pull` to restore).
