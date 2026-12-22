# Daily Publishing, Revocation, Renewal, and Acceptance

**Language**: [中文](./operations.md) | English

This manual is the English guide for daily publishing, revocation, renewal, and acceptance of the Lumichera Plugin Registry. For plugin development, manifests, packaging, installation, and host-side debugging, see the [Plugin Development and Debugging Guide](./lumichera-plugin-development-debugging-guide.en.md).

## Daily Publishing Responsibilities

| Stage | Human Actions | GitHub Actions |
| --- | --- | --- |
| Release a new version | Commit plugin changes, update the Manifest version, and push the corresponding tag (`v1.0.0` ↔ `1.0.0` inside the package; `+build` is rejected). Use a SemVer prerelease suffix and mark the release as Pre-release for trial versions. | Build platform ZIPs and `release-assets.json`, and create the GitHub Release (plugin repository workflow). |
| Approve for listing | Review the candidate PR, package verification results, and logs; only approve and merge when the logs confirm that GitHub asset identity verification actually ran and passed (the registered `asset_id`/`download_url` match the real Release assets). Do not approve if degraded/skipped warnings appear. | Discover Releases on schedule or manually (skipping drafts), download and verify, record commit SHA, Release ID, Asset ID, and actual SHA-256, and create or update the candidate PR (`discover.yml`, using a scoped GitHub App token). |
| Sign and deliver | Approve the protected signing publication according to configuration (environment `signing`). | Read only merged records, re-verify that assets match the approved identity/digests, generate the catalog, revocation list, and panel artifacts, sign with TUF and deploy to Pages, then run online signature verification probes (`sign-publish.yml`). |

## Revocation

