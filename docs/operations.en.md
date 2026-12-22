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

## Renewal

| Role | Validity | Renewal Method |
| --- | --- | --- |
| `root` | 1 year | Offline 2/3 threshold rotation, starting 90 days before expiry; keep all historical `N.root.json` files on the static site |
| `targets` | 90 days | Publish a new version on catalog/revocation changes; manually renewed by maintainers 30 days before expiry (`renew.yml` sends reminders) |
| `snapshot` | 14 days | Checked daily by `renew.yml` and auto-renewed when `< 3` days remain (independent online key) |
| `timestamp` | 72 hours | Checked daily by `renew.yml` and auto-renewed when `< 2` days remain (independent online key) |

- Renewal must run even without new Releases; publishing and renewal are serialized, metadata changes increment versions, and `timestamp.json` is published last. See [tuf/README.md](../tuf/README.md) for key and root-of-trust management.
- Manually triggering `Renew online roles` before the renewal thresholds (`timestamp < 2d` or `snapshot < 3d`) skips re-signing and deployment.

## Full Panel, Raw-Byte Revision Constraint, and Batch Verification

### 1. Revisions Increment on Target Raw Bytes

- `catalog.json` and `revocations.json` `revision` values increment independently without rollback; `check-publish` compares against live baseline raw bytes (`size`/`sha256`/`sha512`), so any byte change (including icon references or formatting changes) requires a strict `revision` bump.
- Online-only renewals (`renew.yml`) or same-byte `targets` re-signing before expiry keep both targets byte-identical and do not require incrementing `revision`.

### 2. Reading the TUF-Signed Manifest (`panel-manifest.json`)

