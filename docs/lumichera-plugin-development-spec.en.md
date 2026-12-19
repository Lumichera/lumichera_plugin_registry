# Lumichera Plugin Development Specification V1

[简体中文](./lumichera-plugin-development-spec.md) | **English**

This specification is for developers who write, test, and publish Lumichera extensions. Plugin ZIP formats and service APIs are governed by the Manifest and runtime implementation of the target Lumichera version. This project's `verify-release` command already supports `release-assets.json` V1. Integration and rollout status for the official Registry workflows is governed by acceptance results in the publishing repository.

## 1. Choosing Extension Capabilities and Runtime Modes

| `type` | Capability | Integration Essentials |
| --- | --- | --- |
| `FaceDetect` | Face detection and feature extraction | `POST /detect_faces` accepts `application/octet-stream` image bytes and responds with an `FD01` binary stream including the header `X-Face-Stream-Format: FD01`. |
| `ImageTextToVector` | Image/text to vector embedding | `POST /image_to_vector` accepts `application/octet-stream` image bytes. `POST /text_to_vector` accepts JSON containing a non-empty `text` field. A successful response is JSON containing `vector`, which must be 512-dimensional and L2-normalized. |
| `GeoDetect` | Reverse geocoding (latitude/longitude) | The current reference plugin provides `POST /reverse` and `POST /reverse/batch`, accepts coordinates in JSON, returns location data as `Place`, and requires Bearer authentication plus the `Origin` registered during pairing. |
| `Storage` | Managed storage driver | **Supported only in `managed` mode.** Communicates with Lumichera over gRPC (`transport: {"protocol": "grpc", "version": "1", "security": "mtls"}`, abbreviated `grpc/1/mtls`). It exposes no HTTP API, `/model/status`, `/model/load`, or `/shutdown`. |

The supported public types are `Storage` (managed only) and `FaceDetect`, `ImageTextToVector`, `GeoDetect` (external only). `Backup` has been reclaimed as a built-in host implementation and is forbidden for new extension packages or new releases. Declaring `managed` on a non-`Storage` type is rejected by the host (`ErrManagedNonStorage`). Adding a new capability type requires defining and integrating it in the Lumichera backend `lumichera_service` first. See the [Lumichera Plugin Integration Guide][host-expand] for the `FD01` frame format. Complete request, response, and authentication rules for `GeoDetect` are defined in `docs/api.md` of the corresponding reference plugin repository; verify business calls against the target server host before publishing.

| `mode` | Use Case | Lifecycle |
| --- | --- | --- |
| `external` | Only for `FaceDetect` / `ImageTextToVector` / `GeoDetect`; independently deployed, cross-host services, or services requiring GPUs or large models | Started and stopped by the deployer. After startup, the process registers with Lumichera, which performs health checks and dispatches requests. |
| `managed` | Only for `Storage`; the host assigns a port and session token and handles startup, shutdown, and crash retries | Managed process lifecycle by Lumichera. The initial certified managed platform is `windows/amd64`. |

The initial official catalog accepts only first-party, trusted plugins. Services requiring large dependencies, elevated system privileges, or interactive installation should prefer `external`.

## 2. Repository, Identifiers, and Manifest

Each plugin lives in its own repository. The repository should provide a README, license or authorization notice, build instructions, environment dependencies, installation instructions, and a changelog. Published releases must be reproducible from the corresponding Git tag. Sample configs must use placeholder values; real tokens, model credentials, and the Lumichera service URL must be supplied by the deployment environment.

