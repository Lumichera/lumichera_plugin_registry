# Lumichera Plugin Registry

[简体中文](README.md) | **English**

Official plugin registry for Lumichera, handling plugin version registration, approval, and TUF-signed publishing.

Plugin repositories release ZIP packages via GitHub Releases:
- **`Storage` (`managed` only)**: ZIP packages contain the programs and resources managed by Lumichera.
- **`MediaProcessing` (`managed` only)**: Also run as managed processes, providing video probing, frame extraction, and transcoding. This repository's registration and validation rules, the host store, and the pinned control repository commit all support this type (see below).
- **`FaceDetect` / `ImageTextToVector` / `GeoDetect` (`external` only)**: ZIP packages only register the plugin identity and version (platform may be `any/any`); the deployer runs the actual service independently.

The Lumichera server verifies the published catalog and revocation list against its bundled trust root, selects the latest compatible stable release based on revocation rules, host version, and platform, then downloads the ZIP package from the plugin repository and checks its file size and SHA-256 hash. Approved prereleases are installed only when explicitly selected.

Browse registered plugins, versions, and revocation records: [Public Plugin Panel](https://lumichera.github.io/lumichera_plugin_registry/)

## Related Documentation

- [Lumichera Plugin Development and Debugging Guide (Chinese)](docs/lumichera-plugin-development-debugging-guide.md) — For plugin developers: Manifest, runtime modes, packaging, publishing, installation, and debugging.
- [Registry Publishing and Operations Guide (Chinese)](docs/operations.md) — For maintainers: candidate review, signing and publishing, revocation, renewal, and verification.

## Registering and Publishing Plugins

1. **Register the plugin**: Each plugin maps to one GitHub repository, with its registration file at `registry/plugins/<plugin-id>.yaml`. For initial onboarding, submit a PR with basic plugin info (`versions: []`) and increment `catalog_revision` in the same PR. Once merged, automated discovery opens candidate PRs for new releases and increments the catalog revision. [Registration Format](registry/plugins/README.md) · [Registration Example](registry/plugins/_example.yaml) · [Revision Config](registry/revision.yaml)
2. **Publish a GitHub Release**: Use tags formatted as `v<MAJOR.MINOR.PATCH[-prerelease]>`; removing the leading `v` must match `manifest.version` inside the package. `+build` metadata is disallowed, and prerelease suffixes must match the GitHub Release Pre-release flag. Upload all platform ZIP packages alongside `release-assets.json` (draft releases are skipped).
3. **Review the candidate PR**: Automated discovery downloads and pre-checks release files, opens or updates a candidate PR, and records the commit SHA, Release ID, Asset ID, file size, and SHA-256. CI validates the registration format, revision numbers, and same-version repackaging, and re-checks the ZIP packages, embedded manifests, `release-assets.json`, and platform rules for added or changed versions. Any change to file contents or identity requires publishing a new version. [Candidate PR Validation](.github/workflows/validate.yml)
4. **Sign and publish**: After merging the candidate PR, manually trigger **Sign and publish** from `main`, enter a `reason`, and approve it in the `signing` environment. The workflow re-verifies the release files, builds the signed catalog and full panel, deploys to GitHub Pages, and verifies the live site with a fresh client (sites with prior releases are also re-verified using the pre-publish client cache).
   - First-time setup on an empty site: set `bootstrap=true`. Trust-root replacement also uses `bootstrap=true` (the in-repo root must differ from the live root); see the rebootstrap section of the [Operations Guide](docs/operations.en.md) for the order of steps.
   - First full-panel upgrade on an existing legacy site: keep `bootstrap=false` and `persist_approved_only=false`.
   - If deployment fails: start a new run from `main` to re-fetch the live baseline. [Sign and Publish Workflow](.github/workflows/sign-publish.yml)
5. **Write back approval status**: After live verification passes, if any versions need their status updated, the workflow opens an `approved` status write-back PR for maintainers to merge. If a release is already live and you only need to re-open the write-back PR, set `persist_approved_only=true` (mutually exclusive with `bootstrap`); the workflow uses the verified live catalog as the source of truth. [Operations Guide](docs/operations.md)

### Release Manifest and Constraints

- **Manifest format**: New releases must use the V1 object format for `release-assets.json`, with top-level `schema_version: 1` and an `artifacts` array. Each entry specifies `file`, `os`, `arch`, `min_service_version`, and `max_service_version` (strict SemVer strings; empty or omitted means unbounded). `fetch_candidate_assets.py` no longer translates legacy top-level arrays or `min/max_nas_version` fields; candidate releases must provide standard V1 manifests.
- **Types and platforms**: `managed` mode is only allowed for `Storage` and `MediaProcessing` plugins and requires concrete `os` and `arch` values; `FaceDetect`, `ImageTextToVector`, and `GeoDetect` are `external` only and may use `any/any` (`os=any` must be paired with `arch=any`).
- **Host version ranges**: Supported host version ranges for the same version and platform must not overlap (inclusive of endpoints).
- **`Storage`-specific requirements**: Version entries must also declare `storage_type`, `storage_protocol_version: "1"`, and object-form `transport` (`grpc`/`1`/`mtls`); each package's `min_service_version` must be `>= 1.5.0` and match the embedded manifest. The embedded manifest must declare `config_schema` (a package-relative path to the configuration JSON Schema).
- **`MediaProcessing`-specific requirements**: Version entries must declare `media_protocol_version: "1"` and object-form `transport` (`grpc`/`1`/`mtls`), and must not declare `storage_type` or `storage_protocol_version`. The embedded manifest must meet the same managed gRPC constraints as `Storage` (`runtime`, `--bootstrap-stdin`, `${PORT}`, empty `health.path`, `min_service_version >= 1.5.0`), and `config_schema` is not supported yet.
- **`MediaProcessing` publishing prerequisites**: The host store and the pinned control repository commit (`b6bdad1`) both support this type. Candidate versions follow the same review and signed-publish flow as `Storage`; if local integration testing is not finished yet, integrate first via a local package directory per [Guide Appendix B](docs/lumichera-plugin-development-debugging-guide.en.md#sec-appendix-b).

### Approval Notes and Legacy Compatibility

- **Verify asset checks passed**: Before approving and merging a candidate PR, confirm the logs explicitly show GitHub asset identity verification (`asset_id` and `download_url` against the actual Release assets) ran and passed. CI fails when asset identities cannot be fetched; `verify_control.py --allow-missing-identities` is for local debugging only and its result is not grounds for approval.
- **Legacy exemptions**: Previously approved versions are not retroactively changed. `example-plugin` 1.0.0 (`FaceDetect` + `managed`) is kept via file-fingerprint exemption in `scripts/registry_rules.py`, and `lumichera_plugin_imgtext_to_vector` 1.0.0 remains unchanged.
- **Pinned control repo version**: All workflows (`validate.yml`, `panel-ci.yml`, `sign-publish.yml`, `renew.yml`) are now unified on `lumichera_plugins_control` commit `b6bdad1`, supporting `Storage`, `MediaProcessing`, `protocol_version: "1"`, V1 artifact fields, and full panel builds (see the [Development and Debugging Guide (Chinese)](docs/lumichera-plugin-development-debugging-guide.md) and [Registry Operations Guide (Chinese)](docs/operations.md)).

### Automated Discovery

**Discover releases** runs automatically at `02:00` and `14:00 UTC` daily, and can also be triggered manually.

- **Permissions**: Install the GitHub App only on this repository with read/write permissions for `Contents`, `Pull requests`, and `Issues`, and configure the secrets `REGISTRY_APP_ID` and `REGISTRY_APP_PRIVATE_KEY` in the `online-keys` environment (see [Repository security settings](docs/operations.en.md#repository-security-settings)).
- **Discovery and alerts**: The workflow uses the App token to push candidate branches and open PRs (which triggers CI checks automatically). If same-version repackaging is detected, it refuses to overwrite and opens an alert issue (not duplicated while this repository’s App already has one open for the same plugin version). Re-discovering the same package reuses the existing candidate record. To stop a closed candidate PR from being recreated, add the version to the [ignore list](registry/discover-ignore.yaml). Without an App token, only read-only discovery runs. [Discovery Workflow](.github/workflows/discover.yml)
- **Status write-back**: Sign and publish reuses this App configuration (requesting `Contents` and `Pull requests` permissions) to open `approved` status write-back PRs. Without an App configured, it falls back to the default `GITHUB_TOKEN` (requires allowing GitHub Actions to create PRs); PRs created this way do not run checks automatically, so a maintainer with write access must click **Approve workflows to run** on the PR. [Sign and Publish Workflow](.github/workflows/sign-publish.yml) · [GitHub's token trigger rules](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## Published Files and Revisions

| Pages Path | Description |
| --- | --- |
| `metadata/` | TUF signing metadata, keeping historical root versions with consistent snapshots enabled. |
| `targets/` | Core signed files including `catalog.json`, `revocations.json`, `panel-manifest.json`, and `icons/<sha256>.png`. TUF resolves hash-prefixed filenames from metadata references. |
| `/` (`index.html`), `panel-config.json`, `assets/`, `data/`, `icons/<sha256>.png` | Public read-only panel and static assets; their file sizes and SHA-256 hashes are recorded and verified via `panel-manifest.json`. |
| `panel.json` | Legacy panel summary for older clients, also verified by `panel-manifest.json`. |
| Unprefixed files under `targets/icons/` | Legacy icon aliases for older clients, verified byte-for-byte against the corresponding TUF-signed icons. |

- **Revision rules**: When editing registrations manually, update the matching revision in the same PR—increment `catalog_revision` for catalog changes and `revocations_revision` for revocation rule or release-list changes. Both increment independently; PRs that only write back `approved` status keep the existing revision numbers. [Revision Config](registry/revision.yaml) · [PR Revision Check Script](scripts/check_revision.py)
- **Publish comparison**: Before publishing, `check-publish` compares against the verified live files. Any change to `catalog.json` or `revocations.json` requires the matching revision to strictly increase; re-signing identical contents may keep the same revision number. [TUF Publish & Verify Script](scripts/tuf_publish.py)
- **Revocation and recovery**: To revoke a problematic version, add a revocation rule via a registration PR and publish it. To lift a revocation, remove the rule in the same PR, list the original rule ID in `revocation_releases`, and increment `revocations_revision`. Published rules cannot be edited; to change one, add a rule with a new ID and lift the old ID. All active revocations are preserved whenever the catalog is republished. [Revocation Rule Format](registry/plugins/README.md#撤销规则格式)

## Renewal and Verification

| TUF Role | Lifetime | Maintenance |
| --- | --- | --- |
| `root` | 1 year (initial) | Offline 2-of-3 multisig; alerts and starts key rotation when <= 90 days remain. |
| `targets` | 90 days | Signed with `signing` environment approval; alerts and schedules manual renewal when <= 30 days remain. |
| `snapshot` | 14 days | Auto-renewed when < 3 days remain (also re-signs `timestamp`). |
| `timestamp` | 72 hours | Auto-renewed when < 2 days remain. |

**Renew online roles** checks expiration daily at `03:00 UTC` and can also be triggered manually. It shares a concurrency lock with publishing and only deploys when a renewal is needed. Renewal keeps un-resigned role files and the full panel intact file-by-file, aborts deployment if any required file is missing or fails hash verification, and re-verifies live after deployment. For trust root setup, key rotation, and recovery details, see: [Renewal Workflow](.github/workflows/renew.yml) · [TUF Trust Root & Key Management](tuf/README.md) · [Operations & Verification](docs/operations.md)

## Local Validation

Registration and revision checks require Python 3 and PyYAML. Run `git fetch origin main` at the repository root first, as both checks compare against `origin/main`.

**Bash (Linux, macOS, or Git Bash)**

```bash
python3 scripts/check_registration.py --no-repack --base-ref origin/main registry/plugins/*.yaml
python3 scripts/check_revision.py --base-ref origin/main
```

**Windows PowerShell**

```powershell
$registrations = @(Get-ChildItem -Path registry\plugins -Filter *.yaml -File | Select-Object -ExpandProperty FullName)
python scripts\check_registration.py --no-repack --base-ref origin/main @registrations
python scripts\check_revision.py --base-ref origin/main
```

### Panel Regression and Live Verification

Both checks require the `tuf` Python package and `lumichera_plugins_control` checked out outside this repository at the commit pinned in `panel-ci.yml`, pointed to via `PLUGINS_CONTROL_DIR`:
- **Offline regression tests**: Also require go-tuf CLI `v0.7.0` on `PATH`; tests run with temporary keys and a local HTTP server.
- **Live verification**: Validates the published catalog and full panel against the initial public trust root.

[Panel & TUF CI](.github/workflows/panel-ci.yml) · [Integration Tests](tests/test_panel_tuf_integration.py) · [TUF Publish & Verify Script](scripts/tuf_publish.py) · [Initial Public Trust Root](tuf/1.root.json)

**Bash**

```bash
export PLUGINS_CONTROL_DIR=../lumichera_plugins_control
python3 -m unittest discover -s tests -v

python3 scripts/tuf_publish.py verify \
  --base-url https://lumichera.github.io/lumichera_plugin_registry \
  --root tuf/1.root.json \
  --panel-mode required \
  --control-dir "$PLUGINS_CONTROL_DIR"
```

**Windows PowerShell**

```powershell
$env:PLUGINS_CONTROL_DIR = '..\lumichera_plugins_control'
python -m unittest discover -s tests -v

python scripts\tuf_publish.py verify `
  --base-url https://lumichera.github.io/lumichera_plugin_registry `
  --root tuf\1.root.json `
  --panel-mode required `
  --control-dir "$env:PLUGINS_CONTROL_DIR"
```
