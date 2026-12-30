# Daily Publishing, Revocation, Renewal, and Acceptance

**Language**: [中文](./operations.md) | English

This manual is the English guide for daily publishing, revocation, renewal, and acceptance of the Lumichera Plugin Registry. For plugin development, manifests, packaging, installation, and host-side debugging, see the [Plugin Development and Debugging Guide](./lumichera-plugin-development-debugging-guide.en.md).

## Daily Publishing Responsibilities

| Stage | Human Actions | GitHub Actions |
| --- | --- | --- |
| Release a new version | Commit plugin changes, update the Manifest version, and push the corresponding tag (`v1.0.0` ↔ `1.0.0` inside the package; `+build` is rejected). Use a SemVer prerelease suffix and mark the release as Pre-release for trial versions. | Build platform ZIPs and `release-assets.json`, and create the GitHub Release (plugin repository workflow). |
| Approve for listing | Review the candidate PR, package verification results, and logs; only approve and merge when the logs confirm that GitHub asset identity verification actually ran and passed (the registered `asset_id`/`download_url` match the real Release assets). Do not approve if degraded/skipped warnings appear. | Discover Releases on schedule or manually (skipping drafts), download and verify, record commit SHA, Release ID, Asset ID, and actual SHA-256, and create or update the candidate PR (`discover.yml`, using a scoped GitHub App token). |
| Sign and deliver | Approve the protected signing publication according to configuration (environment `signing`). | Read only merged records, re-verify that assets match the approved identity/digests, generate the catalog, revocation list, and panel artifacts, sign with TUF and deploy to Pages, then run online signature verification probes (`sign-publish.yml`). |

## Repository security settings

These settings live on GitHub and cannot be expressed in repository files; a repository administrator must apply them.

| Item | Requirement |
| --- | --- |
| `main` ruleset | Make `validate` (`validate.yml`) a required check; decide whether administrators keep the always-bypass permission. |
| Environment `signing` | Required reviewers; deployment branches limited to `main`. Secrets: keys and passphrases for targets, snapshot, and timestamp. |
| Environment `online-keys` | No approval; deployment branches limited to `main`. Secrets: keys and passphrases for snapshot and timestamp, `REGISTRY_APP_ID`, `REGISTRY_APP_PRIVATE_KEY`. |

A job can bind only one environment, so the snapshot/timestamp keys are stored in both.

Two behaviors can make an incomplete migration look finished:

- When a workflow references a missing environment, GitHub creates it with no protection, so create the environments and restrict the branch first.
- When an environment lacks a secret, the job falls back to the repository secret of the same name; successful runs before you delete the repository secrets do not prove the environments are complete.

Migration order:

1. Create `online-keys`, and limit the deployment branches of it and `signing` to `main`.
2. Make sure you hold the original value of every secret (GitHub cannot read them back), then add them to both environments:
   - `signing`: `TUF_TARGETS_KEY`, `TUF_TARGETS_PASSPHRASE`, `TUF_SNAPSHOT_KEY`, `TUF_SNAPSHOT_PASSPHRASE`, `TUF_TIMESTAMP_KEY`, `TUF_TIMESTAMP_PASSPHRASE`
   - `online-keys`: `TUF_SNAPSHOT_KEY`, `TUF_SNAPSHOT_PASSPHRASE`, `TUF_TIMESTAMP_KEY`, `TUF_TIMESTAMP_PASSPHRASE`, `REGISTRY_APP_ID`, `REGISTRY_APP_PRIVATE_KEY`
3. Check the names one by one with `gh secret list --env signing` and `gh secret list --env online-keys`.
4. Delete the repository secrets, then immediately run `Discover releases` and a full `Sign and publish` from `main` (it publishes and approves every merged version on `main`, so check them first), and confirm the next real renewal succeeds.
5. If anything fails, restore the repository secret with `gh secret set <name> < <value-file>`. `timestamp` is valid for only 72 hours, so act quickly.

### Trust-root replacement (rebootstrap)

When the existing trust chain can no longer be rotated and must be replaced wholesale with keys and a root from a fresh ceremony, complete the following steps within a single window. Matching the migration order above, back up original values and delete repository-level secrets after verifying both environments' secret names and before running the publishing/verification workflows, so verification runs cannot silently fall back to old repository-level values:

