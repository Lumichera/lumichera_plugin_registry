# Lumichera Plugin Registry

[简体中文](README.md) | **English**

Official plugin registry for Lumichera. Plugin repositories publish plugin ZIP artifacts via GitHub Releases: `Storage` (managed only) ZIPs contain programs and resources managed by Lumichera, while `FaceDetect` / `ImageTextToVector` / `GeoDetect` are `external` types (optionally `any/any`) whose ZIPs are registration packages recording plugin identity and version; the deployer deploys the service independently. This repository handles version registration, approval, and TUF-signed publishing. The server verifies the catalog and revocation list against the trust root shipped with the service, selects the highest compatible stable version based on revocation rules, host version, and platform, and downloads the corresponding ZIP asset from the plugin repository while verifying its exact byte size and SHA-256 digest. Approved prereleases are only available via explicit version selection.

Browse plugins, versions, and revocation records on GitHub Pages. [Public Plugin Panel](https://lumichera.github.io/lumichera_plugin_registry/)

## Related Documentation

- [Lumichera Plugin Development Specification V1](docs/lumichera-plugin-development-spec.en.md) — Manifest, runtime modes, packaging, and release requirements for plugin developers.
- [GitHub Plugin Publishing and Registry Operations Plan](docs/lumichera-github-plugin-registry-operations-plan.en.md) — Registry setup, GitHub Releases, candidate review, signing, and routine operations.

## Registering and Publishing Plugins

1. **Register the plugin.** Each plugin corresponds to one GitHub repository, with its registration file at `registry/plugins/<plugin-id>.yaml`. For initial onboarding, you can submit a PR that registers only the plugin identity with `versions: []` and increments `catalog_revision` in the same PR. Once merged, the discovery workflow creates candidate PRs for new releases and increments the catalog revision. [Registration Format](registry/plugins/README.md) · [Registration Example](registry/plugins/_example.yaml) · [Revision Config](registry/revision.yaml)
2. **Publish a Release.** Use tags in the format `v<MAJOR.MINOR.PATCH[-prerelease]>`; stripping the leading `v` must match `manifest.version` inside the package. `+build` metadata is disallowed, and any prerelease suffix must match the GitHub Release prerelease flag. Upload all platform ZIPs together with `release-assets.json`; draft releases are skipped.
3. **Review the candidate PR.** Automated discovery downloads and performs initial verification of assets, creates or updates a candidate PR, and records the commit SHA, Release ID, Asset ID, exact byte size, and SHA-256. Read-only CI validates the registration format, revision numbers, and same-version repackaging, and re-verifies ZIP archives, embedded manifests, artifact manifests, and platform constraints for added or changed versions. Any change to asset contents or identity requires publishing a new version. [Candidate PR Validation](.github/workflows/validate.yml)
4. **Sign and publish.** After the candidate PR is merged, manually run **Sign and publish** from `main`, provide a `reason`, and approve it via the `signing` environment. Enable `bootstrap=true` only when seeding an empty site for the first time. When publishing the full panel for the first time on an existing legacy site, keep `bootstrap=false` and `persist_approved_only=false`. The workflow re-verifies release assets, marks approved versions in the workspace, and generates the signed catalog and full panel. A separate deploy job uses the artifacts produced by this run attempt after upload succeeds. Once deployed, the workflow verifies this batch's role versions, target digests, and full panel using a fresh client; sites with an existing publication are also re-verified using the pre-publish client cache. If the deploy job fails, start a new run from `main` to re-fetch the live baseline. [Sign and Publish Workflow](.github/workflows/sign-publish.yml)
5. **Persist approval status.** After live signature verification passes, the workflow opens an `approved` persistence PR if there are versions pending write-back for maintainers to review and merge. If a release is already published and you only need to re-open the write-back PR, set `persist_approved_only=true`; the workflow uses the verified live catalog as the source of truth. `bootstrap` and `persist_approved_only` are mutually exclusive. [Operations Guide](docs/operations.md)

New releases use the V1 object format for `release-assets.json`, with top-level `schema_version: 1` and an `artifacts` array. Each artifact declares `file`, `os`, `arch`, `min_service_version`, and `max_service_version` (strict string SemVer; empty string/omitted means unbounded; for historical compatibility, reading prefers the new fields and falls back to legacy `min_nas_version`/`max_nas_version`; `fetch_candidate_assets.py` currently translates only the legacy top-level array format into the V1 object). `managed` is allowed only for type `Storage` and requires concrete `os`/`arch`; `FaceDetect`/`ImageTextToVector`/`GeoDetect` are `external` only and may use `any/any` (`os=any` must be paired with `arch=any`). Closed host compatibility ranges for the same version and platform must not overlap (including endpoints). `Storage` versions must also declare version-level `storage_type`, `storage_protocol_version: "1"`, and object-form `transport` (`grpc`/`1`/`mtls`); artifact `min_service_version` must be >= 1.5.0 and match the package manifest.

Approved historical versions are not retroactively changed: `example-plugin` 1.0.0 (`FaceDetect` + `managed`) is retained by exact-fingerprint exemption in `scripts/registry_rules.py`; `lumichera_plugin_imgtext_to_vector` 1.0.0 remains unchanged. When approving a candidate PR, approve and merge only when logs explicitly show GitHub asset identity verification (`asset_id`/`download_url` against the real Release assets) executed and passed; do not approve if logs show fallback/not-executed warnings. Current control-side pins (`validate.yml` at `f184c71`; panel/sign/renew at `6e284a97`) do not yet support `Storage`/new fields: the upgrades may run in parallel, but all must complete and pass regression checks before the first `Storage` plugin ships (see the [Development Specification](./docs/lumichera-plugin-development-spec.en.md) and [Operations Plan](./docs/lumichera-github-plugin-registry-operations-plan.en.md)).

### Automated Discovery

**Discover releases** runs on a schedule daily at `02:00` and `14:00 UTC`, and can also be triggered manually. Install the GitHub App only on this repository with read and write permissions for `Contents`, `Pull requests`, and `Issues`, and configure repository secrets `REGISTRY_APP_ID` and `REGISTRY_APP_PRIVATE_KEY`. The discovery workflow uses the App installation token to push candidate branches and open PRs so that candidate validation checks are triggered. If same-version repackaging is detected, the workflow refuses to overwrite and opens an alert issue using the `Issues` permission. Without an App token, only read-only discovery is performed. Re-discovering the same artifact reuses the existing candidate record. [Discovery Workflow](.github/workflows/discover.yml)

Sign and publish uses the same App configuration to open `approved` persistence PRs, requesting `Contents` and `Pull requests` permissions. When no App is configured, it falls back to the default `GITHUB_TOKEN`, and the repository must allow GitHub Actions to create PRs. PRs created by that token trigger pending registration validation workflows, so a maintainer with write access must click **Approve workflows to run** on the PR to start required checks. [Sign and Publish Workflow](.github/workflows/sign-publish.yml) · [GitHub's token trigger rules](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## Signed Artifacts and Revisions

| Pages Path | Contents |
| --- | --- |
| `metadata/` | TUF role metadata, retaining historical root versions with consistent snapshots enabled. |
| `targets/` | Logical targets including `catalog.json`, `revocations.json`, `panel-manifest.json`, and `icons/<sha256>.png`. TUF resolves digest-prefixed target filenames from metadata references. |
| `/` (`index.html`), `panel-config.json`, `assets/`, `data/`, `icons/<sha256>.png` | Public read-only panel and static assets. The signed target `panel-manifest.json` records the exact byte size and SHA-256 digest of each file. |
| `panel.json` | Legacy panel summary for backwards compatibility with older clients, also verified by `panel-manifest.json`. |
| Unprefixed aliases under `targets/icons/` | Legacy icon paths for backwards compatibility with older clients, verified byte-for-byte against the corresponding TUF-signed icons. |

When manually modifying registrations, update the corresponding revision in the same PR. Increment `catalog_revision` for catalog content changes, and increment `revocations_revision` for changes to revocation rules or release lists. The two revisions increment independently; PRs that only persist `approved` status keep the existing revision numbers. [Revision Config](registry/revision.yaml) · [PR Revision Check Script](scripts/check_revision.py)

During publishing, `check-publish` compares against the verified live baseline. Any change to the raw bytes of `catalog.json` or `revocations.json` requires the corresponding revision to strictly increase. Byte-identical re-signing may keep the same revision number. [TUF Publish & Verify Script](scripts/tuf_publish.py)

Revocations are added by introducing rules via a registration PR and delivered through signed publishing. To lift a revocation, remove the rule in the same PR, explicitly reference the original rule ID in `revocation_releases`, and increment `revocations_revision`. All active revocations are preserved when republishing a recovery catalog. [Revocation Rule Format](registry/plugins/README.md#撤销规则格式)

## Renewal and Verification

| TUF Role | Lifetime | Maintenance |
| --- | --- | --- |
| `root` | 1 year (initial) | Offline 2-of-3 threshold signing; alerts and initiates rotation when 90 days or fewer remain. |
| `targets` | 90 days | Signed with `signing` environment approval; alerts and schedules manual renewal when 30 days or fewer remain. |
| `snapshot` | 14 days | Automatically renewed when fewer than 3 days remain, also re-signing `timestamp`. |
| `timestamp` | 72 hours | Automatically renewed when fewer than 2 days remain. |

**Renew online roles** checks expiration times daily at `03:00 UTC` and can also be triggered manually. Renewal shares a concurrency group with publishing and only uploads and deploys when renewal is needed. Renewal preserves the raw bytes of un-resigned roles and preserves the full panel file-by-file according to the signed manifest, aborting deployment if any required file is missing or has a digest mismatch. After deployment, it re-verifies against the expected batch. See the following documents for the initial trust root, key rotation, and failure recovery. [Renewal Workflow](.github/workflows/renew.yml) · [TUF Trust Root & Key Management](tuf/README.md) · [Operations & Verification](docs/operations.md)

## Local Validation

Registration and revision checks require Python 3 and PyYAML. First run `git fetch origin main` at the repository root to update `origin/main`, which both checks use as their baseline.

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

Both checks require the `tuf` Python package and `lumichera_plugins_control` checked out at the pinned commit specified in `panel-ci.yml`. Check out the control repository outside this repository and point `PLUGINS_CONTROL_DIR` to that directory. Offline regression tests also require the go-tuf CLI `v0.7.0` on `PATH` and run with ephemeral keys and a local HTTP server. Live verification validates the published catalog and full panel against the initial public trust root. [Panel & TUF CI](.github/workflows/panel-ci.yml) · [Integration Tests](tests/test_panel_tuf_integration.py) · [TUF Publish & Verify Script](scripts/tuf_publish.py) · [Initial Public Trust Root](tuf/1.root.json)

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
