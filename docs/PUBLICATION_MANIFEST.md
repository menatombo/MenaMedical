# Publication manifest

Status: **for review before publication**. Generated locally by `scripts/publication_audit.py`
(standard library only, no Git commands, no network). Synthetic and fictional content only;
this is a development prototype and is not medical guidance.

An ignore matcher alone does not establish publication safety. Before publishing, the publisher
must independently inspect tracked files, staged content and the full repository history.
Ignore rules do not untrack files that were committed earlier.

## Summary

- Intended public files: 80 (this manifest itself is excluded from the table because its
  own hash cannot be listed inside it).
- Files with no audit findings: 80 of 80.
- Required private paths checked: 16; excluded by the combined ignore rules: 16 of 16.
- Project-specific private paths (listed only in a private file): 2 checked, 2 present locally, 0 in the public set.
- Project-specific identity markers loaded from a private file: 9.

Checks per file: identifying information (names, user names, machine names, e-mail addresses),
credentials and keys, internal instructions or agent prompts, absolute local paths, embedded
metadata (non-text files, byte-order marks, identity-like keys), and references to private documents.
Hashes are of the working-tree bytes; line-ending conversion at commit time would change them.

## Public files

| File | Bytes | SHA-256 | Audit |
|---|---:|---|---|
| `.gitignore` | 2585 | `638616688953e714bee4b4b1494782fcbb95004fa49732bce062bc93b7dcf61e` | clean |
| `LICENSE` | 11358 | `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30` | clean |
| `README.md` | 3391 | `4c9d5c66d91db156c78ad9e497a9445d3fd08924ec3367eebea8d9163448595e` | clean |
| `config/settings.json` | 308 | `019912f6de120974fd371dc85334748d4703d111264081e9a9c1ae3a94d82dab` | clean |
| `docs/ARCHITECTURE.md` | 23307 | `b6d7ff724c9a72dde137e39b3b8aac3ef19a9fa5018ce9619574b04593768a18` | clean |
| `docs/CLINICAL_CONTENT_GOVERNANCE.md` | 8717 | `3a9d55e6967a6bb3cf971ddf0286698d9a6604f63aa50703bdae0992b31c4074` | clean |
| `docs/LOCAL_SETUP.md` | 9814 | `fc394f9f371d18af6e36fed51587d4a568beddfd9269464ab5ec263f1e1cc946` | clean |
| `docs/ROADMAP.md` | 6738 | `7ad8b8021a261d7eeb3cace5aec0d35e0cc990dad9799e6f5200c0d9dcc9f7a8` | clean |
| `docs/SECURITY_AND_FAILURE_MODES.md` | 10371 | `2b4f62caaeccbf44f38fada538173e674d7b47fe7916348b9740092e7174a21c` | clean |
| `docs/SESSION_PERSISTENCE_PROPOSAL.md` | 11792 | `1da8bc5a3605212cd03f8e34482a891f7f53d3543cbd2c4657c3f7ada6bb875e` | clean |
| `environment.yml` | 332 | `f9ae7587487da2b9023a400d24491de91992040d3c38f8d17df06a80c392fe71` | clean |
| `knowledge/README.md` | 1428 | `fc0af4b26e5bd68806188ea1537f162edf5fa969dabe945dc45478f8970307e7` | clean |
| `knowledge/fixtures/synthetic_assessment_pathways.json` | 8484 | `72673b18f3c9a913eaf7e195f3266e39eb5ad0209570ff7940cd0bfb12506b37` | clean |
| `knowledge/fixtures/synthetic_reference_fixtures.json` | 11304 | `b3cf7baab611ad20bb923b0e4c7bbfbd677e50337137c10d76ec0a283e209652` | clean |
| `knowledge/fixtures/synthetic_reference_links.json` | 7466 | `f7d10b482c935b53f3b6546d0ed4dd5d86873098aff63d33a1d626e598a451f1` | clean |
| `knowledge/schema/assessment-pathway.schema.json` | 8268 | `66084634432e08e10811313f24715978ca5d066f6bdfd9fb21ba2c8e178f9a9c` | clean |
| `licenses/gpt-oss-20b-LICENSE.txt` | 11357 | `58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd` | clean |
| `licenses/gpt-oss-20b-USAGE_POLICY.txt` | 200 | `d6387ef7985019c45db8d9801e6ac5fd9f98f02b9f1c56f8c5af80c3e8f385d0` | clean |
| `licenses/llama.cpp-LICENSE.txt` | 1078 | `94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d` | clean |
| `licenses/llvm-openmp-LICENSE.txt` | 19741 | `fdad1758a9e1f9d5a81e18879b3406772115edc92c24bfa36b70c654f325e8e4` | clean |
| `mena_medical/__init__.py` | 692 | `86e91d0001a144696fd0fc703adc166976ac7acfc364cf7fcf101403e62a8841` | clean |
| `mena_medical/__main__.py` | 125 | `40f0884e5d0b2067d5b66a480f8b171495c13eceb6ce74cf7319727339461f72` | clean |
| `mena_medical/assessment/__init__.py` | 461 | `91761091dbe6588d7a2d08316724364df112efa1f09d248a150ff7e7efa1255d` | clean |
| `mena_medical/assessment/definition.py` | 23361 | `22075f17f3afaed0483693386536e51d1ff5fa88717a05e4158166480ebf9bc4` | clean |
| `mena_medical/assessment/engine.py` | 44373 | `87a5f0bc10b0d3f872465901000756b6dc1e27027a3a05b5ce203c73bf243a85` | clean |
| `mena_medical/cli.py` | 3157 | `44030bd71ac0ba0d15a80f081c9f74d94bea801a3096513b8a1bc204925844c1` | clean |
| `mena_medical/config.py` | 6552 | `fd948d9c73f0c44a49084051cdef5ff2c6aa9741b8b263877fa9fb7d1c098c7a` | clean |
| `mena_medical/content/__init__.py` | 70 | `7d17f07cacd949235f6223ab8d1f71e3f9bbaffbe1a46575517ae5054ab9b14c` | clean |
| `mena_medical/content/repository.py` | 20046 | `08d930f5d7405c30481221d686f2dccf4db328a4d6bc879ae8c685ef5cb08c06` | clean |
| `mena_medical/content/search.py` | 3016 | `713da1428cf0391d8f3c1ca0360f08b440198ab999c2cab1031371163ff01968` | clean |
| `mena_medical/db/__init__.py` | 84 | `ad276f8367a851d844fc92e3147ecc21f9a7f5d64fa5d3c41483808b806a0255` | clean |
| `mena_medical/db/connection.py` | 1682 | `7dc82de8944d710a85bab35e6f2a5a97a1060fc02f69e157dbbe2891441a8b76` | clean |
| `mena_medical/db/content_admin.py` | 1707 | `c6d7aa2b0c8a378866b89c1c44b56f0f2d6dda1b5bd8bb12bdbb3bca73948801` | clean |
| `mena_medical/db/fixtures.py` | 20338 | `179a8ca338074787bac4eb193aed9d66e149280e6c6e884337168f73d6033632` | clean |
| `mena_medical/db/migrations.py` | 5209 | `995642d03634df03d52fdb3cac6e0611d3b54352762aa492ef2ce42f84d97a07` | clean |
| `mena_medical/db/migrations/0001_initial_schema.sql` | 7911 | `326c5812e544c0614ca53525345a78590d8b0462c70c5a9a62d972d5d689286c` | clean |
| `mena_medical/db/migrations/0002_search_support.sql` | 803 | `85f61ec37dbb8c916832161ba695713a34dc550a6d40fc10b24d49ba76b576dd` | clean |
| `mena_medical/db/migrations/0003_withdrawal_safeguards.sql` | 1402 | `bcb68e8fe635c4072c763ec3dda9a6fefd9f00f434a7d7eb77c6ebd0c864da20` | clean |
| `mena_medical/db/migrations/0004_reference_links.sql` | 2611 | `8d6307f60e2cac7d5dc6708d99b1f6bac591669f0aadbe1d6820708671a3a149` | clean |
| `mena_medical/errors.py` | 2334 | `8fd3974ec972e0a02a85ecaf9eeb131b148e2dd783fdcb6136f077255c2cd679` | clean |
| `mena_medical/inference/__init__.py` | 337 | `5cafefeea0184c59d34cbca575b72f07e6d94aca11df75a90e60460f1410b65a` | clean |
| `mena_medical/inference/adapter.py` | 3379 | `1d9a88cd009f2116bf0ed2e4c2ea5b5ef70216425c3dd51b1d052d8eb2f9db6e` | clean |
| `mena_medical/inference/model_files.py` | 1947 | `8817b0f726870c88286373162a5a0ffb6dbd5d31f61914579e47d329077d2427` | clean |
| `mena_medical/paths.py` | 4033 | `cf823da46b1c16e3b8a30874857f88b410b5f3ad79ba9b17e49c758d68249bfb` | clean |
| `mena_medical/services.py` | 5908 | `db23629467e66238bed7fe14e8fa63b907f4f064f494124e2aa71d79f784368e` | clean |
| `mena_medical/ui/__init__.py` | 133 | `e83a2277bee3a404d3fab5303847ef88735bcc0ca865d54536dd59f53a91d439` | clean |
| `mena_medical/ui/app.py` | 18981 | `797ed2bc569c7d44a2e7b0517659db837100ba54aeee008d814b8317f796a923` | clean |
| `mena_medical/ui/assessment_view.py` | 34913 | `5175e39519f439a6c97115c27c362c82bbf3ec989e00a7f50eaade884b6b5b8b` | clean |
| `models/MODEL_INVENTORY.md` | 3281 | `afa71f272b1d080fbe55757b7598e95471ee3e81ebec357e0430dd9f4467c193` | clean |
| `models/MODEL_MANIFEST.md` | 1426 | `3b4de5dc84f8a0281abcaabaf9b3c2db320478f7029a1f461aa2e2c81cc83d31` | clean |
| `models/SHA256SUMS.txt` | 106 | `1e5da298cc3852f4b3d0355e690859af5b182c878069bd97f68ec722933d69b8` | clean |
| `run_mena_medical.py` | 521 | `fb0e290b11afcd999ce594d8fb86239c898b9c8ce0064dd01c3c6f34868235c7` | clean |
| `run_tests.py` | 577 | `e0b808ef9a79d43cb6b6801f05a022caa25dbb54c42e14a3c79b2bb14cf9a1e9` | clean |
| `scripts/publication_audit.py` | 17431 | `fbd1ac3f90e3b841b4b78ca63dafd73c4d547e77c4c7bf4eabf1e41746399c96` | clean |
| `scripts/start-llama-server.ps1` | 1849 | `bea6e10e7cf058a4a36f5dd6f70d7c04b32aa6196085c7b0d72f4f8c1edbf7e1` | clean |
| `tests/__init__.py` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | clean |
| `tests/helpers.py` | 1629 | `022af448932846a847081e6cec2160f16f8a820f555f7e47a0f60af1ade769a1` | clean |
| `tests/test_acceptance.py` | 12898 | `29930af481d9da34de3afbab7074ee71c8828614e3a3c90bb399f0d3c3a452c8` | clean |
| `tests/test_assessment_definitions.py` | 7077 | `bf8c97082f9f551e3008b705b321daa44eeb55a8fceaf0e86c1e9cc9bf51e2a7` | clean |
| `tests/test_assessment_engine.py` | 12578 | `ebf44796d1b983189d5014262ac4ba3f62ae0dc573b5bdce2404e1a86c147641` | clean |
| `tests/test_config_gate.py` | 4885 | `3e33d6eadd3a661dc5447b1cef276b9eb58caeb984bb9073bbd8a0a6b314c1e7` | clean |
| `tests/test_content_lifecycle.py` | 9165 | `d956241f565d3c123ea6f088ccdf1365b2c99110c3f4f1195b925070e5a0e777` | clean |
| `tests/test_correction_workflow.py` | 15061 | `7fe9ddba4d66306f4154b734bb0d05464c07e5047b8188a067dea463a5fbade3` | clean |
| `tests/test_database.py` | 6720 | `ab416046a2fca4c5cff0e04515659b0cbcb5d92a818d15d700dde2d7723f4bb7` | clean |
| `tests/test_fixtures.py` | 5635 | `9443ada78e7838f6b1722c317b5af532033bbbba8b67e33d99e864ea8b93f4d5` | clean |
| `tests/test_gui_smoke.py` | 4016 | `01134d90b61f5d9c4d14a3856bd9ac7323c14384365475f4991e7d85a9e9cc58` | clean |
| `tests/test_inference.py` | 3623 | `35f053fa44c03075edd542b448bceeeff38243a95ae6df20a77d85bdf79cb52b` | clean |
| `tests/test_migration_splitter.py` | 4191 | `d979e6ac013339aabc06f7b719415425a76ddfa94ad98d1fb5003cb4f920edd7` | clean |
| `tests/test_parser_fuzz.py` | 5202 | `7d1ce27f8bc2ba00bbcc82f528d23a9cf2b6344d700b6fd6c9d80446ab42eb44` | clean |
| `tests/test_paths.py` | 2644 | `d641fbd2d199048ffee1cd113faf0736537adf1ac4de929fa7d9e869f0a33f98` | clean |
| `tests/test_publication_privacy.py` | 5616 | `cfbd2eb559673bccc1f0241ca6adb04e7b47b72fbab4ec4e8a04f89c6733fca0` | clean |
| `tests/test_reference_links.py` | 8395 | `9e57e36ad159c4db836766581f5e152aef3b58c2e9e4c8b1703a0295b88cc9e7` | clean |
| `tests/test_repository_search.py` | 8682 | `7b7a1579b08f2832f319f843d1382c2bde8e0287bc2560bd48f2258513051a04` | clean |
| `tests/test_review_regressions.py` | 6542 | `9ff0607709ebb893463f2fc0503b5e947845c3bec5e04dc9cf255389fd60e9b8` | clean |
| `tests/test_search_parity.py` | 6108 | `cff039f216b08ca079a8866fc0c27c744201227d7b79701149d39f5aee127abf` | clean |
| `tests/test_services.py` | 4922 | `5054a608b5894e052aa613e064f2fa640f0102981b56aa3b440cfa432cecbf4c` | clean |
| `tests/test_state_validation.py` | 9645 | `c9678bb65c38c0863448c48460e1fdf5a5e0838f2293d89cb58e0964301ec9eb` | clean |
| `tests/test_truth_logic.py` | 9913 | `6df2bb261ab594d57b6273bc408218864bad7837c19f8d696fd97ad3128e7626` | clean |
| `tests/test_ui_assessment.py` | 17515 | `1f08e320a7f4e8c3d29b841a70d5da3c2f3c06531f55db8cbbdff4921b3638da` | clean |
| `tests/test_ui_correction_references.py` | 7993 | `4b783484fc32e6f40d2e9cfcc1dc6e9ba950c4e009c867f4ae6088ff074848b9` | clean |