- `id` must be globally unique and immutable. It must be at most 128 characters long and contain only ASCII letters, digits, underscores, hyphens, and dots. `.`, `..`, and any ID containing `..` are prohibited. Plugin registration, ZIPs, the Registry, and Lumichera's local plugin directory all share the same ID.
- `schema_version` is fixed at integer `1`, and `kind` is fixed at `expand`. `type` and `mode` must match the official catalog entry for the same ID. Changing the type or runtime mode requires agreeing on a migration plan with the host and Registry maintainers first.
- `name` is required and must not exceed 32 UTF-8 bytes. Providing `description`, `author`, and `homepage` is recommended; specify an in-package icon via a relative path in `icon`. The official catalog uses compliant PNGs up to 1 MiB with both width and height at most 1024 pixels. All compliant PNGs across assets in the same Release must have the same SHA-256. If no compliant PNG is provided, the catalog displays a placeholder icon.
- `manifest.version` in each plugin ZIP is required and non-empty. Official releases require it to be SemVer without a `v` prefix and without `+build` metadata, such as `1.2.0` or `1.3.0-beta.1`. Git tags must use a lowercase `v` prefix. Stripping the leading `v` from the tag must match the ZIP version. The GitHub Release Pre-release flag must match whether the version has a prerelease suffix. Draft Releases are not eligible for approval. `manifest.json` must declare `kind: "expand"` at the top level; the legacy `storage_drivers` field is no longer accepted.
- Type and mode pairing is strict: `Storage` supports only `managed`; `FaceDetect`, `ImageTextToVector`, and `GeoDetect` support only `external`. `Backup` is built into the host and forbidden for new packages. A non-`Storage` type declaring `managed` is rejected (`ErrManagedNonStorage`). `Storage` uses gRPC transport `grpc/1/mtls` (object `{"protocol":"grpc","version":"1","security":"mtls"}`) and has no HTTP API.
- `compatibility.os` and `compatibility.arch` are string arrays; omitting them, leaving them empty, or including `any` means unbounded on that dimension. `compatibility.min_service_version` and `compatibility.max_service_version` define an inclusive server host version range; omitting or leaving either empty means unbounded on that side. Manifest host version bounds allow a lowercase `v` prefix and `+build` metadata; see Section 5.2 for artifact manifest bound syntax. Platform and version ranges declared by an artifact must fall within the package's compatibility range. Declare only verified platforms.
- `protocol_version` is the communication protocol version between the plugin and Lumichera Service. Every ZIP's `manifest.json` must explicitly declare the top-level string `"1"`. Verification trims leading/trailing whitespace and requires an exact match; omitting it or passing `null`, an empty string, whitespace-only string, non-string, or unsupported values such as `"2"` or `"1.0"` will be rejected. Plugin release version, host version range, and the model version reported in health responses are independent; Plugin SDK versions are managed by the plugin project's dependency manifest. All ZIPs in the same Release must share identical `id`, `type`, `version`, `mode`, `schema_version`, `protocol_version`, and `name`.

### Minimal External Service Manifest Example

```json
{
  "schema_version": 1,
  "id": "example-geo-service",
  "kind": "expand",
  "type": "GeoDetect",
  "name": "Example Geo Service",
  "version": "1.0.0",
  "protocol_version": "1",
  "mode": "external"
}
```

See the [Lumichera Extension Manifest Specification][host-manifest] for all fields and constraints.

## 3. Common Service Endpoints (`external` only)

The HTTP endpoint contract below applies only to `external` plugins (`FaceDetect` / `ImageTextToVector` / `GeoDetect`). `Storage` plugins run in `managed` mode and expose **no HTTP API**: there is no `/model/status`, `/model/load`, or `/shutdown`, and the host checks health over gRPC `Health.Check`.

`external` plugins must expose `GET /model/status`. The status endpoint, any custom `health.path`, business endpoints, and `POST /shutdown` (if implemented) must all verify `Authorization: Bearer <key>`. Return `401` if the token is missing, malformed, or unverifiable, and `403` if valid credentials lack access permission. `external` plugins use the key provided at registration; `managed` plugins use the session token issued by the host. If a business protocol also requires `Origin` validation, enforce it according to that protocol. The status endpoint must respond quickly, with model initialization running asynchronously.

A successful response uses HTTP `200` and `Content-Type: application/json`, with all four fields below as strings. Missing fields or `null` values are treated as protocol errors.

```json
{
  "status": "ready",
  "error": "",
  "error_code": "",
  "model_version": ""
}
```

| `status` | Plugin Behavior |
| --- | --- |
| `idle` | Service is listening, not yet ready to serve requests. |
| `loading` | Loading models or initializing. |
| `ready` | Ready to serve requests. Lumichera only dispatches to enabled and ready instances. |
| `failed` | Initialization or runtime failed; provide a stable `error_code` and a diagnostic `error` message without leaking credentials or user data. |

