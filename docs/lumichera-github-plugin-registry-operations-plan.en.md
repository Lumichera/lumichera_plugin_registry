# GitHub Plugin Publishing and Registry Operations Plan

[简体中文](./lumichera-github-plugin-registry-operations-plan.md) | **English**

GitHub serves two roles. Plugin repositories host source code and publish plugin ZIP artifacts with `release-assets.json`, while the official Registry repository registers plugins, approves versions, signs metadata, and distributes the catalog. The Lumichera backend `lumichera_service` discovers versions from the official catalog and downloads the plugin ZIP artifact from the corresponding Release.

## 1. Initial Setup

| What You Need to Do | Completion Criteria |
| --- | --- |
| Create the official Registry repository | The repository can be named `lumichera_plugin_registry`. Enable GitHub Actions and Pages, and protect the default branch with PR approvals and required checks. |
| Select a pilot plugin repository | Start with one first-party plugin on one platform. ZIPs published to the official Registry must place `manifest.json` at the ZIP root and explicitly declare `"schema_version": 1` and `"protocol_version": "1"`. |
| Configure the plugin release workflow | Trigger builds on Git tags and upload plugin ZIPs and `release-assets.json`. For example, tag `v1.0.0` corresponds to package version `1.0.0`. The asset manifest declares filenames, `os`, `arch`, and server compatibility ranges. |
| Configure Registry workflows | Configure scheduled and manual discovery, Release verification, candidate PR validation, signed publishing, and scheduled renewal. Discovery opens or updates candidate PRs via a scoped GitHub App; signed publishing runs in a protected environment. |
| Establish trust and operational ownership | Store TUF root private keys offline and ship the initial public trust root with `lumichera_service`. Protect `targets` signing approvals in GitHub, and configure separate renewal permissions and expiration alerts for `snapshot` and `timestamp`. |
| Merge the first plugin registration PR | Register the binding between the plugin ID and repository. After the first version passes validation, approval, and signing, verify ZIP installation and mode-specific behavior in `lumichera_service`. |