- Problematic versions are revoked by adding a revocation rule via a Registry PR (format in [registry/plugins/README.md](../registry/plugins/README.md#撤销规则格式)), which is delivered to the server through the signing and publishing pipeline.
- Ship fixes as a new version to be published and approved (do not overwrite packages in place).
- Lifting a mistaken revocation must not be done by merely deleting a line; all three steps below must be completed in the **same PR**:
  1. Remove the original rule from `revocations` in the registration file;
  2. Add that rule ID to the top-level `revocation_releases` list in the registration file;
  3. Increment `revocations_revision` in `registry/revision.yaml`.
  After publishing, verify that the `releases` array in the generated `revocations.json` includes that rule ID.
- Routine refreshes or omitted rules do not lift active revocations; when restoring and republishing the previous working catalog, all active revocations are retained.

### Catalog and Revocation File Formats

Both `catalog.json` (`format: "lumichera-registry-catalog/1"`) and `revocations.json` (`format: "lumichera-registry-revocations/1"`) must include top-level `schema_version: 1` and an independently incremented positive integer `revision`.

#### Full `catalog.json` Example

```json
{
  "format": "lumichera-registry-catalog/1",
  "schema_version": 1,
  "revision": 1,
  "plugins": [
    {
      "plugin_id": "example-s3-storage",
      "repo": "Lumichera/example-s3-storage",
      "type": "Storage",
      "name": "Example S3 Storage",
      "icon": {
        "path": "icons/<64-lowercase-hex>.png",
        "sha256": "<64-lowercase-hex>"
      },
      "versions": [
        {
          "version": "1.0.0",
          "channel": "stable",
          "mode": "managed",
          "tag": "v1.0.0",
          "commit_sha": "<40-char-sha1>",
          "release_id": 1,
          "storage_type": "s3",
          "storage_protocol_version": "1",
          "transport": {
            "protocol": "grpc",
            "version": "1",
            "security": "mtls"
          },
          "artifacts": [
            {
              "asset_id": 1,
              "file": "example-s3-storage-1.0.0-linux-amd64.zip",
              "download_url": "https://github.com/Lumichera/example-s3-storage/releases/download/v1.0.0/example-s3-storage-1.0.0-linux-amd64.zip",
              "os": "linux",
              "arch": "amd64",
              "min_service_version": "1.5.0",
              "max_service_version": "2.0.0",
              "size": 1,
              "sha256": "<64-lowercase-hex>"
            }
          ]
        }
      ]
    },
    {
      "plugin_id": "example-face-detect",
      "repo": "Lumichera/example-face-detect",
      "type": "FaceDetect",
      "name": "Example Face Detect",
      "versions": [
        {
          "version": "1.0.0",
          "channel": "stable",
          "mode": "external",
          "tag": "v1.0.0",
          "commit_sha": "<40-char-sha1>",
          "release_id": 2,
          "artifacts": [
            {
              "asset_id": 2,
              "file": "example-face-detect-1.0.0-any-any.zip",
              "download_url": "https://github.com/Lumichera/example-face-detect/releases/download/v1.0.0/example-face-detect-1.0.0-any-any.zip",
              "os": "any",
              "arch": "any",
              "min_service_version": null,
              "max_service_version": null,
              "size": 1,
              "sha256": "<64-lowercase-hex>"
            }
          ]
        }
      ]
    }
  ]
}
```

Key requirements:

- `Storage` versions use `mode: "managed"` and include version-level `storage_type`, `storage_protocol_version: "1"`, and object-form `transport` (`grpc`/`1`/`mtls`); `external` versions must not declare these three fields.
- Every artifact must explicitly include `asset_id`, `file`, `download_url` (strictly `https://github.com/{repo}/releases/download/v{version}/{file}` with no query string), `os`, `arch`, `size` (`> 0` and `<= 512 MiB`), `sha256` (64-character lowercase hex), `min_service_version`, and `max_service_version` (explicitly `null` when unbounded).

#### Full `revocations.json` Example

```json
{
  "format": "lumichera-registry-revocations/1",
  "schema_version": 1,
  "revision": 1,
  "rules": [
    {
      "id": "rev-example-001",
      "plugin_id": "example-plugin",
      "scope": "version",
      "version_range": ">=1.0.0,<1.0.3",
      "reason": "Public revocation reason description"
    }
  ],
  "releases": []
}
```

#### Three Revocation Scopes and Field Requirements

All IDs in `rules[].id` and `releases[]` must be non-empty strings without leading or trailing whitespace, unique within their own list, and the same ID must not appear in both lists. Every rule must include `id`, `plugin_id`, `scope`, and a non-empty user-facing `reason`.

| `scope` | `version_range` | `sha256` |
| --- | --- | --- |
| `plugin` | Omitted (must not be set) | Omitted (must not be set) |
| `version` | Required, strict SemVer range (e.g., `1.0.0` or `>=1.0.0,<1.0.3`; no `v` prefix or `+build`) | Omitted (must not be set) |
| `sha256` | Optional (same syntax when set) | Required, 64-character lowercase hex |

## Latest Plugin Spec Sync (2026-12-22)

- Scripts in this repository now enforce the latest plugin development guide: type/mode pairing (`Storage` only `managed`; `FaceDetect`/`ImageTextToVector`/`GeoDetect` only `external`; `Backup` forbidden; non-Storage declaring `managed` returns `ErrManagedNonStorage`), `kind: expand`, `protocol_version: "1"`, Storage version-level `storage_type`/`storage_protocol_version`/`transport` (`{"protocol":"grpc","version":"1","security":"mtls"}`), `runtime`/`health`/`config_schema` constraints, strict artifact field types and non-overlapping ranges, and V1 `release-assets.json` reading the new `min/max_service_version` first (falling back to legacy `min/max_nas_version` when missing).
- `Storage` has no HTTP endpoints (no `/model/status`/`/model/load`/`/shutdown`); health uses gRPC `Health.Check`. For external `/model/status`, 512-dim vectors, L2 ±0.001, 60-second timeout, and 503 when the model is unloaded, see the development guide.
- Distinguish during archive acceptance: for `external`, check `/model/status` and business endpoints; for `Storage`, check `--bootstrap-stdin`/`${PORT}`, `config_schema`, host installation handshake, and gRPC `Health.Check`, and perform both positive and negative mTLS acceptance — a valid client certificate connects and passes `Health.Check` returning `ready`; missing or invalid/untrusted client certificates must be rejected on both connection and health check. Acceptance records must note the target host version and platform tested.
- Candidate PR approval rule: when `gh` is unavailable, GitHub queries fail, or results cannot be parsed, the workflow degrades to a warning and continues local checks. Reviewers must inspect the logs and only approve/merge when GitHub asset identity verification explicitly executed and passed (registered `asset_id` and `download_url` match the real Release assets). Degraded/skipped warnings count as incomplete identity verification and must not be approved or merged.
- Historical exemptions and unchanged items: `example-plugin` 1.0.0 (`FaceDetect` + `managed`) is retained under an exact-fingerprint exemption in `scripts/registry_rules.py` (modifying any field invalidates it); `lumichera_plugin_imgtext_to_vector` 1.0.0 remains unchanged, with candidate artifact/compatibility caveats documented only.
- **Cross-repository blockers (upgrade order and release gate)**: the following control-side pinned commit upgrades can proceed in parallel, but all must finish and pass regression checks before the first `Storage` plugin goes live: (1) upgrade `6e284a97` in `panel-ci.yml`/`sign-publish.yml`/`renew.yml` to a commit where `PUBLISHABLE_EXPAND_TYPES` includes `Storage` and supports the new fields, updating panel test fixtures/assertions in sync; (2) upgrade `f184c71` in `validate.yml` to a commit supporting `protocol_version`, `Storage`, and V1 fields. Only after all pinned commits are upgraded and regression checks pass may the first `Storage` plugin be approved/published; afterward, remove the legacy field translation compatibility layer in `fetch_candidate_assets.py`.

## Renewal (Master Revision Plan §2.2)

| Role | Validity | Renewal Method |
| --- | --- | --- |
| `root` | 1 year | Offline 2/3 threshold rotation, starting 90 days before expiry; keep all historical `N.root.json` files on the static site |
| `targets` | 90 days | Publish a new version on catalog/revocation changes; manually renewed by maintainers 30 days before expiry (`renew.yml` sends reminders) |
| `snapshot` | 14 days | Checked and auto-renewed daily by `renew.yml` (independent online key) |
| `timestamp` | 72 hours | Checked and auto-renewed daily by `renew.yml` (independent online key) |

- Renewal must run even when there are no new Releases for long periods; publishing and renewal are serialized, metadata changes increment versions, and `timestamp.json` is published last.
- Maintainers handle signing, renewal, and deployment failure alerts.

## Full Panel, Raw-Byte Revision Constraint, and Batch Verification

### 1. Revisions Increment on Target Raw Bytes

- `revision` in `catalog.json` and `revocations.json` increments monotonically and independently; rollbacks are disallowed.
- `scripts/tuf_publish.py fetch` persists the raw-byte `size`, `sha256`, and `sha512` of both online targets; whenever `check-publish` reads digests from the baseline state, it compares strictly by raw bytes. Any byte change (including icon references, formatting, or non-structural fields) requires the corresponding `revision` to strictly increment; it falls back to legacy structural field comparison only when historical baseline state lacks digests.
- When only renewing online roles (`renew.yml`) or re-signing identical bytes because `targets` is nearing expiry, the raw bytes of both targets remain completely unchanged and no `revision` increment is required.

### 2. Reading the TUF-Signed Manifest (`panel-manifest.json`)

- Official publishing in `sign-publish.yml` reuses the verified ZIPs from the same `verify-assets --cache-dir` run to extract compliant PNG icons (written to signed catalog `plugin.icon`: `icons/<sha256>.png` + `sha256`, while keeping legacy `panel.json` `targets/icons/<sha256>.png` and unprefixed `targets/icons/` aliases), builds the full static panel, and generates `panel-manifest.json` (`format: "lumichera-registry-panel-manifest/1"`, `schema_version: 1`) before signing it alongside `catalog.json`, `revocations.json`, and icons with the `targets` role.
- The manifest records the exact byte length and SHA-256 of every public panel file in lexicographical path order (`index.html`, `panel-config.json`, `assets/panel.css`, `assets/panel.js`, `assets/placeholder-icon.svg`, `data/*.json`, compliant icons, and legacy `panel.json`); `.nojekyll` is ensured during assembly and checked locally, while online acceptance does not depend on fetching dotfiles.
- Verify the online signed manifest from the repository root using the root of trust. Point `--control-dir` to the out-of-repo checkout at the pinned panel CI commit. [Local Validation](../README.md#本地校验)
  ```bash
  python3 scripts/tuf_publish.py verify \
    --base-url https://lumichera.github.io/lumichera_plugin_registry \
    --root tuf/1.root.json \
    --panel-mode required \
    --control-dir ../lumichera_plugins_control
  ```
  Or pull into the local repo first and read the committed target:
  ```bash
  python3 -c 'import scripts.tuf_publish as tp; print(tp._load_committed_target_bytes("tufrepo", "panel-manifest.json").decode("utf-8"))'
  ```

### 3. Identifying the Actually Deployed Batch

- Each `check-publish --expected-out /tmp/tuf-expected.json` exports the exact role versions (`root` / `targets` / `snapshot` / `timestamp`) of the candidate batch and the `size` / `sha256` / `sha512` of `catalog.json`, `revocations.json`, and `panel-manifest.json`.
- Both signed publishing and online renewal start a separate `deploy` job only after the upload job succeeds, preventing Pages from querying artifacts prematurely inside the same job. Deployment uses only the artifact uploaded by the current run attempt. If deployment fails, start a new run from `main` to fetch a fresh online baseline and generate a signed batch.
- Post-deployment online verification (`verify --expected-state /tmp/tuf-expected.json`) uses the expected state saved by the upload job and the old client cache, verifying the actually served role versions and target digests with both a brand-new client and the cached client; if Pages CDN still serves the previous batch, verification fails and awaits retry.
- To manually check the currently deployed batch online:
  1. `GET /metadata/timestamp.json` → `snapshot.json` version → `GET /metadata/<N>.snapshot.json` → `targets.json` version → `hashes` of each target in `GET /metadata/<M>.targets.json`;
  2. Check that `integrity.catalog` / `integrity.revocations` in `GET /panel-config.json` match the TUF target digests; check that `integrity.verifications` / `integrity.panel_meta` match the `size` and `sha256` entries for `data/verifications.json` / `data/panel-meta.json` in the signed `panel-manifest.json`; and verify the catalog/revocation revision numbers shown in the page status bar.

### 4. Renewal Preservation Failures and Full-Panel Corruption Recovery

- `renew.yml` uses the trusted root to verify whether the current `targets.json` signs `panel-manifest.json`, and checks both before upload and after deployment that the raw bytes of un-resigned roles (`root`, `targets`, and `snapshot` during timestamp-only renewals) match the verified baseline exactly:
  - **Manifest is signed**: downloads and verifies all public panel files (including `panel.json`) against the manifest and pinned upstream `verify-panel` (full-panel mode requires a valid `--control-dir`; omitting it fails). Even if both `index.html` and `panel-config.json` return 404, or any static HTML/JS/CSS/icon byte mismatches, the isolated staging phase fails and aborts deployment without uploading incomplete artifacts.
  - **Manifest not signed (legacy compatibility only before first full-panel launch)**: enters legacy mode only when both `index.html` and `panel-config.json` explicitly return HTTP 404 (retaining accessible `panel.json`, warning and continuing only on explicit 404); half-deployed sites or unexpected HTTP/network errors always abort.
  - If online `timestamp` / `snapshot` has expired, renewal can use `--allow-expired-recovery`: always anchoring on local `tuf/1.root.json` (a same-version remote root must match the local signed content; cross-version rotates step-by-step verifying both old and new root threshold signatures), verifying role threshold signatures and metadata hash chains, and validating candidate fresh metadata with a full local `Updater` before allowing upload.
  - When `--expected-state` is passed to online verification, it validates the 4 positive integer role versions, boolean `has_panel_manifest`, full `size`/`sha256`/`sha512` digests, and consistency with `--panel-mode` before accessing Pages; empty objects, missing fields, or mode contradictions fail immediately.
- **Recovery procedure when the full panel is corrupted**:
  1. Do not bypass `preserve-panel` or force deployment into legacy mode;
  2. Check the current online TUF revisions against `registry/revision.yaml` on `main` (if catalog/revocation content has not changed, keep revisions consistent with the current online signed bytes; if content changed, ensure the corresponding revision incremented);
  3. Have a maintainer approve and run `Sign and publish` in the protected `signing` environment (`bootstrap=false`, `persist_approved_only=false`) so the pinned `lumichera_plugins_control` regenerates the full panel and a newly signed `panel-manifest.json`, deploys, and restores the full site upon online batch verification.
- **Scope of acceptance**:
  - Registry side covers: the full Pages site, compatible `panel.json` and `targets/icons/` aliases, auto-renewal preservation, offline regression tests, and control-side `sync-preview` checks.
  - Server-side installation blocking and persistence across restarts during drills are verified separately in `lumichera_service`.
  - **Note**: manually triggering `Renew online roles` without reaching the renewal threshold (`timestamp < 2d` or `snapshot < 3d`) does not re-sign or deploy and **cannot** be used as evidence of renewal preservation; wait for a real automatic renewal run that meets the threshold to verify that the manifest and all assets stay intact.

## Offline Regression Test Records

To run offline regressions locally, execute the following from the repository root. Point `PLUGINS_CONTROL_DIR` to the out-of-repo checkout at the pinned read-only CI commit. [Panel and TUF CI](../.github/workflows/panel-ci.yml)

```bash
PLUGINS_CONTROL_DIR=../lumichera_plugins_control python3 -m unittest discover -s tests -v
```

Latest rule unit tests (no control repo / go-tuf dependency, including `tests/test_registry_rules.py`):

```powershell
$regs = @(Get-ChildItem registry\plugins -Filter *.yaml -File | Select-Object -ExpandProperty FullName)
python scripts\check_registration.py @regs
python scripts\check_registration.py --no-repack --base-ref origin/main @regs
python scripts\check_revision.py --base-ref origin/main
python -m unittest discover -s tests -p "test_registry_rules.py" -v
```

Historical passing results from 2026-12-07 (using pinned upstream `b2dd8fb680e5cc472a421af6370673395bc83a78`, local `go-tuf` CLI, `python-tuf 7.0.1`, and a local HTTP server):
- `python -m unittest discover -s tests -v`: `Ran 11 tests in 144.096s — OK` (covering initial seeding, `1 -> 2` publishing, same-byte renewal, blocking same-version different-byte `root`/`targets`/`snapshot`, independent revision rollback, same-revision byte mutation, legacy digestless state, strict `--expected-state` structure and mode-contradiction blocking, missing `--control-dir` blocking in full-panel mode, `Updater` internal root chaining and differently wrapped valid same-version remote roots, explicit `--prev-state` missing file/empty object/expected-mode mismatch (`--expected-prev-mode`) and incomplete `root_chain` (missing `1..N` or mismatching `metadata.root`) blocking, pre-upload and post-publish missing/tampered blocking for signed icon targets and legacy `targets/icons/` aliases, missing `--prev-metadata-dir` cache on existing site upgrades and mistaking candidate/tampered cache for old cache, URL/cross-batch/HTML/JS/CSS/manifest/icon/legacy-digest negative cases, dual-entry 404 with and without manifest, Pages serving stale batch, valid root rotation `1 -> 2`, same-version remote root mismatch blocking, expired `timestamp` and expired `snapshot` recovery paths, real compliant PNG icons and placeholder fallback, control-side `sync-preview` and workflow contracts).
- `python scripts/check_registration.py registry/plugins/example-plugin.yaml registry/plugins/lumichera_plugin_imgtext_to_vector.yaml`: passed.
- `python scripts/check_revision.py --base-ref origin/main`: passed (`catalog_revision 2 -> 2, revocations_revision 2 -> 2`).
- Current CI evidence: [panel-ci run #10](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50499391619) passed on `ubuntu-latest` on 2026-12-19, running `python3 -m unittest discover -s tests -v`, including the POSIX symlink regression.

## Pilot Acceptance (Verify in Order)

Items 1–3 passed verification. Item 4 has recent workflow evidence for online verification and scheduled renewal (see below); valid root rotation passed offline regression, while production root rotation awaits a drill. The 2026-12-08 review of item 5 is historical: public Pages served the full static panel and online TUF verification passed at that time. Item 6 and the server-side test revocation drill remain pending.

1. Release is genuinely downloadable and candidate PR checks run automatically. Discovery creates PRs using a GitHub App token. PRs created with the default `GITHUB_TOKEN` require approval before required checks run. [Verified: Discover creates PRs via App token, and required checks run automatically]
2. Unapproved versions do not appear in the catalog; drafts, tag mismatches, platform conflicts, touching/overlapping host ranges, missing Unix executable bits, and wrong packages cannot pass publishing. [Verified: catalog includes only approved versions; registration and package negative cases are blocked]
3. Rediscovering the same artifact is idempotent; swapping a package for the same version is rejected with alerts. [Verified: repeated Discover runs produce no diff; swapped packages are rejected by registration validation and asset identity verification]
4. Signed artifacts are verifiable from Pages; scheduled renewal runs without new Releases; interrupted deployments can recover; servers holding an old root of trust can rotate step-by-step across multiple root versions. [Partially verified: [renewal run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365) on 2026-12-21 and [sign-publish run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891) on 2026-12-22 both passed post-deployment online verification; `1 -> 2` root rotation passed offline regression, production root rotation awaits a drill, and interrupted-deployment recovery was not covered by these runs]
5. Panel displays a placeholder image when an icon digest is wrong; panel matches the signed catalog and requires no login. [Verified: public entry points are accessible; full panel, legacy `panel.json`, and icons for both plugins passed online verification; placeholder fallback passed offline regression]
6. Real server can install independently (can still browse, install, and update when the plugin center is down). [Not verified]

Then drill a test revocation rule: approval → signing → server blocking → persistence across restart. [Not done]

### Full-Panel Launch Acceptance Record

- [x] During the 2026-12-08 review, the public Pages root path, `/index.html`, `/panel-config.json`, and `/panel.json` all returned HTTP 200. Verified with `tuf/1.root.json`, `--panel-mode required`, and the control repo at the pinned panel CI commit: all 12 panel files and 2 compatibility icon aliases passed. Both catalog and revocation revisions in public data are `2`, and the revocation list contains `rev-drill-001`.
- [x] The [sign-publish run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891) passed post-deployment batch verification with `--expected-state` on 2026-12-22.
- [ ] Complete browser inspection of the status bar, revocation list view, plugin icons, and local control-side `sync-preview`.
- [x] The [renewal run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365) met the renewal threshold and passed re-signing, unchanged-role and panel-preservation checks, deployment, and online verification on 2026-12-21.

## Pre-Launch Checklist

Status: checked 2026-12-07. The first eight items are complete (evidence noted inline) and retained as the launch record; remaining items follow below.

- [x] Pilot plugin decided: repo, plugin ID, target platform (pilot `Lumichera/example-plugin`, linux/amd64; first real plugin `lumichera_plugin_imgtext_to_vector`, any/any)
- [x] Scoped GitHub App created and installed only on this repository (minimal permissions for discovery/PR creation), App private key stored as a repository secret; validation and signing workflows have independent permissions (App `lumichera-registry-discover`, installed only on this repo; `validate.yml` has only `contents: read`)
- [x] TUF root keys generated offline (2/3 threshold) and stored offline; initial public root of trust delivered to the server with its release; online `snapshot`/`timestamp` keys stored in protected workflow secrets (`1.root.json` delivered, valid until 2027-12-02)
- [x] TUF server/signing tooling decided (go-tuf/v2 client on server side; go-tuf CLI v0.7.0 + `scripts/tuf_publish.py` on signing side), consistent snapshots enabled
- [x] Package verification tool delivered by `lumichera_plugins_control` as a pure-validation CI entrypoint (`verify-release`, reusing its ZIP/Manifest/icon/platform/range/SemVer checks), wired into `validate.yml`'s in-package check step (PR #17 merged, PR #18 enhanced)
- [x] Protected environment `signing` created: required reviewers + `targets` signing approval
- [x] Pages source set to GitHub Actions; default branch protection: PR approval + `validate.yml` as required check; repo allows Actions to create and approve PRs (persistence PRs from signed publishing are no longer rejected)
- [x] First plugin registration PR merged; after the first version passed checks, approval, and signing, real installation was verified on the server (`lumichera_plugin_imgtext_to_vector` 1.0.0 published in catalog, host acceptance passed)

Still pending:

- [ ] Test revocation drill: approval → signing → server blocking → persistence across restart (closing item of pilot acceptance, never executed)
- [ ] Status confirmation after backend triggers `POST /appstore/v2/registry/refresh` (Master Revision Plan acceptance item 9, awaiting backend reply)
- [ ] Pilot `example-plugin` releases compliant 1.0.1: switch to a valid type/mode (`Storage` + `managed` or an external type + `external` recommended), add `kind`/`protocol_version`/Storage fields and `runtime` constraints to `manifest.json`, upgrade `release-assets.json` to V1 object format (1.0.0 is non-compliant with the latest host spec and currently relies on the "approved historical version exact-fingerprint exemption")
- [ ] Complete control-side pinned commit upgrades and regressions before launching the first `Storage` plugin (upgrades can run in parallel, but all must complete and pass regression before approving/publishing the first Storage plugin): `panel-ci.yml`/`sign-publish.yml`/`renew.yml` (`6e284a97` -> commit where `PUBLISHABLE_EXPAND_TYPES` includes `Storage` and supports new fields) and `validate.yml` (`f184c71` -> commit supporting `protocol_version`/`Storage`/V1 fields); then remove the legacy field translation compatibility layer in `fetch_candidate_assets.py`
- [ ] Root rotation drill (step-by-step rotation across versions holding an old root of trust) and independent server installation verification while the plugin center is down