- During official publishing, `panel-manifest.json` (`format: "lumichera-registry-panel-manifest/1"`, `schema_version: 1`) records lexicographically sorted byte sizes and SHA-256 digests of all public panel files and legacy `panel.json`, signed by `targets` alongside `catalog.json`, `revocations.json`, and compliant icons (see [README.en.md](../README.en.md#published-files-and-revisions) for the file list).
- Verify the live signed manifest from the repository root (`--control-dir` points to the out-of-repo checkout at the pinned panel CI commit; see [Local Validation](../README.en.md#local-validation)):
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

- Both signed publishing and online renewal start a separate `deploy` job after upload and only deploy the artifact from the current run attempt. If deployment fails, trigger a fresh run from `main` to re-fetch the live baseline and re-sign; if only the post-deploy `approved` persistence PR fails, rerun with `persist_approved_only=true`.
- Post-deployment verification (`verify --expected-state`) checks the expected role versions and target digests using both a brand-new client and the pre-publish cached client, failing and retrying if Pages CDN still serves the previous batch.
- To manually verify the currently deployed batch online:
  1. Inspect `GET /metadata/timestamp.json` → `GET /metadata/<N>.snapshot.json` → `GET /metadata/<M>.targets.json` target `hashes`;
  2. Confirm `integrity.catalog` / `integrity.revocations` in `GET /panel-config.json` match the TUF target digests, `integrity.verifications` / `integrity.panel_meta` match `size` and `sha256` in the signed `panel-manifest.json`, and check the catalog/revocation revisions in the page status bar.

### 4. Renewal Preservation Failures and Full-Panel Corruption Recovery

- `renew.yml` verifies the signed `panel-manifest.json` and the raw bytes of unchanged roles (`root`, `targets`, and `snapshot` during timestamp-only renewals) using the trusted root; any missing or mismatched panel asset aborts before upload. If live `timestamp`/`snapshot` has expired, `--allow-expired-recovery` verifies the signature chain anchored on local `tuf/1.root.json` and re-signs fresh metadata.
- **Recovery steps when the full panel is corrupted**:
  1. Do not bypass `preserve-panel` or downgrade to legacy mode;
  2. Check live TUF revisions against `registry/revision.yaml` on `main` (keep revisions unchanged if catalog/revocation bytes are unchanged; bump the corresponding revision if content changed);
  3. Approve and run `Sign and publish` in the protected `signing` environment (`bootstrap=false`, `persist_approved_only=false`) to rebuild and re-sign the full panel and manifest with the pinned `lumichera_plugins_control` commit and pass online batch verification.

## Local Validation and Regression Tests

Run the full offline regression suite from the repository root (`PLUGINS_CONTROL_DIR` points to the control repo checked out at the commit pinned in [panel-ci.yml](../.github/workflows/panel-ci.yml); see [Local Validation](../README.en.md#local-validation) for prerequisites):

```bash
PLUGINS_CONTROL_DIR=../lumichera_plugins_control python3 -m unittest discover -s tests -v
```

Lightweight rule unit tests and registration checks (no control repo or `go-tuf` required):

```powershell
$regs = @(Get-ChildItem registry\plugins -Filter *.yaml -File | Select-Object -ExpandProperty FullName)
python scripts\check_registration.py --no-repack --base-ref origin/main @regs
python scripts\check_revision.py --base-ref origin/main
python -m unittest discover -s tests -p "test_registry_rules.py" -v
```

Latest verification baseline:
- CI (2026-12-19): [panel-ci run #10](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50499391619) passed full regression on `ubuntu-latest` (including POSIX symlink checks).
- Online & local review (2026-12-21 / 2026-12-22): [renewal run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365) and [sign-publish run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891) passed post-deployment verification; the new interrupted-deployment recovery test `test_12_interrupted_deployment_and_persist_approved_recovery`, rule unit tests (23/23), local control-side `sync-preview`, `tuf_publish.py verify --panel-mode required`, and browser panel inspection all passed.
- Server integration & unit test review (2026-12-22, `lumichera_service`): all Registry, revocation, 1→2→3 root rotation, and local offline install regressions in `core/app`, `controllers/appstore/expand`, and `service/app/expand` passed; local server cache `metadata/root.json` matches `tuf/1.root.json` SHA-256 (`736c2698...`), `browse/snapshot.json` and `policy.json` verified, and the revocation drill with explicit `rev-drill-001` release (PR #25) plus `POST /appstore/registry/refresh` confirmation are complete.
- Control-side `Storage` upgrade regression (2026-12-22): all 4 workflows unified on `lumichera_plugins_control` commit `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`, `scripts/registry_rules.py` aligned, and the legacy translation layer in `scripts/fetch_candidate_assets.py` removed; full offline regression passed 36/36 (12 existing panel/TUF tests + new `test_13_storage_plugin_verify_release_publish_panel_and_sync_preview` + 23 rule unit tests), along with `check_registration.py`, `check_revision.py`, and workflow YAML checks.

## Pending Drills and Release Blockers

- [x] Test revocation drill: approval → signing → server blocking → persistence across restart and explicit `rev-drill-001` release closure (PR #25 merged and verified, 2026-12-22)
- [x] Status confirmation after triggering `POST /appstore/registry/refresh` and polling `GET /appstore/registry/status` (verified, 2026-12-22)
- [x] `example-plugin` compliance closure (Option A, decided 2026-12-22): retain `1.0.0` under exact-fingerprint exemption solely as a historical archive; because `lumichera_service`'s `registry_catalog.go` enforces a uniform `mode` across all versions under the same `plugin_id`, no `1.0.1` will be published under `example-plugin`—new example plugins must use a new `plugin_id`
- [x] Control-side pinned commit upgrades and regressions before publishing the first `Storage` plugin (completed 2026-12-22): `panel-ci.yml`/`sign-publish.yml`/`renew.yml`/`validate.yml` unified on `34221bda67cca3add57b5dafe0b6e2ca7d696b0d` (supporting `Storage`/`protocol_version`/V1 fields and panel builds), `registry_rules.py` aligned, legacy translation layer in `fetch_candidate_assets.py` removed, and full regression passed 36/36 (including end-to-end `Storage` publish/panel/`sync-preview` and v2/v3 `lumichera-verification-public/1` compatibility)
- [ ] Production root rotation drill and live offline installation verification (`go-tuf/v2` 1→2→3 root rotation and local offline install unit tests passed; remaining items are offline production root media drill and live disconnected-host installation check while the plugin center is unreachable)