Even when `health.path` is configured, `/model/status` must still be retained for reverse registration and manual health checks.

`POST /model/load` is a recommended manual load endpoint. Plugins may omit it or reject load requests according to their own policy. If provided, it must validate the Bearer token; the request body is a JSON object that may specify the model/version to load (see the [Lumichera Plugin Integration Guide][host-expand] for field examples). When the model is not loaded, business endpoints should return HTTP `503`. Callers determine actual readiness via `GET /model/status`.

`ImageTextToVector` vectors must be exactly 512-dimensional and L2-normalized (within ±0.001 of unit length); request timeout is 60 seconds; return HTTP `503` when the model is not loaded. `FaceDetect` returns an `FD01` binary stream (`X-Face-Stream-Format: FD01`). `GeoDetect` must follow `docs/api.md` of the reference plugin for `Place` responses, Bearer auth, and `Origin` enforcement. The HTTP endpoint and `/model/status` rules above do not apply to `Storage`.

## 4. Development Requirements for Each Mode

### 4.1 `external` Services

1. Deploy the service independently and start HTTP listening first. Provide a base URL reachable by Lumichera when registering, along with a dedicated Bearer key for that instance.
2. Call `POST /appstore/expand/register` to register the service. Include `"protocol_version": "1"` at the top level of the JSON before encryption. For installed plugins, the value must match `protocol_version` in their registration ZIP. After validating the protocol, the host calls `/model/status` and accepts `idle`, `loading`, or `ready` as evidence that the service is running. Rate-limit retries for temporary connectivity failures or conflicts. See the [Lumichera Plugin Integration Guide][host-expand] for the encryption envelope, fields, and credentials for both requests.

   Before exiting, call `POST /appstore/expand/register/delete` to deregister. This request may omit `protocol_version`. The reference project used `DELETE /appstore/expand/register` in v1.0.0 and switched to the `POST` route in the v1.0.1 release. Test the deregistration route on each Lumichera host version you claim to support and confirm that the host removes the registration.
3. For IDs registered in the official Registry, first install the corresponding registration ZIP in Lumichera to record the plugin ID and version from the package. This ZIP does not deploy or start the `external` service; the deployer then starts and reverse-registers that service. The host records the package identity and version, and the deployer is responsible for ensuring the running service matches the registered package. Handle revocations or identity rejections through the remediation process.
4. Including basic deployment documentation in the registration package is recommended. Large models, databases, and service data are managed by the deployer. `runtime` may be omitted for `external` plugins; if runtime info is kept, declaring `runtime.env_type` is prohibited. `external` plugins must also not declare `storage_type`, `storage_protocol_version`, `transport`, or `config_schema`. After the registration package is installed in Lumichera, the plugin deployer handles deploying and starting the service.

### 4.2 `managed` Processes (`Storage` only)

`managed` mode is allowed only for type `Storage`. The following version metadata must appear in both `manifest.json` and the Registry registration version entry; the object-form `transport` is identical across `manifest.json`, registration YAML, and `catalog.json`:

- **Storage metadata**:
  - `storage_type`: trimmed and lowercased, must match `^[a-z][a-z0-9_-]{0,63}$` and must not be `local`; exactly one value per Storage version. The legacy `storage_drivers` array is no longer accepted.
  - `storage_protocol_version`: string `"1"` (whitespace-trimmed comparison only).
  - `transport`: object `{"protocol": "grpc", "version": "1", "security": "mtls"}` (abbreviated `grpc/1/mtls`); all three fields must be strings normalized to `grpc`/`1`/`mtls`, with no string shorthand or extra fields. Allowed only for `Storage` (managed).
