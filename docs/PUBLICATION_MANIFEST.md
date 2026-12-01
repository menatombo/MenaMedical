# Publication manifest

Status: **for review before publication**. Generated locally by `scripts/publication_audit.py`
(standard library only, no Git commands, no network). Synthetic and fictional content only;
this is a development prototype and is not medical guidance.

An ignore matcher alone does not establish publication safety. Before publishing, the publisher
must independently inspect tracked files, staged content and the full repository history.
Ignore rules do not untrack files that were committed earlier.

## Summary

- Intended public files: 97 (this manifest itself is excluded from the table because its
  own hash cannot be listed inside it).
- Files with no audit findings: 97 of 97.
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
| `.gitignore` | 2751 | `ade8fe05affe2427c45df276444bcae06d4c82e49adeea720ecc724c58e34feb` | clean |
| `LICENSE` | 11358 | `cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30` | clean |
| `README.md` | 3391 | `4c9d5c66d91db156c78ad9e497a9445d3fd08924ec3367eebea8d9163448595e` | clean |
| `config/settings.json` | 715 | `f7b6f5d432cf2d83dc3ee5deab50488083665a4df46fe31d7fda7c69bad06fc5` | clean |
| `docs/ARCHITECTURE.md` | 31985 | `826a0b5399e9cbb412769ee476c6ed6ca12a645707f425d648a0eb5b6c6da016` | clean |
| `docs/CLINICAL_CONTENT_GOVERNANCE.md` | 8717 | `3a9d55e6967a6bb3cf971ddf0286698d9a6604f63aa50703bdae0992b31c4074` | clean |
| `docs/LOCAL_SETUP.md` | 12391 | `c88f747e15d9e59f8e44b6b32c183ee898e1b32143cf885322dd29a0a429f131` | clean |
| `docs/QA_REPORT.md` | 11320 | `48fb31799286bf745d2767525126688de4275d3a56eccbfe0cc15f7ba33c8291` | clean |
| `docs/ROADMAP.md` | 7266 | `197525289646390f35616adfa569472d7ea44c61cbfd40ca74e7b10641900df5` | clean |
| `docs/SECURITY_AND_FAILURE_MODES.md` | 15115 | `bed52da8944f63fd924a5b3519bbf2a932c34ea358a33cbb9648f9c74f34f30d` | clean |
| `docs/SESSION_PERSISTENCE.md` | 16946 | `d96391e68718699b4f46684cbb0f7d8de47a701e9eff039bc3871d9d9da9ee9d` | clean |
| `docs/SESSION_PERSISTENCE_PROPOSAL.md` | 497 | `54b2dea39dabb5e879d4e0fc3423c76850946408c34b3dddeeadf61536f3f068` | clean |
| `environment.yml` | 332 | `f9ae7587487da2b9023a400d24491de91992040d3c38f8d17df06a80c392fe71` | clean |
| `knowledge/README.md` | 1803 | `626e000efb1e1b4da05f6154a7c40e175335e4754a5ee5b6546cd3bdfa2b4fac` | clean |
| `knowledge/fixtures/synthetic_assessment_pathways.json` | 9041 | `26c2480cc46681160b305b12632ae9593cff6436cd94a027310a82aa1a0e065b` | clean |
| `knowledge/fixtures/synthetic_reference_fixtures.json` | 11304 | `b3cf7baab611ad20bb923b0e4c7bbfbd677e50337137c10d76ec0a283e209652` | clean |
| `knowledge/fixtures/synthetic_reference_links.json` | 8848 | `bfce75816649f97f6c1942fa119b7ce8bf4a95187f59a907b9bb730b6dfdd0f6` | clean |
| `knowledge/schema/assessment-pathway.schema.json` | 9420 | `9955056430ece5dec5cdbbe305f0427619b116d055a19ad29d7fe97ca96a9765` | clean |
| `licenses/gpt-oss-20b-LICENSE.txt` | 11357 | `58d1e17ffe5109a7ae296caafcadfdbe6a7d176f0bc4ab01e12a689b0499d8bd` | clean |
| `licenses/gpt-oss-20b-USAGE_POLICY.txt` | 200 | `d6387ef7985019c45db8d9801e6ac5fd9f98f02b9f1c56f8c5af80c3e8f385d0` | clean |
| `licenses/llama.cpp-LICENSE.txt` | 1078 | `94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d` | clean |
| `licenses/llvm-openmp-LICENSE.txt` | 19741 | `fdad1758a9e1f9d5a81e18879b3406772115edc92c24bfa36b70c654f325e8e4` | clean |
| `mena_medical/__init__.py` | 692 | `86e91d0001a144696fd0fc703adc166976ac7acfc364cf7fcf101403e62a8841` | clean |
| `mena_medical/__main__.py` | 125 | `40f0884e5d0b2067d5b66a480f8b171495c13eceb6ce74cf7319727339461f72` | clean |
| `mena_medical/assessment/__init__.py` | 461 | `91761091dbe6588d7a2d08316724364df112efa1f09d248a150ff7e7efa1255d` | clean |
| `mena_medical/assessment/audit.py` | 3936 | `d9b9dcbc7d3bc7101397429691ac99ba69b3a4d6c7b77b40a7643a17b26d9817` | clean |
| `mena_medical/assessment/definition.py` | 25966 | `44e1dd268e4ca7921752fe6ce2b1f2b7aee387fc6da24471efd36202bc3e5ac6` | clean |
| `mena_medical/assessment/engine.py` | 50132 | `7711524112c3455b8f1c362bf63922495dffd93568109a2dd61964da85ad77bf` | clean |
| `mena_medical/cli.py` | 3901 | `28be1b8d70b5b2e217b5015229efbafacc8e76357d50f3ac74f12e6ba24bd8e4` | clean |
| `mena_medical/config.py` | 7809 | `ac31172bc4e104cf4c09a0adc24ddfb3cd96993e597bfa21da73fa991543c9d5` | clean |
| `mena_medical/content/__init__.py` | 70 | `7d17f07cacd949235f6223ab8d1f71e3f9bbaffbe1a46575517ae5054ab9b14c` | clean |
| `mena_medical/content/repository.py` | 20789 | `8bc9586d8eb06963e15a015b31b008020c8701e1bfbd958f18619d5f029689e7` | clean |
| `mena_medical/content/search.py` | 3016 | `713da1428cf0391d8f3c1ca0360f08b440198ab999c2cab1031371163ff01968` | clean |
| `mena_medical/db/__init__.py` | 84 | `ad276f8367a851d844fc92e3147ecc21f9a7f5d64fa5d3c41483808b806a0255` | clean |
| `mena_medical/db/connection.py` | 1682 | `7dc82de8944d710a85bab35e6f2a5a97a1060fc02f69e157dbbe2891441a8b76` | clean |
| `mena_medical/db/content_admin.py` | 1707 | `c6d7aa2b0c8a378866b89c1c44b56f0f2d6dda1b5bd8bb12bdbb3bca73948801` | clean |
| `mena_medical/db/fixtures.py` | 24380 | `17bd07299038bfdb8b05dc6d0036e4967634ca999bb74495dbd16d5409cc9f30` | clean |
| `mena_medical/db/migrations.py` | 5209 | `995642d03634df03d52fdb3cac6e0611d3b54352762aa492ef2ce42f84d97a07` | clean |
| `mena_medical/db/migrations/0001_initial_schema.sql` | 7911 | `326c5812e544c0614ca53525345a78590d8b0462c70c5a9a62d972d5d689286c` | clean |
| `mena_medical/db/migrations/0002_search_support.sql` | 803 | `85f61ec37dbb8c916832161ba695713a34dc550a6d40fc10b24d49ba76b576dd` | clean |
| `mena_medical/db/migrations/0003_withdrawal_safeguards.sql` | 1402 | `bcb68e8fe635c4072c763ec3dda9a6fefd9f00f434a7d7eb77c6ebd0c864da20` | clean |
| `mena_medical/db/migrations/0004_reference_links.sql` | 2611 | `8d6307f60e2cac7d5dc6708d99b1f6bac591669f0aadbe1d6820708671a3a149` | clean |
| `mena_medical/errors.py` | 2765 | `c47ae1d16472fa9b33f84a4450c2a502f483de7e44cae05b212a55f68b534d77` | clean |
| `mena_medical/inference/__init__.py` | 337 | `5cafefeea0184c59d34cbca575b72f07e6d94aca11df75a90e60460f1410b65a` | clean |
| `mena_medical/inference/adapter.py` | 3379 | `1d9a88cd009f2116bf0ed2e4c2ea5b5ef70216425c3dd51b1d052d8eb2f9db6e` | clean |
| `mena_medical/inference/model_files.py` | 1947 | `8817b0f726870c88286373162a5a0ffb6dbd5d31f61914579e47d329077d2427` | clean |
| `mena_medical/paths.py` | 4413 | `9515839ec1014c91e3ae35454dbec0bb6dbabc7190ec35ac831e2deb12a7ec1a` | clean |
| `mena_medical/services.py` | 12218 | `36a41900043030dedc93d5074c3c660027390bd2f0d3d0c142e0781880ce3554` | clean |
| `mena_medical/sessions/__init__.py` | 499 | `a38651acb00591cbd2d689bd8f7915aff5f793bc8d9f604ed7b6fccd7e9d47d8` | clean |
| `mena_medical/sessions/codec.py` | 2080 | `ca1c2c3c77ed7f110bcb9adca70f6ef570cbf2bfae73fa4bb04a536dfbff43c7` | clean |
| `mena_medical/sessions/store.py` | 29693 | `b12ed52acb5451b33c4b653317ebb33a46b2f39019451cc3abec96bac28c557c` | clean |
| `mena_medical/ui/__init__.py` | 133 | `e83a2277bee3a404d3fab5303847ef88735bcc0ca865d54536dd59f53a91d439` | clean |
| `mena_medical/ui/app.py` | 23649 | `3f4a8440bec79ddb2380cd52a140744258027228b0a671f435f50e07931afa61` | clean |
| `mena_medical/ui/assessment_view.py` | 47335 | `31ee2329e51db4cf0de4db29e0d0364452c4de742b2b5ad862c6fb0f38cd7435` | clean |
| `mena_medical/ui/consent.py` | 6391 | `a6136556b0d4e68daf04d3f431b9267b394d8e754644b022648040dba87d29de` | clean |
| `models/MODEL_INVENTORY.md` | 3281 | `afa71f272b1d080fbe55757b7598e95471ee3e81ebec357e0430dd9f4467c193` | clean |
| `models/MODEL_MANIFEST.md` | 1426 | `3b4de5dc84f8a0281abcaabaf9b3c2db320478f7029a1f461aa2e2c81cc83d31` | clean |
| `models/SHA256SUMS.txt` | 106 | `1e5da298cc3852f4b3d0355e690859af5b182c878069bd97f68ec722933d69b8` | clean |
| `run_mena_medical.py` | 521 | `fb0e290b11afcd999ce594d8fb86239c898b9c8ce0064dd01c3c6f34868235c7` | clean |
| `run_tests.py` | 577 | `e0b808ef9a79d43cb6b6801f05a022caa25dbb54c42e14a3c79b2bb14cf9a1e9` | clean |
| `scripts/public_set_check.py` | 4483 | `0b6456396243a36c1f4170ee141eefc7e845416498e841ceb51098fc0b13892c` | clean |
| `scripts/publication_audit.py` | 17431 | `fbd1ac3f90e3b841b4b78ca63dafd73c4d547e77c4c7bf4eabf1e41746399c96` | clean |
| `scripts/start-llama-server.ps1` | 1849 | `bea6e10e7cf058a4a36f5dd6f70d7c04b32aa6196085c7b0d72f4f8c1edbf7e1` | clean |
| `tests/__init__.py` | 0 | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` | clean |
| `tests/helpers.py` | 2346 | `5fdaf8e7fad574cdd47ebd859f150644884a81b94e553ccff6061145c66f494e` | clean |
| `tests/test_acceptance.py` | 13319 | `c9d792b24a17f50d98fda5c3efcc57133a8701dd2ba13f650169a25131fe36cd` | clean |
| `tests/test_assessment_definitions.py` | 7077 | `bf8c97082f9f551e3008b705b321daa44eeb55a8fceaf0e86c1e9cc9bf51e2a7` | clean |
| `tests/test_assessment_engine.py` | 13762 | `600538c2416881fb067c335a2599fa72e49a537f2b4fb3d879157c651e6bc709` | clean |
| `tests/test_config_gate.py` | 4885 | `3e33d6eadd3a661dc5447b1cef276b9eb58caeb984bb9073bbd8a0a6b314c1e7` | clean |
| `tests/test_content_lifecycle.py` | 9468 | `fd08c101977a1d3e056e6d261cdd99d9334bb8dfdf7ccc3ece8bdda8af04105b` | clean |
| `tests/test_correction_workflow.py` | 15344 | `428f786259cc0914839076aa62fadfba970292aebc729baca42ea2fe0d496180` | clean |
| `tests/test_database.py` | 6720 | `ab416046a2fca4c5cff0e04515659b0cbcb5d92a818d15d700dde2d7723f4bb7` | clean |
| `tests/test_escalation_operations.py` | 16129 | `9f314ded01ac386ab292a1469aeaf20b128f667b2b193ea3f57937027688a713` | clean |
| `tests/test_fixtures.py` | 5635 | `9443ada78e7838f6b1722c317b5af532033bbbba8b67e33d99e864ea8b93f4d5` | clean |
| `tests/test_gui_smoke.py` | 4016 | `01134d90b61f5d9c4d14a3856bd9ac7323c14384365475f4991e7d85a9e9cc58` | clean |
| `tests/test_inference.py` | 3623 | `35f053fa44c03075edd542b448bceeeff38243a95ae6df20a77d85bdf79cb52b` | clean |
| `tests/test_migration_splitter.py` | 4191 | `d979e6ac013339aabc06f7b719415425a76ddfa94ad98d1fb5003cb4f920edd7` | clean |
| `tests/test_parser_fuzz.py` | 5202 | `7d1ce27f8bc2ba00bbcc82f528d23a9cf2b6344d700b6fd6c9d80446ab42eb44` | clean |
| `tests/test_paths.py` | 2644 | `d641fbd2d199048ffee1cd113faf0736537adf1ac4de929fa7d9e869f0a33f98` | clean |
| `tests/test_publication_privacy.py` | 5616 | `cfbd2eb559673bccc1f0241ca6adb04e7b47b72fbab4ec4e8a04f89c6733fca0` | clean |
| `tests/test_qa_engine_properties.py` | 17542 | `1e900c9334cf1ec4bb0b909b084b7c765f4c11c3b75be3bdf4ca068628ec4843` | clean |
| `tests/test_qa_offline.py` | 4832 | `300328e5519cf71890be5ea989ed03d34b3da74bd80468503c449bd59a53ebd3` | clean |
| `tests/test_qa_session_store.py` | 15892 | `f4375cfaa06f53618d4a2ef01f87da8f027e024fbe346692cf16d4b9948b71d6` | clean |
| `tests/test_qa_ui_keyboard.py` | 13112 | `df667468b5c5114f0d77bb7ab8ab490b0490570f14ed6ff60548761b581a5c2e` | clean |
| `tests/test_reference_coverage.py` | 8008 | `c484541343002d0675c9fa8ad8b240dc94fa13f5af8275995b4bb4f609e7b60a` | clean |
| `tests/test_reference_links.py` | 8628 | `4b0f3150acc445794d6a52f2dc77f12b65911ec3cbe5d26881036b5b4864c11d` | clean |
| `tests/test_repository_search.py` | 8682 | `7b7a1579b08f2832f319f843d1382c2bde8e0287bc2560bd48f2258513051a04` | clean |
| `tests/test_review_regressions.py` | 6542 | `9ff0607709ebb893463f2fc0503b5e947845c3bec5e04dc9cf255389fd60e9b8` | clean |
| `tests/test_search_parity.py` | 6108 | `cff039f216b08ca079a8866fc0c27c744201227d7b79701149d39f5aee127abf` | clean |
| `tests/test_services.py` | 4922 | `5054a608b5894e052aa613e064f2fa640f0102981b56aa3b440cfa432cecbf4c` | clean |
| `tests/test_session_store.py` | 21968 | `6e6dc32c5bc33f19f8ddb8aa18e6894f56dd1e39a1da98d5503a5915aa89e10e` | clean |
| `tests/test_startup_consent.py` | 13710 | `116138d3639571f46236a2db929e90b82e00bf3111cd1aa39b6d478d3f83da2e` | clean |
| `tests/test_state_validation.py` | 9977 | `dfc94cf1bcff82c046bcb0a0a67336532d0ab96d00db9280282fb0f2c9207cc1` | clean |
| `tests/test_truth_logic.py` | 10030 | `36081999be5e36528bc24c6ead182e07d5fbfb54356382134e41cea7da847010` | clean |
| `tests/test_ui_assessment.py` | 17521 | `d1368b8d363e0fdcf2692c6dc308dee723a28226ba2449e9196842d0616d96e7` | clean |
| `tests/test_ui_correction_references.py` | 8628 | `cbc26075f9a7e02806f67df8b933d26ff5079a62b2cbc13752354bca4c13cdcc` | clean |
| `tests/test_ui_sessions.py` | 9147 | `ebcf2aec60285c8077084beaddec968df04af5f121211312fd52a7eed7621b64` | clean |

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
