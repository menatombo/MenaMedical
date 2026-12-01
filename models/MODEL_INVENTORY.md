# Model inventory (read-only inspection, 2026-11-30)

Companion to `MODEL_MANIFEST.md` (acquisition record, unchanged). Nothing was
downloaded, moved, converted or requantized. Weights stay gitignored; this
file, `MODEL_MANIFEST.md` and `SHA256SUMS.txt` are trackable.

## Files present under `models/`

| File | Bytes | Kind | Status |
|---|---|---|---|
| `gpt-oss-20b-GGUF/gpt-oss-20b-MXFP4.gguf` | 12,109,566,624 | GGUF v3 weights | Real file. SHA256 re-computed 2026-11-30 (12.4 s): `27cd6c43…ae35901`, matches manifest and LFS oid. |
| `gpt-oss-20b-GGUF/eagle3-gpt-oss-20b-Q8_0.gguf` | 134 | Git LFS pointer | Not downloaded (target 921,488,000 bytes, oid `6955f98a…7d63f`). Optional speculative-decoding draft head. |
| `gpt-oss-20b-GGUF/eagle3-gpt-oss-20b-BF16.gguf` | 135 | Git LFS pointer | Not downloaded (target 1,722,588,800 bytes, oid `b82e890a…65aa`). Optional draft head. |
| `gpt-oss-20b-GGUF/README.md`, `.gitattributes`, `.src_sha`, `convert.log` | small | upstream repo files | `.src_sha`: PRIMARY `6cee5e81…` (openai/gpt-oss-20b), EAGLE3 `c2825cb4…`. |
| `gpt-oss-20b-GGUF/.git/` | not measured | git + LFS object store of the clone | Not inspected. Per `MODEL_MANIFEST.md` it holds a second 12,109,566,624-byte copy of the weights. |

## GGUF header of the MXFP4 file

Read with a standard-library parser (metadata only, no tensors loaded):

| Key | Value |
|---|---|
| GGUF version / tensors / metadata keys | 3 / 459 / 36 |
| `general.architecture` / `general.name` | `gpt-oss` / `gpt-oss-20b` |
| `general.size_label` | `32x2.4B` (mixture of experts, 32 experts, 4 used per token) |
| `general.license` | `apache-2.0` |
| `general.file_type` | 38 (`MOSTLY_MXFP4_MOE`: MXFP4 expert weights) |
| `general.quantization_version` | 2 |
| `gpt-oss.block_count` | 24 |
| `gpt-oss.context_length` | 131072 (YaRN, original 4096, factor 32) |
| `tokenizer.ggml.model` / `pre` | `gpt2` / `gpt-4o` (o200k Harmony vocabulary) |
| `tokenizer.chat_template` | present (16,714 characters; Harmony format) |

## Licensing

* Weights: Apache-2.0 (`licenses/gpt-oss-20b-LICENSE.txt`) plus the gpt-oss
  usage policy (`licenses/gpt-oss-20b-USAGE_POLICY.txt`).
* Redistribution of weights in a release has **not** been reviewed; project
  policy forbids bundling weights until it is.

## Runtime compatibility

* llama.cpp b12774 official Windows builds in `runtime/llama.cpp/cpu-x64` and
  `runtime/llama.cpp/cuda-12.4-x64` loaded this file and answered a request on
  2026-11-30 (see `docs/LOCAL_SETUP.md` §5: CPU ~17.5 tok/s, CUDA ~131.6 tok/s
  generation on a development desktop). The prototype does not start a
  server.
* Output uses the Harmony format (reasoning and final channels); the future
  adapter must request enough tokens and read the final channel.

## Intended integration

The prototype uses `UnavailableInferenceAdapter` unconditionally. It only reads
the first 64 bytes of the model file to report truthful status ("present, not
enabled"). A future `LlamaServerAdapter` will launch
`scripts/start-llama-server.ps1`-equivalent argument arrays (127.0.0.1 only,
`--offline`), with startup timeouts, health checks, cancellation and clean
shutdown, and will only explain approved passages. See
`docs/ARCHITECTURE.md` and `docs/ROADMAP.md` phase 4.