- **Runtime `runtime`**:
  - `runtime.env_type` is required: `binary`, `venv`, or `system`. For `binary` and `venv`, `runtime.command` must be an in-package relative path whose file exists in the ZIP; for `system`, `runtime.command` is a bare command name containing no `/\` or `:`.
  - `runtime.args` must be a string array containing the exact argument `--bootstrap-stdin` and at least one argument containing `${PORT}`. Legacy REST arguments are forbidden: `--token`, `-token`, `--token=`, `-token=`, any `${TOKEN}`, `--service-url`, `--service-url=`, any `${SERVICE_URL}`, `--register`, `--register=`.
  - `runtime.check_args` is optional; if provided it must be a string array with no `${PORT}` / `${TOKEN}` / `${SERVICE_URL}` or legacy REST arguments (recommended: `["--check"]`). Self-checks run during install staging and before every start with a default timeout of 5 seconds.
  - `runtime.auto_start` may be omitted (default true); explicitly setting `false` is rejected for `Storage`.
  - If provided, `runtime.required_files` must be in-package relative paths that exist in the ZIP; relative paths such as `runtime.workdir` must not be absolute or contain `..`.
- **Health `health`**: for `Storage`, `health.path` must be empty (missing, empty string, whitespace, or `{}` all count as empty). `health.interval_sec` <= 3600, `health.timeout_sec` <= 300, `health.ready_timeout_sec` <= 3600, and any provided value must be an integer. `Storage` has no HTTP interface; `/model/status`, `/model/load`, and `/shutdown` do not apply. Health is checked over gRPC `Health.Check`.
- **Compatibility**: `compatibility.min_service_version` must be >= `1.5.0`. Every Registry artifact's `min_service_version` must be non-empty, >= `1.5.0`, and semantically equal to `manifest.compatibility.min_service_version` (ignoring optional `v` prefix and `+build` difference); `max_service_version` must not exceed the package compatibility range.
- **Configuration Schema `config_schema`** (optional, strongly recommended): an in-package relative path such as `config.schema.json`, present in the ZIP and not a symlink; raw bytes <= 32 KiB, UTF-8 without BOM, LF-only (no `\r`), strict JSON (no trailing content, duplicate keys, `NaN`/`Infinity`, or unknown top-level fields). Top-level `schema_version` must be integer `1`; normalized `driver_type` must equal `storage_type`; `fields` (if present) must be an array of objects with <= 64 entries; `groups` (if present) must be an array of objects with <= 16 entries. Field-level semantics and matching the binary's embedded bytes SHA-256 are enforced by the host during install/handshake; static scripts check the structure above.
- **Data directory**: managed processes obtain their persistent data directory from `LUMICHERA_PLUGIN_DATA_DIR` at runtime. The package directory is for binaries and read-only assets and may be replaced or removed during updates, rollbacks, or uninstalls. Business data schema upgrades should support backup or rollback verification. Legacy plugins writing into the package directory must migrate their data out before switching.

The minimal `windows/amd64` Storage managed manifest example is below. The ZIP must contain `bin/worker.exe`; the program must accept `--bootstrap-stdin` and `${PORT}` and answer gRPC `Health.Check`.

```json
{
  "schema_version": 1,
  "id": "example-s3-storage",
  "kind": "expand",
  "type": "Storage",
  "name": "Example S3 Storage",
  "version": "1.0.0",
  "protocol_version": "1",
  "mode": "managed",
  "storage_type": "s3",
  "storage_protocol_version": "1",
  "transport": {
    "protocol": "grpc",
    "version": "1",
    "security": "mtls"
  },
  "compatibility": {
    "os": ["windows"],
    "arch": ["amd64"],
    "min_service_version": "1.5.0"
  },
  "runtime": {
    "env_type": "binary",
    "command": "bin/worker.exe",
    "args": ["--bootstrap-stdin", "--port", "${PORT}"],
    "check_args": ["--check"],
    "auto_start": true,
    "required_files": ["bin/worker.exe"]
  },
  "health": { "path": "" },
  "config_schema": "config.schema.json"
}
```

> Historical note: the approved `example-plugin` 1.0.0 uses `FaceDetect` + `managed`, which the latest host no longer supports. That version is retained by exact-fingerprint exemption in the Registry and is not retroactively rejected; changing any fingerprint field invalidates the exemption. New versions must migrate to a legal pairing (`Storage` + `managed`, or an external type + `external`).

## 5. Packaging and Releases

### 5.1 ZIP Artifacts Published to the Registry

Plugin ZIPs published to the official Registry must place `manifest.json` directly at the ZIP root (although local `inspect` and `verify-release` tolerate a single wrapper directory with no stray files, the official Registry discovery script requires `manifest.json` at the ZIP root). `managed` ZIPs contain programs and declared assets managed by Lumichera. `external` ZIPs are registration packages for recording plugin identity and version; they contain at least the manifest and may include an icon and deployment instructions, but do not deploy or start the service.

```text
example-face-worker-1.0.0-windows-amd64.zip
├── manifest.json
├── bin/
│   └── worker.exe
├── README.md
└── LICENSE
```

- Both compressed size and actual extracted size must each be at most **512 MiB**, with at most **10,000** ZIP entries. Symlinks, absolute paths, drive-letter paths, duplicate entries, and `..` path traversal are forbidden. `manifest.json` must be directly at the ZIP root, UTF-8 encoded, and at most 256 KiB. Icons, bundled models, configuration schemas, and `runtime.required_files` must use safe relative paths within the package. Managed executables for Unix targets must preserve execute permission bits.
- Icons must be PNG files <= 1 MiB with width and height in 1..1024 and a valid IHDR chunk. When multiple ZIPs in the same Release include icons, their content SHA-256 must match; invalid or missing icons fall back to a placeholder in the official catalog. Candidate package verification (`verify_package.py` / `discover.py`) rejects invalid new package icons, while `build_catalog.py` keeps the tolerant behavior of warning and falling back to a placeholder.
- `config_schema` (optional for `Storage`, strongly recommended) points to an in-package `config.schema.json`: raw bytes <= 32 KiB, UTF-8 without BOM, LF-only (no `\r`), strict JSON (no trailing content, duplicate keys, `NaN`/`Infinity`, or unknown top-level fields), `schema_version == 1`, normalized `driver_type` equal to `storage_type`, `fields` (array of objects) <= 64 entries, `groups` (array of objects) <= 16 entries. Field-level semantics and binary-embedded-SHA-256 matching are enforced by the host.
- `bundled` models must declare an in-package path. Required models must be included in the package with their real SHA-256. Including actual byte size for bundled models is recommended; verification tools validate declared digests and sizes greater than zero. Large models may be declared with `source: external`, with acquisition, verification, and loading steps documented in deployment docs. Managed packages must not declare models with `source: download` and `required: true`. Omitting `required` defaults to `true`.
- Publish plugin ZIPs as GitHub Release assets. GitHub's auto-generated source archives are not plugin artifacts. Asset filenames should be stable; `<id>-<version>-<os>-<arch>.zip` is recommended.

### 5.2 `release-assets.json` V1

The manifest is UTF-8 encoded and uploaded alongside the ZIPs in the same Release. `schema_version` is fixed at integer `1`. `artifacts` is a non-empty array where each entry must specify `file`, `os`, and `arch` strings. `min_service_version` and `max_service_version` are optional server host version bounds; when provided, they **must be strings (never `null`)**, and non-empty values must be SemVer without a `v` prefix or `+build` metadata. Ranges are inclusive, and the lower bound must not exceed the upper bound. Omitting a bound or setting it to an empty string `""` means unbounded on that side (by contrast, `catalog.json` must explicitly include both keys and outputs `null` for unbounded limits online).

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "file": "example-face-worker-1.0.0-windows-amd64.zip",
      "os": "windows",
      "arch": "amd64",
      "min_service_version": "",
      "max_service_version": ""
    }
  ]
}
```