1. Run a fresh ceremony per [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md); store every passphrase in the password manager and verify each one can be retrieved.
2. Write the new keys and passphrases into both the `online-keys` and `signing` environments (overwriting the old values), verify every secret name with `gh secret list --env signing` and `gh secret list --env online-keys`, and delete any remaining repository-level secrets (the new root replaces all TUF keys, so old repository-level TUF secrets cannot sign the new chain; if an environment secret is missing, restore it to the environment from backup). Note: once the targets pair in `signing` is overwritten, the old chain can no longer sign releases, so the remaining steps must follow immediately.
3. Replace `tuf/1.root.json` in the repository with the new root (version must be 1) via PR, update the SHA-256, expiry, and rotation-window dates in `tuf/README.md`, `tuf/KEY-CEREMONY.md`, and the operations manuals, and merge to `main`.
4. Run `Sign and publish` manually from `main` with `bootstrap=true` and approve the `signing` environment. When a release is already live, the publish script only allows reseeding if the in-repo root differs from the live `1.root.json` (an accidental bootstrap with the same root is refused), and the baseline state records the replaced root's SHA-256. TUF metadata versions restart from 1 on the new chain; catalog content revisions are unaffected.
5. Update the host's trust anchor to the new `1.root.json` (clearing the client metadata cache if needed), and verify catalog refresh and plugin installation.
6. Run `Discover releases` manually and confirm the next real `Renew online roles` renewal succeeds; once everything passes, revoke any retired GitHub App private key in the App settings.

## Upgrading the pinned control repository commit

Renewal re-verifies the live panel with the pinned control repository commit. If a new commit tightens the panel format while the live panel was built by the old one, the next real renewal fails at the `preserve-panel` step, and `timestamp` is valid for only 72 hours. The offline regression tests do not cover this cross-version case, so follow this order:

1. Before merging, run `tuf_publish.py verify --panel-mode required --control-dir <checkout of the new commit>` against the live site. An error means you must republish right after merging; if it passes, publish on the normal schedule.
2. Update the commit in all 4 workflows, `tests/test_panel_tuf_integration.py`, and the docs in one PR. Do not merge while `Renew online roles` may be running (daily from `03:00 UTC`; GitHub can delay it by an hour or two), and make sure a `signing` reviewer is available.
3. Immediately after merging, run `Sign and publish` from `main` (`bootstrap=false`, `persist_approved_only=false`) to rebuild the panel with the new commit. Revisions stay the same when the catalog and revocations are unchanged.
4. Repeat the check from step 1 with the new commit, and confirm the next real renewal succeeds.

If republishing fails and cannot be fixed quickly, restore the old pin via PR so renewal works again. If the new panel is already live, first run the step 1 check with the old commit to confirm it still passes.

## Revocation