See [Plugins Control CLI Usage](../README.md#命令行使用) for CI verification commands and arguments. See the [Lumichera Registry Integration Guide](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-integration.md) for server trust root configuration, sync TTLs, and recovery behavior.

## 2. Routine Release Responsibilities

| Stage | Your Actions | GitHub Actions |
| --- | --- | --- |
| Publish a new version | Commit plugin changes, bump the Manifest version, and push the matching tag. For trial builds, use a SemVer prerelease suffix and mark the GitHub Release as Pre-release. | Build ZIPs (with `manifest.json` at the root) and `release-assets.json`, and create the GitHub Release. |
| Release discovery | No manual registration needed for new versions of existing plugins; trigger manually if needed or wait for scheduled discovery. | The official `discover` workflow runs on schedule or manually to discover Releases, perform initial verification, record commit SHA, Release ID, Asset ID, and actual SHA-256, and open or update a candidate PR. |
| Candidate PR check & approval | Review the candidate PR and verification results, then merge once approved. | The official `validate` workflow runs candidate PR gate checks (target gate: validate `release-assets.json`, `min_service_version`/`max_service_version`, and explicit `"protocol_version": "1"` in every ZIP against the current contract). |
| Signing & delivery | Approve the protected signing-publish environment as configured. | The official `sign-publish` workflow generates a cohesive batch of `catalog.json`, `revocations.json`, and compliant PNG icons based on approved records, runs `build-panel` and `verify-panel`, signs `catalog.json`, `revocations.json`, `panel-manifest.json`, and icons under TUF `targets` (and re-signs `snapshot` and `timestamp`), deploys to Pages, and verifies live role versions and target digests. |

> **Current Workflow Version Discrepancy Notice (as of 2026-12-08)**: The official Registry's candidate PR workflow (`validate.yml`) is currently still pinned to an older control repository commit `f184c71`: that version allows omitting `protocol_version`, and its control-side `verify-release` only reads the legacy fields `min_nas_version` and `max_nas_version`, treating V1 artifacts that provide only `min_service_version`/`max_service_version` as unbounded. The Registry's `discover.py` and asset re-verification scripts fall back to the current keys only when the legacy keys are missing or `null` (an empty string `""` in a legacy key is still treated as unbounded). For example, two `windows/amd64` ZIPs under the same version (with host ranges `1.0.0`–`1.9.0` and `2.0.0`–`2.9.0`) are allowed to coexist by current checks and discovery/re-verification scripts, whereas the older control side rejects them with `ARTIFACT_RANGE_OVERLAP` during the candidate PR verification step. In addition, the current candidate script checks Asset ID/download URL and enables `--require-asset-identities` when the GitHub API listing succeeds, but if `gh` is unavailable, the query fails, or the response cannot be parsed, it only warns and falls back to verifying local files so candidate checks may still pass; reviewers should inspect run logs on candidate PRs to confirm identity checks actually executed (if query failures must block publication, the Registry workflow must be updated separately). Once `validate.yml` is upgraded to a pinned commit supporting the current contract and script field handling is unified, this version discrepancy will be eliminated.

An approved plugin version maps permanently to a fixed set of artifacts. To fix an asset, publish a new version. If same-version repackaging is detected, workflows must refuse to overwrite and raise an alert.

## 2.1 Signed Target Contract

`release-assets.json` is the review input delivered by a plugin repository to the Registry and is not the final `catalog.json` distributed on Pages. Signed publishing must generate and validate both core business targets—`catalog.json` and `revocations.json`—and include them in the same TUF `targets` signing batch together with `panel-manifest.json` and compliant static icons (`icons/<sha256>.png`); TUF generates consistent snapshots and digests for all signed targets.

`catalog.json` must use `format: "lumichera-registry-catalog/1"`:

```json
{
  "format": "lumichera-registry-catalog/1",
  "schema_version": 1,
  "revision": 1,
  "plugins": [
    {
      "plugin_id": "example-plugin",
      "repo": "Lumichera/example-plugin",
      "type": "FaceDetect",
      "name": "Example Plugin",
      "icon": {
        "path": "icons/<64-lowercase-hex>.png",
        "sha256": "<64-lowercase-hex>"
      },
      "versions": [
        {
          "version": "1.0.0",
          "channel": "stable",
          "mode": "managed",
          "commit_sha": "<40-char-sha1>",
          "release_id": 1,
          "artifacts": [
            {
              "asset_id": 1,
              "file": "example-plugin-1.0.0-linux-amd64.zip",
              "download_url": "https://github.com/Lumichera/example-plugin/releases/download/v1.0.0/example-plugin-1.0.0-linux-amd64.zip",
              "os": "linux",
              "arch": "amd64",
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

`revocations.json` must use `format: "lumichera-registry-revocations/1"`:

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
      "reason": "Public explanation for the revocation"
    }
  ],
  "releases": []
}
```

Mandatory constraints:

- **Revisions and raw bytes**: `schema_version` (fixed at `1`) and positive integer `revision` sit at the top level of both `catalog.json` and `revocations.json` and are maintained independently. Whenever the **raw bytes** of either target change (including icon reference updates or JSON formatting changes), that target's `revision` must increment; when target bytes are preserved unchanged, renewals may retain the existing `revision`. Batch membership is determined by the TUF `targets` metadata of that publish run.
- **Required plugin fields and icons**: Every plugin must provide `plugin_id`, `repo`, `type`, and `name`; public `type` values must be supported by `lumichera_service`. If the plugin has a compliant PNG icon, it may include an `icon` object where `icon.path` is `icons/<sha256>.png` and `icon.sha256` is the 64-character lowercase hex SHA-256 of the icon bytes; TUF target metadata separately records the distribution digest (currently `sha512` for live icon targets).
- **Versions and host compatibility bounds**: Each version's `mode` (`managed` / `external`) and `channel` (`stable` / `prerelease`) live on the version record. Every artifact in `catalog.json` **must explicitly include** `min_service_version` and `max_service_version`; ranges are inclusive, both `null` and empty string `""` represent an unbounded limit (the live catalog always outputs `null`), and omitting either field fails panel validation; non-empty bounds must be strict SemVer without a `v` prefix or `+build` metadata, and the lower bound must not exceed the upper bound. By contrast, `release-assets.json` submitted by plugin repositories may omit both keys, and when supplied must use strings (never `null`). In published artifacts, `protocol_version` is declared inside the ZIP's `manifest.json` and is omitted from both the signed catalog and `release-assets.json` (for the identically named field in external service reverse-registration requests, see [Section 4.1 of the Development Specification](./lumichera-plugin-development-spec.en.md#41-external-services)); the host filters artifacts by platform and host version, and validates the embedded protocol version during install staging after download and extraction.
- **Download URL**: `download_url` must match the GitHub Release asset URL corresponding to `repo`, `v<version>`, and `file`.
- **Revocation rules and explicit lifting**: Both `rules[].id` and `releases[]` must be non-empty strings without leading/trailing whitespace; neither array may contain duplicates, and the same ID must not appear in both. Each entry in `rules` must also specify `plugin_id`, `scope` (`plugin` / `version` / `sha256`), and a non-empty public `reason`. Field constraints per `scope` are shown below:

  | `scope` | `version_range` | `sha256` |
  | --- | --- | --- |
  | `plugin` | Omitted (must not be set) | Omitted (must not be set) |
  | `version` | Required; strict SemVer range expression such as `1.0.0` or `>=1.0.0,<1.0.3` (comma-separated AND clauses supporting `>=`, `<=`, `>`, `<`, `==`, `=`, or bare exact match; operands forbid `v` prefix and `+build`) | Omitted (must not be set) |
  | `sha256` | Optional (same syntax as above if set) | Required; 64-character lowercase hex |

  Active rules remain in effect until explicitly lifted by a higher revision. To lift a rule, remove it from `revocations` in the registration file, add its ID to `revocation_releases`, and increment `revocations_revision` in the same Registry PR; the generated `revocations.json` writes that ID into `releases`. Merely omitting a rule from the registration file does not lift an active revocation.
- **TUF signing, panel, and digests**: During publishing, run `build-panel` and `verify-panel` using the same batch of targets, sign `panel-manifest.json` together with `catalog.json`, `revocations.json`, and icons under TUF `targets`, and re-sign `snapshot` and `timestamp`. After deployment, verify from Pages that live role versions and every target's byte length and digest match the expected batch. The server requires TUF target metadata for `catalog.json` and `revocations.json` to declare either a `sha256` or `sha512` digest; live TUF target metadata currently uses `sha512` uniformly.

Both targets are already published following the required structure above; see [Lumichera Service Publish Blockers](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-publish-blockers.md) for historical blockers and acceptance records.

## 3. Revocation, Renewal, and Verification

- Problematic versions are revoked by adding revocation rules via a Registry PR and delivering them through the signed publish workflow to `lumichera_service`. Fixes are published and approved as new versions. To lift a false-positive revocation, remove the rule from `revocations` in the registration file, add its ID to `revocation_releases`, and increment `revocations_revision` in the same Registry PR so that the generated `revocations.json` records it in `releases`; simply omitting the rule cannot lift an active revocation.
- Even when no new Releases arrive for long periods, scheduled workflows must check expiration times and renew online roles. Renewal verifies and preserves the full set of site files against the verified `panel-manifest.json`; when raw target bytes remain unchanged, renewal may keep the existing `revision`. Maintainers respond to signing and deployment failure alerts, renew `targets` on schedule, and rotate the trust root as planned.
- Pilot acceptance confirms in order that Releases are actually downloadable, candidate PR checks run automatically, unapproved versions do not appear in the catalog, signed artifacts verify from Pages, and a real `lumichera_service` instance can install independently. Runtime verification confirms readiness via `GET /model/status`; `POST /model/load` is optional for plugins to expose or accept. Afterwards, exercise approval, signing, server-side blocking, and post-restart persistence using a test revocation rule.

### Current Live Status and Pending Verification Items (as of 2026-12-08)

- **Completed live verifications**:
  - GitHub Pages `index.html` (HTTP 200) and `panel-config.json` are reachable, and both live `catalog.json` and `revocations.json` are at revision `2`;
  - Following the live `timestamp` → `snapshot` → `targets` version chain, actual byte lengths and SHA-512 digests of `catalog.json`, `revocations.json`, and `panel-manifest.json` all match metadata, and the two core target digests in `panel-config.json` match as well; test revocation rule `rev-drill-001` is published live (TUF signature verification is backed by the official publish run's live verification record);
  - The scheduled renewal triggered at `2026-12-07 03:51 UTC` verified upload, deployment, and live checks (preserving the then-current `panel.json`); the signed publish at `18:26 UTC` the same day deployed the full static panel and `panel-manifest.json` and passed live signature verification.
- **Recorded but not independently re-verified**:
  - Official Registry operations logs state that `ImageTextToVector` `1.0.0` passed one host installation verification; this control-repository documentation audit did not access the `lumichera_service` repository and did not independently re-verify that host install record or the registration, health check, and managed runtime implementations.
- **Pending verification and cross-repository follow-ups**:
  1. **Host-side verification (`lumichera_service`)**: standalone host installation while Plugins Control is offline, installation blocking when matching a revocation rule, revocation state persistence across restarts, and re-verifying registration, health check, and managed runtime clauses against the actual host implementation;
  2. **Full-panel automated renewal verification**: after the full static panel is live, the first automated renewal reaching the renewal threshold must prove that the signed `panel-manifest.json` and complete site files are preserved verbatim and pass live signature verification;
  3. **Registry candidate gate sync and regression (`lumichera_plugin_registry`)**: update `validate.yml` to a pinned commit containing the current contract and unify field reading across discovery/re-verification scripts; regressions must cover both (1) artifacts with non-empty host version bounds and **two non-overlapping artifacts for the same platform** (confirming legacy `ARTIFACT_RANGE_OVERLAP` no longer triggers and bounds stay consistent across local verification, discovery, candidate checks, and signed catalog), and (2) new artifacts missing `protocol_version` (confirming the candidate gate rejects them). Additionally, if GitHub asset identity lookup failures must block candidate releases (rather than warning and falling back), update the Registry candidate workflow accordingly.

## Related Documentation

- [Lumichera Plugin Development Specification](./lumichera-plugin-development-spec.en.md)
- [Lumichera Plugin Integration Guide](https://github.com/Lumichera/lumichera_service/blob/main/docs/lumichera-plugin-integration-guide.md)