`release-assets.json` is the review input submitted by the plugin repository, not the final Registry target. During signed publishing, the Registry workflow must also populate top-level `format`, `schema_version`, and `revision`; plugin-level `plugin_id` / `repo` / `type` / `name` (plus an `icon` object containing `path` and `sha256` when a compliant icon exists); and version-level `mode`, commit, and Release identity. Each artifact must explicitly emit `min_service_version` and `max_service_version` (using `null` for unbounded limits in the live catalog), with the download URL field emitted as `download_url`. The revocation list separately outputs `rules` and `releases`. See the [Signed Target Contract](./lumichera-github-plugin-registry-operations-plan.en.md#21-signed-target-contract) for the final format and complete examples.

For versions with `type == "Storage"`, the `catalog.json` version entry must include version-level `storage_type` (single value), `storage_protocol_version`, and object-form `transport` (`{"protocol":"grpc","version":"1","security":"mtls"}`). `transport` is allowed only for managed `Storage`; the legacy `storage_drivers` array is rejected. The Registry registration YAML version entry must also declare these three fields; non-`Storage` versions must not. Artifact entries must declare `file` (pure `.zip` filename), `download_url` (strictly `https://github.com/<repo>/releases/download/v<version>/<file>` with no query string), `size` (>0 and <=512 MiB), `sha256` (64 lowercase hex digits), `os`/`arch` (lowercase tokens 1–32 chars), and `min/max_service_version` (`null` means unbounded). For Storage, every artifact `min_service_version` must be non-empty, >= `1.5.0`, and semantically equal to `manifest.compatibility.min_service_version`.

> **History and compatibility notes**: approved historical versions are not retroactively changed. `example-plugin` 1.0.0 (`FaceDetect` + `managed`) is retained by exact-fingerprint exemption in `scripts/registry_rules.py`; `lumichera_plugin_imgtext_to_vector` 1.0.0 is an approved external version whose candidate artifact/compatibility range records remain unchanged and require a new version for changes. V1 `release-assets.json` prefers the new `min/max_service_version` fields when present and falls back to legacy `min/max_nas_version`; `fetch_candidate_assets.py` currently translates only the legacy top-level array to the V1 object and does not rewrite V1 objects.

- Platform identifiers must be 1–32 characters matching `[a-z0-9_-]`, e.g., `windows` and `amd64`. `managed` packages must specify a concrete `os`. `external` registration packages may use `any/any` once compatibility is verified. When `os=any`, `arch` must also be `any`.
- Within the same version, artifacts with the same normalized `(os, arch)` must not have overlapping version ranges (touching endpoints count as overlapping). Different specificity tiers may coexist. The host filters by platform and version range first, then selects in order of exact `os/arch`, `os/any`, and `any/any`. If multiple candidates exist in the highest matching tier, the host rejects selection.
- `file` must be unique, end with `.zip` (case-insensitive), and exactly match the uploaded asset filename. Filenames must not contain leading/trailing whitespace, directory separators, colons, null bytes, or `..`. Current verification tools warn on ZIPs absent from the manifest; only ZIPs listed in the manifest are verified. Parsers ignore unknown fields; use the field names listed in this section when publishing.
- Registry workflows retrieve the release commit, Release ID, and Asset ID from GitHub, and verification tools compute byte size and SHA-256 from the actual asset. Developers publish the Release and artifact manifest; the official Registry approves, signs, and distributes the catalog. Approved artifacts for a version remain immutable; fixes must be delivered as a new version.

## 6. Local Package Verification and Release Acceptance

Run the following commands from the project root. The examples assume both the asset manifest and ZIP are in `dist`.

```powershell
python -m app.cli inspect .\dist\example-face-worker-1.0.0-windows-amd64.zip --os windows
python -m app.cli verify-release --plugin-id example-face-worker --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
```

`inspect` checks a single ZIP and its Manifest. `verify-release` additionally verifies the tag, release version, prerelease flag, asset manifest, and cross-asset consistency. Both commands require `"protocol_version": "1"` to be explicitly declared in the package. Older artifacts missing this declaration must update their Manifest and be published as a new version. Use `--prerelease` for prerelease versions. Both commands perform static checks only; `runtime.check_args` and runtime endpoint behavior must be verified on the target host. Formal verification uses GitHub asset identities retrieved by Registry workflows: when the GitHub API listing succeeds, the script verifies the registered Asset ID and download URL and passes `--require-asset-identities` to `verify-release`; however, if `gh` is unavailable, the API query fails, or the response cannot be parsed, the current candidate script only emits a warning and falls back to checking local files, so the workflow does not block automatically. **Approval rule**: approve and merge only when the logs explicitly show asset identity verification executed and passed (registered Asset ID and download URL match the real Release assets). A fallback/not-executed warning means identity verification is incomplete and **must not be approved**. If query failures must automatically block publication, update the Registry workflow separately.

> **Registry validation version differences (as of 2026-12-18)**: this specification requires `"protocol_version": "1"` in every ZIP and enforces `Storage` manifest/version metadata plus V1 `release-assets.json` fields.
>
> - This repository's `scripts/registry_rules.py` together with `check_registration.py`, `verify_package.py`, `verify_release.py`, and `discover.py` already enforce `protocol_version`, `kind == "expand"`, type/mode pairing, Storage metadata, runtime/health/config_schema, and V1 range fields (new `min/max_service_version` when present, falling back to legacy `min/max_nas_version`).
> - The official review workflow `validate.yml` still checks out the legacy control repository commit `f184c71`, which permits missing `protocol_version` and reads only legacy range field names `min/max_nas_version`. For V1 manifests containing only the new fields, the legacy control side treats ranges as unbounded. `panel-ci.yml` / `sign-publish.yml` / `renew.yml` pin `6e284a97`, whose `PUBLISHABLE_EXPAND_TYPES` does not include `Storage` and rejects `Storage` catalogs and panel builds.
> - **Blocker and release gate**: the following control-repository pin upgrades may run in parallel, but all must complete and pass regression checks before the first `Storage` plugin ships: `panel-ci.yml`/`sign-publish.yml`/`renew.yml` from `6e284a97` to a commit whose `PUBLISHABLE_EXPAND_TYPES` includes `Storage` and supports the new fields; `validate.yml` from `f184c71` to a commit supporting `protocol_version`, `Storage`, and V1 fields. Only after all relevant pins are upgraded and regression checks pass may the first `Storage` plugin be published; afterwards remove the legacy field translation shim in `fetch_candidate_assets.py` and update the docs. Repository-side scripts already enforce the new rules first.

> **Historical note**: earlier discrepancy reports about `validate.yml` reading legacy `min_nas_version`/`max_nas_version` are superseded by the 2026-12-18 status above. Repository-side scripts now read new fields first and fall back to legacy fields; the remaining blocker is upgrading the control-repository pins.

- [ ] Local static verification passes, confirming `manifest.json` is at the ZIP root and explicitly declares `"protocol_version": "1"`. Test missing, malformed, and invalid tokens, and verify health endpoint responses for initializing, ready, and failed states.
- [ ] For `external`, verify initial registration and re-registration after a disconnect. Confirm that the deregistration request sent before exit removes the registration on the target host and that the running service version matches the registration ZIP; also verify `/model/status`, HTTP `503` for an unloaded model, and 512-dimensional normalized vectors. For `Storage` (managed only), verify `--bootstrap-stdin`/`${PORT}`, `runtime.check_args`, `config_schema` validation, clean startup and shutdown, and gRPC `Health.Check` with positive and negative mTLS checks: a valid client certificate connects and passes `Health.Check`; a missing, invalid, or untrusted certificate must be rejected for the connection and health check. Record the target host version and platform used for acceptance.
- [ ] Exercise business endpoints on all declared supported Lumichera versions and platforms. Verify data remains readable after upgrading from the previous version and after explicit rollback.
- [ ] After publishing a Release, inspect the official Registry candidate check logs to confirm GitHub asset identity verification (Asset ID and download URL) actually ran and passed, and confirm local artifact byte size and SHA-256 match the registration. Do not approve or merge if logs show identity-verification fallback/not-executed warnings.
- [ ] For initial publication, submit a PR registering the plugin ID and repository. Once approved and published to the official catalog, verify browsing, downloading, installing, and running in Lumichera.

Plugin developers are responsible for plugin code, release ZIP artifacts, and test results. Catalog maintainers are responsible for approval, signing, and revocation. Lumichera is responsible for verifying the catalog and enforcing installation policies.

## Related Documentation

- [Plugins Control CLI Usage and CI Verification](../README.md#命令行使用)
- [GitHub Plugin Publishing and Registry Operations Plan](./lumichera-github-plugin-registry-operations-plan.en.md)
- [Lumichera Extension Manifest Specification][host-manifest]
- [Lumichera Plugin Integration Guide][host-expand]
- [Lumichera Registry Integration Guide](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-integration.md)

[host-manifest]: https://github.com/Lumichera/lumichera_service/blob/main/docs/expand-manifest-spec.md
[host-expand]: https://github.com/Lumichera/lumichera_service/blob/main/docs/lumichera-plugin-integration-guide.md