- Problematic versions are revoked by adding a revocation rule via a Registry PR (format in [registry/plugins/README.md](../registry/plugins/README.md#撤销规则格式)), which is delivered to the server through the signing and publishing pipeline.
- Ship fixes as a new version to be published and approved (do not overwrite packages in place).
- Lifting a mistaken revocation must not be done by merely deleting a line; all three steps below must be completed in the **same PR**:
  1. Remove the original rule from `revocations` in the registration file;
  2. Add that rule ID to the top-level `revocation_releases` list in the registration file;
  3. Increment `revocations_revision` in `registry/revision.yaml`.
  After publishing, verify that the `releases` array in the generated `revocations.json` includes that rule ID.
- Published rules must not be edited, and release records must not be removed or reused: to change a range or reason, add a rule with a new ID and lift the old ID with the steps above in the same PR.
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

Rules allow only the fields below; “omit” means the field must not appear at all, even empty; `version_range` must contain no whitespace.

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

Registration CI requires a non-empty `description` and `author` for every plugin file. Missing or empty values fail CI, with no historical exemptions; both values should match the embedded manifest. `homepage` may be omitted or empty; a non-empty value must be an HTTP(S) URL. See the [registration file format](../registry/plugins/README.md) for field limits.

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
- Server integration & unit test review (2026-12-22, `lumichera_service`): all Registry, revocation, 1→2→3 root rotation, and local offline install regressions in `core/app`, `controllers/appstore/expand`, and `service/app/expand` passed; local server cache `metadata/root.json` matches `tuf/1.root.json` SHA-256 (`736c2698...`, previous trust root), `browse/snapshot.json` and `policy.json` verified, and the revocation drill with explicit `rev-drill-001` release (PR #25) plus `POST /appstore/registry/refresh` confirmation are complete.
- Control-side revocation and panel checks tightened (2026-12-30): all 4 workflows upgraded from `b6bdad1` to `lumichera_plugins_control` commit `623392fe5b50d52fdf5ee86721c314b90a8b8294` (revocation rules aligned with the host parser; panel static files covered by `integrity.assets`). Offline regression passed 78/78 in the control repo and 57/57 in this repository; republish immediately after merging per [Upgrading the pinned control repository commit](#upgrading-the-pinned-control-repository-commit).
- Control-side `MediaProcessing` support (2026-12-28): all 4 workflows upgraded from `34221bda` to `lumichera_plugins_control` commit `b6bdad1d4b1a8bf831c2545ff65df60e994ebbf6` (remote `main`, supporting `MediaProcessing` in inspect / verify-release). Control repo offline regression passed 42/42; the workflow pin contract case `test_06` in this repository's `tests/test_panel_tuf_integration.py` now uses the new commit.
- Control-side `Storage` upgrade regression (2026-12-22): all 4 workflows unified on `lumichera_plugins_control` commit `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`, `scripts/registry_rules.py` aligned, and the legacy translation layer in `scripts/fetch_candidate_assets.py` removed; full offline regression passed 36/36 (12 existing panel/TUF tests + new `test_13_storage_plugin_verify_release_publish_panel_and_sync_preview` + 23 rule unit tests), along with `check_registration.py`, `check_revision.py`, and workflow YAML checks.

## Offline Root Media Drill and Disconnected-Host Installation Verification

Run both drills during an operations window. Keep item 5 of the pending list unchecked until they are executed and the evidence is recorded. Evidence must contain only public digests and log locations; never record private keys, passphrases, or key file contents.

### Execution Order and Pre-Window Preparation

Run in the order "A offline root media drill → B disconnected-host installation → record evidence".

Preparation (T-1 day):

- Confirm the window time, operator, reviewer, offline machine, real host, target plugin, and target service version.
- Prepare the 3 root media and 3 passphrases; keep the offline machine disconnected and pre-copy the `tuf` CLI `v0.7.0` (`go install github.com/theupdateframework/go-tuf/cmd/tuf@v0.7.0`), repository `tuf/1.root.json`, and the `python-tuf` verification script.
- Confirm the real host starts `lumichera_service` normally, one target plugin is published with `plugin_id`, version, ZIP filename, size, and SHA-256 recorded, and prepare the disconnection method (disable NIC or firewall) and service restart method.

### 1. Production Offline Root Media Drill (Do Not Publish the Candidate Root)

- See [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根) for the checklist, commands, verification script, and record table.
- Key steps on the offline machine (no network, no `tuf commit`, no publication):

  ```bash
  sha256sum 1.root.json
  # Expected: b5d32de5b2e798c21b2097a63de92d7806120d6d52393b707f58cbb4e5093c7f
  mkdir root-rotation-drill && cd root-rotation-drill
  mkdir -p repository keys staged
  cp ../1.root.json repository/root.json
  # Insert 2 media, import both root keys into keys/ (leave media untouched; rename or merge if names collide)
  tuf gen-key --expires=365 root
  tuf sign root.json
  cp staged/root.json candidate-2.root.json
  sha256sum repository/root.json candidate-2.root.json
  ```

- Verify the `1→2` chain with the `python-tuf` script in [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根) and confirm it prints `root 1->2 OK`; fill the record table, then delete the entire `root-rotation-drill/` directory.
- Acceptance: use 2 of the 3 real offline root media to produce a `1.root.json → candidate 2.root.json` signature meeting the 2/3 threshold; `python-tuf` verifies the `1→2` chain; the candidate root has version 2, threshold 2, and an expiry about one year out; neither Pages nor `tuf/` in the repository changes; the candidate root and temporary key copies are destroyed after the drill.
- **Blocker before formal rotation**: workflows still hardcode `tuf/1.root.json`, and there is no path yet to publish a new `N.root.json` to Pages; resolve and regress this before the 90-day window starting 2027-09-29.

### 2. Plugin Center Disconnected-Host Independent Installation Verification

Prerequisites: a real host running the target `lumichera_service` version; one published plugin with its `plugin_id`, version, ZIP filename, size, and SHA-256 recorded.

Steps:

1. Online preparation: trigger `POST /appstore/registry/refresh` and poll `GET /appstore/registry/status` until the local cache of `catalog.json`, `revocations.json`, and TUF metadata is refreshed; record the catalog/revocations revisions and `timestamp` expiry.
2. Download the target plugin ZIP to a local directory on the host and verify its size and SHA-256 against the catalog entry.
3. Disconnect: disable host networking (on Linux use `nmcli networking off` or `ip link set <iface> down`; on Windows use `Disable-NetAdapter -Name "<adapter>" -Confirm:$false`) and confirm GitHub and Pages are unreachable while the local service API remains available.
4. Disconnected independent install: install from the local ZIP through the plugin center's local/independent installation entry; confirm verification uses the local cached catalog and the package `manifest.json` without external requests.
5. Functional acceptance: confirm the plugin is ready and `GET /model/status` returns `ready` (verify `POST /model/load` as needed when the plugin provides it); check logs for no external download failures or degraded warnings.
6. Restart persistence: after restarting the service, confirm the plugin is still installed and ready and the local cache and revocation list remain intact.

Common verification commands:

```bash
curl -X POST http://127.0.0.1:<port>/appstore/registry/refresh
curl http://127.0.0.1:<port>/appstore/registry/status
sha256sum <plugin>-<version>-<os>-<arch>.zip
curl -m 5 https://github.com          # must fail after disconnecting
curl http://127.0.0.1:<port>/model/status
```

Evidence record:

| Item | Value |
| --- | --- |
| Date / operator | |
| Host ID / OS / architecture | |
| Service version | |
| Plugin ID / version | |
| ZIP filename / size / SHA-256 | |
| Catalog revision / revocations revision / `timestamp` expiry | |
| Disconnection method and confirmation | |
| Installation result and `/model/status` | |
| Post-restart state | |
| Log/screenshot archive location | |

### Abort Conditions

Stop immediately and restore networking if any of the following occurs; keep item 5 unchecked:

- A root medium is missing, a passphrase is unavailable, or the `1.root.json` digest mismatches.
- Candidate root verification fails or its version/threshold/expiry is wrong.
- The plugin ZIP digest mismatches the catalog entry.
- Installation fails while disconnected, `/model/status` is not `ready`, or state is lost after restart.
- Any external request occurs, or private keys/passphrases appear in logs.

### Window Close-Out

1. Consolidate both record tables into the acceptance record (public digests and log locations only).
2. Update this document and [operations.md](./operations.md): check item 5 and add the drill date, operator, result, and evidence location to "Latest verification baseline".
3. Open a PR and have it reviewed.
4. Before formal rotation, open a separate task to add the `N.root.json` publication path and remove the workflow hardcoding of `tuf/1.root.json`.

## Pending Drills and Release Blockers

- [x] Test revocation drill: approval → signing → server blocking → persistence across restart and explicit `rev-drill-001` release closure (PR #25 merged and verified, 2026-12-22)
- [x] Status confirmation after triggering `POST /appstore/registry/refresh` and polling `GET /appstore/registry/status` (verified, 2026-12-22)
- [x] `example-plugin` compliance closure (Option A, decided 2026-12-22): retain `1.0.0` under exact-fingerprint exemption solely as a historical archive; because `lumichera_service`'s `registry_catalog.go` enforces a uniform `mode` across all versions under the same `plugin_id`, no `1.0.1` will be published under `example-plugin`—new example plugins must use a new `plugin_id`
- [x] Control-side pinned commit upgrades and regressions before publishing the first `Storage` plugin (completed 2026-12-22): `panel-ci.yml`/`sign-publish.yml`/`renew.yml`/`validate.yml` unified on `34221bda67cca3add57b5dafe0b6e2ca7d696b0d` (supporting `Storage`/`protocol_version`/V1 fields and panel builds), `registry_rules.py` aligned, legacy translation layer in `fetch_candidate_assets.py` removed, and full regression passed 36/36 (including end-to-end `Storage` publish/panel/`sync-preview` and v2/v3 `lumichera-verification-public/1` compatibility)
- [ ] Production root rotation drill and live offline installation verification (`go-tuf/v2` 1→2→3 root rotation and local offline install unit tests passed; remaining items are the real offline production root media drill and the plugin center disconnected-host independent installation check, to be executed during an operations window: see [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根) for the root drill and [this document](#offline-root-media-drill-and-disconnected-host-installation-verification) for the disconnected-host check; resolve the `N.root.json` publication path and remove the workflow hardcoding of `tuf/1.root.json` before formal rotation)
