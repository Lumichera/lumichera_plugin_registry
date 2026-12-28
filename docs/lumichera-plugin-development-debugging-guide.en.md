# Lumichera Plugin Development and Debugging Guide

**Language**: [中文](./lumichera-plugin-development-debugging-guide.md) | English

This guide covers all plugin forms currently supported by Lumichera, taking you from selection, development, local integration, and debugging all the way to troubleshooting and release. The host currently supports three public plugin categories:

- **Storage plugins (`Storage` · `managed`)**: Local child processes automatically started, monitored, and stopped by the host, communicating over encrypted gRPC (HTTP/2 + mTLS) to connect remote storage backends.
- **Media processing plugins (`MediaProcessing` · `managed`)**: Share the same managed child process, stdin bootstrap frame, and gRPC/mTLS transport as storage plugins, providing video probing (Probe), preview frame extraction, and HLS segment transcoding. The reference implementation is the standalone repository [`lumichera_media_ffmpeg`](https://github.com/Lumichera/lumichera_media_ffmpeg).
- **AI / Geo plugins (`FaceDetect` / `ImageTextToVector` / `GeoDetect` · `external`)**: HTTP services started and operated independently by you, authenticated with Bearer Tokens, reporting status via `/model/status` and "checking in" (reverse-registering) with the host.

### Quick Navigation by Role

- **Only want to develop a storage plugin (any language; code examples below use Go)**: Read [Chapters 1–3](#sec-1); consult [Appendix A](#sec-appendix-a) when you need the full protocol contract, cross-language implementation requirements, config schema, or OAuth writeback details.
- **Developing or debugging the FFmpeg media processing plugin (`lumichera_media_ffmpeg`)**: Read [Chapters 1–3](#sec-1) for the common managed plugin rules, then see [Appendix B](#sec-appendix-b) for manifest, build, local integration, and troubleshooting steps.
- **Developing or integrating an external AI / Geo HTTP service**: Read [Chapters 1, 2, 4, 5, and 7](#sec-1); same-host GPU AI plugins should also read [Appendix C](#sec-appendix-c).
- **Preparing to package and publish a plugin to the official catalog**: Read [Chapter 2](#sec-2), [Chapter 6](#sec-6), and [Chapter 8 (Release Acceptance)](#sec-8-sub5); for ops approval, revocation, and signed publishing, see the [Official Catalog Daily Operations Manual](./operations.en.md).

### Plain-Language Glossary

| Term | Plain-Language Meaning |
| --- | --- |
| **Host** | The main Lumichera program (`lumichera_service`), responsible for managing plugins and invoking plugin capabilities |
| **Plugin Manifest (`manifest.json`)** | The "ID card" placed at the root of the plugin package, telling the host who you are, which OS/arch you support, and how to start |
| **Catalog** | The "registered plugin roster" maintained by the host in `<app_dir>/app.toml`, read and written automatically by the host—do not edit manually |
| **Reverse Registration** | After an external plugin starts on its own, it proactively sends an encrypted HTTP request to the host to "check in" with its access URL and key |
| **Bootstrap Frame** | After launching a managed plugin (storage / media processing), the host quietly sends encrypted config (temporary certificates and session token) over standard input (`stdin`) so secrets are not exposed on the command line |
| **Reverse Callback** | The managed plugin proactively dials back to the host's mTLS gRPC channel; media plugins use it to read video bytes by handle (`MediaSource.ReadAt`) and request GPU leases (`HostGPU`), and never access host disk paths directly |
| **Circuit Breaker (`circuit_open`)** | When a managed plugin crashes 5 times within 5 minutes, the host pauses auto-restart to protect the system; an administrator manually restarts it after fixing the issue |

> **Documentation Maintenance Convention**: The main text keeps the shortest integration path and copy-pasteable debugging examples; Appendix A centralizes the protocol contract, config schema, parameters, exit codes, error semantics, and upgrade constraints for managed storage plugins; Appendix B covers the manifest, protocol, build, and debugging essentials for managed media processing plugins (with `lumichera_media_ffmpeg` as the reference implementation). When the main text references storage / media plugin details, Appendix A / Appendix B is authoritative respectively; when documentation conflicts with source code, the current source code is authoritative.

---

## Table of Contents

- [1. Plugin Forms Overview](#sec-1)
  - [1.1 Plugin Matrix](#sec-1-1)
  - [1.2 Selection Flow](#sec-1-2)
  - [1.3 Reference Entry Index](#sec-1-3)
- [2. Common Model and Directory Conventions](#sec-2)
  - [2.1 Core Identifiers](#sec-2-1)
  - [2.2 `app_dir` and Directory Layout](#sec-2-2)
  - [2.3 Common Manifest (`manifest.json`) Constraints](#sec-2-3)
  - [2.4 Local Scan and Import](#sec-2-4)
- [3. Managed Plugins (Storage / MediaProcessing · gRPC/1/mTLS)](#sec-3)
  - [3.1 Scope](#sec-3-1)
  - [3.2 Key Manifest Rules](#sec-3-2)
  - [3.3 Process Entrypoint and Driver Implementation](#sec-3-3)
  - [3.4 Startup Handshake and Communication Flow](#sec-3-4)
  - [3.5 Local Development and Integration](#sec-3-5)
  - [3.6 Iteration, Packaging, and Data Directory](#sec-3-6)
- [4. External Plugins (HTTP · Bearer · `/model/status`)](#sec-4)
  - [4.1 Applicable Types and Examples](#sec-4-1)
  - [4.2 External Manifest Example](#sec-4-2)
  - [4.3 Process Startup and Argument Conventions](#sec-4-3)
  - [4.4 `/model/status` Protocol](#sec-4-4)
  - [4.5 Reverse Registration and Unregistration](#sec-4-5)
  - [4.6 Business API Contracts](#sec-4-6)
  - [4.7 External Plugin Debugging Steps](#sec-4-7)
- [5. Plugin Management and Runtime Debugging](#sec-5)
  - [5.1 Management API Overview](#sec-5-1)
  - [5.2 Runtime States and Fields](#sec-5-2)
  - [5.3 Logs and Data Directory](#sec-5-3)
- [6. Registry Publishing and Installation](#sec-6)
  - [6.1 Packaging and Versioning](#sec-6-1)
  - [6.2 Release Asset Manifest (`release-assets.json` V1)](#sec-6-2)
  - [6.3 Local Checks and Release](#sec-6-3)
  - [6.4 Initial Registration and Approval](#sec-6-4)
  - [6.5 Installation and Runtime Acceptance](#sec-6-5)
- [7. Common Troubleshooting](#sec-7)
- [8. Development Acceptance Checklist](#sec-8)
  - [General](#sec-8-sub1)
  - [Managed Storage](#sec-8-sub2)
  - [Managed MediaProcessing](#sec-8-sub6)
  - [External Plugins](#sec-8-sub3)
  - [Security](#sec-8-sub4)
  - [Release Acceptance](#sec-8-sub5)
- [9. References](#sec-9)
- [Appendix A: Storage Plugin Development and Integration Specification (Managed gRPC · `storage_protocol_version: "1"`)](#sec-appendix-a)
  - [0. Scope and Immutable Boundaries](#sec-app-a-0)
  - [1. Quick Start (Go, Minimal Runnable Plugin)](#sec-app-a-1)
  - [2. Manifest Contract](#sec-app-a-2)
  - [3. Process and Runtime Contract](#sec-app-a-3)
  - [4. Protocol Overview](#sec-app-a-4)
  - [5. Handshake and Instance Initialization](#sec-app-a-5)
  - [6. Data-Plane Semantics](#sec-app-a-6)
  - [7. Streaming Frame Protocol and Protobuf Contract](#sec-app-a-7)
  - [8. Optional Capabilities and Multipart/Fragment Strategy](#sec-app-a-8)
  - [9. Error Model](#sec-app-a-9)
  - [10. OAuth Loopback Writeback and Active Push](#sec-app-a-10)
  - [11. Concurrency, Streaming, and Resource Constraints](#sec-app-a-11)
  - [12. Packaging, Registration, and Integration](#sec-app-a-12)
  - [13. Acceptance Test Checklist](#sec-app-a-13)
  - [14. Common Troubleshooting](#sec-app-a-14)
  - [15. Prohibited Items Quick Reference](#sec-app-a-15)
  - [Table A-1: Existing Managed Storage Plugins and Entrypoints](#sec-app-a-appendix-a)
  - [Table A-2: Cross-Language Implementation Policy and Checklist](#sec-app-a-appendix-b)
- [Appendix B: Media Processing Plugin Development and Debugging (`lumichera_media_ffmpeg` · `media_protocol_version: "1"`)](#sec-appendix-b)
  - [B.1 Project Overview and Capabilities](#sec-app-b-1)
  - [B.2 Plugin Manifest](#sec-app-b-2)
  - [B.3 Process Entrypoint and gRPC Services](#sec-app-b-3)
  - [B.4 Handshake, Session Configuration, and Reverse Callback](#sec-app-b-4)
  - [B.5 Build Environment and Self-Check](#sec-app-b-5)
  - [B.6 Unit and Integration Tests](#sec-app-b-6)
  - [B.7 Local Package Layout and Host Integration](#sec-app-b-7)
  - [B.8 GPU Scheduling and Concurrency Configuration](#sec-app-b-8)
  - [B.9 Publishing Status](#sec-app-b-9)
  - [B.10 Common Troubleshooting](#sec-app-b-10)
- [Appendix C: External AI Plugin GPU Scheduling and Acceptance](#sec-appendix-c)
  - [C.1 Integration Boundary and Startup Arguments](#sec-app-c-1)
  - [C.2 Lease Lifecycle and Device Binding](#sec-app-c-2)
  - [C.3 Rollout, Acceptance, and Troubleshooting](#sec-app-c-3)

<a id="sec-1"></a>
## 1. Plugin Forms Overview

<a id="sec-1-1"></a>
### 1.1 Plugin Matrix

| Form | `type` | `mode` | Host Discovery | Runtime & Communication | Current Repo Examples |
| --- | --- | --- | --- | --- | --- |
| Managed Storage Plugin | `Storage` | `managed` | Local package dir scan or Registry install | Host launches executable child process; stdin bootstrap frame delivers mTLS credentials; local gRPC/HTTP2 + mTLS | [Standalone storage plugins](#sec-app-a-appendix-a) |
| Managed Media Processing Plugin | `MediaProcessing` | `managed` | Local package dir scan or Registry install (publishing status in [Appendix B.9](#sec-app-b-9)) | Same as managed storage plugins; additionally requires a reverse mTLS callback (`MediaSource` reads source, `HostGPU` leases) | [`lumichera_media_ffmpeg`](#sec-appendix-b) |
| External Face Plugin | `FaceDetect` | `external` | Reverse registration, or import `external` package then register endpoint | Standalone HTTP service; Bearer Token; `/model/status` + `/detect_faces` | [face manifest](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/face/manifest.json), [face/ai.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/face/ai.py) |
| External Image-Text Vector Plugin | `ImageTextToVector` | `external` | Same as external face plugin | Standalone HTTP service; Bearer Token; `/model/status` + `/text_to_vector` + `/image_to_vector` | [imgtext manifest](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/manifest.json), [imgtext/ai.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py) |
| External Geo Plugin | `GeoDetect` | `external` | Same as external plugins | Standalone HTTP service; health probed via `/model/status` | No standalone example implementation in current repo |
| Built-in Storage Driver | — | — | Static host code | In-process call, not a plugin | [local.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/local.go), etc. |

Notes:

- `Storage` plugins must be installed from a local package directory or Registry and launched as managed processes by the host; they cannot reverse-register over HTTP.
- Currently only `Storage` and `MediaProcessing` support the `managed` native gRPC child-process mode; both must be `managed` (`MediaProcessing` declaring `external` returns `ErrMediaModeUnsupported`).
- When installing from Registry, the host store compatibility check admits `managed` `Storage` and `MediaProcessing`; other types declaring `managed` are rejected (`ErrManagedNonStorage`).
- Built-in storage drivers such as `local` live directly in host code, are not plugins, and cannot be bound to a `PluginID`.

<a id="sec-1-2"></a>
### 1.2 Selection Flow

```mermaid
flowchart TD
    A[Developing a plugin] --> B{Connecting a remote storage backend?}
    B -- Yes --> C[Storage + managed + grpc/1/mtls]
    C --> D[Local expand package debugging<br/>or publish to Registry]
    B -- No --> M{Providing video probe,<br/>frame extraction, or transcoding to the host?}
    M -- Yes --> N[MediaProcessing + managed + grpc/1/mtls<br/>reference: lumichera_media_ffmpeg]
    N --> O[Local expand package debugging<br/>see Appendix B]
    M -- No --> E{Service type}
    E --> F[FaceDetect / ImageTextToVector / GeoDetect]
    F --> G[external HTTP service<br/>reverse registration or external manifest package]
    G --> H[Health check /model/status<br/>business APIs per type]
```

<a id="sec-1-3"></a>
### 1.3 Reference Entry Index

| Purpose | Reference File |
| --- | --- |
| Managed storage process entrypoint | [plugin_runner.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_runner.go) |
| gRPC server / client | [plugin_grpc_server.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go), [plugin_grpc_client.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go) |
| Driver interface | [storage.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/storage.go) |
| Transport layer (bootstrap frames, mTLS, cert rotation) | [src/core/plugintransport](https://github.com/Maizer/lumichera_service/tree/main/src/core/plugintransport) |
| Managed session / Supervisor | [managed_session.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/managed_session.go), [supervisor_transport.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/supervisor_transport.go) |
| Storage config schema parsing & built-in sources | [src/core/storageschema](https://github.com/Maizer/lumichera_service/tree/main/src/core/storageschema), [schema_provider.go](https://github.com/Maizer/lumichera_service/blob/main/src/service/storage/schema_provider.go) |
| External reverse-registration client | [service_register.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/service_register.py) |
| External status field builder | [ai_runtime.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/ai_runtime.py) |
| Probe status parser | [probe.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/probe.go) |
| Plugin management service & APIs | [service/app/expand](https://github.com/Maizer/lumichera_service/tree/main/src/service/app/expand), [api/appstore/expand](https://github.com/Maizer/lumichera_service/tree/main/src/api/appstore/expand) |
| Managed media plugin orchestration (handshake, session config, source read proxy, GPU identity binding) | [plugin_manager.go](https://github.com/Maizer/lumichera_service/blob/main/src/service/media/plugin_manager.go) |
| Host media capability registry and client adapters | [src/core/media](https://github.com/Maizer/lumichera_service/tree/main/src/core/media) ([plugin_client.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/media/plugin_client.go), [registry.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/media/registry.go)) |
| Media / GPU protocol definitions | [media.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/media/v1/media.proto), [gpu.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/gpu/v1/gpu.proto) |
| FFmpeg media plugin reference implementation | [`lumichera_media_ffmpeg`](https://github.com/Lumichera/lumichera_media_ffmpeg) (`internal/media/runner.go`, `internal/media/server.go`, `internal/media/limiter.go`) |

---

<a id="sec-2"></a>
## 2. Common Model and Directory Conventions

<a id="sec-2-1"></a>
### 2.1 Core Identifiers

| Concept | Description |
| --- | --- |
| Plugin ID | `id` in the manifest, globally unique; install/start/stop operations for the same plugin ID are serialized. Only `[A-Za-z0-9_.-]` allowed, length ≤ 128, cannot be `.` or `..`, and cannot contain `..` path segments |
| Plugin Type | `type` in the manifest: `Storage` / `MediaProcessing` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| Run Mode | `mode` in the manifest: `managed` (host-managed child process) / `external` (standalone HTTP service) |
| Driver Type | `storage_type`, used only by `Storage` plugins; v1 must declare exactly one valid type (cannot use built-in `local`) |
| Instance Name | Name given to a concrete storage instance in the storage config API, e.g. `acme_demo` |
| `source` | `manual` (direct reverse registration), `local` (local directory scan import), `store` (installed from Registry store) |

<a id="sec-2-2"></a>
### 2.2 `app_dir` and Directory Layout

`[plugin] app_dir` in the host config specifies the plugin root directory; when omitted, it defaults to `./app` under the host working directory. The current repo's `src/app.toml` configures:

```toml
[plugin]
app_dir = './app'
```

The plugin root directory contains:

```text
<app_dir>/
  app.toml                         # Catalog maintained automatically by the host—do not edit manually
  expand/
    <manifest.id>/                 # Plugin package dir; folder name must exactly match id in manifest.json
      manifest.json                # Plugin manifest
      config.schema.json           # Required config schema for Storage plugins (UTF-8 LF)
      ...executables or static assets...
    icon/                          # Plugin icons stored centrally by the host
  data/
    <manifest.id>/                 # Persistent data dir for managed plugins (preserved across upgrade/uninstall)
```

Common rules:

- The plugin package root must contain a `manifest.json`.
- The folder name must match `id` in the manifest exactly; symlinks, reparse points, and temporary `.install-*` / `.old-*` directories are never imported.
- Relative paths in the manifest (`icon`, `config_schema`, `runtime.workdir`, `runtime.required_files`, `models[].path`) must stay inside the package directory; `../` traversal is forbidden.
- **Do not write business data into the package directory**: upgrades, rollbacks, and uninstalls replace or delete the package directory wholesale. Managed plugins must store persistent data under `LUMICHERA_PLUGIN_DATA_DIR` (`<app_dir>/data/<id>`).

<a id="sec-2-3"></a>
### 2.3 Common Manifest (`manifest.json`) Constraints

| Field | Description |
| --- | --- |
| `schema_version` | Fixed integer `1` |
| `id` | Unique plugin ID; must match the enclosing folder name exactly |
| `kind` | Fixed `"expand"` |
| `type` | `Storage` / `MediaProcessing` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| `name` | Display name; non-empty, UTF-8 length ≤ 32 bytes |
| `version` | Version string (required); for Registry publishing, use SemVer without a `v` prefix or `+build` metadata (e.g., `1.2.0`, `1.3.0-beta.1`), matching the catalog record |
| `mode` | `managed` or `external` |
| `protocol_version` | **Required string**, currently only `"1"` is supported; missing, `null`, empty, whitespace-only, or non-string values are rejected as invalid manifests, and other versions are rejected as incompatible |
| `media_protocol_version` | Required only for `MediaProcessing`, currently only `"1"` is supported (missing returns `ErrMediaProtocolVersionRequired`, other values are rejected as incompatible with `ErrUnsupportedMediaProtocolVersion`); must not be declared by other types |
| `icon` | Optional, relative path inside package. The official catalog accepts only PNG icons (≤ 1 MiB, dimensions 1..1024 px, valid IHDR); every ZIP with an icon in the same Release must have the same SHA-256 |
| `health` | Health check configuration: `path`, `interval_sec`, `timeout_sec`, `ready_timeout_sec` |
| `compatibility` | Compatibility range: `os`, `arch`, `min_service_version`, `max_service_version` (closed interval; optional `v` prefix and `+build` allowed in manifest, forbidden in Registry `release-assets.json`) |
| `models` | Optional model asset declarations (`bundled` / `external` / `download`). `bundled` must be packed in the ZIP with a real SHA-256; `external` is fetched and verified by the deployer; `managed` forbids `source: "download"` with `required: true` (omitting `required` defaults to `true`) |

`manifest.json` must be UTF-8 encoded and ≤ 256 KiB; the legacy `storage_drivers` array field is no longer accepted.

`health` defaults and upper bounds:

- `interval_sec` (probe interval): default `15`s, max `3600`s
- `timeout_sec` (single probe timeout): default `5`s, max `300`s
- `ready_timeout_sec` (startup readiness timeout): default `120`s, max `3600`s

Except for managed gRPC plugins (`Storage` / `MediaProcessing`), if `health.path` is omitted from the manifest, the host automatically fills in `/model/status`.

<a id="sec-2-4"></a>
### 2.4 Local Scan and Import

Every time the host starts, it automatically scans `<app_dir>/expand/*/manifest.json`:

1. Skips invalid folder names, symlinks/reparse points, and reserved directories such as `icon`, `.install-*`, and `.old-*`.
2. Reads and validates `manifest.json`, requiring the folder name to match `id` exactly.
3. Checks OS, architecture, and host version compatibility: newly discovered incompatible packages are skipped with a startup warning; previously registered entries are preserved.
4. Writes validated entries into `<app_dir>/app.toml`, marking newly imported plugins with `source = "local"`.
5. If an entry with the same ID already exists in the catalog, its existing `activated` and `source` are preserved; because managed plugins receive a random local port on every launch, the catalog stores only placeholder address/key values and never persists real ports or secrets.

Notes:

- Local scanning runs **only at host startup**; restart the host after adding or modifying local plugin packages.
- Newly scanned plugins default to **disabled** (`activated = false`); enable them via `PATCH /appstore/expand/active`.
- Installed `Storage` / `MediaProcessing` plugins auto-start with the host only when enabled and `runtime.auto_start = true`.

---

<a id="sec-3"></a>
## 3. Managed Plugins (Storage / MediaProcessing · gRPC/1/mTLS)

<a id="sec-3-1"></a>
### 3.1 Scope

This chapter uses `type: "Storage"` + `mode: "managed"` as an example to describe the common rules for managed plugins; the `Storage` data-plane contract `storage_protocol_version` is currently fixed at `"1"`. `type: "MediaProcessing"` reuses this chapter's process model, bootstrap frame, mTLS, and management flow, but differs in manifest fields (`media_protocol_version`, no `storage_type` / `config_schema`), gRPC services, and publishing status—see [Appendix B](#sec-appendix-b) for the differences. Transport for both managed plugin types is fixed at:

```json
{
  "protocol": "grpc",
  "version": "1",
  "security": "mtls"
}
```

<a id="sec-3-2"></a>
### 3.2 Key Manifest Rules

The following uses the standalone plugin `acme_storage` as an example. Manifests for existing plugins reside in [their respective repositories](#sec-app-a-appendix-a).

```json
{
  "schema_version": 1,
  "id": "acme_storage",
  "kind": "expand",
  "type": "Storage",
  "name": "Acme Storage Driver",
  "version": "1.0.0",
  "author": "Lumichera",
  "homepage": "",
  "description": "Managed Acme storage driver plugin",
  "protocol_version": "1",
  "storage_protocol_version": "1",
  "storage_type": "acme",
  "config_schema": "config.schema.json",
  "mode": "managed",
  "compatibility": {
    "os": ["windows"],
    "arch": ["amd64"],
    "min_service_version": "1.5.0"
  },
  "health": {
    "interval_sec": 15,
    "timeout_sec": 5,
    "ready_timeout_sec": 30
  },
  "runtime": {
    "env_type": "binary",
    "command": "storage-plugin-acme.exe",
    "args": ["--port", "${PORT}", "--bootstrap-stdin"],
    "check_args": ["--check"],
    "required_files": ["storage-plugin-acme.exe", "config.schema.json"],
    "auto_start": true
  },
  "transport": {
    "protocol": "grpc",
    "version": "1",
    "security": "mtls"
  }
}
```

Key validations:

- `mode` must be `managed`; declaring `external` returns `ErrStorageModeUnsupported`.
- `storage_protocol_version` must equal `"1"`.
- `storage_type` normalizes to exactly one type matching `^[a-z][a-z0-9_-]{0,63}$`; `local` is forbidden.
- `config_schema` (required): relative path inside the package (e.g., `"config.schema.json"`) pointing to a JSON Schema describing user configuration fields (≤ 32 KiB, ≤ 64 fields, ≤ 16 groups, UTF-8 without BOM with LF line endings, no trailing content, duplicate keys, `NaN`/`Infinity`, or unknown top-level fields). Path traversal and symlinks are forbidden. Storage manifests must declare it (missing returns `ErrConfigSchemaRequired`); `external` plugins may not. Once declared, it must be listed in `runtime.required_files` and be byte-for-byte SHA-256 identical to the embedded bytes in the binary. The host validates both schema legality and raw-byte SHA-256 during install, local scan, and startup. See [Appendix A §2.3](#sec-app-a-2-3) for field, type, and location-role rules.
- `transport` must be `grpc/1/mtls`.
- `compatibility.min_service_version` must be valid SemVer `>= 1.5.0`; missing or lower returns `ErrManagedMinVersionRequired`.
- `health.path` must be omitted (setting `health.path` on a managed `Storage` plugin declaring `transport` returns `ErrLegacyManagedArg`; do not even set an empty string).
- `runtime.env_type` is required: `binary` / `venv` / `system`.
  - `binary` / `venv`: `command` is relative to the package root and does not fall back to `PATH`.
  - `system`: `command` must be a bare command name without `/`, `\`, or `:`, resolved from the merged environment `PATH`.
- `runtime.args` must include `--bootstrap-stdin` and `${PORT}`; legacy args `--token`, `-token`, `--service-url`, `${SERVICE_URL}`, `--register`, and `${TOKEN}` are forbidden.
- `runtime.check_args` should be `["--check"]`, executed during install staging and every startup preflight with a 5-second timeout; must not contain `${PORT}`, `${TOKEN}`, `${SERVICE_URL}`, or legacy REST args.
- `runtime.auto_start` defaults to `true` when omitted; `Storage` may not explicitly set `false`.

<a id="sec-3-3"></a>
### 3.3 Process Entrypoint and Driver Implementation

The plugin process is implemented and built in its own standalone repository. The Go example below assumes module name `acme_storage` and follows the in-repo runner layout used by [existing standalone plugins](#sec-app-a-appendix-a).

```go
package main

import (
    _ "embed"
    "os"

    "acme_storage/internal/acme"
    "acme_storage/internal/sdk/core/storage"
)

//go:embed config.schema.json
var configSchemaRaw []byte

func main() {
    os.Exit(storage.RunManagedPlugin(storage.ManagedPluginConfig{
        PluginID:        "acme_storage",
        Version:         "1.0.0",
        StorageType:     acme.DriverType,
        Caps:            acme.DriverCaps,
        ConfigSchemaRaw: configSchemaRaw,
        Builders: map[string]storage.PluginDriverBuilder{
            acme.DriverType: buildInstance,
        },
    }))
}

func buildInstance(req storage.InstanceInitRequest) (storage.PluginBuiltInstance, error) {
    drv, err := acme.New(req.DriverName, storage.Options{
        Type:     acme.DriverType,
        Root:     req.Root,
        Settings: req.Settings,
    })
    if err != nil {
        return storage.PluginBuiltInstance{}, err
    }
    return storage.PluginBuiltInstance{Driver: drv}, nil
}
```

`ManagedPluginConfig` has no `HealthPath` field; process health is reported through standard gRPC `grpc.health.v1.Health`.

A Storage plugin's `manifest.json` must declare `config_schema`, and the runner in the example receives bytes identical to the packaged `config.schema.json` via `ManagedPluginConfig.ConfigSchemaRaw`. `RunManagedPlugin` validates the schema and reports its digest in `GetCapabilities` for host verification. See [Appendix A §2.3](#sec-app-a-2-3) for configuration requirements.

`Builders` selects a constructor by `driver_type`. `GRPCPluginServer` automatically performs type assertions on the built instance to detect these optional capability interfaces:

| Interface | Purpose |
| --- | --- |
| `StreamPutter` | Streaming upload with known length |
| `MultipartUploader` | Multipart sessions: `CreateMultipart` / `UploadPart` / `ListParts` / `CompleteMultipart` / `AbortMultipart` |
| `FragmentUploader` | Resumable range uploads: `CreateFragment` / `QueryOffset` / `UploadRange` / `AbortFragment` |
| `ThumbRenderer` | Server-side thumbnail rendering |
| `Sizer` | Object size lookup |

The base `Storage` interface must be implemented (see [storage.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/storage.go)):

- `Name` / `Caps` / `Health`
- `Put` / `Get` / `Stat` / `Exists` / `Delete`
- `Materialize`

Implementation notes:

- **Strip leading key prefixes**: logical `key` values from the host may start with `./` (e.g., `./file/Files/a.jpg`). Strip leading `./` before mapping to object storage or cloud drive paths to avoid 404s.
- **Honor range reads**: `Get` must respect `offset` / `length`; `offset < 0` reads from the beginning, and `length <= 0` reads to EOF.
- **Reuse standard "not found" error**: return or wrap `os.ErrNotExist` (aliased as `storage.ErrNotExist`) when an object is missing; do not invent custom string errors.
- **Return independent instances**: every constructor call must return an isolated, concurrency-safe instance; closing an instance must release its own connections and background tasks.
- **Do not return bare gRPC status codes**: wrap standard errors from the `storage` package (`GRPCPluginServer` converts them into gRPC status errors with `PluginError` details). Hand-writing bare `Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted` causes the host to misclassify business errors as `ErrPluginUnavailable`.

<a id="sec-3-4"></a>
### 3.4 Startup Handshake and Communication Flow

> The bundled runner in existing Go plugins handles bootstrap frames, mTLS sessions, and health checks. When implementing your own runner, verify every item against [Appendix A](#sec-appendix-a).

```mermaid
sequenceDiagram
    participant S as Lumichera Service
    participant P as Managed Plugin
    S->>S: Scan local package / validate manifest / preflight
    S->>P: Launch child: command --port <port> --bootstrap-stdin
    S->>P: Write INIT bootstrap frame over stdin pipe<br/>(mTLS materials, session_id, session_token)
    P->>P: Read first frame, create ServerSession, start gRPC Server
    P->>P: Listen on 127.0.0.1:<port>
    S->>P: mTLS conn 1: PluginControl.Describe
    S->>P: mTLS conn 2: plugin Health.Check
    S->>P: StorageInstance.GetCapabilities
    P-->>S: Mark ready after verification passes
    loop Runtime
        S->>P: StorageObject / StorageMultipart / StorageFragment / StorageOAuth RPCs
        S->>P: Health.Check / cert rotation bootstrap frames
    end
```

Key points:

- The host picks a random free local port for `${PORT}`; the plugin listens only on `127.0.0.1:<port>` and never exposes external ports.
- The host sends bootstrap frames over the stdin pipe (`4-byte big-endian length + protobuf(commonv1.BootstrapEnvelope)`, max body 256 KiB per frame, `version = 1`, monotonically increasing `sequence`).
- The first frame must be `BOOTSTRAP_ACTION_INIT` and must be read within 30 seconds; timeout or invalid first frame exits with code `1`.
- Runtime certificate rotation and callback trust updates use the same stdin pipe (`ROTATE_PREPARE` / `ROTATE_ACTIVATE` / `ROTATE_RETIRE` / `ROTATE_ABORT` / `UPDATE_CALLBACK_TRUST`).
- All traffic enforces TLS 1.3 + ALPN `h2` + mTLS, and every RPC metadata must carry `x-lumichera-session-token`.
- Maximum single gRPC message size is 4 MiB; plugin `stdout`/`stderr` output is collected strictly as logs (host retains the latest 200 lines).
- Managed storage plugins expose no HTTP endpoints and do not use `/model/load`, `/model/status`, or `/shutdown`; health checking uses gRPC `Health.Check` exclusively.

<a id="sec-3-5"></a>
### 3.5 Local Development and Integration

The steps below continue using the example plugin `acme_storage` (`storage_type: "acme"`) to walk through local integration:

1. Build the target-platform executable and run the `--check` self-check in your plugin repository per [Build and Self-Check](#sec-app-a-12-1), or obtain a plugin ZIP artifact matching the host platform.
2. Confirm the host `<app_dir>` (`[plugin].app_dir`, defaulting to `./app` under the actual working directory). Unpack `manifest.json`, `config.schema.json`, and the executable from the package into `<app_dir>/expand/acme_storage/`; the directory name must match `id` in the manifest.
3. Restart the host so it scans and imports that directory.

   > **Two notes when building the host from source locally**:
   > - **Version gate**: `src/version/version.go` currently defaults to `Version = "1.5.0"`, already satisfying the Managed gRPC minimum `>= 1.5.0`, so you can build directly. Only if the actual host version is lower than the manifest's `compatibility.min_service_version` do you need to upgrade the host or inject a higher version via `-ldflags` (e.g., `-ldflags "-X lumichera_service/version.Version=1.5.0"`); otherwise new packages are skipped with `service version ... is lower than required min ...` and registered plugins report `incompatible_host` at startup.
   > - **Enable CGO**: the host itself depends on CGO; if you set `CGO_ENABLED=0` in the current shell earlier, switch it back to `1` (or unset it) before building or running the host.
   >
   > Linux / macOS:
   > ```sh
   > CGO_ENABLED=1 go build -o lumichera_service ./src
   > ```
   >
   > Windows (PowerShell):
   > ```powershell
   > Remove-Item Env:CGO_ENABLED -ErrorAction SilentlyContinue   # or $env:CGO_ENABLED = '1'
   > go build -o lumichera_service.exe ./src
   > ```
   >
   > Ensure CGO is also enabled when starting the host with `go run`; only pass `-ldflags "-X lumichera_service/version.Version=1.5.0"` if the host version is below the plugin's minimum.
4. **Enable the plugin**: enable it in the admin UI or send:

```http
PATCH /appstore/expand/active
Content-Type: application/x-www-form-urlencoded

id=acme_storage&active=true
```

Once enabled, the managed plugin automatically attempts to start; you can also call `POST /appstore/expand/start` directly.

5. **Check runtime status and logs**: confirm status becomes `ready`, and inspect recent output via logs if startup fails:

```http
GET /appstore/expand/status?id=acme_storage
GET /appstore/expand/logs/acme_storage
```

6. **Test and save a storage instance locally**: first call `testconfig` to dry-run candidate settings without persisting:

```http
POST /storage/drivers/acme_demo/testconfig
Content-Type: application/x-www-form-urlencoded

Type=acme&PluginID=acme_storage&Root=photos&Settings.endpoint=https%3A%2F%2Fexample.com
```

`testconfig` only validates candidate settings and does not save the instance. Submit the full form to save, then read it back and test the saved instance:

```http
PUT /storage/drivers/acme_demo
Content-Type: application/x-www-form-urlencoded

Type=acme&PluginID=acme_storage&Root=photos&Settings.endpoint=https%3A%2F%2Fexample.com

GET /storage/drivers/acme_demo
POST /storage/drivers/acme_demo/test
```

**Managed plugins cannot be started manually like normal services**: passing only `--port` exits immediately with code `2` (missing `--bootstrap-stdin`); passing both `--port` and `--bootstrap-stdin` reads the first stdin frame and exits with code `1` if the pipe closes early, the frame is invalid, or 30 seconds elapse. During development, write end-to-end tests in your plugin repository covering real child-process startup, gRPC handshake, and driver calls; for the host-side startup flow, refer to [plugin_grpc_process_test.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go).

<a id="sec-3-6"></a>
### 3.6 Iteration, Packaging, and Data Directory

- Replacing the executable: stop with `POST /appstore/expand/stop`, replace the file, then call `POST /appstore/expand/restart` or `start`.
- Changing the manifest or config schema: restart the host to trigger local rescan (or upgrade via the store). Existing entries keep their `activated` state and `source`, and the host automatically backfills historical field-protection snapshots before overwriting the old catalog. Always keep UTF-8 LF line endings when editing `config.schema.json` and rebuild the binary embedding the exact same bytes.
- Write logs to `stdout` / `stderr` for host collection; never print session tokens, private keys, or certificate materials.
- Write business data to `<app_dir>/data/<id>` pointed to by `LUMICHERA_PLUGIN_DATA_DIR`; never write business data into the package directory.
- Place `manifest.json`, the executable, and the `config.schema.json` referenced by `config_schema` (consistent with `runtime.required_files` and `runtime.command`) at the ZIP root; compute SHA-256 on upload/publish and accurately declare `os` / `arch` / `min_service_version` in the Registry artifact.

For more details on packaging, Registry fields, error model, OAuth callbacks, and concurrency constraints, see [Appendix A](#sec-appendix-a) Chapters 9–12.

---

<a id="sec-4"></a>
## 4. External Plugins (HTTP · Bearer · `/model/status`)

<a id="sec-4-1"></a>
### 4.1 Applicable Types and Examples

Currently public `external` types:

- `FaceDetect`: example [plugins/ai/face/ai.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/face/ai.py)
- `ImageTextToVector`: example [plugins/ai/imgtext-to-vector/ai.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py)
- `GeoDetect`: probed by the host as an `external` type; no standalone example in this repo yet

External plugins are HTTP services you launch independently—the host does not spawn or supervise them. There are two integration options:
- **Direct reverse registration**: no manifest package; start the service and send a registration request directly to the host (good for quick local integration).
- **Install package then register**: install an `external` manifest package via local scan or Registry so the host stores name, icon, and metadata, then have the external service reverse-register its real URL and key (recommended for formal distribution).

<a id="sec-4-2"></a>
### 4.2 External Manifest Example

If you first import an `external` registration package via local directory scan or Registry and then have the external service reverse-register its endpoint, the `id`, `type`, and `protocol_version` reported by the external service must match `manifest.json` inside the package verbatim; otherwise, the host creates a separate `manual` record under the new ID while the original package record remains without a usable URL. Using a fictional plugin `acme_imgtext_vector` as an example:

```json
{
  "schema_version": 1,
  "id": "acme_imgtext_vector",
  "kind": "expand",
  "type": "ImageTextToVector",
  "name": "Acme Image-Text Vector",
  "version": "1.0.0",
  "author": "Acme",
  "homepage": "",
  "description": "External image-text vectorization service",
  "icon": "icon.png",
  "protocol_version": "1",
  "mode": "external",
  "health": {
    "path": "/model/status",
    "interval_sec": 15,
    "timeout_sec": 5,
    "ready_timeout_sec": 600
  }
}
```

Rules:

- `external` packages must not declare `runtime.env_type`, `transport`, or `config_schema`.
- `storage_protocol_version` and `storage_type` are allowed only on `Storage`.
- `runtime` is not needed; starting, supervising, and managing the external service process is the deployer's responsibility. Include basic deployment instructions in the registration package; large models, databases, and service data are managed by the deployer.
- `icon` is a relative path inside the package (loaded into the icon directory by the host).
- Scanned external packages start with `source = "local"`; Registry-installed ones have `source = "store"`; direct reverse registrations without a package have `source = "manual"`.

<a id="sec-4-3"></a>
### 4.3 Process Startup and Argument Conventions

Using the two Python reference services in this repo as examples, startup scripts are `start.ps1` / `start.sh`. Common arguments and environment variables:

| Argument / Env Var | Description |
| --- | --- |
| `--host` / `LUMICHERA_AI_HOST` | Listen address, default `127.0.0.1`; set to `0.0.0.0` or NIC address for cross-host deployment. `LUMICHERA_AI_HOST` is read only by `start.ps1` / `start.sh` and forwarded as `--host`; pass `--host` when invoking `ai.py` directly |
| `--port` / `LUMICHERA_AI_PORT` | Listen port; default `8001` for face, `8002` for vector. `LUMICHERA_AI_PORT` is read only by the startup scripts; pass `--port` when invoking `ai.py` directly |
| `--token` / `LUMICHERA_AI_TOKEN` | Bearer Token; required unless local insecure no-auth debugging is explicitly enabled |
| `--service-url` / `LUMICHERA_SERVICE_URL` | Lumichera Service URL, e.g. `http://127.0.0.1:8962`; enables automatic reverse registration when set |
| `--advertise-url` / `LUMICHERA_ADVERTISE_URL` | Reachable URL reported to the host for this plugin; must be reachable from the host in cross-host setups |
| `--plugin-id` / `LUMICHERA_PLUGIN_ID` | Plugin ID; if an `external` registration package was imported beforehand, explicitly set this to the same `id` as in the package's `manifest.json` |
| `--plugin-name` / `LUMICHERA_PLUGIN_NAME` | Display name |
| `--plugin-version` / `LUMICHERA_PLUGIN_VERSION` | Version string, default `1.0.0` |
| `--icon` / `LUMICHERA_PLUGIN_ICON` | Icon file path; uses built-in SVG when omitted |
| `--allow-insecure-no-auth` | Allowed only for local debugging when `--service-url` is not configured |
| `--gpu-ipc-endpoint` / `LUMICHERA_GPU_IPC_ENDPOINT` | Protected host GPU IPC endpoint on the same machine; must match the host configuration |
| `--require-gpu-scheduler` | Require GPU use through the host scheduler; when not in CPU mode and the IPC endpoint is missing, refuse to use the GPU |
| `LUMICHERA_GPU_SCHEDULER_MODE` / `LUMICHERA_GPU_REQUIRE_SCHEDULER` | Set to `enforce` or `1` respectively to enable the above requirements |
| `--device-mode` / `LUMICHERA_AI_DEVICE_MODE` | `auto`, `gpu`, or `cpu`; set `cpu` explicitly for CPU-only deployments |

GPU IPC integration and rollout requirements are in [Appendix C](#sec-appendix-c).

Any launch method works as long as the auth token, host URL, plugin reachable URL (and optional model directory) are passed. Below are **cross-platform direct CLI examples (Linux / macOS / Windows)** (substitute `python3` if needed):

**1. Start the face reference service**:

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8001
```

**2. Start the image-text vector reference service** (without `--model-path`, it stays `idle` until you call `POST /model/load`; when pairing with an imported `external` registration package, append `--plugin-id <manifest.id>` so reverse registration updates the same record):

```sh
python plugins/ai/imgtext-to-vector/ai.py --host 127.0.0.1 --port 8002 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8002 --model-path "<local model dir>"
```

> **Using wrapper scripts or environment variables**: the repo also provides wrapper scripts (`plugins/ai/<name>/start.sh` for Linux / macOS, `plugins/ai/<name>/start.ps1` for Windows), and supports injecting the matching env vars (`LUMICHERA_AI_TOKEN`, `LUMICHERA_SERVICE_URL`, `LUMICHERA_ADVERTISE_URL`, `LUMICHERA_CLIP_MODEL`, `LUMICHERA_PLUGIN_ID`, etc.) via Docker / systemd.

Cross-host deployment notes:

- If `LUMICHERA_ADVERTISE_URL` is non-loopback while the listen address is still loopback, the reference startup script exits with an error; set `LUMICHERA_AI_HOST=0.0.0.0` or the actual NIC address.
- The `url` reported to the host must be directly reachable by the host; never advertise `0.0.0.0` or a loopback-only address.

<a id="sec-4-4"></a>
### 4.4 `/model/status` Protocol

The host uniformly probes `GET {url}/model/status` (trailing slashes stripped). Requests carry:

- `Accept: application/json`
- `Authorization: Bearer <key>` (when key is non-empty)
- `Origin: <configured origin>`

The response must be a JSON object, and **all 4 required fields must be strings** (extra diagnostic fields are permitted):

```json
{
  "status": "ready",
  "error": "",
  "error_code": "",
  "model_version": "blaze_face_full_range+arcface-1.0"
}
```

Valid `status` values: `idle` / `loading` / `ready` / `failed` (trimmed and lowercased).

Behavior conventions:

- Pre-registration probing uses `PolicyAlive` for `FaceDetect` / `ImageTextToVector` / `GeoDetect`: `idle`, `loading`, and `ready` all count as alive and authenticated so registration succeeds.
- Only `ready` sets `Online = true` in runtime state for business scheduling; `idle` / `loading` are observable but offline. The standalone `PingApiStatus` helper in `service/app/expand/geo.go` accepts only `ready` and is used for a separate probe path, not different registration rules.
- `failed` returns an error code and summary; extra fields (such as `device`) can be shown in the UI.
- Missing any of `status` / `error` / `error_code` / `model_version`, non-string field types, invalid JSON, or non-2xx responses produce corresponding failure states (`invalid_response` / `http_error` / `unreachable` / `unauthorized`).
- The status endpoint must enforce Bearer auth; auth failure returns `401` / `403`, which the host marks as `unauthorized`.
- Response bodies are truncated safely on UTF-8 boundaries; `error` summary is capped at 512 bytes, and `error_code` / `model_version` at 64 bytes.

<a id="sec-4-5"></a>
### 4.5 Reverse Registration and Unregistration

Direct reverse registration suits local/temporary integration without a manifest package; formal distribution should still provide an `external` manifest package.

```mermaid
sequenceDiagram
    participant P as External Plugin
    participant S as Lumichera Service
    P->>P: Start HTTP server and listen
    P->>S: GET /config/rsa/publickey
    S-->>P: Data.publickey (PEM)
    P->>P: Generate 16B AES key, build JSON<br/>AES-128-CBC(IV=key, PKCS7) + RSA-OAEP(SHA-256)
    P->>S: POST /appstore/expand/register<br/>form: info=<keyB64>.<dataB64>
    S->>P: GET {url}/model/status (with Bearer)
    P-->>S: idle / loading / ready
    S->>S: Write Catalog and runtime state
    loop HealthMonitor periodic probe
        S->>P: GET {url}/model/status
    end
    P->>S: POST /appstore/expand/register/delete<br/>form: info=<keyB64>.<dataB64>
```

**Public key**:

```http
GET /config/rsa/publickey
```

Response shape:

```json
{
  "Data": {
    "publickey": "-----BEGIN PUBLIC KEY----- ..."
  }
}
```

**Encrypted payload**:

- AES-128-CBC, random 16-byte key, IV equal to the AES key, PKCS7 padding.
- Wrap the AES key with the host's RSA public key using OAEP (MGF1-SHA256 / SHA-256).
- `info = base64(encryptedAesKey) + "." + base64(ciphertext)`.
- Request body is `application/x-www-form-urlencoded`, form field `info`.
- Python implementations can reuse [service_register.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/service_register.py).

**Registration JSON fields** (decrypted `info` plaintext):

| Field | Required | Description |
| --- | --- | --- |
| `id` | Yes | Plugin ID |
| `name` | Yes | Display name |
| `type` | Yes | `FaceDetect` / `ImageTextToVector` / `GeoDetect`; `Storage` is forbidden |
| `url` | Yes | Host-reachable base URL; cannot be empty or a placeholder |
| `key` | Yes | Bearer secret; cannot be empty or a placeholder |
| `time` | Yes | Unix timestamp in seconds; >300s skew from server time is rejected as expired |
| `icon` | Yes (new registration) | Valid image base64 or `data:image/...;base64,...` |
| `version` | Yes | Version string, e.g. `1.0.0` |
| `author` / `description` / `homepage` | No | Display metadata |
| `protocol_version` | Yes (registration) | Must be string `"1"` |

Registration / unregistration notes:

- Plaintext example for `POST /appstore/expand/register` (must be encrypted into `info` when sent):

```json
{
  "id": "acme_face_detect",
  "name": "Acme Face Detect",
  "type": "FaceDetect",
  "url": "http://127.0.0.1:8001",
  "key": "unique-bearer-secret",
  "time": "1797380000",
  "icon": "data:image/svg+xml;base64,...",
  "version": "1.0.0",
  "author": "Acme",
  "description": "External face detection service",
  "homepage": "",
  "protocol_version": "1"
}
```

- Re-registering an existing ID updates metadata, URL, or runtime state. For `local` or `store` plugins, the host verifies that `type` and `protocol_version` match the original manifest, rejecting mismatches with `ErrIdentityMismatch` or `ErrProtocolVersionMismatch`.
- **Unregister route and method**: the current host exposes `POST /appstore/expand/register/delete` (form field `info`). In the repo, `unregister()` in [service_register.py](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/service_register.py) still uses the old `DELETE /appstore/expand/register` route. The reference client's `unregister()` uses the same route; other callers likewise must use `POST`, and must not call the old `DELETE /appstore/expand/register`.
- **Unregister behavior**: `manual` records are deleted completely (including icon and runtime state); `local` / `store` records keep the package directory, catalog entry, version, source, and enabled state, clearing only the active URL and setting runtime state to `stopped` so re-registering the same ID with a new URL resumes service.
- Unregister payloads include `id`, `url`, `key`, and `time` (`protocol_version` is ignored); `url` and `key` must match the currently registered record or the host returns `401`.
- `Storage` cannot be registered manually via `/appstore/expand/register`; managed gRPC plugins do not use HTTP register/unregister endpoints.
- Direct reverse registrations without a package are recorded as `mode = external`, `source = manual`, and their `key` is persisted in `<app_dir>/app.toml`. Use high-entropy random keys and tighten config file permissions in production.

<a id="sec-4-6"></a>
### 4.6 Business API Contracts

#### FaceDetect

Host call site: [core/ai/facedetect/detect.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/ai/facedetect/detect.go).

| Item | Contract |
| --- | --- |
| `POST {url}/detect_faces` | Body is raw image bytes; `Content-Type: application/octet-stream`; `Authorization: Bearer <key>` |
| Success response | `200`, header `X-Face-Stream-Format: FD01` |
| Stream format | `[u32be header_len][header_json]`, followed by repeated `[u32be meta_len][meta_json][u32be image_len][image_bytes]` until EOF |
| `header` | `{"status":"success","image_size":{"width":W,"height":H}}`, width & height > 0 |
| Each face | Valid `bounding_box`; `confidence_score` ∈ [0,1]; exactly 6 `keypoints`; exactly 512-dim `embedding`; `face_image_format: "jpeg"`; JPEG face crop bytes |
| Timeout | 5-minute host request timeout |

Model-loading helper endpoints (provided by the reference implementation, callable for debugging/ops):

- `POST /model/load`, JSON fields `min_detection_confidence` and `min_suppression_threshold` (both 0..1).
- `GET /model/status`: keeps listening and returns `failed` on load failure; calling `POST /model/load` again after fixing the model recovers to `ready`.
- `POST /shutdown` requests graceful shutdown.

#### ImageTextToVector

Host call sites: [textvector/vector.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/ai/textvector/vector.go) and [imagevector/vector.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/ai/imagevector/vector.go).

| Endpoint | Request | Response |
| --- | --- | --- |
| `POST {url}/text_to_vector` | JSON `{"text":"..."}` | JSON `{"vector":[float,...]}` |
| `POST {url}/image_to_vector` | Raw image bytes, `Content-Type: application/octet-stream` | JSON `{"vector":[float,...]}` |
| `POST /model/load` | JSON fields `model_name` (required), `sha256`, `model_version` | Load result status |
| `POST /shutdown` | — | Requests graceful shutdown |

Vector validation:

- `vector` is non-empty and length is exactly 512.
- Every element is a finite float; L2 norm must be within `±0.001` of 1.
- Text timeout: 60 seconds; image timeout: 60 seconds.
- When the model is not loaded, business endpoints return `503`; after fixing the model, call `/model/load` to recover without restarting the process.

#### GeoDetect

`GeoDetect` is retained as a public `external` type: registration uses the same `/model/status` contract allowing `idle/loading/ready`; the standalone `PingApiStatus` helper in `service/app/expand/geo.go` accepts only `ready` for business readiness probing. The reference plugin exposes `POST /reverse` and `POST /reverse/batch` (JSON coordinate input, `Place` object output), requiring a Bearer token and an `Origin` header matching registration; see `docs/api.md` in the corresponding reference plugin repo for exact field definitions.

<a id="sec-4-7"></a>
### 4.7 External Plugin Debugging Steps

1. **Local startup without host** (choose one when only debugging HTTP APIs; commands work on Linux / macOS / Windows, substitute `python3` if needed):

   First make sure `LUMICHERA_SERVICE_URL` is not set in the current terminal (otherwise the service attempts to register with the host, and no-auth mode fails immediately; run `unset LUMICHERA_SERVICE_URL` on Linux / macOS or `Remove-Item Env:LUMICHERA_SERVICE_URL -ErrorAction SilentlyContinue` in Windows PowerShell).

- **With auth** (recommended, matches step 3 probe):

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token dev-token
```

- **Without auth** (local debugging only, without `--service-url` or `LUMICHERA_SERVICE_URL`): also clear `LUMICHERA_AI_TOKEN` (`unset LUMICHERA_AI_TOKEN` or `Remove-Item Env:LUMICHERA_AI_TOKEN -ErrorAction SilentlyContinue`), then run:

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --allow-insecure-no-auth
```

Note: whenever `--token` or `LUMICHERA_AI_TOKEN` is non-empty, `require_auth_token` enables Bearer auth and ignores `--allow-insecure-no-auth`; skipping auth is forbidden whenever `--service-url` or `LUMICHERA_SERVICE_URL` is set.

2. **Connect to host for integration**: stop the step 1 process on `127.0.0.1:8001` first (e.g., `Ctrl+C`) to avoid port conflicts, then pass the auth token, host URL, and plugin advertise URL (or use matching env vars with `start.sh` / `start.ps1`). The service reverse-registers automatically on startup:

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token dev-token --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8001
```

3. **Manually check status**: call `GET /model/status` with `Authorization: Bearer <token>` (use `curl.exe` on Windows PowerShell 5.1 to avoid the `Invoke-WebRequest` alias):

```sh
curl -H "Authorization: Bearer dev-token" http://127.0.0.1:8001/model/status
```

The response must include all four string fields, with `status: "ready"` when the model is ready.

4. Verify the registration record in the host: call `GET /appstore/expand/list` and check `Id`, `Source`, `Url`, and `Activated`; if an `external` registration package was imported beforehand, verify that `Id` matches the package's `manifest.json` and no extra `manual` record was created.
5. Enable/disable state: first-time manual registration defaults to `activated=false` and is excluded from scheduling. Call `PATCH /appstore/expand/active` with an authorized account sending `id=<plugin ID>&active=true`; re-registering the same ID preserves the existing enabled state.
6. Verify runtime state: call `GET /appstore/expand/status?id=<plugin ID>` and confirm `Status` is `ready` and `Online` is `true`; read the external endpoint from `Url` in the list response.
7. Business verification: send a real business request through the host (face detection or vector extraction) to confirm the host routes to the target plugin properly; hitting the plugin's own `/model/status` does not prove the host has enabled and scheduled it.
8. **Run reference tests** (cross-platform):

```sh
python plugins/ai/test_ai_plugins.py
```

---

<a id="sec-5"></a>
## 5. Plugin Management and Runtime Debugging

<a id="sec-5-1"></a>
### 5.1 Management API Overview

The following endpoints live under `/appstore/expand`; read endpoints generally require a signed-in session, while write operations and `GET /appstore/expand/logs/:id` require admin/operator permissions (`logs/:id` returns `403` for ordinary signed-in users):

| Method | Path | Purpose | Parameters |
| --- | --- | --- | --- |
| `POST` | `/appstore/expand/register` | External plugin reverse registration | Form `info` (hybrid encrypted) |
| `POST` | `/appstore/expand/register/delete` | External plugin unregistration | Form `info` (hybrid encrypted) |
| `GET` | `/appstore/expand/list` | List registered plugins | Optional Query `type`, `activated` |
| `GET` | `/appstore/expand/status` | Return runtime snapshots | Repeatable Query `id`; omit for all |
| `POST` | `/appstore/expand/ping` | Manually probe and update runtime state | Form `id` (repeatable) |
| `PATCH` | `/appstore/expand/active` | Enable/disable switch | Form `active` + `id` (repeatable) |
| `POST` | `/appstore/expand/start` | Start `managed` plugin | Form `id` (repeatable) |
| `POST` | `/appstore/expand/stop` | Stop `managed` plugin | Form `id` (repeatable) |
| `POST` | `/appstore/expand/restart` | Restart `managed` plugin and reset circuit breaker | Form `id` (repeatable) |
| `GET` | `/appstore/expand/logs/:id` | Return last 200 log lines of managed plugin (admin/operator only; `403` otherwise) | Path `id` |
| `POST` | `/appstore/expand/uninstall` | Uninstall plugin and clean package dir | Form `id` |
| `POST` | `/appstore/registry/refresh` | Refresh Registry catalog | — |
| `GET` | `/appstore/registry/status` | Registry sync status | — |
| `GET` | `/appstore/expands` | Browse Registry list | Query `name` / pagination |
| `GET` | `/appstore/expands/:id` | Registry detail | Path `id`, Query `version` |
| `POST` | `/appstore/expands/:id/install` | Install from Registry | JSON `version`, `artifactSha256`, optional `allowDowngrade` |

Notes:

- `external` plugins are not managed by the host; calling `start/stop/restart` on them returns `ErrNotManaged` (`must be started externally`).
- `Storage` plugins that still have bound storage instances cannot be stopped, disabled, or uninstalled directly; the host rejects with conflict.
- Before a `MediaProcessing` plugin is stopped or restarted, the host removes it from the media capability registry and revokes all of its `source_handle`s; during that window video probe, frame extraction, and HLS transcode requests return "no ready video media plugin" (`no ready video media plugin available ...`), and recover automatically once it is `ready` again.
- For local development and debugging, simply place the package and restart the host to scan—you do not need the Registry install API.

<a id="sec-5-2"></a>
### 5.2 Runtime States and Fields

`GET /appstore/expand/status` returns a map of runtime snapshots keyed by plugin ID; `GET /appstore/expand/list` returns an array of plugins (each containing `Id`, `Source`, `Url`, `Activated`, and a nested `Runtime` snapshot). Field meanings:

| Field | Description |
| --- | --- |
| `Id` / `Mode` / `Status` | Plugin ID, run mode, normalized status |
| `Online` | Whether online and available; `true` for external plugins only when `ready` |
| `Pid` | Managed child process PID; omitted when 0 |
| `RestartCount` | Crash restart count |
| `LastError` / `ErrorCode` | Last error summary and code; omitted when empty |
| `CircuitOpen` | Whether circuit breaker is open; omitted when false |
| `ModelVersion` | `model_version` reported by external `/model/status`; omitted when empty |
| `LastCheckedAt` / `LastSeenAt` / `StartedAt` | Probe and start timestamps; `StartedAt` omitted when 0 |
| `Transport` / `SessionId` | Transport marker and session ID for managed gRPC (no secrets); omitted for non-managed |
| `Url` | Ephemeral runtime URL for managed plugins (usually empty and omitted for external plugins); **read external plugin URLs from `Url` in `/appstore/expand/list` items** |

Examples:

```json
{
  "Data": [
    {
      "Id": "acme_face_detect",
      "Name": "Acme Face Detect",
      "Url": "http://127.0.0.1:8001",
      "Kind": "expand",
      "Type": "FaceDetect",
      "Mode": "external",
      "Source": "manual",
      "Version": "1.0.0",
      "Activated": true,
      "Runtime": {
        "Id": "acme_face_detect",
        "Mode": "external",
        "Status": "ready",
        "Online": true,
        "RestartCount": 0,
        "LastCheckedAt": 1797380000,
        "LastSeenAt": 1797380000
      }
    }
  ]
}
```

```json
{
  "Data": {
    "acme_face_detect": {
      "Id": "acme_face_detect",
      "Mode": "external",
      "Status": "ready",
      "Online": true,
      "RestartCount": 0,
      "LastCheckedAt": 1797380000,
      "LastSeenAt": 1797380000
    }
  }
}
```

> `RuntimeSnapshot` for external plugins omits `Key` (`json:"-"`), and `Url` may also be omitted; use the list item's `Url` and runtime state after `PATCH /appstore/expand/active` for business routing and endpoint management.

Status enum:

- `stopped`: not running or not yet started
- `starting`: managed process starting (within `ready_timeout_sec`)
- `idle` / `loading`: external model not ready yet; online is false
- `ready`: health probe passed; online is true
- `failed`: preflight, startup, handshake, or external `/model/status` failed
- `unauthorized`: external Bearer auth failed
- `unreachable`: connection failure or gateway error
- `registry_blocked`: blocked by Registry identity / revocation / policy

Common `ErrorCode` values:

- `invalid_manifest` / `incompatible_host` / `preflight_failed`
- `start_failed` / `handshake_failed`
- `process_exited` / `circuit_open`
- `unreachable` / `unauthorized` / `http_error` / `invalid_response`
- `registry_blocked`

Managed process backoff and circuit breaker: involuntary exits restart with exponential backoff starting around 1s, capped at 30s; 5 crashes within 5 minutes open the circuit breaker (`circuit_open`), requiring an admin to investigate and call `restart`.

<a id="sec-5-3"></a>
### 5.3 Logs and Data Directory

- Managed plugin logs: written to `stdout` / `stderr`; host buffers the latest 200 lines in memory, retrievable via `GET /appstore/expand/logs/:id`.
- Managed plugin persistent data: `LUMICHERA_PLUGIN_DATA_DIR` = `<app_dir>/data/<plugin_id>`; created with `0o700` by the host and preserved across upgrade, rollback, revocation, and uninstall.
- External plugin logs are collected by the deployer; the host reads only runtime status via `/model/status`.
- Never print tokens, keys, private keys, certificate materials, or signed URLs in logs.

---

<a id="sec-6"></a>
## 6. Registry Publishing and Installation

> **Scope note**: This section covers the full flow for plugin authors to package, validate, publish to the official catalog (`lumichera_plugin_registry`), and complete installation acceptance. For maintainer approval, catalog/revocation file formats, TUF signing/publishing, renewal, and recovery, see the [Daily Operations Manual](./operations.en.md). Host support for `Storage` does not mean the official catalog is ready for production `Storage` publishing; check the operations manual for control-repo pinned commit upgrade status and blockers.
>
> **`MediaProcessing` publishing**: the host store and the pinned commit of the control tooling (`lumichera_plugins_control`, `b6bdad1`) both support this type, and this repository's registration rules and validation scripts do too (version-level `media_protocol_version` / `transport`, see the [registration format](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/registry/plugins/README.md)). The release flow is the same as for `Storage`. Before `lumichera_media_ffmpeg` completes local integration ([Appendix B.7](#sec-app-b-7)) and passes release acceptance, do not submit registration PRs or upload Release candidate packages for it.

<a id="sec-6-1"></a>
### 6.1 Packaging and Versioning

Three package types can currently be published to the Registry:

1. **Managed Storage program package**: ZIP root contains `manifest.json`, the executable referenced by `runtime.command`, and `config.schema.json` referenced by `config_schema` (required; it must also appear in `runtime.required_files` and match embedded binary bytes), meeting `grpc/1/mtls` manifest rules. Unix executables must keep executable permission bits.
2. **External registration package**: ZIP root contains `manifest.json` (plus optional PNG icon and deployment docs) to register identity and version metadata; the host does not deploy or launch external services from this ZIP—deployers run and reverse-register them separately.
3. **MediaProcessing managed media package**: ZIP root contains `manifest.json`, the executable referenced by `runtime.command`, and all FFmpeg runtime DLLs (all listed in `runtime.required_files`), declaring `media_protocol_version: "1"` and the `grpc/1/mtls` manifest rules; must not declare `storage_type` / `storage_protocol_version`, and `config_schema` is not accepted yet. For release status and artifact requirements see [Appendix B.9](#sec-app-b-9).

ZIP structure and size limits:

- **Official listings place `manifest.json` at the ZIP root** (host install and local `inspect` / `verify-release` allow a single wrapper top-level dir, but official auto-discovery does not).
- Both compressed and uncompressed total ZIP size must not exceed **512 MiB**, with at most **10,000** entries; symlinks, absolute paths, drive-letter paths, duplicate entries, and `..` traversal are forbidden.
- `manifest.json` must be UTF-8 encoded and ≤ **256 KiB**; must explicitly declare `"schema_version": 1`, `"kind": "expand"`, and `"protocol_version": "1"`.
- **Icons**: the official catalog accepts only PNG icons (≤ 1 MiB, dimensions 1..1024 px, valid IHDR); every ZIP with an icon in the same Release must have identical SHA-256. Invalid or missing icons fall back to a placeholder in the catalog; candidate verification rejects non-compliant icons.
- **Models and config schema**: `bundled` models must be included in the ZIP with real SHA-256 (non-zero size recommended); `external` models are fetched and verified by the deployer; `managed` plugins must not set `source: "download"` with `required: true` (omitting `required` defaults to `true`). `Storage` `config_schema` must be a relative in-package path, UTF-8 without BOM, LF line endings, ≤ 32 KiB; see [Appendix A §2.3](#sec-app-a-2-3).

Version, tag, and prerelease consistency:

- `manifest.version` is required, using SemVer without a `v` prefix or `+build` metadata (e.g., `1.0.0`, `1.3.0-beta.1`).
- Git tags must start with lowercase `v` (e.g., `v1.0.0`, `v1.3.0-beta.1`) and match `manifest.version` exactly after stripping `v`.
- GitHub Release `Pre-release` flag must match whether the version contains a prerelease suffix (e.g., `-beta.1`); Draft releases are ignored by auto-discovery.
- Every ZIP in the same GitHub Release must share the same `id`, `type`, `version`, `mode`, `schema_version`, `protocol_version`, and `name`. Name assets `<id>-<version>-<os>-<arch>.zip`; never use GitHub auto-generated source archives.

```text
acme_storage-1.0.0-windows-amd64.zip
├── manifest.json
├── config.schema.json
└── storage-plugin-acme.exe
```

<a id="sec-6-2"></a>
### 6.2 Release Asset Manifest (`release-assets.json` V1)

Each GitHub Release must upload a UTF-8 `release-assets.json` (version 1 object format) alongside the ZIPs. It is used strictly by the official catalog review workflow, not as the final client-facing `catalog.json`.

**Storage (`managed`) example** (consistent with `id: "acme_storage"` in §3.2 and §3.3; actual publishing must satisfy the Storage prerequisite in §6.3):

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "file": "acme_storage-1.0.0-windows-amd64.zip",
      "os": "windows",
      "arch": "amd64",
      "min_service_version": "1.5.0",
      "max_service_version": ""
    }
  ]
}
```

**External example** (matching `id: "acme_imgtext_vector"` in §4.2):

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "file": "acme_imgtext_vector-1.0.0-any-any.zip",
      "os": "any",
      "arch": "any",
      "min_service_version": "",
      "max_service_version": ""
    }
  ]
}
```

Rules:

- `schema_version` is fixed at integer `1`; `artifacts` has at least one entry.
- `file` is a unique bare filename (ending in `.zip`, no path separators, colons, `\0`, or `..`) matching the Release asset name exactly.
- **Platform range**: `os` and `arch` must be 1–32 char lowercase tokens (`[a-z0-9_-]`). Official assets declare concrete `os/arch`; only `external` may use `any/any` after compatibility verification (`os=any` and `arch=any` must be paired). Do not use combos like `windows/any` as publishable examples. Host runtime still selects packages in `os/arch` → `os/any` → `any/any` priority, while official discovery/validation expects concrete platforms or `external` `any/any`.
- **Compatible version range**: `min_service_version` and `max_service_version` form a closed interval; when present they **must be strings, never `null`**, with no `v` prefix or `+build`. Leave omitted or `""` in `release-assets.json` for unbounded bounds; the generated `catalog.json` explicitly includes both fields with `null` for unbounded values.
- **Non-overlapping ranges**: for the same version and `(os, arch)`, host compatibility closed intervals must not overlap (touching at endpoints counts as overlap). Declared platforms and host ranges must not exceed `manifest.json`'s `compatibility`.
- **Extra Storage constraint**: `min_service_version` is required, `>= 1.5.0`, and SemVer-equal to `compatibility.min_service_version` inside the package.

For final `catalog.json` version records and field requirements, see [Appendix A §12.3](#sec-app-a-12-3) and the [Daily Operations Manual](./operations.en.md).

<a id="sec-6-3"></a>
### 6.3 Local Checks and Release

Run static checks from the **corresponding repository root** (examples assume ZIPs and `release-assets.json` sit under `./dist`):

1. **In the `lumichera_plugins_control` repo root**, run single-package and full-release validation. The example below uses an **External** package (matching §6.2 asset naming; change `--no-prerelease` to `--prerelease` for prereleases):

```powershell
python -m app.cli inspect .\dist\acme_imgtext_vector-1.0.0-any-any.zip --os any
python -m app.cli verify-release --plugin-id acme_imgtext_vector --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
```

   `inspect` validates a single ZIP layout and `manifest.json`; `verify-release` also checks Git tag, version, prerelease flag, `release-assets.json`, and multi-package consistency within the same Release. Both commands require `"protocol_version": "1"` explicitly.

> **Storage / MediaProcessing publishing prerequisite**: `lumichera_plugins_control` pinned commit `b6bdad1d4b1a8bf831c2545ff65df60e994ebbf6` matches the pinned commit in all four Registry workflows (`validate.yml`, `panel-ci.yml`, `sign-publish.yml`, `renew.yml`), which support `Storage`, `MediaProcessing`, `protocol_version: "1"`, V1 artifact fields, and full panel builds. For upgrade history see the [official catalog operations manual](./operations.en.md). Run static checks on `Storage` packages using the IDs and filenames matching §3.2–§3.3 and §6.1–§6.2:
> ```powershell
> python -m app.cli inspect .\dist\acme_storage-1.0.0-windows-amd64.zip --os windows
> python -m app.cli verify-release --plugin-id acme_storage --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
> ```
> Note: passing static checks verifies archive and catalog contracts only; target-host mTLS/gRPC and runtime acceptance under §8 are still required.

2. **In the `lumichera_plugin_registry` repo root**, run local registration and revision checks: see [Registry README Local Validation](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/README.md#本地校验) (`scripts/check_registration.py`, `scripts/check_revision.py`, and unit tests; fetch `origin/main` first).

3. **Static checks vs. runtime acceptance**: the CLIs above validate only file layout, manifests, and release metadata—they **never start the plugin**. Real execution of `runtime.check_args`, mTLS handshake, gRPC `Health.Check`, config schema digest verification, and `external` `/model/status` + business APIs must still be verified on the target host environment.

4. **Upload Release**: upload all target platform ZIPs and `release-assets.json` to the same GitHub Release (not Draft). **Never modify approved ZIP files or contents in place**; bump the version and publish a new release for fixes.

<a id="sec-6-4"></a>
### 6.4 Initial Registration and Approval

1. **Initial registration**: each plugin maps to one GitHub repo. On first onboarding, submit a PR to `lumichera_plugin_registry` adding `registry/plugins/<plugin-id>.yaml` binding the plugin ID to the repo (start with `versions: []` and increment `catalog_revision`).
2. **Auto-discovery**: once the registration PR is merged, future GitHub Releases need no manual registration; Registry's `discover` workflow runs on schedule (or manually) to find new releases, download and verify assets, and open/update a candidate PR recording `commit_sha`, `release_id`, `asset_id`, size, and `sha256`.
3. **Review and asset identity verification**: maintainers may approve and merge only when verification logs explicitly show that the real Release's `asset_id` and `download_url` passed verification; if query failure or unavailable `gh` degraded the check to a warning skipping identity verification, **do not approve**.
4. **Post-approval visibility and revocation**: new versions appear in signed `catalog.json` and the public panel only after the candidate PR is merged and signed/published in the protected environment (`sign-publish`). Unapproved versions are invisible to hosts. Problematic versions are blocked via `revocations.json`; see the [Daily Operations Manual](./operations.en.md) for revocation registration, release, and recovery.

<a id="sec-6-5"></a>
### 6.5 Installation and Runtime Acceptance

Admins can use the admin store UI or call the APIs in order:

```text
POST /appstore/registry/refresh -> poll GET /appstore/registry/status
GET  /appstore/expands/{id}?version=...  -> get version and artifactSha256
POST /appstore/expands/{id}/install     -> JSON {version, artifactSha256}
PATCH /appstore/expand/active            -> enable (first install defaults to disabled)
GET  /appstore/expand/status?id=...      -> confirm ready
```

Complete runtime acceptance by mode after install and enable:

- **External plugins**: after confirming the host recorded the registration package, deploy and start the external service separately and reverse-register via `POST /appstore/expand/register` (same `id`); confirm `Source="store"`, `Url`, and `Activated=true` in `GET /appstore/expand/list`, verify `/model/status` returns `ready` and host business calls succeed; test unregistration separately for `manual` vs. `local`/`store` (see §4.5).
- **Managed Storage plugins**: confirm the host launched the process, completed the stdin bootstrap handshake, passed mutual mTLS checks (valid client cert succeeds; missing/invalid cert rejected), and gRPC `Health.Check` returned `SERVING`; verify `GET /appstore/expand/status` is `ready`, and bind a storage instance per §3.5 to test reads/writes.
- **MediaProcessing managed media plugins**: confirm process launch, stdin bootstrap handshake, and mTLS mutual authentication, `Health.Check` returns `SERVING`, and `GET /appstore/expand/status` is `ready`; verify `GetCapabilities` and HLS (`m3u8` / `ts`) requests per [Appendix B.6](#sec-app-b-6) and [B.7](#sec-app-b-7).

For complete Registry admission, TUF signing, upgrade/rollback, and error code details, see [Appendix A](#sec-appendix-a) Chapter 12 and [service/app/expand](https://github.com/Maizer/lumichera_service/tree/main/src/service/app/expand).

---

<a id="sec-7"></a>
## 7. Common Troubleshooting

| Symptom | Check First | Fix |
| --- | --- | --- |
| Package placed locally but missing from list | Is `<app_dir>` right? Does folder name equal `id` in `manifest.json`? Was host restarted? Is dir a symlink/reparse point? Does startup log show `skip incompatible local manifest ...: service version <current> is lower than required min <min>`? | Fix dir and restart host; if actual host version is below `compatibility.min_service_version`, upgrade host or re-enable CGO per §3.5 and inject a higher `lumichera_service/version.Version` via `-ldflags` |
| Manifest validation failed | `schema_version=1`, `kind=expand`, `protocol_version="1"`, valid public `type` | Fix `manifest.json` against examples; for Storage check `storage_type` / `storage_protocol_version` |
| Managed plugin starts as `incompatible_host` / log `service version ... is lower than required min ...` | Host version is below plugin `compatibility.min_service_version` (Managed gRPC requires `>= 1.5.0`); current source defaults to `version.Version = "1.5.0"` | Build directly from current source; if running an older host, upgrade it or inject a higher version via `-ldflags` per §3.5 |
| Install/start returns `ErrTransportRequired` / `ErrLegacyManagedArg` / `ErrManagedMinVersionRequired` | Is `transport` `grpc/1/mtls`? Do `args` contain `--bootstrap-stdin` and `${PORT}`? Are `health.path`, `--token`, `--service-url` still present? Is `min_service_version >= 1.5.0`? | Fix manifest per §3.2 |
| Managed plugin preflight passes but startup fails or exits after 30s | Uses `RunManagedPlugin`? Missing `--bootstrap-stdin`? Listening on `127.0.0.1:<port>`? Reading first frame within 30s? | Check `/appstore/expand/logs/:id` and exit code; reproduce with the process bootstrap-frame test |
| Status `handshake_failed` | Do `PluginControl.Describe` identity/version/type/transport match? Is `grpc.health.v1.Health` SERVING? Are required services registered? Do `StorageInstance.GetCapabilities` `storage_type` and `config_schema_version`/`config_schema_sha256` match, and is the session OAuth callback enabled when `oauth_provider=true` is declared? | Fix `NewGRPCPluginServer` config and manifest; ensure embedded schema bytes match packaged file exactly (LF endings); do not invent an HTTP health path |
| Status `config_schema_invalid` / `config_schema_mismatch` or API returns `503 SchemaUnavailable` / `SchemaDigestMismatch` | Packaged `config.schema.json` missing, symlinked, > 32 KiB, invalid JSON, or modified / converted to CRLF after install so digest drifts from Catalog | Restore the exact UTF-8 LF `config.schema.json` matching the binary, or repackage and restart/upgrade; never edit only the file on disk without rebuilding |
| Status `preflight_failed` | `runtime.env_type` / `runtime.command` resolution; `required_files` exist; `check_args` exits 0 within 5s | Fix manifest or package files; run `--check` standalone first |
| Repeated retries after `process_exited` | Runtime panic, logs, config/remote connectivity; failure count within 5 minutes | Fix root cause and call `POST /appstore/expand/restart` to reset circuit breaker |
| External registration returns `401` | Is `time` within 300s? Does `key` match existing entry? On unregister, do `url`/`key` match? | Refresh timestamp and compare with current host `app.toml` |
| External registration returns `400` / `ErrProtocolVersionRequired` | JSON encrypted properly? `protocol_version` is string `"1"`? Valid base64 `icon`? Accidentally registering `Storage`? | Use `service_register.py` or verify fields per §4.5 |
| External registration returns `503` / status `unreachable` | Is `LUMICHERA_ADVERTISE_URL` reachable from host? Listening only on loopback? Firewall? Wrong `--service-url`? | Fix listen/advertise addresses; set `LUMICHERA_AI_HOST` to a reachable NIC address for cross-host |
| External status stuck at `idle`/`loading` (offline) | Does `/model/status` return `ready`? Did model load fail? Check `error_code` / `error` | Fix model files/paths, then call `/model/load` or restart service |
| External status `invalid_response` | Does `/model/status` return JSON? Are all 4 required fields strings? Is `model_version` missing? | Return all 4 string fields per §4.4 |
| External status `unauthorized` | Does `/model/status` verify Bearer? Does registration key match startup token? | Align `LUMICHERA_AI_TOKEN` / `--token` |
| Storage request fails / extra prefix level | `Root` vs key prefix concatenation count; did plugin strip leading `./` before mapping object key? | Fix key mapping per Appendix A |
| Error `ErrPluginUnavailable` | Bare gRPC status code returned? Single message > 4 MiB? Services/RPCs mismatch `Describe`? | Return business errors with `PluginError` details; split chunked messages |
| `GET /appstore/expand/logs/:id` is empty | Writing logs to `stdout`/`stderr`? Is process alive? Truncated at 200 lines? | Check process state and log output streams |
| Enable/disable/restart returns busy or conflict | Another install/uninstall/lifecycle op running for same ID? Storage still bound to an instance? | Wait for in-flight op; unbind/unroute before disabling or uninstalling |
| Status `registry_blocked` | Registry policy / revocation / identity check or install recovery log | Resolve Registry policy or recover install transaction before retrying |
| Video playback/preview reports `no ready video media plugin available` | Is the `MediaProcessing` plugin placed in the local package dir, enabled, and `ready`? Is it being stopped/restarted? | Import and enable `lumichera_media_ffmpeg` per [Appendix B.7](#sec-app-b-7); for other media plugin issues see [Appendix B.10](#sec-app-b-10) |

---

<a id="sec-8"></a>
## 8. Development Acceptance Checklist

<a id="sec-8-sub1"></a>
### General

- [ ] Plugin ID, type, mode, and version match `manifest.json` and protocol entrypoint
- [ ] `protocol_version` explicitly set to string `"1"`
- [ ] No absolute paths or `..` traversal in manifest; package dir is a regular dir named equal to `id`
- [ ] `health` interval / timeout / ready timeout are within allowed bounds
- [ ] Local package imports via host startup scan and reaches expected state after enabling

<a id="sec-8-sub2"></a>
### Managed Storage

- [ ] `--check` exits 0 and outputs `transport=grpc/1/mtls` (includes `config_schema_version=1`)
- [ ] Manifest includes `transport: grpc/1/mtls`, `--bootstrap-stdin`, and `${PORT}`, with no `health.path`, `--token`, `${TOKEN}`, or `--service-url`
- [ ] `config.schema.json` is UTF-8 LF, ≤ 32 KiB, listed in `runtime.required_files`, byte-for-byte SHA-256 identical to embedded binary bytes, and correctly sets `secret`/`managed` and `location_role`
- [ ] `runtime.env_type`, `command`, and `required_files` resolve cleanly in preflight
- [ ] First frame read within 30s; subsequent rotation frames handled; process exit/pipe error triggers shutdown
- [ ] Required gRPC services, `Describe` identity/version, and `GetCapabilities` `storage_type` match completely
- [ ] mTLS, session token, 4 MiB message limit, streaming frames, and error details conform to spec
- [ ] Binding two instances to the same plugin and writing different content to the same key do not interfere with each other, and a `testconfig` with the same name does not replace the live instance; empty objects, unknown length, range reads, special-character keys, single-object deletion, read/write cancellation, and resumable upload/OAuth (if supported) all pass E2E
- [ ] Logs never leak keys/certs; business data written only to `LUMICHERA_PLUGIN_DATA_DIR`

<a id="sec-8-sub6"></a>
### Managed MediaProcessing

- [ ] Manifest is `type: "MediaProcessing"`, `mode: "managed"`, `media_protocol_version: "1"`, with `transport: grpc/1/mtls`, `--bootstrap-stdin`, `${PORT}`, and without `storage_type`, `storage_protocol_version`, or `health.path`
- [ ] `--check` inside the package dir exits 0 and outputs `media_protocol=1 transport=grpc/1/mtls`; FFmpeg runtime DLLs sit next to the executable and are listed in `runtime.required_files`
- [ ] Registers the three services `MediaProcessor`, `PluginControl`, `grpc.health.v1.Health`; `GetCapabilities` returns `media_protocol_version="1"` with non-empty `video`; `ConfigureSession` returns `accepted=true` for `off` / `observe` / `enforce`
- [ ] Reads source data only through reverse mTLS `MediaSource.ReadAt`, never accesses host local paths; requests fail without crashing when source handles expire or are revoked
- [ ] Falls back to the software path on hardware decode/encode failure as designed; allocates no hardware without GPU authorization in `enforce` mode
- [ ] `go test ./internal/media/...` (including real FFmpeg integration tests, not skipped) passes; host-side `codecs` / `m3u8` / `ts` requests actually dispatch to the plugin
- [ ] `task_token`, session tokens, and certificate material never appear in logs or error messages

<a id="sec-8-sub3"></a>
### External Plugins

- [ ] All 4 `/model/status` fields are strings, status enum valid, clear `error_code` on failure
- [ ] Bearer token strictly enforced; registration key matches service token
- [ ] Reverse registration encryption, timestamp, and icon follow spec; unregistration uses `POST /appstore/expand/register/delete`; **verify unregistration by source**: `manual` deletes the entire record, `local`/`store` keeps install record, version, source, and enabled state while clearing URL and setting runtime state to `stopped`
- [ ] First manual registration defaults to disabled; verify `Id`, `Source`, `Url`, `Activated` in `GET /appstore/expand/list`, enable via `PATCH /appstore/expand/active`, and verify `ready` + `Online=true` in `GET /appstore/expand/status`
- [ ] When using an `external` registration package, the `id` reverse-registered by the external service matches `manifest.json` in the package and no extra `manual` record is created
- [ ] Business API shapes, dimensions/stream format, and timeouts pass host validation; actual host-side business call verified
- [ ] Listen address, advertise address, and Service URL are all reachable in cross-host setups
- [ ] Status endpoint exposes model-load failures and recovers to `ready` after fix
- [ ] Same-host GPU AI plugins verify IPC, lease lifecycle, disconnect recovery, and actual device placement per [Appendix C](#sec-appendix-c); pure CPU plugins explicitly set `cpu` and check the compliance report

<a id="sec-8-sub4"></a>
### Security

- [ ] Never commit or log private keys, mTLS certs, session tokens, or Bearer tokens
- [ ] Managed plugins do not read external `.env` files or CLI flags for secrets; use stdin bootstrap frames exclusively
- [ ] Management endpoints protected with admin/operator permissions and never exposed to untrusted networks
- [ ] Production restricts access to `<app_dir>/app.toml` and Registry config

<a id="sec-8-sub5"></a>
### Release Acceptance

- [ ] Record target host version, OS/arch platform, plugin version, and asset SHA-256 for this acceptance run
- [ ] `manifest.json` sits at ZIP root; static checks (`inspect` / `verify-release` at pinned `lumichera_plugins_control` commit `b6bdad1` and local checks in `lumichera_plugin_registry`) all pass, together with target-host runtime acceptance for the plugin's mode
- [ ] `Storage` plugin passes positive and negative mTLS acceptance: valid client cert connects and passes gRPC `Health.Check`; missing or invalid/untrusted certs are rejected on both connection and health check
- [ ] `External` plugin unregistration verified by source: `manual` deletes record completely; `local`/`store` preserves record/version/source/enabled state, clears URL, sets `stopped`
- [ ] After upgrade and rollback on target host version/platform, existing business data (`LUMICHERA_PLUGIN_DATA_DIR` or remote storage) remains readable
- [ ] Revoked versions from the official catalog are blocked from install (or enable) on target host, and remain blocked after host restart
- [ ] GitHub asset identity verification (`asset_id` and `download_url` from real Release) explicitly passed in review logs with no degraded/skipped warnings

---

<a id="sec-9"></a>
## 9. References

- [Storage Plugin Development and Integration Specification (Appendix A)](#sec-appendix-a)
- [Storage Plugin Config Schema Specification](#sec-app-a-2-3)
- [Storage Config Schema Core Package and Built-in Sources](https://github.com/Maizer/lumichera_service/tree/main/src/core/storageschema)
- [Managed Transport and Bootstrap Frames](https://github.com/Maizer/lumichera_service/tree/main/src/core/plugintransport)
- [Managed Storage gRPC Client/Server](https://github.com/Maizer/lumichera_service/tree/main/src/core/storage)
- [Media Processing Plugin Development and Debugging (Appendix B)](#sec-appendix-b)
- [Managed Media Plugin Orchestration](https://github.com/Maizer/lumichera_service/blob/main/src/service/media/plugin_manager.go) · [Host Media Core](https://github.com/Maizer/lumichera_service/tree/main/src/core/media)
- [FFmpeg Media Processing Plugin Repository `lumichera_media_ffmpeg`](https://github.com/Lumichera/lumichera_media_ffmpeg)
- [Plugin Catalog and Manifest Validation](https://github.com/Maizer/lumichera_service/tree/main/src/core/app)
- [Plugin Business Service and Reverse Registration](https://github.com/Maizer/lumichera_service/tree/main/src/service/app/expand)
- [Plugin Management API Routes](https://github.com/Maizer/lumichera_service/tree/main/src/api/appstore/expand)
- [AI External Plugin Examples](https://github.com/Maizer/lumichera_service/tree/main/plugins/ai)
- [AI External Plugin Tests](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/test_ai_plugins.py)
- [Official Plugin Registry Daily Operations Manual (`lumichera_plugin_registry`)](./operations.en.md)
- [Official Plugin Registry Local Validation (`lumichera_plugin_registry`)](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/README.md#本地校验)

---

<a id="sec-appendix-a"></a>
## Appendix A: Storage Plugin Development and Integration Specification (Managed gRPC · `storage_protocol_version: "1"`)

> **Audience**: Storage driver plugin developers, plugin packagers and Registry publishers, integration and ops engineers.
> **Protocol Sources of Truth**:
> - Plugin process and bootstrap frames: [plugin_runner.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_runner.go)
> - gRPC server: [plugin_grpc_server.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go)
> - gRPC client and streaming frames: [plugin_grpc_client.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go)
> - Host proxy and retry: [plugin_proxy_grpc.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_proxy_grpc.go)
> - Error model: [plugin_errors.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_errors.go)
> - Config Schema parsing and built-in sources: [core/storageschema](https://github.com/Maizer/lumichera_service/tree/main/src/core/storageschema)
> - Transport layer (mTLS, bootstrap frames, rotation, callback listener): [core/plugintransport](https://github.com/Maizer/lumichera_service/tree/main/src/core/plugintransport)
> - Protocol definitions: [storage.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) · [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)

This appendix defines the complete contract for developing, self-checking, packaging, registering, installing, and binding **managed storage plugins** (`type: "Storage"` + `mode: "managed"` + `transport: grpc/1/mtls`). All rules follow the current source code; when conflicts occur, source code wins.

> **Transport model completely replaced**: Managed plugins expose **native gRPC over HTTP/2 + TLS 1.3 mutual auth (mTLS)** only—there is no REST/JSON listener, and `Authorization: Bearer <token>` and `/storage/v1/*` routes are no longer used. The legacy HTTP prototype (`PluginServer` in `plugin_server.go`) remains solely for historical unit tests; **do not** build new plugins on it.
>
> **Independent builds and protocol compatibility**: Storage plugins are built and released in their own repositories. The host launches the built executable according to the plugin manifest and communicates with it over the Managed v1 gRPC protocol. Existing Go plugins include their own runner; see [Table A-2](#sec-app-a-appendix-b) for implementation and verification requirements.

---

<a id="sec-app-a-0"></a>
### 0. Scope and Immutable Boundaries

| Owner | Responsibility | Notes |
|---|---|---|
| **Plugin process** | Driver implementation, plugin-side gRPC server, own OAuth refresh, in-instance session cache | Deliverable of this specification |
| **Host (Lumichera Service)** | `blob`/`cache` routing, logical object keys, replica tables, resumable upload session tables, local hot cache/temp files, local thumbnail persistence, OAuth token persistence, instance binding & switching, policy & revocation, mTLS sessions & cert rotation | Plugin **must not** take over |
| **Transport layer** | Per-session ephemeral CA, mTLS certs, anonymous pipe bootstrap frames, session token, cert rotation & shared callback trust set | Host and plugin each implement the protocol requirements. Existing Go plugins handle this via their in-repo `internal/sdk` |
| **Built-in driver** | `local` | Local directories use `Type=local` and `Root`; binding `plugin_id` is prohibited |

Hard constraints:

1. `type == "Storage"` extensions in v1 **allow only** `mode: "managed"`, and `runtime.auto_start` must be `true`.
2. `storage_type` must be a single string (normalized to lowercase), and **must not** be `"local"`; the legacy array field `storage_drivers` returns `ErrLegacyStorageDrivers`.
3. New plugins **must declare** `transport: {"protocol":"grpc","version":"1","security":"mtls"}`, and `compatibility.min_service_version` must be present and `>= 1.5.0` (first host version supporting Managed gRPC).
4. Manual registration of `Storage` via `POST /appstore/expand/register` is forbidden.
5. Plugins listen only on `127.0.0.1:${PORT}` and must not expose a REST listener; the host no longer allocates HTTP endpoints or `--token` for managed plugins.
6. Persistent plugin data may only be written to `LUMICHERA_PLUGIN_DATA_DIR`, never into the package directory (upgrades/rollbacks replace or delete the package directory).
7. Private keys, session tokens, and callback credentials may only arrive via anonymous stdin bootstrap frames or be held by the SDK; never put them in CLI args, env vars, logs, snapshots, or config files.

---

<a id="sec-app-a-1"></a>
### 1. Quick Start (Go, Minimal Runnable Plugin)

<a id="sec-app-a-1-1"></a>
#### 1.1 Directory Layout and Module Integration

Existing Go plugins each maintain their own `go.mod`, `main.go`, `manifest.json`, and `config.schema.json`. Taking WebDAV as an example:

```text
lumichera_storage_webdav/
├── go.mod
├── main.go
├── manifest.json
├── config.schema.json
├── build.ps1
├── internal/
│   ├── sdk/                 # This plugin's runner and protocol implementation
│   └── webdav/              # Driver implementation and tests
└── vendor/
```

Build from the plugin repository root. Host and plugin maintain their own dependencies independently and verify interoperability against Managed v1.

<a id="sec-app-a-1-2"></a>
#### 1.2 Process Entrypoint

[Section 3.3](#sec-3-3) shows an entrypoint using the plugin repository's bundled runner. `RunManagedPlugin` in existing Go plugins handles startup argument parsing, handshake, and process exit.

```go
package main

import (
	_ "embed"
	"os"

	mydriver "acme_storage/internal/acme"
	"acme_storage/internal/sdk/core/storage"
)

//go:embed config.schema.json
var configSchemaRaw []byte

func main() {
	os.Exit(storage.RunManagedPlugin(storage.ManagedPluginConfig{
		PluginID:        "acme_storage",
		Version:         "1.0.0",
		StorageType:     mydriver.DriverType,
		Caps:            mydriver.DriverCaps,
		ConfigSchemaRaw: configSchemaRaw,
		Builders: map[string]storage.PluginDriverBuilder{
			mydriver.DriverType: buildInstance,
		},
	}))
}

func buildInstance(req storage.InstanceInitRequest) (storage.PluginBuiltInstance, error) {
	drv, err := mydriver.New(req.DriverName, storage.Options{
		Type:     mydriver.DriverType,
		Root:     req.Root,
		Settings: req.Settings,
	})
	if err != nil {
		return storage.PluginBuiltInstance{}, err
	}
	return storage.PluginBuiltInstance{
		Driver:            drv,
		MultipartStrategy: mydriver.DefaultMultipartStrategy(), // optional: provide only when implementing MultipartUploader
	}, nil
}
```

Process health is reported via standard gRPC `grpc.health.v1.Health`. `ConfigSchemaRaw` in the example directly uses this plugin's compile-time embedded schema.

`Builders` maps driver type → instance constructor. `GRPCPluginServer` looks up the constructor by `driver_type` and **automatically** asserts optional interfaces (`StreamPutter` / `MultipartUploader` / `FragmentUploader` / `ThumbRenderer` / `Sizer`) without a manual capability list. `AllowThumbRender *bool` allows disabling `ThumbRenderer` per instance (S3 uses it for the `render_thumb` switch).

<a id="sec-app-a-1-3"></a>
#### 1.3 Required Interface

`Storage` is the only required interface (see [storage.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/storage.go)):

```go
type Storage interface {
	Name() string
	Caps() Caps
	Health(ctx context.Context) error
	Put(ctx context.Context, key string, r io.Reader, size int64) error
	Get(ctx context.Context, key string, offset, length int64) (io.ReadCloser, error)
	Stat(ctx context.Context, key string) (ObjectInfo, error)
	Exists(ctx context.Context, key string) (bool, error)
	Delete(ctx context.Context, key string) error
	Materialize(ctx context.Context, key string, tmpDir string) (string, func(), error)
}
```

Implementation conventions:

* `key` is always a POSIX logical path, and **the host preserves leading `./`** (e.g., `./file/Files/<md5>/12.0.chunk.task`) for compatibility with the built-in `local` driver. Remote plugins **must strip leading `./` and `.` segments** when mapping real object keys or drive paths (e.g., S3 uses `strings.TrimPrefix(storage.Join(key), "./")` and trims extra leading `/`; OneDrive path resolution likewise) to avoid 404s, while returning the caller's original logical `key` in `ObjectInfo.Key`. Never assume keys start with `/`.
* `Get` must honor `offset`/`length`: `offset < 0` reads from start, `length <= 0` reads to end. `Caps().RangeRead == false` does **not** mean `offset` can be ignored—seek internally after materializing.
* All methods must respect `ctx` cancellation and deadlines; callers close the returned `ReadCloser`.
* Drivers must be concurrency-safe (multiple goroutines read/write the same instance simultaneously).
* `ErrNotExist` must reuse `os.ErrNotExist` semantics (aliased by the host as `storage.ErrNotExist`), or upstream `errors.Is` checks and error mapping break.
* `Materialize` writes into `tmpDir` (use system temp dir if empty); the returned cleanup function may be called multiple times or never, so it must be idempotent.
* Constructors must return isolated instances per call (separate connections, caches, and auth state); never reuse mutable instances keyed solely by `DriverName`.

---

<a id="sec-app-a-2"></a>
### 2. Manifest Contract

<a id="sec-app-a-2-1"></a>
#### 2.1 Field Table (Required / Key Fields for Storage Plugins)

| Field | Required | Values and Validation |
|---|---|---|
| `schema_version` | Yes | Integer `1` |
| `id` | Yes | Matches Registry `plugin_id`, `app.toml` instance `plugin_id`, and dir name; satisfies `IsValidAppID` (`[A-Za-z0-9_.-]`, ≤128, no `..`) |
| `kind` | Yes | `"expand"` |
| `type` | Yes | `"Storage"` |
| `name` / `version` | Yes | `name` ≤32 UTF-8 bytes; `version` required and matches Registry version record |
| `protocol_version` | Yes | Required string, trimmed and non-empty (omitted, `null`, empty, whitespace-only, or non-string rejected as invalid manifest); host supports only `"1"`, other values (e.g., `"1.0"`, `"2"`) return `ErrIncompatible` + `ErrUnsupportedProtocolVersion` |
| `storage_protocol_version` | Yes | Exactly `"1"`; missing returns `ErrStorageProtocolVersionRequired`, unsupported returns `ErrIncompatible` + `ErrUnsupportedStorageProtocolVersion` |
| `storage_type` | Yes | A single normalized driver type (`^[a-z][a-z0-9_-]{0,63}$`, no `"local"`); missing returns `ErrStorageTypeRequired`, invalid value `ErrInvalidStorageType`; the legacy array field `storage_drivers` returns `ErrLegacyStorageDrivers` |
| `config_schema` | Yes (Storage) | Relative in-package path (e.g., `"config.schema.json"`); Storage manifests must declare it (missing returns `ErrConfigSchemaRequired`); `external` manifests may not; `MediaProcessing` is accepted by the host but not yet by the official catalog (see [Appendix B.2](#sec-app-b-2)); `Storage` additionally requires schema `driver_type` to match `storage_type`; no `..`, absolute paths, or symlinks/reparse points; valid UTF-8 JSON (LF recommended) ≤ 32 KiB; see [§2.3](#sec-app-a-2-3) |
| `mode` | Yes | `"managed"` only; `external` returns `ErrStorageModeUnsupported` |
| `transport` | Yes | Fixed `{"protocol":"grpc","version":"1","security":"mtls"}` (trimmed/lowercased). Missing returns `ErrTransportRequired`, non-`grpc/1/mtls` returns `ErrUnsupportedTransport`; non-managed gRPC types (`external` or non-`managed` manifests) declaring `transport` return `ErrTransportNotAllowed` |
| `compatibility.os` / `.arch` | No | Blank means any; defer to the artifacts each plugin registers in the Registry; cross-platform releases must be tested per platform before declaring |
| `compatibility.min_service_version` | **Yes** (with `transport`) | Valid SemVer `>= 1.5.0` (`ManagedFirstGRPCHostVersion`), missing/lower returns `ErrManagedMinVersionRequired`; must also match catalog artifact `min_service_version` |
| `compatibility.max_service_version` | No | Closed SemVer interval upper bound; must satisfy `min <= max` |
| `health.path` | **Forbidden** | Setting `health.path` on a managed `Storage` package with `transport` returns `ErrLegacyManagedArg` (probing uses gRPC). **Must be omitted** |
| `health.interval_sec` / `timeout_sec` / `ready_timeout_sec` | No | Defaults 15 / 5 / 120; caps 3600 / 300 / 3600. `timeout_sec` governs periodic gRPC probes, `ready_timeout_sec` governs startup handshake |
| `runtime.env_type` | Yes | `"binary"` (recommended) / `"venv"` / `"system"`; `binary`/`venv` resolve only inside package dir, never falling back to `PATH` |
| `runtime.command` | Yes | Resolved per `env_type`: `binary`/`venv` are relative to package dir (subdirs allowed, e.g., `bin/storage-plugin-<type>.exe`; no `PATH` fallback; Windows tries `PATHEXT` if extensionless, Unix checks exec bit); `system` is a bare name without `/` or `\` resolved via merged `PATH` |
| `runtime.args` | Yes (functional) | Must contain `--bootstrap-stdin` and `${PORT}` (runtime must pass `--port ${PORT}`), recommended `["--port","${PORT}","--bootstrap-stdin"]`. Legacy REST args (`--token`, `-token`, `--token=…`, `-token=…`, anything containing `${TOKEN}`, `--service-url`, `${SERVICE_URL}`, `--register`) return `ErrLegacyManagedArg`; missing `--bootstrap-stdin` returns `ErrBootstrapStdinRequired`, missing `${PORT}` returns `ErrManagedPortRequired` |
| `runtime.required_files` | Recommended | At least the executable; include `config.schema.json` when `config_schema` is declared; each entry must exist, be a non-dir, with no absolute paths or `..` |
| `runtime.check_args` | Recommended | `["--check"]`; run during staging and every startup preflight, 5s timeout with process-tree isolation; no `${PORT}`/`${TOKEN}` substitution |
| `runtime.auto_start` | No (default `true`) | Omit for `true`; `Storage` cannot set `false` (returns `ErrStorageAutoStartRequired`) |
| `runtime.env` | No | Extra env vars; **never** put secrets here (persisted into config) |
| `models` | No | Typically not needed for storage plugins |

> Manifest validation calls `ValidateManagedTransport()`: managed gRPC manifests (Storage / MediaProcessing) that omit `transport` are rejected; there is no transitional fallback. All managed gRPC packages must declare `transport` and `--bootstrap-stdin` in full.

<a id="sec-app-a-2-2"></a>
#### 2.2 Recommended Manifest

```json
{
  "schema_version": 1,
  "id": "lumichera_storage_<type>",
  "kind": "expand",
  "type": "Storage",
  "name": "<Type> Storage Driver",
  "version": "1.0.0",
  "author": "Lumichera",
  "homepage": "https://github.com/owner/plugin-repo",
  "description": "Managed <type> storage driver plugin",
  "protocol_version": "1",
  "storage_protocol_version": "1",
  "storage_type": "<type>",
  "config_schema": "config.schema.json",
  "mode": "managed",
  "compatibility": {
    "os": ["windows"],
    "arch": ["amd64"],
    "min_service_version": "1.5.0"
  },
  "health": {
    "interval_sec": 15,
    "timeout_sec": 5,
    "ready_timeout_sec": 30
  },
  "runtime": {
    "env_type": "binary",
    "command": "storage-plugin-<type>.exe",
    "args": ["--port", "${PORT}", "--bootstrap-stdin"],
    "check_args": ["--check"],
    "required_files": ["storage-plugin-<type>.exe", "config.schema.json"],
    "auto_start": true
  },
  "transport": {
    "protocol": "grpc",
    "version": "1",
    "security": "mtls"
  }
}
```

> One Storage plugin in v1 can declare only one driver type; split multiple backends into separate plugins.

<a id="sec-app-a-2-3"></a>
#### 2.3 Config Schema Specification (`config.schema.json` · v1)

Managed storage plugins ship a static `config.schema.json` (identical raw UTF-8 LF bytes embedded in the binary) to declare the user config form, front-end/pre-flight validation rules, secret/managed key classification, and backend location roles for rebinding. Managed Storage plugins must declare `config_schema`; the no-schema compatibility path (`version = 0`, `sha256 = ""`) has been removed, and installation and startup are rejected when it is missing.

##### Full Example (Third-Party `acme` Plugin)

```json
{
  "schema_version": 1,
  "driver_type": "acme",
  "auth_mode": "static",
  "root": {
    "supported": true,
    "required": false,
    "label": "Root Prefix (Root)",
    "placeholder": "lumichera"
  },
  "groups": [
    { "id": "connection", "label": "Connection & Auth", "order": 10 },
    { "id": "advanced", "label": "Advanced Transport", "order": 20, "collapsible": true }
  ],
  "fields": [
    {
      "key": "endpoint",
      "aliases": ["url", "base_url"],
      "type": "string",
      "required": true,
      "location_role": "endpoint",
      "validation": { "format": "url", "max_length": 512 },
      "ui": { "group": "connection", "order": 10, "widget": "text", "label": "Server Endpoint" }
    },
    {
      "key": "account_id",
      "type": "integer",
      "required": true,
      "default": 1001,
      "location_role": "container",
      "validation": { "min": 1 },
      "ui": { "group": "connection", "order": 20, "widget": "number", "label": "Account ID" }
    },
    {
      "key": "api_secret",
      "aliases": ["secret"],
      "type": "string",
      "required": true,
      "secret": true,
      "ui": { "group": "connection", "order": 30, "widget": "password", "label": "API Secret" }
    },
    {
      "key": "use_tls",
      "type": "boolean",
      "default": true,
      "ui": { "group": "advanced", "order": 10, "widget": "switch", "label": "Enable TLS" }
    },
    {
      "key": "scopes",
      "type": "string_array",
      "ui": {
        "group": "advanced",
        "order": 20,
        "widget": "text",
        "label": "Scopes (JSON string array)",
        "visible_when": { "field": "use_tls", "eq": true }
      }
    }
  ]
}
```

##### Size Limits and Top-Level Constraints

| Dimension | Specification and Hard Limits |
| --- | --- |
| Encoding & line endings | Valid UTF-8 JSON with strict `DisallowUnknownFields` and no trailing tokens; **LF** line endings (`.gitattributes` enforces `*.schema.json eol=lf`) |
| Size & count caps | File ≤ **32 KiB (32,768 bytes)**; `fields` ≤ **64**; `groups` ≤ **16**; `aliases` per field ≤ **8**; `enum_options` ≤ **64**; `pattern` ≤ **256 bytes**; `label`/`placeholder` ≤ **128 bytes**; `description` ≤ **512 bytes** |
| `schema_version` | Required; currently `1` only |
| `driver_type` | Required for `Storage` and must match `storage_type` (`^[a-z][a-z0-9_-]{0,63}$`); optional for other `managed` types (same format when set) |
| `auth_mode` | Optional: `"none"` / `"static"` / `"oauth"`, default `"static"` |
| `root` | Optional `{ supported, required, label, label_i18n, description, description_i18n, placeholder }`; defaults to `supported=true, required=false`. Submitting non-empty `Root` when `supported=false` returns `400 InvalidSetting (root/unsupported)`; empty `Root` when `required=true` returns `400 InvalidSetting (root/required)` |

##### Field Keys, Types, Security Classification, and Location Constraints

| Rule | Authoritative Contract (aligned with [schema.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storageschema/schema.go)) |
| --- | --- |
| `key` & `aliases` | `key` required, matches `^[a-z][a-z0-9_]{0,63}$`; `aliases` match case-insensitively; all `key` + `aliases` must be globally unique **case-insensitively**; reserved key `statebackup_enabled` is **forbidden** in `key` or `aliases` |
| 6 field types | `string` / `integer` / `number` / `boolean` / `enum` / `string_array`. `testconfig` and `PUT` coerce form strings into strongly typed Go values (`string` / `int64` / `float64` / `bool` / `[]string`) before `CreateInstance` and persistence |
| `string_array` form encoding | In `application/x-www-form-urlencoded`, pass a valid JSON string array (e.g., `Settings.scopes=["a,b","c"]`); `"[]"` means explicit empty array; `""` clears/deletes the key; omitted keeps existing value; invalid JSON string array returns `400 InvalidSetting` |
| Duplicate keys & alias conflicts | Submitting the same `Settings.<key>` (including case variants) or different aliases for the same canonical key with conflicting values in one request fails immediately with `400 InvalidSetting` (`duplicate_key` / `alias_conflict`) |
| `default` semantics | Used only for documentation, UI pre-fill, and third-party location fallback; `Parse` validates `default`'s JSON type and `validation` rules statically, but the host **never writes `default` to disk automatically** |
| `validation` | `min` / `max` (`min <= max`), `multiple_of` (positive integer), `min_length` / `max_length` (non-negative, `min <= max`; Unicode code points for `string`, element count for `string_array`), `pattern` (valid Go RE2), `format` (`url` / `uri` / `hostname`), `enum_options` (required for `type == "enum"`) |
| `secret` vs. `managed` | **Strictly mutually exclusive** (cannot set both `secret: true` and `managed: "oauth"`). `secret: true` reads back masked as `******`; updating with `""` or `******` preserves the prior value by alias-group priority. `managed: "oauth"` is stripped on reads, ignored on form writes, and cleared per policy on auth reset |
| Dual-layer protection snapshot & minimal projection | Host persists `secret_keys` / `managed_keys` (including all aliases) in both Catalog and driver instance `schema_protection`, auto-backfilling before overwriting old Catalog on upgrade/rescan. On cross-plugin rebinding `CreateInstance`, host excludes legacy custom protected fields not declared by the target schema (and rejects rebinding when targeting a schema-less legacy plugin if legacy custom protected keys remain) |
| `location_role` | Optional `""` / `"endpoint"` / `"container"` / `"prefix"`. At most 1 `endpoint` and 1 `prefix` (`string` only); multiple `container` fields allowed to form an ordered tuple (**scalars only**: `string` / `enum` / `integer` / `boolean`, no `number` / `string_array`), optionally with `location_case_insensitive: true`. Third-party drivers must declare at least one `location_role` and both sides' dimensions and effective values must match to rebind |
| `ui.visible_when` | Single-field condition `{ "field": "<defined non-managed key>", "eq": <scalar>, "not_empty": <bool> }`: no self-reference, cannot reference `managed: "oauth"` fields, at least one of `eq` / `not_empty` required, `eq` accepts JSON scalars only (no objects/arrays) |

##### Query and Runtime Validation Behavior

* `GET /storage/support` returns `HasConfigSchema`, `ConfigSchemaVersion`, and `ConfigSchemaSHA256` on both `Drivers[]` and `StoragePlugins[]`.
* `GET /storage/schema?type=...&plugin_id=...` verifies on every request that the raw-byte SHA-256 of on-disk `config.schema.json` matches the Catalog digest before hitting the compiled cache, returning `Data.DriverType` / `PluginID` / `Version` / `SHA256` / `Schema` and `ETag` (`304` on matching `If-None-Match`); missing file or digest drift returns `503 SchemaUnavailable` / `SchemaDigestMismatch`, **never a stale `304`**.

---

<a id="sec-app-a-3"></a>
### 3. Process and Runtime Contract

<a id="sec-app-a-3-1"></a>
#### 3.1 Startup Flags and Exit Codes

| Flag | Required | Description |
|---|---|---|
| `--port` | Required at runtime | Random port assigned by the host; plugin must listen on `127.0.0.1:<port>` |
| `--bootstrap-stdin` | Required at runtime | Declares reading bootstrap frames from stdin anonymous pipe (mTLS materials, session ID, session token, optional callback credentials) |
| `--check` | Self-check | Perform local config validation and exit; **must not** listen on ports, read stdin, or access remote backends |

Removed legacy flag: `--token` (REST prototype placeholder) no longer exists.

Exit codes of `RunManagedPlugin`:

| Exit Code | Scenario |
|---|---|
| `0` | `--check` passed; or clean exit after `PluginControl.Shutdown` / `SIGINT` / `SIGTERM` |
| `1` | `--check` failed (`PluginID` empty, `Builders` empty, `ConfigSchemaRaw` empty, or invalid); failed/timed out reading first frame; `NewServerSession` failed; `NewGRPCPluginServer` failed; listen failed; abnormal `Serve` exit |
| `2` | Flag parse error; missing `--port`; missing `--bootstrap-stdin` |

> Passing `--port` without `--bootstrap-stdin` exits immediately with code `2` without attempting to read stdin. Only when both are provided does the process read the first frame, exiting with code `1` on read error, premature EOF, or 30-second timeout.

`--check` success output (ends with `config_schema_version=1`):

```text
ok plugin=<plugin_id> version=<version> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

`--check` validates only non-empty `PluginID`, non-empty `Builders`, and non-empty, valid `ConfigSchemaRaw`—it does not instantiate drivers or read remote credentials.

<a id="sec-app-a-3-2"></a>
#### 3.2 Transport and Authentication (mTLS + Session Token)

* For each plugin session, the host generates a **one-time ephemeral root CA** and issues two leaf certs: plugin server (`plugin-server`) and host client (`host-client`). Identity lives in the URI SAN: `spiffe://lumichera/plugin/{pluginID}/session/{sessionID}/{role}` (parser enforces `Scheme == "spiffe"` and `Host == "lumichera"`); roles are `host-client` / `plugin-server` / `callback-client` / `callback-server`.
* The plugin gRPC server accepts **TLS 1.3 + ALPN `h2` + mTLS** only; client certs must be signed by the active session CA, carry role `host-client`, match `plugin_id`/`session_id`, and belong to an active (or staged/retiring during rotation) generation.
* Every RPC must also send metadata `x-lumichera-session-token: <session_token>`. Server interceptors `UnarySessionAuth` / `StreamSessionAuth` compare in constant time alongside cert identity. Missing/wrong token returns `Unauthenticated`; identity/role/generation mismatch returns `PermissionDenied`.
* Host dials loopback explicitly with env proxies disabled (`grpc.WithNoProxy()`), enforcing TLS 1.3 + ALPN `h2`.
* Maximum single gRPC message size is **4 MiB** (`plugintransport.MaxMessageSize`) on both send and receive sides.
* Unified keepalive: time 30s, timeout 10s, server min ping interval 10s, permit pings without active streams.
* Private keys arrive solely over the stdin bootstrap frame and live in `ServerSession` memory; never persist, log, or return them in RPCs.

<a id="sec-app-a-3-3"></a>
#### 3.3 Bootstrap Frame Protocol (Anonymous stdin Pipe)

The host sends unidirectional commands over the child's stdin pipe; `stdout`/`stderr` are strictly logs (host keeps the last 200 lines).

**Frame format**: `4-byte big-endian length` + `protobuf(commonv1.BootstrapEnvelope)`; max body **256 KiB**; `version = 1`; strictly increasing `sequence` (retransmits use a new sequence number).

| Action | Timing | Plugin Behavior (automatic in Go SDK) |
|---|---|---|
| `BOOTSTRAP_ACTION_INIT` | First frame after launch | Must be read within **30s**; first action must be INIT, `plugin_id` equals own ID, non-empty `session_id`, `init.transport_version = 1`, `init.server_credential` and `init.session_token` required; if `init.callback_client_credential` is set, `init.callback_endpoint` is required |
| `ROTATE_PREPARE` / `ROTATE_ACTIVATE` / `ROTATE_RETIRE` / `ROTATE_ABORT` | Session cert rotation | `ServerSession.ApplyEnvelope` stages/activates/retires/aborts new cert material; `RunManagedPlugin` runs a read-only `VerifyCallback` probe (5s timeout) using the staged callback client credential after PREPARE |
| `UPDATE_CALLBACK_TRUST` | Shared callback listener trust rotation | Updates callback trust roots and phase; `RunManagedPlugin` runs a read-only `VerifyCallback` probe during PREPARE/ACTIVATE |

* First-frame timeout (30s) or invalid content → exit immediately with code `1`.
* Subsequent frames are handled solely by `plugintransport.ServerSession`; duplicate frames converge idempotently by `action` + `rotation_id` + phase, and stale sequence numbers are rejected.
* **Pipe failure triggers shutdown**: read errors (including `ErrFrameTruncated`/EOF) stop new admissions and initiate graceful shutdown.
* `--check` neither reads bootstrap frames nor listens on ports.

<a id="sec-app-a-3-4"></a>
#### 3.4 Startup Handshake Sequence

After starting a session, the host executes these steps (any failure prevents publishing `ready`):

1. Allocate a loopback port; generate session ID, ephemeral CA, plugin server leaf cert, host client leaf cert, and session token; if callback capability is needed, also generate callback client CA/leaf and register with the shared `CallbackServer`.
2. Launch process with `--port <port> --bootstrap-stdin` and write the `INIT` first frame over the anonymous pipe (10s write deadline).
3. Process reads first frame → `NewServerSession` → `NewGRPCPluginServer` → listen `127.0.0.1:<port>` → start serving gRPC.
4. Host opens **control and data connections** (two independent mTLS connections carrying the session token) and completes within `health.ready_timeout_sec` (default 120s):
   * `PluginControl.Describe`: verifies `plugin_id`, `session_id`, `plugin_type` (`Storage`), `package_version`, `protocol_version`, `storage_protocol_version`, `transport` (`grpc`/`1`/`mtls`), and required services (`StorageInstance`, `StorageObject`, `PluginControl`, `grpc.health.v1.Health`);
   * `grpc.health.v1.Health.Check`: service `""` returns `SERVING`;
   * `StorageInstance.GetCapabilities`: `storage_protocol_version` matches manifest, normalized `storage_type` equals manifest `storage_type`; `config_schema_version`/`config_schema_sha256` are cross-checked bidirectionally; when `oauth_provider=true` is declared, verify the session has the OAuth callback channel enabled.
5. On handshake success, publish `ready`; if process exits before handshake completes (e.g., port race), host retries up to 3 times (50ms backoff); other failures become `handshake_failed`.

<a id="sec-app-a-3-5"></a>
#### 3.5 Shutdown, Crashes, and Lifecycle

**Plugin side** (`RunManagedPlugin` behavior):

* `PluginControl.Shutdown(force)`: synchronously calls `SetNotServing()` before replying (flips gRPC health to `NOT_SERVING`), replies immediately, then stops asynchronously:
  * `force == false`: bounded `GracefulStop` up to **5s**, then forced `Stop()`;
  * `force == true`: bounded graceful stop for **200ms**, then forced `Stop()` (allowing `ShutdownResponse` to flush).
* `SIGINT` / `SIGTERM`: identical to `force == false` (`NOT_SERVING` first, up to 5s).
* Bootstrap pipe read failure: triggers graceful shutdown.
* Exits with code `0` after graceful shutdown.

**Host side**:

* `ManagedSession.Close()` sends `Shutdown(force=false)` over the control connection (default grace 5s, `DefaultShutdownGrace`), waits within the grace window, then calls `ForceClose()` to terminate the process tree (Windows Job Object / Unix process group) and close connections.
* Policy revocation or force-stop paths may call `ForceClose()` immediately; plugins must never rely on "never exiting" to stay alive.
* Involuntary exits trigger exponential backoff restarts from `1s` up to `30s`; **5 crashes within 5 minutes** open the circuit breaker (`status: failed`, `error_code: circuit_open`), requiring admin restart.
* Before crash restart, the host re-reads `manifest.json` fail-closed; incompatibilities record `invalid_manifest` / `incompatible_host` and stop retrying.

**Data directory and logs**:

| Item | Rule |
|---|---|
| Persistent data | Env var `LUMICHERA_PLUGIN_DATA_DIR` = `<app_dir>/data/<plugin_id>`; host calls `os.MkdirAll` with `0o700` only when creating it (does not tighten permissions on existing dirs; OS/ACL semantics apply); preserved across upgrade, rollback, revocation, and uninstall |
| Package dir | `<app_dir>/expand/<plugin_id>`, replaced wholesale on upgrade/rollback and deleted on uninstall—**never write business data** |
| Logs | Write to `stdout` / `stderr`; host keeps the latest 200 lines (`GET /appstore/expand/logs/:id`). **Never** print session tokens, private keys, cert materials, or signed URLs |

<a id="sec-app-a-3-6"></a>
#### 3.6 Process-Level Health Check

Process health uses standard **`grpc.health.v1.Health`** (service name `""`):

* Set to `SERVING` once `GRPCPluginServer` starts serving;
* Immediately set to `NOT_SERVING` on shutdown signal (`Shutdown` RPC, `SIGINT`/`SIGTERM`, pipe error);
* Host `HealthMonitor` runs `ProbeManagedSession` (`Health.Check`, timeout = manifest `health.timeout_sec`, default 5s) over the control connection—**no HTTP probing**;
* Therefore `health.path` in manifests is explicitly forbidden (returns `ErrLegacyManagedArg` when `transport` is set); `health.interval_sec`, `timeout_sec`, and `ready_timeout_sec` remain active.

---

<a id="sec-app-a-4"></a>
### 4. Protocol Overview

<a id="sec-app-a-4-1"></a>
#### 4.1 Services and RPCs

The plugin process exposes these gRPC services (`package lumichera.plugin.storage.v1` / `lumichera.plugin.common.v1`, plus standard health):

| Service | RPC | Request → Response | Notes / Required Capability |
|---|---|---|---|
| `StorageInstance` | `GetCapabilities` | `GetCapabilitiesRequest` → `GetCapabilitiesResponse` | Plugin ID, version, `storage_protocol_version`, `storage_type`, `caps`, `oauth_provider`; `config_schema_version` / `config_schema_sha256` are verified bidirectionally and must match the packaged schema (currently `1` and a 64-char lowercase SHA-256) |
| `StorageInstance` | `CreateInstance` | `CreateInstanceRequest` → `CreateInstanceResponse` | Creates instance and returns capability snapshot and upload strategies |
| `StorageInstance` | `CloseInstance` | `CloseInstanceRequest` → `CloseInstanceResponse` | Releases instance; unknown handle succeeds idempotently |
| `StorageInstance` | `CheckInstance` | `CheckInstanceRequest` → `CheckInstanceResponse` | Calls driver `Health` to diagnose remote config errors independently |
| `StorageObject` | `PutObject` | **client streaming** `PutObjectRequest` → `PutObjectResponse` | First frame header + data frames; `mode` distinguishes `PUT` vs `PUT_STREAM` (`StreamPutter` only) |
| `StorageObject` | `GetObject` | `GetObjectRequest` → **server streaming** `GetObjectResponse` | First frame always header, then chunks; `offset < 0` from start, `length <= 0` to EOF |
| `StorageObject` | `Stat` | `StatObjectRequest` → `StatObjectResponse` | Returns `ObjectInfo` |
| `StorageObject` | `Exists` | `ExistsObjectRequest` → `ExistsObjectResponse` | Existence check |
| `StorageObject` | `Size` | `SizeObjectRequest` → `SizeObjectResponse` | Requires `Sizer` |
| `StorageObject` | `DeleteObject` | `DeleteObjectRequest` → `DeleteObjectResponse` | Idempotent single-object delete |
| `StorageObject` | `RenderThumbnail` | `RenderThumbnailRequest` → **server streaming** `GetObjectResponse` | Requires `ThumbRenderer`; header `content_type` = requested `format`, then chunks |
| `StorageMultipart` | `CreateMultipart` / `UploadPart`(stream) / `ListParts` / `CompleteMultipart` / `AbortMultipart` | See §6.2 | Requires `MultipartUploader` |
| `StorageFragment` | `CreateFragment` / `QueryOffset` / `UploadRange`(stream) / `AbortFragment` | See §6.3 | Requires `FragmentUploader` |
| `StorageOAuth` | `PushTokenUpdate` | `PushTokenUpdateRequest` → `PushTokenUpdateResponse` | Host pushes `REFRESH` / `CLEAR` to plugin |
| `StorageOAuthProvider` | `BuildAuthorizeURL` / `ExchangeCode` / `RefreshToken` | See `storage.proto` | Optional; generates authorization URL, exchanges code, and refreshes tokens without an instance; strictly paired with `GetCapabilities.oauth_provider=true` |
| `PluginControl` | `Describe` / `GetTransportStatus` / `VerifyTransport` / `Shutdown` | See `common.proto` | Process identity, transport status, rotation diagnostics, shutdown. `VerifyTransport` always returns `verified=false` on the production server (used only on temporary rotation listeners) |
| `grpc.health.v1.Health` | `Check` | `HealthCheckRequest` → `HealthCheckResponse` | Service `""`; `SERVING` / `NOT_SERVING` |
| `HostOAuth` (listener on host, not plugin) | `PersistToken` / `VerifyCallback` | See §10 | Plugin calls host's shared callback listener with session-scoped mTLS callback client |

`RunManagedPlugin` advertises full service names in `DescribeResponse.services` for `StorageInstance`, `StorageObject`, `StorageMultipart`, `StorageFragment`, `StorageOAuth`, `PluginControl`, and `grpc.health.v1.Health`. The host requires `StorageInstance`, `StorageObject`, `PluginControl`, and `grpc.health.v1.Health` during startup handshake.

> v1 has **no** `GET …/list` or `DELETE …/prefix` (nor any HTTP routes). Object listing and prefix deletion have been removed from the protocol.

<a id="sec-app-a-4-2"></a>
#### 4.2 Lifecycle Sequence

```mermaid
sequenceDiagram
    participant S as Supervisor
    participant P as Plugin Process
    participant H as Host Orchestrator (PluginManager)
    participant R as storage.Registry

    S->>S: Preflight (--check, etc.)
    S->>P: Launch --port <port> --bootstrap-stdin
    S->>P: Write INIT bootstrap frame over stdin (mTLS / session_token)
    P->>P: NewServerSession → NewGRPCPluginServer → listen 127.0.0.1:<port>
    S->>P: mTLS Describe / Health.Check(SERVING)
    S->>P: mTLS GetCapabilities (check protocol version & storage_type)
    H->>P: mTLS CreateInstance(handle, driver_type, settings…)
    P-->>H: caps / optional / multipart_strategy / fragment_strategy
    H->>R: Publish PluginProxy (static wrapper selected by optional)
    R-->>H: Business R/W calls instance RPCs via gRPC client
    S->>P: PluginControl.Shutdown (graceful)
    P-->>S: Reply immediately & set NOT_SERVING, exit cleanly ≤5s
```

<a id="sec-app-a-4-3"></a>
#### 4.3 Instance Handle Semantics (Important)

* `instance_handle` is a UUID generated by the host for a single publication generation; plugins treat it strictly as an opaque **key** and must not parse its contents.
* Duplicate `CreateInstance` with the same `handle` is idempotent: return the cached capability snapshot from the first build and **close** the newly built duplicate driver. The server instance table deduplicates concurrent builds and closes losers.
* Unknown `handle` on instance-level RPCs returns `ERROR_REASON_INSTANCE_NOT_FOUND`, gRPC `FailedPrecondition`, with `Stage = BEFORE_DRIVER` (server automatically attaches `ErrPreCommit`). The host performs a singleflight rebuild and retries once with a **new** `handle`.
* If the host sees a stale generation during initialization, it calls `CloseInstance` to release the handle.
* Resumable upload state (S3 `uploadId`, OneDrive/Google Drive `uploadUrl`) must live remotely/persistently—never in memory only—so uploads resume across handle rotations and process restarts.

<a id="sec-app-a-4-4"></a>
#### 4.4 Ephemeral Instances (Candidate Probing)

Handles with `CreateInstanceRequest.ephemeral == true` are used only for "probe before switch" connectivity/init checks:

* Plugins must auto-expire them after `ttl_seconds` (default 60; server sweeps every 5s); expired access returns `instance_not_found` (`FailedPrecondition` + `BEFORE_DRIVER`).
* **Ephemeral instances must never carry an `oauth_callback` lease**: the server rejects `ephemeral && oauth_callback != nil` with `ERROR_REASON_INVALID_ARGUMENT` (`InvalidArgument`) before invoking the driver builder.
* The host omits `refresh_token` in candidate probe `settings`; ephemeral handles never participate in OAuth writeback and must not rotate or overwrite the live `refresh_token`.
* Construction and `CheckInstance` for ephemeral instances must have **no remote write side effects**; defer remote folder/prefix creation until the first real write.

<a id="sec-app-a-4-5"></a>
#### 4.5 Wire Encoding of `settings` (`ConfigValue`)

`CreateInstanceRequest.settings` is `map<string, ConfigValue>`, preserving types recursively to avoid JSON float precision loss on `int64`:

| TOML/Go Type | `ConfigValue.kind` |
|---|---|
| `string` | `string_value` |
| `bool` | `bool_value` |
| `int`/`int32`/`int64`/`uint*` (within positive `int64`) | `int_value` |
| `float32`/`float64` | `double_value` |
| `[]any` / `[]string` | `list_value` (`ConfigList`) |
| `map[string]any` | `map_value` (`ConfigMap`) |
| `nil` | `null_value = EXPLICIT_NULL_VALUE` (distinct from unset) |

Go plugins' `GRPCPluginServer` handles `SettingsFromWire` ↔ `map[string]any`; unsupported values (overflowing `int64`, `time.Time`, etc.) fail `CreateInstance` with `InvalidArgument`.

---

<a id="sec-app-a-5"></a>
### 5. Handshake and Instance Initialization

<a id="sec-app-a-5-1"></a>
#### 5.1 `Describe` and `GetCapabilities`

`PluginControl.Describe` (served by `ServerSession`) returns:

```text
plugin_id / plugin_type / package_version / protocol_version / storage_protocol_version
transport_protocol="grpc" / transport_version="1" / transport_security="mtls"
services=[...] / session_id
```

The host verifies every field and checks that all required services appear in `services`. `VerifyTransport` always returns `verified=false` on the production server (used only for temporary listeners during rotation preparation).

`StorageInstance.GetCapabilities` returns:

```text
plugin_id, version, storage_protocol_version="1",
storage_type, caps, oauth_provider,
config_schema_version=1, config_schema_sha256="<64-hex-sha256>"
```

* Normalized `storage_type` must exactly match manifest `storage_type` (legacy fields `drivers`/`driver_caps` have been reserved and removed in `storage.proto`).
* `storage_protocol_version` must equal the manifest value (currently `"1"`).
* `caps` is an **informational** static capability preview; the host does not replace runtime capabilities with it; runtime capabilities come from `CreateInstanceResponse.caps`.
* When `oauth_provider` is `true`, the server must also register `StorageOAuthProvider` (`BuildAuthorizeURL` / `ExchangeCode` / `RefreshToken`), and the plugin schema must trigger the session OAuth callback channel (`auth_mode: "oauth"` or any field with `managed: "oauth"`), otherwise the handshake fails immediately.
* `config_schema_version` / `config_schema_sha256` (strict bidirectional verification enabled):
  * Return `config_schema_version` (currently `1`) and the 64-char lowercase hex `config_schema_sha256` of the raw UTF-8 LF `config.schema.json` bytes. The host verifies both sides during startup handshake and candidate validation; any mismatch or one-sided omission blocks `Ready`;
  * Go plugins handle this automatically via `ManagedPluginConfig.ConfigSchemaRaw` (`//go:embed`); cross-language plugins must embed or bundle the same LF `config.schema.json` and compute its raw-byte SHA-256.

<a id="sec-app-a-5-2"></a>
#### 5.2 `CreateInstance`

Request fields (`CreateInstanceRequest`):

| Field | Description |
|---|---|
| `instance_handle` | Host-generated handle; non-empty after trim or `InvalidArgument` |
| `driver_name` | Instance name (admin-chosen, used by routes/replicas) |
| `driver_type` | Driver type; trimmed/lowercased, must hit `Builders` or `Unsupported` |
| `root` | Driver root prefix semantics (object prefix / drive root folder) |
| `settings` | `ConfigValue` map from §4.5 (contains plaintext secrets); never log or write to package dir |
| `binding_generation` / `runtime_generation` | Host binding and runtime generations for diagnostics/OAuth leases |
| `ephemeral` / `ttl_seconds` | Ephemeral handle flag and TTL (default 60s) |
| `oauth_callback` | `OAuthCallbackLease` (only for non-ephemeral instances on callback-capable sessions; see §10) |

Response fields (`CreateInstanceResponse`):

```text
instance_handle, driver_type, caps, optional,
multipart_strategy?, fragment_strategy?
```

Server behavior (built into Go SDK; non-Go implementations must replicate):

* `settings` decode failure → `InvalidArgument`.
* `driver_type` missing from `Builders` → `Unsupported`; builder errors map via wrapped sentinels (see §9).
* Duplicate `handle` → returns existing snapshot and closes the extra built driver.
* Ephemeral instance + non-nil `oauth_callback` → `InvalidArgument`.
* Non-ephemeral `oauth_callback`: `callback_token` required; `endpoint` must match the session's authenticated callback endpoint (normalized address + server identity), or `InvalidArgument` (`INVALID_ARGUMENT`, `BEFORE_DRIVER`).
* Extra built instances on insert failure/race must be closed. Creating instances after shutdown returns `CLOSED` (`Unavailable`).
* `optional` is derived by asserting interfaces on `Driver`:

| `optional` Field | Interface | Endpoint |
|---|---|---|
| `stream_putter` | `StreamPutter` | `PutObject` mode=`PUT_STREAM` |
| `multipart_uploader` | `MultipartUploader` | `StorageMultipart` |
| `fragment_uploader` | `FragmentUploader` | `StorageFragment` |
| `thumb_renderer` | `ThumbRenderer` (when `AllowThumbRender` is not false) | `RenderThumbnail` |
| `sizer` | `Sizer` | `Size` |

**Declare means implement**: the host statically picks one of 32 Go interface wrapper combinations from `optional`; any capability marked true must actually work or fast paths fail. Unimplemented RPCs called manually return `Unsupported` (`Unimplemented`), and `RenderThumbnail` returns `THUMB_UNSUPPORTED`.

**Zero-RPC part sizing**: `multipart_strategy` / `fragment_strategy` are cached by the host; `MultipartPartSize` / `FragmentPartSize` execute purely in memory via `UploadStrategy.ComputePartSize`.

<a id="sec-app-a-5-3"></a>
#### 5.3 `CheckInstance` and `CloseInstance`

* `CheckInstance`: looks up handle (missing returns `INSTANCE_NOT_FOUND` + `BEFORE_DRIVER`), calls `driver.Health(ctx)`, maps errors per §9. Used to diagnose remote config errors independently after init or in ops.
* `CloseInstance`: removes and closes the instance; **unknown handle succeeds idempotently** (empty response). Subsequent instance RPCs on the closed handle return `INSTANCE_NOT_FOUND`.

---

<a id="sec-app-a-6"></a>
### 6. Data-Plane Semantics

<a id="sec-app-a-6-1"></a>
#### 6.1 Single-Object Read/Write

| RPC | Host Calling Pattern | Plugin Requirement |
|---|---|---|
| `PutObject` (`mode=PUT_MODE_PUT`) | Client streams 256 KiB chunks; known length declares `size` in header, unknown length is staged by host in `storage.TempDir()` then sent with known length; empty object sends header (`size=0` or omitted) then half-closes | Read body per header `size` (default `-1` unknown), make object visible atomically upon completion; server checks actual bytes against declared size and returns `PutObjectResponse.size` |
| `PutObject` (`mode=PUT_MODE_PUT_STREAM`) | Used only when `optional.stream_putter=true`; requires explicit `size` in header; non-rewindable continuous stream | Must not spool the entire object to disk just to do a single PUT; upload sequentially per driver's own chunking rules |
| `GetObject` | Unary request with `instance_handle`, `key`, `offset`, `length`; response stream always sends header first (even for empty objects), then chunks | Strictly honor `[offset, offset+length)`; `offset<0` from start, `length<=0` to EOF; **send response header frame first before streaming body** |
| `Stat` | Read-only metadata | Return `ObjectInfo`; missing object must return `os.ErrNotExist` semantics |
| `Exists` | Existence check | Missing object returns `false, nil`, not an error |
| `DeleteObject` | Idempotent delete | Missing object may return success or `NOT_EXIST` (host treats both as success); do not return `Internal` |
| `RenderThumbnail` | `key`, `width`, `format` | Stream image bytes; set header `content_type` to `format` |

`ObjectInfo` fields: `key`, `size`, `mod_time_unix` (Unix **seconds**), `etag` (empty string when unavailable).

<a id="sec-app-a-6-2"></a>
#### 6.2 Multipart Sessions (S3-like: `MultipartUploader`)

* `MultipartPartSize(size)`: returns `0` when `size <= 0` (no resumable session); otherwise part size for this object. The host computes this locally from `multipart_strategy` with **no RPC**; plugins still implement it to supply bucket strategy defaults and support static drivers/unit tests.
* `CreateMultipart`: creates a remote session and returns `upload_id`. The host creates one only when no valid local session exists; plugins must tolerate multiple open sessions for the same object and resume accurately by `upload_id`.
* `UploadPart`: client streaming; first frame `UploadPartHeader` (`instance_handle`, `key`, `upload_id`, `part_number`, optional `size`), followed by chunks; `part_number` is 1-based; returns `etag` (no surrounding quotes). If `size` is set, the server must verify exact byte count or return `InvalidArgument`.
* `ListParts`: returns `repeated UploadPart` (`number`, `etag`, `size`); the host computes `NextPartNumber` from contiguous completed parts.
* `CompleteMultipart` / `AbortMultipart`: idempotent `Complete` retries are recommended to succeed when the target object already exists with matching size; `Abort` should succeed for missing sessions.
* Expired/gone session (remote NoSuchUpload / 404) → return `ErrUploadSessionGone` (see §9) so the host recreates the session instead of treating it as an empty object.

<a id="sec-app-a-6-3"></a>
#### 6.3 Fragment Uploads (OneDrive / Google Drive-like: `FragmentUploader`)

* `CreateFragment` → `upload_url` and `expire_unix` (Unix seconds, 0 if unknown). `upload_url` must be a stable token the plugin can resolve again (do not rely on short in-memory IDs).
* `QueryOffset` (with `upload_url`) → `next` (next byte offset) and `expire_unix`.
* `UploadRange`: client streaming; first frame `UploadRangeHeader` (`instance_handle`, `upload_url`, `start`, `end`, `total`), followed by raw byte chunks.
  * `total >= 0`, `start >= 0`, `start <= end < total`, otherwise `InvalidArgument`.
  * Expected bytes `want = end - start + 1`; the server **buffers the full range in memory** (not a single gRPC frame; each frame still obeys the 4 MiB cap and the host sends 256 KiB frames) before calling `PutFragmentRange`.
  * Max range size is `max(default_part_size, min_part_size, max_part_size)` from the instance strategy, capped at **1 GiB** (`MaxFragmentBytes`) if unset or larger; exceeding it returns `InvalidArgument` with `PluginError.field = "fragment_size"`.
  * Total bytes must equal `want` exactly (short or extra returns `InvalidArgument`); returns `done` (entire object finished) and `expire_unix`.
* `AbortFragment` (with `upload_url`): aborts session; idempotent success recommended when missing.
* Drivers enforce alignment (e.g., OneDrive 320 KiB, Google Drive 256 KiB); the host does not align for drivers. Expired/missing sessions return the corresponding §9 reason so the host rebuilds them.

<a id="sec-app-a-6-4"></a>
#### 6.4 Server-Side Thumbnails (`ThumbRenderer`)

* The host calls `RenderThumbnail` only when `optional.thumb_renderer == true`.
* Returns raw image byte stream; `format` is e.g. `avif` / `webp` / `jpg`, echoed in header `content_type`.
* Exceeds synchronous render limit → `ErrThumbTooLarge` (`ResourceExhausted` + `THUMB_TOO_LARGE`); host falls back to local generation logging only the reason.
* No render capability → do not declare it; if unrenderable at runtime, return `ErrThumbUnsupported` (`Unimplemented` + `THUMB_UNSUPPORTED`); host silently falls back to local generation.
* Other render failures (Unauthenticated/5xx, etc.) also fall back locally with a logged reason; avoid turning normal unrenderable assets into noisy 500s.
* Thumbnails **always land in the host's local cache**; plugins only return bytes.

<a id="sec-app-a-6-5"></a>
#### 6.5 Read-Only Guarantee for Candidate Instances

`ephemeral=true` instances are used to build the driver, run `CheckInstance`, sample `Stat` on existing objects, and check whether open `Multipart`/`Fragment` sessions can resume. Construction and health checks must have **no write side effects**; defer remote folder/bucket-prefix creation until the first real write.

---

<a id="sec-app-a-7"></a>
### 7. Streaming Frame Protocol and Protobuf Contract

<a id="sec-app-a-7-1"></a>
#### 7.1 Frame Structure and Rules

All streaming RPCs use `oneof frame { XxxHeader header = 1; bytes chunk = 2; }`:

| RPC | Frame Message | First Frame | Subsequent Frames | Termination |
|---|---|---|---|---|
| `PutObject` | `PutObjectRequest` | Must be `PutObjectHeader` (once only) | `chunk` only | Client half-close (`CloseAndRecv`) → `PutObjectResponse` |
| `UploadPart` | `UploadPartRequest` | Must be `UploadPartHeader` | `chunk` only | Same → `UploadPartResponse` |
| `UploadRange` | `UploadRangeRequest` | Must be `UploadRangeHeader` | `chunk` only | Same → `UploadRangeResponse` |
| `GetObject` | `GetObjectResponse` | Server always sends `GetObjectHeader` first (even if empty) | `chunk` only | Server returns normally → client reads EOF |
| `RenderThumbnail` | `GetObjectResponse` | Server always sends `GetObjectHeader` (`content_type=format`) | `chunk` only | Same |

Rules:

* Missing first-frame header, duplicate header, `chunk` before header, or actual byte count mismatching declared `size` all return `InvalidArgument`.
* `size` semantics: `PutObjectHeader.size` / `UploadPartHeader.size` are `optional int64`; omitted means unknown length (`-1`, allowed for plain `PUT` only), explicit `0` means empty object, negative is invalid. `PUT_MODE_PUT_STREAM` requires explicit `size`.
* Side-effect tagging on streaming writes: the server passes received bytes to the driver. **If the driver fails after consuming any byte (`count > 0`) or during final drain**, the server joins `ErrPostCommit` and `ErrSideEffectUncertain` (`Stage = AFTER_DRIVER`, `side_effect_uncertain = true`). Failures before any byte is consumed preserve the original error (possibly `BEFORE_DRIVER`). Drivers should not cancel remote sessions internally (leave transient retries/resumes to upper layers).
* Client stream end boundary: the generated client calls `CloseAndRecv()` when `stream.Send` returns `io.EOF` to retrieve the real gRPC status (`decodeSendError`), so servers must report failures via **non-OK gRPC status + `PluginError` details** rather than dropping connections. Unexpected frame ordering or missing response headers are classified as `ErrPluginUnavailable` (protocol violation).
* Recommended chunk size: both sides of the host use **256 KiB** (`UploadChunkSize` / `TransferChunkSize`). Custom implementations must ensure every `bytes` field plus protobuf overhead stays under **4 MiB**, or gRPC rejects it with bare `ResourceExhausted` (treated as plugin unavailable per §9.4).

<a id="sec-app-a-7-2"></a>
#### 7.2 Protobuf Contract and Serialization Notes

* Definitions live in [storage.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) and [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto); Go generated files live in `src/proto/plugin/{storage,common}/v1/*.pb.go`.
* Wire format is **protobuf binary only**; legacy Wire JSON struct-tag compatibility no longer applies.
* Zero-value enums are invalid and must be set explicitly: `PutMode` (`PUT_MODE_UNSPECIFIED` rejected), `OAuthUpdateAction`, `CallbackVerifyScope`, `BootstrapAction`, etc.
* `ConfigValue` preserves explicit `null` (`EXPLICIT_NULL_VALUE`) and 64-bit integer precision; `TokenSnapshot.expires_in` / `ext_expires_in` are `int32`, `acquired_at_unix` is `int64`; `ObjectInfo.mod_time_unix` is Unix seconds; `UploadPart` holds `number`/`etag`/`size`.
* Errors use standard gRPC `status` + `commonv1.PluginError` detail (see §9), never JSON bodies. Non-Go or hand-written gRPC servers must attach this detail.
* The legacy HTTP prototype (`PluginServer` in `plugin_server.go`, old `WireError` constants in `plugin_protocol.go`) remains only for historical unit tests and is unused by `RunManagedPlugin` and the new host; new plugins must not expose REST endpoints.

---

<a id="sec-app-a-8"></a>
### 8. Optional Capabilities and Multipart/Fragment Strategy

<a id="sec-app-a-8-1"></a>
#### 8.1 Capability Flags (`Caps`)

| Field | Meaning | Host Behavior When False |
|---|---|---|
| `range_read` | Backend supports efficient range reads | Still passes `offset`; driver seeks internally after materializing |
| `append` | Supports append writes | Degrades to "read all + rewrite" |
| `atomic_move` | Supports atomic rename | HLS segments write directly to final key |
| `local_path` | Object is a local file whose real path can go to vips/ffmpeg | Must support `Materialize` to a local file |

**Plugin drivers must set `LocalPath` to `false`**. Local directories use the host built-in `local` driver.

<a id="sec-app-a-8-2"></a>
#### 8.2 Optional Interfaces and Host Wrappers

| Interface | Methods | RPC |
|---|---|---|
| `StreamPutter` | `PutStream` | `PutObject` (`mode=PUT_MODE_PUT_STREAM`) |
| `MultipartUploader` | `MultipartPartSize` / `CreateMultipart` / `UploadMultipartPart` / `ListMultipartParts` / `CompleteMultipart` / `AbortMultipart` | `StorageMultipart` RPCs |
| `FragmentUploader` | `FragmentPartSize` / `CreateFragmentSession` / `QueryFragmentOffset` / `PutFragmentRange` / `AbortFragmentSession` | `StorageFragment` RPCs |
| `ThumbRenderer` | `RenderThumb` | `RenderThumbnail` |
| `Sizer` | `Size` | `Size` |

Host `WrapPluginProxy` generates 32 static interface combinations from `optional`. `MultipartPartSize` / `FragmentPartSize` run **purely locally** on the host using the strategy—never over RPC—though plugins still implement them for build-time strategy and unit tests.

<a id="sec-app-a-8-3"></a>
#### 8.3 Upload Strategy Fields

| Field | Meaning | Example |
|---|---|---|
| `algorithm` | Strategy version identifier | `s3_v1` / `onedrive_v1` / `googledrive_v1` |
| `simple_upload_max_size` | ≤ threshold skips resumable session (returns 0) | OneDrive `4 MiB` |
| `default_part_size` | Default part size | S3 `16 MiB` |
| `min_part_size` / `max_part_size` | Part size lower/upper bounds | S3 `5 MiB` / `5 GiB` |
| `alignment` | Alignment granularity | OneDrive `320 KiB`, Google Drive `256 KiB` |
| `max_parts` | Maximum part count | S3 `10000` |

Host `ComputePartSize` order: threshold short-circuit → default → scale up for `max_parts` → raise to `min_part_size` → align up to `alignment` → clamp to `max_part_size` (aligned down).

Transport-related caps:

* **Single gRPC message** max is 4 MiB (including protobuf overhead); host chunks at 256 KiB, so strategy part sizes are not bound by the frame limit, but custom clients must keep each `chunk` frame < 4 MiB.
* **Single `UploadRange` payload** is buffered wholly in plugin server memory before calling `PutFragmentRange`; max allowed range is `max(default_part_size, min_part_size, max_part_size)` (unset fields count as `0`; if `0` or > `1 GiB`, clamped to `1 GiB`). Exceeding returns `InvalidArgument` (`field=fragment_size`). Choose sensible part sizes to avoid memory pressure.

---

<a id="sec-app-a-9"></a>
### 9. Error Model

<a id="sec-app-a-9-1"></a>
#### 9.1 Wire Error Structure

Failures return a gRPC `status` and **must** attach `commonv1.PluginError` in status details:

| `PluginError` Field | Description |
|---|---|
| `reason` | Stable business reason (`ErrorReason` enum; zero value `UNSPECIFIED` forbidden) |
| `message` | Sanitized displayable summary, max 512 bytes; never include keys, tokens, signed URLs, or config bodies |
| `stage` | `EXECUTION_STAGE_UNSPECIFIED` / `BEFORE_DRIVER` / `AFTER_DRIVER` |
| `side_effect_uncertain` | Streaming write may already have caused remote side effects |
| `field` | Config/request field path for field-level errors (e.g., `fragment_size`, custom setting key) |

Go plugins usually just wrap `storage` sentinels; `GRPCPluginServer`'s `PluginStatusError` attaches the detail automatically:

* `ErrNotExist`, `ErrUnsupported`, `ErrThumbUnsupported`, `ErrThumbTooLarge`, `remote.ErrUnreachable`, `ErrClosed`, `context.Canceled`, `context.DeadlineExceeded`, `ErrUploadSessionGone`, `ErrInstancePendingAuth`, `ErrInvalidRequest` map per table below;
* Custom `*WireCodedError` (`invalid_argument`, `conflict`, `unauthorized`, `permission_denied`) map by `Code` and copy `Field` into `PluginError.Field` if set;
* `PluginFieldError` (or `storage.FieldError(field, err)`) writes `Field` into details;
* Everything else maps to `ERROR_REASON_INTERNAL` + `codes.Internal`.

<a id="sec-app-a-9-2"></a>
#### 9.2 Mapping Table

| `ErrorReason` | gRPC Status Code | Host Sentinel (`errors.Is`) | Meaning |
|---|---|---|---|
| `NOT_EXIST` | `NotFound` | `ErrNotExist` (`os.ErrNotExist`) | Object does not exist |
| `INSTANCE_NOT_FOUND` | `FailedPrecondition` | `ErrInstanceNotFound` | Instance handle missing (triggers host re-init) |
| `UPLOAD_SESSION_GONE` | `FailedPrecondition` | `ErrUploadSessionGone` | Upload session expired; recreate |
| `PENDING_AUTH` | `FailedPrecondition` | `ErrInstancePendingAuth` | OAuth drive awaiting authorization |
| `THUMB_TOO_LARGE` | `ResourceExhausted` | `ErrThumbTooLarge` | Exceeds sync render limit (fallback local) |
| `THUMB_UNSUPPORTED` | `Unimplemented` | `ErrThumbUnsupported` | No server-side render (silent fallback local) |
| `UNSUPPORTED` | `Unimplemented` | `ErrUnsupported` | Operation/capability unsupported |
| `BACKEND_UNREACHABLE` | `Unavailable` | `remote.ErrUnreachable` | **Remote backend** unreachable (not plugin process) |
| `CLOSED` | `Unavailable` | `ErrClosed` | Driver/connection released |
| `CANCELED` | `Canceled` | `context.Canceled` | Client canceled |
| `DEADLINE_EXCEEDED` | `DeadlineExceeded` | `context.DeadlineExceeded` | Timeout |
| `INVALID_ARGUMENT` | `InvalidArgument` | — (`WireCodedError` code=`invalid_argument`) | Invalid arg/request/capability |
| `CONFLICT` | `Aborted` | — (`conflict`) | State conflict |
| `UNAUTHORIZED` | `Unauthenticated` (`PermissionDenied` for authz) | — (`unauthorized` / `permission_denied`) | Unauthenticated / unauthorized |
| `INTERNAL` | `Internal` | — (`internal`) | Other internal error |
| `UNSPECIFIED` | — | — | Forbidden; host treats as no business detail |

<a id="sec-app-a-9-3"></a>
#### 9.3 `Stage`, Field Pinpointing, and Side-Effect Semantics

* `PluginStatusError` computes `stage` as:
  * Error chain contains `ErrSideEffectUncertain` or `ErrPostCommit` → `AFTER_DRIVER`, setting `side_effect_uncertain=true` only when `ErrSideEffectUncertain` is present.
  * Else if it contains `ErrPreCommit`, or mapped `reason == INVALID_ARGUMENT` → `BEFORE_DRIVER`.
  * Otherwise `UNSPECIFIED`.
* Pre-driver validation errors are auto-wrapped by the server: unknown handle gets `ErrPreCommit + ErrInstanceNotFound`; empty handle/type, invalid `put mode`, duplicate header, declared-length mismatch all get `INVALID_ARGUMENT` (`BEFORE_DRIVER`).
* Streaming writes (`PutObject` / `UploadPart`) failing after bytes were consumed or during drain return `errors.Join(err, ErrPostCommit, ErrSideEffectUncertain)` → `AFTER_DRIVER` + `side_effect_uncertain=true`. **The host never treats these as safe-to-retry pre-commit failures**; mechanical retry inspects `Stage` (§9.5), and upper layers assume remote side effects may have occurred.
* To pinpoint a form field on config validation errors, return `storage.FieldError("settings.endpoint", err)` (or `&storage.WireCodedError{Code: storage.WireErrInvalidArgument, Field: "settings.endpoint", Message: "..."}` / `&PluginFieldError{}`). Non-empty `Field` errors from `CreateInstance` or `CheckInstance` (`Health`) map uniformly to HTTP `400 InvalidSetting` (with `Code`/`Field`/`Rule`/`Detail`) on both `PUT /storage/drivers/:name` and `POST /storage/drivers/:name/testconfig`.
* Drivers returning `ErrPostCommit`/`ErrSideEffectUncertain` (e.g., remote write succeeded before local finalization failed) should wrap them explicitly to avoid retries.

<a id="sec-app-a-9-4"></a>
#### 9.4 Bare Status Codes and Missing Details (Important)

When **no `PluginError` detail is present or `reason == UNSPECIFIED`**, `DecodePluginError` falls back by status code:

| Bare Status Code | Host Classification |
|---|---|
| `NotFound` | `ErrNotExist` |
| `Canceled` / `DeadlineExceeded` | Matching context error |
| `Unauthenticated` | `WireCodedError{unauthorized}` |
| `PermissionDenied` | `WireCodedError{permission_denied}` |
| `Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted` | **`ErrPluginUnavailable`** (treated as missing service / transport or quota issue; **must not** masquerade as a business error) |
| Others | `WireCodedError{internal}` |

Therefore non-Go or hand-written gRPC servers **must** attach `PluginError` details; Go plugins must not bypass `PluginStatusError` with bare `status.Error(...)`, or `Unsupported` becomes "plugin unavailable" and `BACKEND_UNREACHABLE` breaks replica fallback.

Likewise, **never use `Unavailable` for internal plugin bugs** (use `Internal`). `BACKEND_UNREACHABLE` (`Unavailable` + `reason=BACKEND_UNREACHABLE`) means the remote backend is unreachable and drives replica fallback and deferred promotion. Lifecycle sentinels (`ErrPluginStarting` / `ErrPluginOffline` / `ErrPluginUnavailable` / `ErrPluginPolicyBlocked` / `ErrPluginDraining` / `ErrInstanceNotFound` / `ErrInstancePendingAuth`) are recognized by `IsDeferrableError` and do not trigger the 30-minute failure cooldown.

`ErrNotExist` must use `os.ErrNotExist` semantics; invented string errors map to `Internal`, turning "not found" into a fault.

<a id="sec-app-a-9-5"></a>
#### 9.5 Retries and Idempotency

The host handles pre-driver missing handles via `grpcCall(ctx, replayable, fn)`: only when `errors.Is(err, ErrInstanceNotFound)` and `Stage` is not `AFTER_DRIVER` (`BEFORE_DRIVER` or `UNSPECIFIED`; conservatively allowed when untyped) does it perform a singleflight rebuild and **retry once**.

| RPC | Auto-Retry Once on Pre-Driver `instance_not_found`? |
|---|---|
| `CheckInstance` (Health), `Stat`, `Exists`, `Size`, `DeleteObject`, `CreateMultipart`, `ListParts`, `CompleteMultipart`, `AbortMultipart`, `CreateFragment`, `QueryOffset`, `AbortFragment`, `UploadRange` | **Yes** (`replayable=true`; range bytes are buffered in host memory) |
| `GetObject`, `RenderThumbnail` | **Yes** (only before first header frame / reader handed to caller) |
| `PutObject` (plain `PUT`) | Only when host holds a rewindable temp file (**unknown-length** `Put` staged first); known-length direct streams do not retry |
| `PutObject` (`PUT_MODE_PUT_STREAM`), `UploadPart` | **No** (non-rewindable stream, `replayable=false`) |

Therefore all retryable RPCs should be idempotent where possible:

| RPC | Recommendation |
|---|---|
| `CompleteMultipart` | Succeed when target object already exists with matching size |
| `AbortMultipart` / `AbortFragment` | Succeed when session does not exist |
| `DeleteObject` | Succeed or return `NOT_EXIST` when missing (both treated as success) |
| `CreateMultipart` / `CreateFragment` | Allow creating duplicate sessions (host deduplicates locally; old sessions cleaned by abort or TTL) |
| `UploadRange` | Overwrite `[start,end]` idempotently without duplicating bytes or erroring on length |
| `GetObject` / `RenderThumbnail` long streams | Retried only before header frame; mid-body disconnects resume via Range reads |

---

<a id="sec-app-a-10"></a>
### 10. OAuth Loopback Writeback and Active Push

The host enables session callback credentials based on the plugin package's config schema. Declaring `auth_mode: "oauth"` or any field with `managed: "oauth"` enables it. A plugin also needs to declare `oauth_provider` in `GetCapabilities` and implement authorization URL generation and code exchange to integrate with the host's generic browser authorization flow.

<a id="sec-app-a-10-1"></a>
#### 10.1 Callback Lease and Transport

* The shared callback listener is a **loopback mTLS gRPC service** (`HostOAuth`) started by the host—not an HTTP callback. Eligible plugin sessions receive a per-session `callback_client_credential` (role `callback-client`) and `callback_endpoint` (address, server identity `callback-server`, trust root PEM) in the `INIT` bootstrap frame. The listener registers an independent root and generation per session, binding session identity on first writeback.
* Non-ephemeral `CreateInstanceRequest.oauth_callback` carries `OAuthCallbackLease`:

| Field | Description |
|---|---|
| `callback_token` | Host-generated lease token (required, non-empty) |
| `auth_generation` / `token_version` | Authorization generation and token version |
| `endpoint` | `commonv1.CallbackEndpoint`; must match the session's authenticated callback endpoint (address + server identity), else `CreateInstance` rejects with `InvalidArgument` (`INVALID_ARGUMENT`, `BEFORE_DRIVER`) |

* **Ephemeral instances (`ephemeral=true`) never receive a lease**; rejected immediately by the server. Candidate probes also omit `refresh_token`.
* Go SDK: construct `storage.NewPluginOAuthWriteback(pluginID, req, nil)` inside your builder (refer to `main.go` in the standalone OneDrive plugin repository `lumichera_storage_onedriver`; the host repository no longer bundles the OneDrive plugin entrypoint); `GRPCPluginServer` injects the session's mTLS callback channel into `req.CallbackWriter`. Bypassing the SDK with a bare loopback address and no `CallbackWriter` returns `ErrOAuthWritebackRequiresGRPC`—falling back to HTTP is **forbidden**.
* Go plugins **do not hand-write** callback dialing, cert rotation, or trust updates; `plugintransport.ServerSession` handles `ROTATE_*` / `UPDATE_CALLBACK_TRUST` frames and runs read-only `VerifyCallback` probes (failures are logged as diagnostics for the host to act on).

<a id="sec-app-a-10-2"></a>
#### 10.2 Writeback RPC (`HostOAuth.PersistToken`)

After refreshing a token, plugins must **persist before publish** via `HostOAuth.PersistToken` (mTLS with session `callback-client` cert):

Request `PersistTokenRequest`:

```text
plugin_id, runtime_generation, instance_handle, driver_name,
binding_generation, auth_generation, token_version,
update_id, callback_token, token(TokenSnapshot)
```

Response `PersistTokenResponse`: `accepted`, `token_version`.

The host verifies these in order, persists on success, increments `token_version` by 1, and returns `accepted=true, token_version=<new>`:

1. `callback_token` matches the active lease (constant-time compare);
2. `plugin_id` matches the client certificate identity;
3. `runtime_generation`, `instance_handle`, `driver_name`, and `binding_generation` match the lease;
4. On first writeback, bind the lease to the current session; subsequent writebacks must come from the same session;
5. Lease must still be the active lease for this instance with matching handle and runtime generation;
6. `auth_generation` matches the current authorization generation;
7. **Idempotent replay**: duplicate `update_id` within the same lease returns the already-committed `token_version`;
8. `token_version` matches the current version.

Error mapping (gRPC status codes):

| Host Internal Code | gRPC Status Code | Meaning |
|---|---|---|
| `invalid_token` | `Unauthenticated` | Invalid lease token |
| `session_mismatch` | `PermissionDenied` | Lease bound to another session or cert identity mismatch |
| `stale_generation` / `stale_handle` / `stale_auth_generation` / `stale_token_version` | `FailedPrecondition` | Stale generation/handle/auth gen/version conflict |
| `invalid_payload` (incl. missing `update_id` or `access_token`) | `InvalidArgument` | Missing payload fields |
| `persist_failed` or host internal 5xx | `Internal` | Persistence failure |
| Others | `Aborted` | General rejection |

Plugin writeback client (`PluginOAuthWriteback.PersistBeforePublish`) retry rules:

* Generate a unique `update_id` per refresh; up to 3 attempts (waiting `150ms * attempt` before attempts 2 and 3), **reusing the same `update_id` on retries**.
* **Retryable** (allowlist): `Unavailable`, `DeadlineExceeded`, `Internal`, `ResourceExhausted`.
* **Explicit rejections—abort immediately and never publish new token**: `Unauthenticated`, `PermissionDenied`, `InvalidArgument`, `FailedPrecondition`, `Aborted`, `OAuthWritebackRejected`, plus fatal local errors like `ErrOAuthWritebackRequiresGRPC` / `ErrSessionClosed` / `ErrCallbackNotConfigured`.
* Without a success response (including context cancellation), treat the token as unpersisted and never use it for subsequent requests.

<a id="sec-app-a-10-3"></a>
#### 10.3 Active Host Push (`StorageOAuth.PushTokenUpdate`)

When a user re-authorizes or clears credentials, the host calls `StorageOAuth.PushTokenUpdate`:

```text
instance_handle, action(REFRESH|CLEAR), auth_generation, token_version, token?
```

* Zero-value `UNSPECIFIED` action is rejected (`InvalidArgument`).
* Called only when the driver implements `PluginOAuthUpdater.ApplyOAuthUpdate`; otherwise returns no-op success.
* Plugins must reject **out-of-order and conflicting actions**: smaller `auth_generation`, smaller `token_version` in the same generation, or same generation & version with a different action (`refresh` vs `clear`) must return `&storage.WireCodedError{Code: storage.WireErrConflict}` (`ERROR_REASON_CONFLICT` + gRPC `Aborted`), never silently succeed. Reference drivers do this whenever `storage.IsStaleOAuthPush` or `PluginOAuthWriteback.TryAdvanceFromHostPush` fails.
* `action=clear` must wipe in-memory tokens and refresh state. The host sets a proxy gate before sending `clear` so external callers see `pending_auth`; built-in reference drivers return package-local `ErrTokenUnavailable` while the host gate owns `PENDING_AUTH`. New drivers are encouraged to also return `ErrInstancePendingAuth` (`PENDING_AUTH` + `FailedPrecondition`) as defense in depth.
* Pushes advance auth generation/token version, causing late writebacks from old sessions to be rejected with `stale_auth_generation` / `stale_token_version`.

<a id="sec-app-a-10-4"></a>
#### 10.4 Prohibited Actions

* Never pass `refresh_token` to ephemeral candidate instances or write back from them.
* Never expose an OAuth callback listener inside the plugin process; callbacks live only on the host's shared mTLS listener.
* Never persist tokens to the package directory; the host persists them under `[storage.drivers.<name>.settings]`.
* Never publish a new token snapshot before `PersistToken` confirms persistence.
* Never write private keys, cert materials, `callback_token`, or session tokens into logs or error messages.

---

<a id="sec-app-a-11"></a>
### 11. Concurrency, Streaming, and Resource Constraints

1. **Single-message limit**: gRPC send/receive limit is 4 MiB (`plugintransport.MaxMessageSize`). Host chunks uploads and downloads/thumbnails at 256 KiB; custom implementations must keep every `chunk` frame (including protobuf overhead) well below 4 MiB, or gRPC rejects it with bare `ResourceExhausted` (classified as `ErrPluginUnavailable`).
2. **Connection parameters**: keepalive time 30s / timeout 10s / server min ping interval 10s allowing pings without active streams; initial stream window 1 MiB, connection window 16 MiB. Host disables env proxies on loopback dial.
3. **Flow control and backpressure**: `PutObject` / `UploadPart` stream as bytes arrive (`UploadRange` is the exception: buffers full range in memory before calling driver); `GetObject` / `RenderThumbnail` send header first then stream body. Never buffer whole GB-scale objects in memory.
4. **Cancellation and deadlines**: every RPC must honor `stream.Context()` / `ctx`; closing a download stream cancels the RPC and must promptly release remote readers. Map cancel/deadline to `CANCELED` / `DEADLINE_EXCEEDED`; never swallow `context.Canceled`.
5. **In-flight tracking and draining**: host tracks in-flight count until proxy reader `Close()`; rebind/upgrade/revocation drains in-flight requests first, then `ForceCancel` cancels the root context. Plugins must never hang ignoring cancellation.
6. **Concurrency**: concurrent calls to the same instance must be safe; avoid cross-request mutable state outside session maps.
7. **Memory and disk**:
   * Plain unknown-length `Put` is staged by the host in `storage.TempDir()`; `PUT_MODE_PUT_STREAM` must stream per driver chunking rules without spooling the whole object to disk/memory.
   * `UploadRange` buffers the entire range (`want = end-start+1`) in server memory, capped by the strategy maximum (§6.3) and hard-capped at 1 GiB; size ranges reasonably.
   * Control RPCs (`settings`, etc.) also obey the 4 MiB single-message cap.
8. **Data and config sizing**: never log sensitive `settings` values or include config bodies/cert materials in error `message`.

---

<a id="sec-app-a-12"></a>
### 12. Packaging, Registration, and Integration

<a id="sec-app-a-12-1"></a>
#### 12.1 Build and Self-Check

Build from the plugin repository root, then run `--check`. The following example uses a Go plugin with in-repo `vendor/`:

- **Linux / macOS**:

```sh
CGO_ENABLED=0 go build -mod=vendor -trimpath -ldflags "-s -w" -o storage-plugin-acme .
./storage-plugin-acme --check
```

- **Windows (PowerShell)**:

```powershell
$env:CGO_ENABLED = "0"
go build -mod=vendor -trimpath -ldflags "-s -w" -o storage-plugin-acme.exe .
.\storage-plugin-acme.exe --check
```

* `--check` must exit `0` and output (including `config_schema_version=1`):

```text
ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

* `--check` does not read stdin, listen on ports, or access remote backends.
* For multi-platform releases, cross-compile per platform (e.g., `GOOS=linux GOARCH=amd64`) and verify process-tree cleanup and real plugin execution on each platform before declaring it in manifest `compatibility`.
* See §1.1 for standalone repo module setup.

<a id="sec-app-a-12-2"></a>
#### 12.2 ZIP Package

* Allows at most one top-level wrapper directory; must contain `manifest.json` and the executable matching `runtime.command` (relative to package root); a Storage package must also include the exact UTF-8 LF file referenced by `config_schema` at that relative path, 100% byte-identical to embedded binary bytes.
* Download and extracted total size cap: **512 MiB**; entry count cap: **10,000**; symlinks, absolute paths, and traversal are forbidden.
* During install staging, the host runs strict `LoadManifestConfigSchema` validation (rejecting missing, escaped, symlinked, > 32 KiB, or invalid schemas before replacing the old version) and atomically backfills old schema protection snapshots onto existing bound instances before overwriting the old Catalog record.
* Manifest `id` / `type` / `version` / `mode` / `storage_type` / `storage_protocol_version` / `transport` must match the Registry catalog version record (`storage_type` as normalized set, protocol versions trimmed, `transport` normalized), or installation fails with `IdentityMismatchError`.
* Whenever **either the catalog or the package declares `transport`**, staging enforces strict rules: `grpc`/`1`/`mtls`, `runtime.args` includes `--bootstrap-stdin` and `${PORT}` with no legacy REST args, `compatibility.min_service_version >= 1.5.0`, empty `health.path`, and catalog artifact `min_service_version` matching manifest `compatibility.min_service_version`.

<a id="sec-app-a-12-3"></a>
#### 12.3 Registry Version Record

In signed `catalog.json`, `type == "Storage"` versions must declare version-level metadata (`transport` is required):

```json
{
  "plugin_id": "lumichera_storage_<type>",
  "type": "Storage",
  "name": "<Type> Storage Driver",
  "repo": "<owner>/<plugin-repo>",
  "versions": [
    {
      "version": "1.0.0",
      "channel": "stable",
      "mode": "managed",
      "commit_sha": "<40-char lowercase hex>",
      "release_id": 123456789,
      "storage_type": "<type>",
      "storage_protocol_version": "1",
      "transport": {"protocol": "grpc", "version": "1", "security": "mtls"},
      "artifacts": [
        {
          "asset_id": 987654321,
          "file": "storage-plugin-<type>-1.0.0-windows-amd64.zip",
          "download_url": "https://github.com/owner/plugin-repo/releases/download/v1.0.0/storage-plugin-<type>-1.0.0-windows-amd64.zip",
          "os": "windows",
          "arch": "amd64",
          "min_service_version": "1.5.0",
          "max_service_version": null,
          "size": 12345678,
          "sha256": "<64-char lowercase hex SHA-256>"
        }
      ]
    }
  ]
}
```

Key points:

* `storage_type` must be exactly one normalized type (no `"local"`); `storage_protocol_version` is currently `"1"`; both appear only on `Storage` versions.
* `transport` appears only on `managed` versions; all three fields must be non-empty (trimmed/lowercased), supported values are `grpc`/`1`/`mtls`. When `grpc/1/mtls` is declared, every artifact must explicitly set `min_service_version >= 1.5.0` (no `null`/`""`), matching manifest `compatibility.min_service_version`.
* `Storage` and `MediaProcessing` `managed` plugins can both be published and installed via the Registry (for `MediaProcessing` publishing status see [Appendix B.9](#sec-app-b-9)); other types declaring `managed` return `ErrManagedNonStorage` and are marked un-installable.
* Structurally valid future protocol versions remain forward-compatible in parsing but marked `Compatible: false`.
* Every artifact must explicitly include `min_service_version` and `max_service_version` (`null` or `""` for unbounded); `download_url` must be `https://github.com/{owner}/{repo}/releases/download/v{version}/{file}` with no query string; `file` must be a bare filename ending in `.zip`.
* `managed` plugins **must not** generalize with `os: "any"` (`any` pairs only with `arch: "any"` on `external`); host version intervals for the same `version` + `os` + `arch` must not overlap; `size` must be `> 0` and `<= 512 MiB`.
* After publishing, `catalog.json` / `revocations.json` (and optional `icons/...`) are signed per TUF spec.

<a id="sec-app-a-12-4"></a>
#### 12.4 Installation and Enabling

1. `POST /appstore/registry/refresh` → poll `GET /appstore/registry/status` until `refreshing: false`;
2. `GET /appstore/expands/{id}` to read `Data.selected.Version` and `artifactSha256`;
3. `POST /appstore/expands/{id}/install` with `{"version":"1.0.0","artifactSha256":"<64 hex>"}`; staging validates manifest/transport and runs `--check`;
4. **First-time `Storage` installs default to `activated == false` and do not auto-start**; enable via `PATCH /appstore/expand/active`;
5. Wait for `ready` (`GET /appstore/expand/status`): a managed gRPC session publishes `Ready` only after `Describe`, `Health`, and `GetCapabilities` all pass.

For local development you can skip Registry: unpack into `<app_dir>/expand/<id>/` (dir name = `manifest.id`), restart host to scan and import, then enable explicitly; `Storage` does not support manual reverse registration.

<a id="sec-app-a-12-5"></a>
#### 12.5 Binding, Switching, and Upgrade/Rollback

In `app.toml`:

```toml
[storage.drivers.<name>]
type = '<type>'
root = 'lumichera'
plugin_id = 'lumichera_storage_<type>'

[storage.drivers.<name>.settings]
# driver-private settings
```

* `PluginID` on update forms follows tri-state semantics:

| Scenario | Action and Expected Behavior |
| --- | --- |
| Update config while keeping existing binding | Omit `PluginID` |
| Auto-bind when creating a new remote instance | `PluginID` may be omitted when exactly one installed provider exists for this type; specify explicitly when multiple exist |
| Rebind or roll back a remote instance | Install a verified compatible plugin version or rebind to a compatible plugin; explicitly submitting `PluginID=` is rejected |

* Built-in `local` and local-directory `webdav` **cannot** bind `plugin_id` (rejected at config layer).
* Rebinding keeps the same instance name, type, and backend location; `Force=true` skips only the remote connectivity check while binding, protocol, handshake, and location checks still apply.
* Prefer online switching via `PUT /storage/drivers/:name`; the host executes these safe steps (any failure preserves the old binding, restores write admission and old proxy, and returns `409` on conflict or drain timeout; on drain timeout, check long-lived unclosed read streams first and retry):
  1. Initialize candidate instance with an ephemeral handle and validate config;
  2. Sample `Stat` on existing objects and probe connectivity;
  3. Pause new business writes for this instance, wait for admitted writes and DB transactions to finish, and drain in-flight requests on the old proxy;
  4. **Once writes are completely quiescent**, paginate through all open (`false` and `committing`) `Multipart` / `Fragment` upload sessions verifying they can resume with existing credentials;
  5. Atomically write config to disk and hot-swap the runtime proxy.
* Stopping, disabling, or uninstalling a plugin still bound to any instance is forbidden (`409 Conflict`); before deleting an instance, you must also remove routing, disaster-recovery backup, and existing data references.
* **Version compatibility and upgrade/rollback order**:
  * **Legacy REST host + new gRPC plugin is unsupported**: legacy hosts do not send stdin bootstrap frames or establish mTLS sessions; managed gRPC plugins can only be installed and run on hosts `>= 1.5.0`.
  * **Upgrade and rollback order**: when upgrading, upgrade the host to `>= 1.5.0` first, then install or upgrade gRPC plugins; when rolling back, restore a compatible plugin version first, then downgrade the host.
  * The target version of an upgrade or downgrade must cover **all** currently bound driver types (including offline instances) and maintain `grpc/1/mtls` transport and protocol compatibility; otherwise it is rejected during staging without stopping the old process or replacing artifacts.
* **Orphan object cleanup**: because v1 no longer provides object listing or prefix deletion, interrupted remote upload sessions or timed-out physical deletes may leave orphan objects or temporary upload sessions; the host makes a best effort to abort unfinished upload sessions and logs ops records, and configuring remote lifecycle rules (e.g., S3 Lifecycle to auto-clean unfinished multipart uploads and expired orphan objects) is recommended. Local transient temp files continue to be reclaimed by host `autoclear` based on age rules.

---

<a id="sec-app-a-13"></a>
### 13. Acceptance Test Checklist

<a id="sec-app-a-13-1"></a>
#### 13.1 Unit / Integration (Go)

| Item | Approach |
|---|---|
| Driver interface | Cover normal, `ErrNotExist`, and `ctx` cancel for every `Storage` method |
| gRPC E2E | Refer to `TestManagedWebDAV` in the standalone WebDAV plugin to verify plugin process handshake, instance creation, and remote object operations |
| Process bootstrap frame | Follow [plugin_grpc_process_test.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go): `plugintransport.StartWithBootstrap` + child `RunManagedPlugin` |
| Optional capability consistency | Assert `OptionalCapabilities` matches actual implemented interfaces (declare means implement) |
| Streaming frame protocol | First-frame header, duplicate header rejected, short/over-length rejected, empty `GetObject` still sends header first, oversized chunk rejected by gRPC |
| Error model | `PluginStatusError` / `DecodePluginError` preserve `errors.Is`, `Stage`, `Field`, `SideEffectUncertain`; bare `Unimplemented`/`ResourceExhausted` map to unavailable |
| Pre-driver retry | Unknown handle + `BEFORE_DRIVER` triggers one rebuild retry; `AFTER_DRIVER` or `side_effect_uncertain` does not; `PutStream`/`UploadPart` do not; unknown-length `Put` retries via staging |
| Resumable uploads | After closing/rebuilding proxy, resume with same `upload_id`/`upload_url`; out-of-range/oversized `UploadRange` returns `InvalidArgument` + `field=fragment_size` |
| Ephemeral handles | `ephemeral=true` expires after TTL; rejects `oauth_callback`; gets no callback capability |
| Manifest validation | `app.ParseManifest` and `ValidateManagedTransport` pass; missing `transport`, legacy `--token`/`${TOKEN}`, `health.path`, `min_service_version < 1.5.0`, multiple `storage_type`, `config_schema` on `external` all fail |
| Config Schema & handshake | 4-way SHA-256 match across packaged `config.schema.json`, embedded binary bytes, Catalog, and `GetCapabilities`; LF→CRLF drift rejected; `Field` errors from `CreateInstance`/`CheckInstance` map to `400 InvalidSetting` |
| OAuth | Mismatched callback endpoint rejected; idempotent `update_id` replay; host rejection codes do not retry; retryable codes reuse `update_id`; `clear` sets `pending_auth`; out-of-order push rejected |
| Large-file streaming | Large files (> 20 MiB) in `Put`/`PutStream`/multipart/fragment/`GetObject` stream in 256 KiB frames without buffering whole file in host/plugin memory (except `UploadRange` range) |

<a id="sec-app-a-13-2"></a>
#### 13.2 Process-Level

| Item | Command / Approach |
|---|---|
| Self-check | `<bin> --check` exits 0 and outputs `ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1` |
| Missing args | Omitting `--port` or `--bootstrap-stdin` exits with code 2 |
| Won't start without bootstrap frame | Running `<bin> --port <p> --bootstrap-stdin` with no stdin frame times out within 30s and exits 1 without listening |
| Real child handshake | Follow `TestManagedPluginProcessServesGRPCOverBootstrapPipe`: write INIT over pipe, mTLS Dial, `Describe`, `Health`, `GetCapabilities`, `CreateInstance`, `Shutdown(force=true)` |
| Auth | RPC without session token or with wrong client cert returns `Unauthenticated`/`PermissionDenied`; non-TLS 1.3/ALPN h2 handshake fails |
| Shutdown | `Shutdown(force=false)` sets `NOT_SERVING` and exits ≤5s; `force=true` ~200ms; `SIGTERM` matches graceful path; closing stdin triggers graceful stop |
| Static build | `CGO_ENABLED=0` build succeeds |
| Cross-compile | Target platform `go build` succeeds (still requires real-machine run before release) |

<a id="sec-app-a-13-3"></a>
#### 13.3 Post-Integration Ops Verification

1. `GET /storage/support` shows accurate `InstallablePlugins` / `InstalledPlugins` / `ReadyPlugins` and `HasConfigSchema` / `ConfigSchemaVersion` / `ConfigSchemaSHA256`; `GET /storage/schema?type=...&plugin_id=...` returns schema, `ETag`, and `304`;
2. After `PUT /storage/drivers/:name`, `GET /storage/drivers` `Diagnostics` (`ProcessState` / `BindingState` / `InstanceState` / `BackendHealth`) starts as `ready` / `bound` / `ready` / `unknown`; after `POST /storage/drivers/:name/test` passes, `BackendHealth` updates to `healthy`;
3. Bind two instances to the same plugin and write different content to the same key to verify isolation; confirm a `testconfig` with the same name does not replace the live instance; under an isolated prefix, verify empty objects, unknown length, range reads, special-character keys, single-object deletion, and connection release on mid-read/write cancellation;
4. Round-trip large-file multipart upload + resume through `blob` routing; restart, rebind, or roll back the plugin mid-upload and confirm final size and content match; if OAuth is supported, cover re-authorization, clearing authorization (verifying late refreshes do not restore old authorization), and restart recovery;
5. Stop plugin process → instance enters offline diagnostic state, reads fall back to replicas while routes remain preserved; restart → auto-recovers, stale handles rebuild, and old objects remain readable;
6. Explicitly submitting `PluginID=` on a remote instance is rejected while preserving the existing binding; verify existing data remains readable after installing a compatible plugin version or rebinding to a compatible plugin;
7. Restart host → plugin re-handshakes over bootstrap frame and restores binding automatically (no manual confirmation required).

> **Capability matrix display note**: `StoragePlugins[]` in `/storage/support` displays each ready plugin's `Caps` and `OAuthSupported` reported via `GetCapabilities` from session cache; for plugin-only driver types, `Drivers[].Caps` is backfilled from that plugin's capabilities only when **exactly one ready plugin** exists for that type; when multiple ready plugins or none exist, rely on per-plugin capabilities in `StoragePlugins[]`. Runtime capabilities are always governed by `CreateInstanceResponse.caps` and are unaffected.

---

<a id="sec-app-a-14"></a>
### 14. Common Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| Staging fails `ErrTransportRequired` / `ErrUnsupportedTransport` | Manifest omits `transport` or isn't `grpc`/`1`/`mtls` | Add `transport` (`grpc`/`1`/`mtls`) per §2.2 |
| Staging fails `ErrLegacyManagedArg` | Still declares `--token` / `${TOKEN}` / `health.path` / `--service-url` | Change to `["--port","${PORT}","--bootstrap-stdin"]`; remove `health.path`, `--token` |
| Staging fails `ErrManagedMinVersionRequired` | `compatibility.min_service_version` missing or `< 1.5.0` | Set `>= 1.5.0` matching catalog artifact `min_service_version` |
| Startup fails immediately `invalid_manifest` | `protocol_version` missing/not `"1"`; Storage omits `storage_type` or declares multiple | Check Ch. 2 field table; run `--check` first |
| `preflight failed: command not found` | `runtime.command` mismatches package filename (`binary` never uses `PATH`) | Check relative path inside ZIP and `required_files` |
| `preflight failed: check_args timed out` | `--check` makes network calls or waits on stdin | `--check` does local validation only, exits within 5s |
| No listener / exits after 30s `read bootstrap frame: timed out` | Launched manually without bootstrap frame or missing `--bootstrap-stdin` | Host (or `StartWithBootstrap` in tests) must write INIT over stdin pipe |
| `handshake_failed` / `describe ...` | `Describe` plugin_id, session_id, type, version, protocol, transport, or services mismatch; or early exit | Check `/appstore/expand/logs/:id`; align `RunManagedPlugin` `PluginID`/`Version` with manifest |
| Handshake hangs on health | Process never enters `SERVING` (`NewGRPCPluginServer` incomplete or first frame failed); `grpc.health.v1.Health` missing | Use `RunManagedPlugin`/`NewGRPCPluginServer` without overriding health service |
| `capabilities ...` fails (`Unsupported`) | `GetCapabilities.storage_type` mismatches manifest, `storage_protocol_version` ≠ `"1"`, schema version/sha256 mismatch, or `oauth_provider=true` declared when the session does not have the OAuth callback channel enabled | Check `StorageType` / `Builders` keys and manifest `storage_type` (exactly one), verify `ConfigSchemaRaw` matches UTF-8 LF `config.schema.json` byte-for-byte, and check the OAuth plugin schema declaration |
| `config_schema_invalid` / `config_schema_mismatch` or `503 SchemaUnavailable` / `SchemaDigestMismatch` | Packaged `config.schema.json` missing, traversed, symlinked, > 32 KiB, invalid, tampered, or converted to CRLF | Restore exact UTF-8 LF file matching embedded bytes or rebuild; never edit only on disk |
| Process `ready` but instance `init_failed` | `CreateInstance` failed; missing `settings` key; bad remote creds; builder error; ephemeral with `oauth_callback` | Reproduce via `POST /storage/drivers/:name/testconfig`; check `Diagnostics.Message` |
| Host reports `ErrPluginUnavailable` with clean plugin logs | Bare gRPC status code (`Unimplemented` / `ResourceExhausted` / `Unavailable` / `Internal` without `PluginError`), message > 4 MiB, or RPC mismatch vs `GetCapabilities` | Return errors via `PluginStatusError` (with `PluginError` detail); verify chunks < 4 MiB |
| Large upload rejected `ResourceExhausted` | Single message > 4 MiB | Chunk at 256 KiB |
| Cannot resume after interrupted upload | Session state kept only in memory; `upload_id`/`upload_url` depends on in-process map | Use remote/persistent resumable tokens |
| `UploadRange` returns `InvalidArgument` + `field=fragment_size` | Range exceeds strategy cap (`max(default,min,max)`, unset=0, `0` or >1 GiB→1 GiB), or byte count ≠ `end-start+1` | Check strategy values and client range slicing |
| OAuth writeback rejected in `CreateInstance` (`InvalidArgument`) | Ephemeral instance has lease, `oauth_callback.endpoint` mismatches session endpoint/identity, or session lacks callback capability | Check the plugin schema's OAuth declaration, and confirm the instance is a formal instance and the endpoint comes from the current session |
| OAuth writeback rejected `FailedPrecondition` / `PermissionDenied` / `Unauthenticated` | `stale_generation`/`stale_handle`/`stale_auth_generation`/`stale_token_version`; lease bound to another session; bad callback token | Follow persist-before-publish; never reuse client across handles/sessions; do not retry host rejection codes (§10.2) |
| Plugin policy-blocked / upgrade failed | Hit `revocations.json`; new version omits bound driver type or breaks protocol/transport; drain timeout | Lift revocation and re-enable; ensure new package covers bound instances; check stuck open streams |

---

<a id="sec-app-a-15"></a>
### 15. Prohibited Items Quick Reference

1. Never listen on `0.0.0.0` or expose external ports; never keep or add any REST/HTTP business listener.
2. Never ship a half-implemented transport layer (e.g., TLS without mTLS/session token/bootstrap frame/rotation) claiming Managed v1 compatibility.
3. Never access remotes, read stdin, or listen on ports in `--check`.
4. Never write business data into the package directory (use `LUMICHERA_PLUGIN_DATA_DIR`).
5. Never write keys, tokens, private keys, cert materials, or signed URLs to logs, error `message`, or diagnostics.
6. Never declare the `local` driver or `LocalPath: true`; `storage_type` must be exactly one type.
7. Never accept an OAuth lease, write back tokens, or perform remote writes on `Ephemeral` instances.
8. Never use `Unavailable` for internal plugin bugs (use `Internal`); never omit `PluginError` details returning bare status codes.
9. Never invent custom error types for "object not found" (must have `os.ErrNotExist` semantics).
10. Never depend on removed `GET …/list`, `DELETE …/prefix`, or any HTTP routes.
11. Never treat `instance_handle` as a durable storage key or parse its contents.
12. Never declare a manifest `storage_type` differing from `GetCapabilities.storage_type`, or set `health.path` / legacy `--token` / `${TOKEN}` args.
13. Never reuse credentials from old connections to fake rotation probes; never persist private keys to disk.
14. Never publish new OAuth tokens before writeback confirmation; never retry host-rejected gRPC status codes (§10.2).
15. Never read external on-disk `config.schema.json` at runtime to compute SHA-256 (must be embedded and byte-identical to packaged UTF-8 LF file); never declare reserved key `statebackup_enabled` or set both `secret: true` and `managed: "oauth"`.

---

<a id="sec-app-a-appendix-a"></a>
### Table A-1: Existing Managed Storage Plugins and Entrypoints

All plugins below are maintained in standalone repositories. Each plugin's entrypoint, manifest, config schema, and build script reside at its respective repository root.

| Plugin ID | Driver Type | Driver Implementation Directory |
| --- | --- | --- |
| `lumichera_storage_webdav` | `webdav` | `internal/webdav` |
| `lumichera_storage_s3` | `s3` | `internal/s3` |
| `lumichera_storage_onedrive` | `onedrive` | `internal/onedrive` |
| `lumichera_storage_googledrive` | `googledrive` | `internal/googledrive` |

---

<a id="sec-app-a-appendix-b"></a>
### Table A-2: Cross-Language Implementation Policy and Checklist

<a id="sec-app-a-table2-1"></a>
#### A-2.1 Development Components and Compatibility Verification

* Existing Go plugins maintain their runner, driver interfaces, and transport implementation in `internal/sdk` within each module. `RunManagedPlugin` is those plugins' own process entrypoint implementation and does not require importing the host's Go module to build.
* Plugins may choose their own implementation language and internal structure. When implementing from scratch, start from [Protocol Overview](#sec-app-a-4) ([storage.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) / [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)) and the process/transport conventions in the next section, and verify installation, startup, and driver instance operations against the target host version.

<a id="sec-app-a-table2-2"></a>
#### A-2.2 Transport and Protocol Contract Non-Go Implementations Must Match

1. **Startup flags & stdin frames**: [plugin_runner.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_runner.go) + [bootstrap.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/plugintransport/bootstrap.go). `--port`, `--bootstrap-stdin`, `--check` (outputs `transport=grpc/1/mtls`); 4-byte BE length + `BootstrapEnvelope` protobuf (≤ 256 KiB, `version=1`, increasing `sequence`), `INIT` within 30s; handle `ROTATE_*` and `UPDATE_CALLBACK_TRUST`; shut down on pipe failure.
2. **mTLS & session auth**: [server_session.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/plugintransport/server_session.go), [cert.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/plugintransport/cert.go), [tls.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/plugintransport/tls.go). TLS 1.3 + ALPN `h2`; URI SAN role/generation checks; constant-time `x-lumichera-session-token`; 4 MiB message cap; keepalive settings.
3. **Status details & error mapping**: [plugin_errors.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/storage/plugin_errors.go) and [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto). Return gRPC status + `PluginError` detail (`reason`/`stage`/`side_effect_uncertain`/`field`/`message`) and handle streaming post-commit semantics.
4. **All plugin-side services**: `StorageInstance`, `StorageObject`, `StorageMultipart`, `StorageFragment`, `StorageOAuth` (and optional `StorageOAuthProvider` when `oauth_provider=true` is declared) in [storage.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto); `PluginControl` (`Describe`/`GetTransportStatus`/`Shutdown`; `VerifyTransport` always false on prod server) in [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto); `grpc.health.v1.Health` (`""`, SERVING/NOT_SERVING); streaming frame rules.
5. **OAuth callbacks**: `CallbackPersistToken` / `CallbackVerifyRotation` / `PerformStagedCallbackVerification` / `PerformCallbackTrustVerification` in [server_session.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/plugintransport/server_session.go), plus `HostOAuth.PersistToken` / `VerifyCallback` and `StorageOAuth.PushTokenUpdate` (§10).
6. **ConfigValue**: preserve string/bool/int64/double/list/map/explicit null and 64-bit integer precision (§4.5).
7. **Process & data dir**: `LUMICHERA_PLUGIN_DATA_DIR`, stdout/stderr logs, exit codes, 30s first-frame deadline, graceful/forced shutdown (§3).
8. **Config Schema embedding & handshake digest**: a Storage manifest must declare `config_schema`; embed raw bytes identical to packaged UTF-8 LF `config.schema.json`, compute lowercase hex SHA-256, return `config_schema_version=1` and `config_schema_sha256` from `GetCapabilities`; never read external disk files at runtime (§2.3, §5.1).

<a id="sec-app-a-table2-3"></a>
#### A-2.3 Go Plugin Review Checklist

- [ ] Plugin builds in a standalone module, and the plugin ID and version reported in handshake match the manifest
- [ ] Manifest includes `transport: grpc/1/mtls`, `min_service_version >= 1.5.0`, `args: ["--port","${PORT}","--bootstrap-stdin"]`, no `health.path`/`--token`/`${TOKEN}`, exactly one `storage_type`
- [ ] `config_schema` file is UTF-8 LF, ≤ 32 KiB, listed in `runtime.required_files`, byte-identical to `ManagedPluginConfig.ConfigSchemaRaw` (`//go:embed`), proper `secret`/`managed`, `location_role`, and `ui.visible_when`
- [ ] `CGO_ENABLED=0` build passes; `--check` outputs `transport=grpc/1/mtls` (includes `config_schema_version=1`)
- [ ] Driver builds isolated instances, `Get` honors `offset`/`length`, `ErrNotExist` is `os.ErrNotExist`, `Health` has no write side effects, `Caps().LocalPath=false`
- [ ] Only actually implemented optional interfaces are exposed; sensible `MultipartStrategy`/`FragmentStrategy` values (considering `UploadRange` cap)
- [ ] Errors wrap `storage` sentinels; streaming failures auto-tag `PostCommit`/`SideEffectUncertain`; no bare `status.Error`
- [ ] OAuth drivers use `storage.NewPluginOAuthWriteback` and implement `PluginOAuthUpdater`; never write back on ephemeral instances or publish before confirmation
- [ ] Passes §13.1 Go E2E (`plugintest`) and §13.2 real-process bootstrap/shutdown tests
- [ ] No REST/HTTP listeners or legacy `/storage/v1` routes

---

<a id="sec-appendix-b"></a>
## Appendix B: Media Processing Plugin Development and Debugging (`lumichera_media_ffmpeg` · `media_protocol_version: "1"`)

> **Audience**: `MediaProcessing` managed plugin developers, and debugging/ops staff who need to wire FFmpeg video capabilities into the host locally.
> **Protocol sources of truth**:
> - Protocol definitions: [media.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/media/v1/media.proto) · [gpu.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/gpu/v1/gpu.proto) · [common.proto](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)
> - Host-side orchestration: [plugin_manager.go](https://github.com/Maizer/lumichera_service/blob/main/src/service/media/plugin_manager.go) (handshake validation, `ConfigureSession` dispatch, source read proxy, GPU session binding)
> - Host manifest validation: [manifest.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/manifest.go), [protocol.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/protocol.go), [transport.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/transport.go)
> - Reference plugin implementation: [`lumichera_media_ffmpeg`](https://github.com/Lumichera/lumichera_media_ffmpeg)
>
> The managed process model, stdin bootstrap frame, mTLS, session token, certificate rotation, logging, and management APIs are identical to Storage—see [Chapter 3](#sec-3) and [Appendix A §3](#sec-app-a-3); this appendix documents only the media plugin differences and debugging steps. When conflicts occur with source code, the current source code is authoritative.

<a id="sec-app-b-1"></a>
### B.1 Project Overview and Capabilities

`lumichera_media_ffmpeg` is a Go managed plugin in a standalone repository, implemented by linking FFmpeg 7.0 (n7.0.2 shared libraries) via CGO:

| RPC (`lumichera.plugin.media.v1.MediaProcessor`) | Capability | Implementation Status |
| --- | --- | --- |
| `GetCapabilities` | Reports `media_protocol_version="1"`, input/output containers and codecs, available hardware types, `operations=["video.probe","video.extract_frame","video.transcode_segment"]` | Implemented |
| `ConfigureSession` | Receives the GPU scheduling mode and software/hardware concurrency limits dispatched by the host | Implemented |
| `Probe` | Pure demux-based reading of duration, codecs, width/height, rotation, bitrate, and frame rate | Implemented |
| `ExtractFrame` (server stream) | Extracts a frame at the given timestamp with a single software fallback on hardware decode failure; outputs an upright lossless PNG (header + data chunks) | Implemented |
| `TranscodeSegment` (server stream) | Outputs MPEG-TS per HLS segment (header → data → footer `bytes_written`) | Implemented |
| `GenerateThumbnail` | Image thumbnails | **Not implemented** (absent from `operations`, so the host does not dispatch it) |

Repository layout:

```text
lumichera_media_ffmpeg/
  main.go                 # Plugin ID / version constants; calls media.RunManagedPlugin
  manifest.json
  internal/media/         # Runner (runner.go), MediaProcessor implementation (server.go),
                          # limiter (limiter.go), reverse source reader (source_reader.go), and tests
  internal/ffmpeg/        # FFmpeg wrappers (astiav bindings, transcoding, frame extraction, metadata)
  internal/sdk/           # Transport layer, GPU detection, and generated proto code aligned with the host
  dev/n7.0.2/             # Local FFmpeg development package (include / lib / pkgconfig / bin, gitignored)
```

<a id="sec-app-b-2"></a>
### B.2 Plugin Manifest

```json
{
  "schema_version": 1,
  "id": "lumichera_media_ffmpeg",
  "kind": "expand",
  "type": "MediaProcessing",
  "name": "FFmpeg Media Processing Plugin",
  "version": "1.0.0",
  "author": "Lumichera",
  "homepage": "https://github.com/Lumichera/lumichera_media_ffmpeg",
  "description": "Managed FFmpeg video probe, preview frame extraction, and HLS transcoding plugin for Lumichera.",
  "icon": "icon.png",
  "protocol_version": "1",
  "media_protocol_version": "1",
  "mode": "managed",
  "compatibility": {
    "os": ["windows"],
    "arch": ["amd64"],
    "min_service_version": "1.5.0"
  },
  "health": {
    "interval_sec": 15,
    "timeout_sec": 5,
    "ready_timeout_sec": 30
  },
  "runtime": {
    "env_type": "binary",
    "command": "media-plugin-ffmpeg.exe",
    "args": ["--port", "${PORT}", "--bootstrap-stdin"],
    "check_args": ["--check"],
    "required_files": [
      "media-plugin-ffmpeg.exe",
      "avcodec-61.dll",
      "avdevice-61.dll",
      "avfilter-10.dll",
      "avformat-61.dll",
      "avutil-59.dll",
      "swresample-5.dll",
      "swscale-8.dll"
    ],
    "auto_start": true
  },
  "transport": {
    "protocol": "grpc",
    "version": "1",
    "security": "mtls"
  }
}
```

Differences from the Storage manifest (§3.2):

- `type` is fixed to `MediaProcessing`, and `mode` can only be `managed` (otherwise `ErrMediaModeUnsupported`).
- `media_protocol_version: "1"` is required; missing returns `ErrMediaProtocolVersionRequired`, and other values return `ErrUnsupportedMediaProtocolVersion` at compatibility check.
- Must not declare `storage_type` / `storage_protocol_version` (`non-storage manifest must not declare ...`); the host's manifest validation accepts `config_schema`, but the official catalog does not accept it yet; published packages must not declare it (the current plugin also has no user configuration fields).
- `transport`, `--bootstrap-stdin`, `${PORT}`, `min_service_version >= 1.5.0`, and the prohibition of `health.path` and legacy REST args follow the same rules as Storage (`ValidateManagedTransport`).
- `runtime.auto_start` may be omitted (defaults to `true`); keeping it `true` is recommended, otherwise video capabilities require a manual `start` after host restart.
- **FFmpeg DLLs must ship with the package**: the executable dynamically links the FFmpeg shared libraries; missing any DLL causes the OS to terminate the process before `main` with `0xC0000135` (`STATUS_DLL_NOT_FOUND`, decimal `-1073741515`), surfacing as `preflight_failed`. Listing the 7 DLLs in `runtime.required_files` as above is recommended so preflight reports the missing filename directly.

<a id="sec-app-b-3"></a>
### B.3 Process Entrypoint and gRPC Services

```go
package main

import (
    "os"

    "lumichera_media_ffmpeg/internal/media"
)

const (
    pluginID      = "lumichera_media_ffmpeg" // Must equal manifest.id and the package dir name
    pluginVersion = "1.0.0"                  // Must equal manifest.version
)

func main() {
    os.Exit(media.RunManagedPlugin(media.ManagedPluginConfig{
        PluginID: pluginID,
        Version:  pluginVersion,
    }))
}
```

`RunManagedPlugin` behavior:

| Scenario | Output / Exit Code |
| --- | --- |
| `--check` | Prints `ok plugin=lumichera_media_ffmpeg version=1.0.0 media_protocol=1 transport=grpc/1/mtls`, exit code `0` |
| Argument parse failure, missing `--port`, missing `--bootstrap-stdin` | Exit code `2` |
| No first frame within 30s, first frame not `INIT`, frame `plugin_id` mismatch with the constant, empty `session_id` | Exit code `1` (`read bootstrap frame: ...`) |
| Session / TLS initialization failure, listen on `127.0.0.1:<port>` failure | Exit code `1` |
| Normal startup | Log `lumichera_media_ffmpeg v1.0.0 serving media grpc on 127.0.0.1:<port>` |
| stdin pipe closed or host `Shutdown` | Health set to `NOT_SERVING`, graceful shutdown (5s graceful, 200ms forced) |

Services registered by the plugin and content reported by `PluginControl.Describe`:

- `lumichera.plugin.media.v1.MediaProcessor`, `lumichera.plugin.common.v1.PluginControl`, `grpc.health.v1.Health` (service names `""` and `lumichera.plugin.media.v1.MediaProcessor` both `SERVING`).
- `PluginType="MediaProcessing"`, `ProtocolVersion="1"`, `transport=grpc/1/mtls`, `PackageVersion=pluginVersion`.
- Unary / Stream interceptors first recover from panics (log stack and return `Internal`), then validate `x-lumichera-session-token`.

<a id="sec-app-b-4"></a>
### B.4 Handshake, Session Configuration, and Reverse Callback

```mermaid
sequenceDiagram
    participant S as Lumichera Service
    participant P as lumichera_media_ffmpeg
    S->>P: Launch media-plugin-ffmpeg.exe --port <port> --bootstrap-stdin
    S->>P: stdin INIT bootstrap frame (with reverse callback trust material)
    P->>P: Establish ServerSession, listen on 127.0.0.1:<port>
    S->>P: PluginControl.Describe / Health.Check
    S->>P: MediaProcessor.GetCapabilities
    Note over S: Validate media_protocol_version and non-empty video capability
    S->>P: MediaProcessor.ConfigureSession (gpu_scheduler_mode, concurrency limits, gpu_authorized)
    P-->>S: accepted=true
    S->>S: Register in media capability registry, status ready
    loop Business requests
        S->>P: Probe / ExtractFrame / TranscodeSegment (SourceDescriptor + GPUDispatchHints)
        P->>S: Reverse mTLS MediaSource.ReadAt(source_handle, offset, length)
        P->>S: observe: HostGPU.ReportUsage; enforce: HostGPU.Acquire / Renew / Release
    end
```

Key points:

- The host always enables the reverse callback when launching media plugins (`NeedsCallback=true`) and provides `MediaSource` and (when a GPU scheduler exists) `HostGPU` on the shared `CallbackServer`.
- The plugin **never touches host filesystem paths**: business requests carry only a `SourceDescriptor` (`source_handle`, size, MIME, seekable flag, max read bytes per call, expiry time), and the plugin reads in `ReadAt` chunks on demand. The host reclaims expired handles every minute, and revokes all handles of a session when the plugin stops or restarts.
- Any of the following handshake failures results in `handshake_failed`: `GetCapabilities` call failure, `media protocol version mismatch`, `returned nil video capabilities`, `ConfigureSession` error, or `accepted=false`.
- `GPUDispatchHints.task_token` is issued only in `enforce` mode with authorization, and **must never be written to logs or error messages**.

<a id="sec-app-b-5"></a>
### B.5 Build Environment and Self-Check

Build dependencies (supports `windows/amd64` and `linux/amd64`; for release packaging prefer `scripts/build.ps1` or `scripts/build-linux.sh`; the list below is for manual debug builds, and Linux dependencies are provided by `build-ffmpeg-linux.sh` and CI):

| Dependency | Requirement |
| --- | --- |
| Go | Version declared in `go.mod` (`go 1.26.0`) |
| C compiler | MinGW-w64 `gcc`, with `CGO_ENABLED=1` |
| `pkg-config` | Available in `PATH` (e.g., Chocolatey `pkg-config` or `pkgconf`) |
| FFmpeg development package | n7.0.2 shared build (`avcodec-61` series), extracted to `dev/n7.0.2/` in the repo, containing `include/`, `lib/`, `lib/pkgconfig/*.pc`, `bin/*.dll` (`.pc` uses `${pcfiledir}` relative prefix and is movable as a whole) |

In the plugin repository root (PowerShell):

```powershell
$env:CGO_ENABLED = '1'
# Point only at this repo's FFmpeg package; overrides any system / user-level PKG_CONFIG_PATH pointing at another FFmpeg version
$env:PKG_CONFIG_PATH = "$PWD\dev\n7.0.2\lib\pkgconfig"
go build -o media-plugin-ffmpeg.exe .

# Self-check: DLLs must be in PATH or beside the executable
$env:PATH = "$PWD\dev\n7.0.2\bin;$env:PATH"
.\media-plugin-ffmpeg.exe --check
# ok plugin=lumichera_media_ffmpeg version=1.0.0 media_protocol=1 transport=grpc/1/mtls
```

Notes:

- The plugin source repository may live in any local directory (no drive or path restriction, including OneDrive-synced folders); the commands above assume the repository root as the current directory. See B.7 for host `app_dir` location requirements.
- Do not carry over the `CGO_ENABLED=0` habit from storage plugins; the FFmpeg bindings cannot compile with CGO disabled.
- The `.lib` / `.pc` used at build time and the DLLs loaded at runtime must come from the same FFmpeg version, otherwise runtime errors like "unable to locate procedure entry point" occur.
- When bumping the plugin version, update both `pluginVersion` in `main.go` and `version` in `manifest.json`, otherwise a `Describe` version mismatch fails the handshake.

<a id="sec-app-b-6"></a>
### B.6 Unit and Integration Tests

```powershell
# Transport layer / GPU detection / process utilities (pure Go, CI runs on three platforms)
go test -count=1 ./internal/sdk/...

# Media service, limiter, and real FFmpeg regressions (requires CGO + FFmpeg dev package + runtime DLLs)
$env:CGO_ENABLED = '1'
$env:PKG_CONFIG_PATH = "$PWD\dev\n7.0.2\lib\pkgconfig"
$env:PATH = "$PWD\dev\n7.0.2\bin;$env:PATH"
go test -count=1 -v ./internal/media/...
```

- `TestMediaServerTranscodeAndExtractRegressions` generates test media with the `ffmpeg` / `ffprobe` under `dev/n7.0.2/bin` (or in `PATH`), then drives `Probe` / `ExtractFrame` / `TranscodeSegment` through an in-memory `MediaSource`; when those tools are missing it **skips**, so use `-v` to confirm it actually ran.
- `limiter_test.go` covers hardware / software concurrency semantics for the `off` / `observe` / `enforce` modes (local hardware semaphore disabled under `enforce`, software path still limited).
- Host-side handshake and manifest validation tests: [media_manifest_test.go](https://github.com/Maizer/lumichera_service/blob/main/src/core/app/media_manifest_test.go), [plugin_manager_test.go](https://github.com/Maizer/lumichera_service/blob/main/src/service/media/plugin_manager_test.go).

<a id="sec-app-b-7"></a>
### B.7 Local Package Layout and Host Integration

1. **Assemble the package directory** (directory name must equal `lumichera_media_ffmpeg`):

```text
<app_dir>/expand/lumichera_media_ffmpeg/
  manifest.json
  media-plugin-ffmpeg.exe
  avcodec-61.dll
  avdevice-61.dll
  avfilter-10.dll
  avformat-61.dll
  avutil-59.dll
  swresample-5.dll
  swscale-8.dll
```

```powershell
$pkg = "<app_dir>\expand\lumichera_media_ffmpeg"
New-Item -ItemType Directory -Force $pkg | Out-Null
Copy-Item .\manifest.json, .\media-plugin-ffmpeg.exe $pkg
Copy-Item .\dev\n7.0.2\bin\*.dll $pkg

# Self-check under a system-only PATH to confirm the package dir is self-contained (simulates host preflight)
powershell -NoProfile -Command "`$env:PATH='C:\Windows\System32;C:\Windows'; & '$pkg\media-plugin-ffmpeg.exe' --check; exit `$LASTEXITCODE"
```

2. **Restart the host** to trigger the local scan (host version must be `>= 1.5.0`; see §3.5 step 3 for source-build notes).

   > **Mind the `app_dir` location**: host scanning and preflight reject symlinks / reparse points. Files under OneDrive or similar sync folders may exist as reparse points (e.g., "online-only" files), causing the plugin package to be skipped or preflight to fail. Keeping the plugin **source repository** in OneDrive is fine; but if the plugin is missing from the list or preflight reports file errors, first move the host `app_dir` to a non-synced directory (or mark the folder "Always keep on this device") and retry.
3. **Enable the plugin** (first import defaults to disabled):

```http
PATCH /appstore/expand/active
Content-Type: application/x-www-form-urlencoded

id=lumichera_media_ffmpeg&active=true
```

4. **Confirm runtime state and logs**:

```http
GET /appstore/expand/status?id=lumichera_media_ffmpeg
GET /appstore/expand/logs/lumichera_media_ffmpeg
```

   Expect `Status="ready"`, `Online=true`, `Transport="grpc"`, non-empty `SessionId`, and the log line `serving media grpc on 127.0.0.1:<port>`.

5. **Business verification** (issue requests against the MD5 of an already-imported video file to confirm actual dispatch to the plugin):

```http
GET /media/codecs/<video-md5>                          # Triggers Probe, returns HTML codecs string
GET /media/m3u8/<video-md5>?width=1280&height=720      # Generates HLS playlist
GET /media/ts/<video-md5>?token=<segment token from playlist>  # Triggers TranscodeSegment
```

   Video preview generation calls `ExtractFrame`. When the plugin is not ready, these requests return `no ready video media plugin available ...`.

6. **Iteration**: call `POST /appstore/expand/stop` before replacing the executable or DLLs, then `POST /appstore/expand/start` (or `restart`, which also resets the circuit breaker); restart the host to rescan after changing `manifest.json`.

As with Storage, the plugin **cannot be run manually outside the host**: passing only `--port` exits with code `2`; passing `--port` and `--bootstrap-stdin` waits 30s and exits with code `1` due to no first frame. To debug FFmpeg logic outside the host, use the tests in B.6.

<a id="sec-app-b-8"></a>
### B.8 GPU Scheduling and Concurrency Configuration

At handshake, the host generates `ConfigureSession` from its `app.toml`:

| Host Configuration | Dispatched Field | Description |
| --- | --- | --- |
| `[gpu_scheduler] mode` | `gpu_scheduler_mode` | `off` (default) / `observe` / `enforce`; `gpu_authorized=true` in `observe` and `enforce` |
| `[video] video_hw_concurrency` | `video_hw_concurrency` | Hardware codec concurrency limit; `0` normalizes to `1`, reads fall back to `1` |
| `[video] video_sw_concurrency` | `video_sw_concurrency` | Software codec concurrency limit; `0` normalizes to `1`, reads fall back to half the CPU cores (at least `1`) |
| `[video] video_codec_priority` | Business request `GPUDispatchHints.video_codec_priority` | Hardware vendor attempt order, e.g. `['nvidia', 'intel', 'cpu']` |

On first-time config initialization the host writes the defaults `video_hw_concurrency = 2` and `video_sw_concurrency = 4`; the "read fallback" values in the table above apply only when the config is missing or invalid.

Plugin limiter semantics:

- `off`: local hardware semaphore + software semaphore.
- `observe`: same as `off`, plus asynchronous `HostGPU.ReportUsage` reporting for observation without changing scheduling.
- `enforce`: local hardware semaphore disabled; hardware concurrency and VRAM are fully governed by `HostGPU` leases; refuses the hardware path without GPU authorization; the software path remains limited by the local software semaphore.
- `GetCapabilities.max_concurrency = video_hw_concurrency + video_sw_concurrency`; `hardware_types` / `available_hardware_devices` only include hardware device types actually supported by the current FFmpeg build.

`ConfigureSession` is dispatched only at handshake: restart the plugin to apply changed `[video]` concurrency; `[gpu_scheduler] mode` is a host scheduler setting that takes effect after a host restart in a maintenance window.

`enforce`: the plugin should acquire a lease before hardware tasks, renew it while running, and release it after completion or cancellation; adjust leases as actual hardware decode/encode hits change. When the hardware path fails, fall back losslessly to the software path only if output has not started; the software path remains limited by the software semaphore. Never write `task_token`, lease credentials, or session credentials to logs.

The host's video processing depends on a ready media plugin; when not ready, related requests return HTTP `503` (`video_plugin_unavailable`). The host does not link FFmpeg; FFmpeg and its runtime libraries are built and deployed separately by the media plugin. For the GPU scheduler's PostgreSQL dependency, rollout, and acceptance requirements, see [Appendix C](#sec-appendix-c).

<a id="sec-app-b-9"></a>
### B.9 Publishing Status

- Host store installation admits `managed` `Storage` and `MediaProcessing`; other `managed` types return `ErrManagedNonStorage`.
- `lumichera_plugins_control`'s `inspect` / `verify-release` (pinned commit `b6bdad1` in this repository's workflows) support `MediaProcessing` and `media_protocol_version`.
- This repository's registration rules and validation scripts (`registry_rules.py`, `check_registration.py`, `verify_package.py`, `discover.py`, `build_catalog.py`) already support the type: `MediaProcessing` must be `managed`, version entries must declare `media_protocol_version: "1"` and `transport` (`grpc/1/mtls`), must not declare Storage-only fields, do not support `config_schema` yet, and artifacts must specify a concrete `os` / `arch` with `min_service_version >= 1.5.0`. These two version-level catalog fields are aligned with the host store's catalog parsing and the control repository at `b6bdad1`.
- Release acceptance still follows [Chapter 6](#sec-6) (`release-assets.json` V1 and the acceptance checklist); local package directory distribution (B.7) remains available for integration testing before release.

<a id="sec-app-b-10"></a>
### B.10 Common Troubleshooting

| Symptom | Check First | Fix |
| --- | --- | --- |
| `go build` reports `Package libavcodec was not found in the pkg-config search path` or cannot find `libavcodec/avcodec.h` | Does `PKG_CONFIG_PATH` point to `dev\n7.0.2\lib\pkgconfig`? Is the dev package complete? | Set `PKG_CONFIG_PATH` in the current terminal per B.5 and rebuild |
| `go build` reports `cgo: C compiler "gcc" not found` or undefined astiav symbols | Is `CGO_ENABLED` `1`? Is MinGW-w64 `gcc` in `PATH`? | Install / add `gcc` to `PATH`, set `$env:CGO_ENABLED='1'` |
| `--check` produces no output and exits `-1073741515` (`0xC0000135`); host status `preflight_failed` | Are the FFmpeg DLLs in the same directory as the executable? | Copy `dev\n7.0.2\bin\*.dll` into the package dir and list them in `runtime.required_files` |
| "Unable to locate procedure entry point" at startup | Do packaged DLLs match the FFmpeg version used at build time? Does system `PATH` load another version first? | Rebuild with the n7.0.2 `.pc` / `.lib` and DLLs consistently, then replace |
| Manifest validation failure: `media_protocol_version is required` / `media processing expand only supports managed mode` / `non-storage manifest must not declare storage_type` | Are manifest fields set per B.2? | Add `media_protocol_version: "1"`, `mode: "managed"`, and remove Storage-only fields |
| Log `read bootstrap frame: ... plugin_id ... does not match`, exit code `1` | Do the package dir name / `manifest.id` / `pluginID` in `main.go` match? | Unify all three and rebuild |
| Status `handshake_failed`, error contains `media protocol version mismatch` / `returned nil video capabilities` / `ConfigureSession` | `GetCapabilities` return values; does `main.go` version match the manifest; is `gpu_scheduler_mode` `off` / `observe` / `enforce` | Fix plugin return values or host config, then `restart` |
| Video requests report `no ready video media plugin available` | Is the plugin enabled and `ready`? Was stop / restart just executed? | Enable and wait for `ready`; inspect `logs` |
| Business requests report `callback source client unavailable` / `invalid source descriptor` | Is the reverse callback established (certificate rotation logs)? Has `source_handle` expired or been revoked? | Restart the plugin to rebuild the session; watch handle expiry for long tasks |
| Always transcodes in software | Is `GetCapabilities` `hardware_types` empty? GPU drivers? Is GPU authorized in `enforce` mode? | Update graphics drivers / use an FFmpeg build with hardware acceleration; check `[gpu_scheduler]` device and mode |
| Store installation returns `ErrManagedNonStorage` | Does the host version include the `MediaProcessing` store admission? Is the declared `managed` type `Storage` / `MediaProcessing`? | Upgrade the host, or confirm the type/mode pairing (B.2) |
| GPU lease request or renewal fails | Scheduling mode, device quota, PostgreSQL connection, and `restricted` / `stale_host` in the compliance report | Restore ledger connectivity and check device budget and plugin logs; fall back to software or end the task according to actual capability; do not bypass authorization |

<a id="sec-appendix-c"></a>
## Appendix C: External AI Plugin GPU Scheduling and Acceptance

This section applies to external AI plugins that run **on the same machine as the host** and use the GPU. HTTP business and status endpoints still follow [Chapter 4](#sec-4); GPU scheduling uses a separate protected local IPC. A cross-host HTTP deployment does not imply same-host GPU scheduling access; plan and verify them separately. Managed media plugins use `HostGPU` over reverse mTLS; see [Appendix B](#sec-appendix-b).

<a id="sec-app-c-1"></a>
### C.1 Integration Boundary and Startup Arguments

- The host's `[gpu_scheduler] mode` defaults to `off`. `observe` records usage without enforcing hardware limits through leases; `enforce` requires participating GPU work to hold authorization.
- Production scheduling ledgers for `observe` / `enforce` use the host-configured PostgreSQL. When the ledger is unavailable, the host enters `restricted` and does not silently switch to an in-memory ledger; after the connection is restored, the host attempts recovery automatically.
- Local IPC uses a Windows Named Pipe or Unix Socket and verifies process and plugin identity; it is not an HTTP loopback interface. The instance must already be enabled on the host, and the plugin ID and instance key must match the host registration.
- The reference Python AI service uses `--gpu-ipc-endpoint` (or `LUMICHERA_GPU_IPC_ENDPOINT`) to connect to the host's actual `ipc_endpoint`. `--require-gpu-scheduler`, `LUMICHERA_GPU_SCHEDULER_MODE=enforce`, or `LUMICHERA_GPU_REQUIRE_SCHEDULER=1` enable the mandatory requirement; when not in CPU mode and the endpoint is missing, the service refuses to use the GPU.
- Pure CPU instances explicitly use `--device-mode cpu` (or `LUMICHERA_AI_DEVICE_MODE=cpu`). The host's compliance audit also checks the actual `using_gpu` in the status; configuration alone cannot claim a CPU exemption.

After the reference startup command in [§4.3](#sec-4-3), append the following for same-host enforced scheduling:

```text
--gpu-ipc-endpoint <host's actual IPC endpoint> --require-gpu-scheduler
```

Complete plugin registration, enablement, and identity configuration first, then check the IPC handshake. Do not write the instance key to logs or publish it in examples. The endpoint comes from the deployment environment; do not copy a path from another machine.

<a id="sec-app-c-2"></a>
### C.2 Lease Lifecycle and Device Binding

Same-host GPU AI plugins should follow the [GPU protocol](https://github.com/Maizer/lumichera_service/blob/main/src/proto/plugin/gpu/v1/gpu.proto) and the [Python reference runtime](https://github.com/Maizer/lumichera_service/blob/main/plugins/ai/ai_runtime.py), and verify:

1. Before model loading, acquire a resident lease and a loading slot, and renew during loading. After the model is ready, settle and return the loading slot. Inference requests acquire task leases tied to the current model lease and load generation.
2. Renew leases on a monotonic clock, and track in-flight tasks and release state. Release the task lease when the task ends. On model unload, stop new tasks and drain in-flight requests first, then notify unload, release model VRAM, and release the resident lease.
3. On disconnect, renewal failure, or an uncertain release result, pause related admission, re-handshake, and hand over leases with `Reconcile`. For in-flight or uncertain-release leases, obtain a new handle or an explicit host release confirmation; if neither is available, keep a conservative state and do not report recovery as successful. Declare `InFlightDrained` only when in-flight work has actually drained.
4. Bind execution to the physical device identity returned by the host. The reference CUDA implementation prefers `device_uuid`, then a non-negative `visible_index`; in strict mode, if both are missing, refuse the default card. Before loading, or when the actual execution device cannot be proven, observation records should mark `unknown`; a merely visible device must not be treated as the actual placement.

An unconfirmed lease does not mean the resource has been released. The host may conservatively keep it as `pending_verify`, and a resident lease is not reclaimed automatically just because it was unclaimed on reconnect. When troubleshooting, combine host logs with process state and follow the administrator procedure; do not delete ledger records directly.

<a id="sec-app-c-3"></a>
### C.3 Rollout, Acceptance, and Troubleshooting

1. **`off`**: deploy and enable the media plugin first; verify video probing, preview, and HLS; confirm that AI loads and infers normally.
2. **`observe`**: configure host devices with their physical identifiers, budgets, and the IPC endpoint, then restart the host; connect the same-host AI plugin to IPC. Compare the actual GPU devices with the observation records and check the load, resident, and inference events for both media and AI.
3. **Deployment acceptance**: in the target environment, test PostgreSQL table creation, fail-closed behavior on disconnect, recovery, and cross-restart handover; on real multi-GPU hardware, verify FFmpeg hardware decode/encode, actual AI placement, and resource contention; with a real AI subprocess, verify handshake, renewal, inference, and reclamation on abnormal exit. Per the implementation record, existing automated media integration tests use an in-memory ledger and cannot replace the live testing above.
4. **Pre-switch audit**: as an administrator, call `GET /system/gpu/compliance` and check that the response data has `ready_for_enforce=true`, `restricted=false`, and `stale_host=false`, and that `unconnected_ai_plugins` is empty; pure CPU instances should appear in `cpu_only_ai_plugins`. Fix issues per `remediation` and re-check. Unauthenticated requests return 401; non-administrators receive 403.
5. **`enforce`**: after the above acceptance, switch the host mode in a maintenance window and restart; enable mandatory scheduling for all same-host GPU AI instances and restart them, then check `compliant=true`, actual placement, video processing, and inference. Keep a fault-handling and rollback plan.

| Symptom | Check and Fix |
| --- | --- |
| AI refuses the GPU in enforce mode | Check the IPC endpoint, plugin enablement, ID and instance key; check the host scheduling mode and logs |
| `restricted=true` or requests are rejected | Check PostgreSQL, generation fencing, and device quotas; after the service recovers, wait for automatic recovery and re-check compliance |
| `unconnected_ai_plugins` is non-empty | Connect to local IPC per `remediation`; pure CPU instances should explicitly configure CPU and confirm status reports do not use the GPU |
| Model or inference does not recover after disconnect | Check reconnection and `Reconcile`, unfinished in-flight tasks, and uncertain releases; if leases cannot be confirmed, keep admission stopped |
| Actual placement differs from configuration | Check `device_uuid` / `visible_index`, device visibility, and drivers; verify the actual device on the target machine rather than only checking environment variables |

Implementation details and the current validation boundary are in the [media plugin and GPU scheduling implementation record](https://github.com/Maizer/lumichera_service/blob/main/docs/media-pluginization-and-gpu-scheduling-implementation.md).