## Excluded categories (contents not listed)

- Local environments and toolchains (conda environment, tools).
- Model weights, model clones, compiled runtime binaries and download temporaries.
- Writable runtime data (SQLite development database and sidecars), logs and caches.
- Local configuration overrides, secrets, keys and certificates.
- Internal engineering material: build checkpoints, implementation logs and roadmaps, handoffs,
  manual smoke-test notes, private documentation copies, operating instructions, prompts,
  transcripts and private notes.
- Owner-designated private documents, excluded through the local (untracked) exclude file
  rather than the public ignore file, so their names are not published.

## Required private paths

| Path | Excluded |
|---|---|
| `docs/BUILD_CHECKPOINT.md` | yes |
| `docs/IMPLEMENTATION_LOG.md` | yes |
| `docs/ENGINEERING_HANDOFF.md` | yes |
| `docs/IMPLEMENTATION_ROADMAP.md` | yes |
| `docs/MANUAL_SMOKE_TEST.md` | yes |
| `docs/private/README.private.md` | yes |
| `docs/private/private_markers.txt` | yes |
| `docs/private/private_paths.txt` | yes |
| `.env/python.exe` | yes |
| `models/x.gguf` | yes |
| `runtime/llama-server.exe` | yes |
| `data/mena_medical_dev.sqlite3` | yes |
| `logs/app.log` | yes |
| `tools/x.exe` | yes |
| project-specific private paths (2) | yes |
