# Lumichera Plugin Development and Debugging Guide

**Language**: [中文](./lumichera-plugin-development-debugging-guide.md) | English

This guide covers all plugin forms currently supported by Lumichera, taking you from selection, development, local integration, and debugging all the way to troubleshooting and release. The host currently supports two public plugin categories:

- **Storage plugins (`Storage` · `managed`)**: Local child processes automatically started, monitored, and stopped by the host, communicating over encrypted gRPC (HTTP/2 + mTLS) to connect remote storage backends.
- **AI / Geo plugins (`FaceDetect` / `ImageTextToVector` / `GeoDetect` · `external`)**: HTTP services started and operated independently by you, authenticated with Bearer Tokens, reporting status via `/model/status` and "checking in" (reverse-registering) with the host.

### Quick Navigation by Role

- **Only want to develop a Go storage plugin**: Read [Chapters 1–3](#sec-1) + [Appendix B (Playbook)](#sec-appendix-b); consult [Appendix A](#sec-appendix-a) when you need low-level protocol details.
- **Only want to integrate an external AI / Geo HTTP service**: Read [Chapters 1, 2, 4, 5, and 7](#sec-1); Appendices A–C can be skipped.
- **Only want to deploy the existing image-text vector registration package**: Read [Section 4.2](#sec-4-2) + [Appendix D](#sec-appendix-d).
- **Preparing to package and publish a plugin to the official catalog**: Read [Chapter 2](#sec-2), [Chapter 6](#sec-6), and [Chapter 8 (Release Acceptance)](#sec-8-sub5); for ops approval, revocation, and signed publishing, see the [Official Catalog Daily Operations Manual](./operations.en.md).
- **Investigating historical refactors or maintaining the host itself**: See [Appendix C](#sec-appendix-c).

### Plain-Language Glossary

| Term | Plain-Language Meaning |
| --- | --- |
| **Host** | The main Lumichera program (`lumichera_service`), responsible for managing plugins and invoking plugin capabilities |
| **Plugin Manifest (`manifest.json`)** | The "ID card" placed at the root of the plugin package, telling the host who you are, which OS/arch you support, and how to start |
| **Catalog** | The "registered plugin roster" maintained by the host in `<app_dir>/app.toml`, read and written automatically by the host—do not edit manually |
| **Reverse Registration** | After an external plugin starts on its own, it proactively sends an encrypted HTTP request to the host to "check in" with its access URL and key |
| **Bootstrap Frame** | After launching a managed storage plugin, the host quietly sends encrypted config (temporary certificates and session token) over standard input (`stdin`) so secrets are not exposed on the command line |
| **Circuit Breaker (`circuit_open`)** | When a managed plugin crashes 5 times within 5 minutes, the host pauses auto-restart to protect the system; an administrator manually restarts it after fixing the issue |

> **Documentation Maintenance Convention**: The main text keeps the shortest integration path; Appendix A centralizes storage protocol rules, parameters, exit codes, and error semantics; Appendix B provides copy-pasteable operational steps. When the main text or Appendix B references specific constraints, Appendix A is authoritative; when documentation conflicts with source code, the current source code is authoritative.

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
- [3. Managed Plugins (Storage · gRPC/1/mTLS)](#sec-3)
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
- [Appendix B: Storage Plugin Development Guide (Playbook)](#sec-appendix-b)
  - [1. Define Plugin Boundaries First](#sec-app-b-1)
  - [2. Build and Verify the Reference Plugin](#sec-app-b-2)
  - [3. Create Your Own Go Plugin](#sec-app-b-3)
  - [4. Debug Storage Protocol v1 (gRPC)](#sec-app-b-4)
  - [5. Add Capabilities as Needed](#sec-app-b-5)
  - [6. Publish, Enable, and Bind](#sec-app-b-6)
  - [7. Acceptance and Troubleshooting](#sec-app-b-7)
- [Appendix C: Storage Driver Pluginization Implementation Flow and Verification Records](#sec-appendix-c)
  - [1. Pre-Implementation Checks and Baseline Confirmation](#sec-app-c-1)
  - [2. Phased Implementation Flow and Code Locations](#sec-app-c-2)
  - [3. Issues Found and Fixed During Implementation](#sec-app-c-3)
  - [4. Verification Records and Results](#sec-app-c-4)
  - [5. Transition Retentions and Next Release Steps](#sec-app-c-5)
- [Appendix D: External Image-Text Vector Registration Package](#sec-appendix-d)
  - [D.1 Registration Package Description (README)](#sec-appendix-d-1)
  - [D.2 Standalone Deployment Guide](#sec-appendix-d-2)

<a id="sec-1"></a>
## 1. Plugin Forms Overview

<a id="sec-1-1"></a>
### 1.1 Plugin Matrix

| Form | `type` | `mode` | Host Discovery | Runtime & Communication | Current Repo Examples |
| --- | --- | --- | --- | --- | --- |
| Managed Storage Plugin | `Storage` | `managed` | Local package dir scan or Registry install | Host launches executable child process; stdin bootstrap frame delivers mTLS credentials; local gRPC/HTTP2 + mTLS | [webdav](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json), [s3](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json), [onedrive](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/manifest.json), [googledrive](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/manifest.json) |
| External Face Plugin | `FaceDetect` | `external` | Reverse registration, or import `external` package then register endpoint | Standalone HTTP service; Bearer Token; `/model/status` + `/detect_faces` | [face manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/manifest.json), [face/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/ai.py) |
| External Image-Text Vector Plugin | `ImageTextToVector` | `external` | Same as external face plugin | Standalone HTTP service; Bearer Token; `/model/status` + `/text_to_vector` + `/image_to_vector` | [imgtext manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/manifest.json), [imgtext/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py), [external registration package example](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/manifest.json) |
| External Geo Plugin | `GeoDetect` | `external` | Same as external plugins | Standalone HTTP service; health probed via `/model/status` | No standalone example implementation in current repo |
| Built-in Storage Driver | — | — | Static host code | In-process call, not a plugin | [local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/local.go), etc. |
| `Backup` | `Backup` | — | Moved back into host built-ins | No longer a public plugin type | — |

Notes:

- `Storage` plugins must be installed from a local package directory or Registry and launched as managed processes by the host; they cannot reverse-register over HTTP.
- Currently only `Storage` supports `managed` child-process mode; any other plugin type declaring `managed` is rejected during compatibility checks (`ErrManagedNonStorage`).
- Built-in storage drivers such as `local` live directly in host code, are not plugins, and cannot be bound to a `PluginID`.

<a id="sec-1-2"></a>
### 1.2 Selection Flow

```mermaid
flowchart TD
    A[Developing a plugin] --> B{Connecting a remote storage backend?}
    B -- Yes --> C[Storage + managed + grpc/1/mtls]
    C --> D[Local expand package debugging<br/>or publish to Registry]
    B -- No --> E{Service type}
    E --> F[FaceDetect / ImageTextToVector / GeoDetect]
    F --> G[external HTTP service<br/>reverse registration or external manifest package]
    G --> H[Health check /model/status<br/>business APIs per type]
```

<a id="sec-1-3"></a>
### 1.3 Reference Entry Index

| Purpose | Reference File |
| --- | --- |
| Managed storage process entrypoint | [plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) |
| gRPC server / client | [plugin_grpc_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go), [plugin_grpc_client.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go) |
| Driver interface | [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go) |
| Transport layer (bootstrap frames, mTLS, cert rotation) | [src/core/plugintransport](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport) |
| Managed session / Supervisor | [managed_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/managed_session.go), [supervisor_transport.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/supervisor_transport.go) |
| Storage config schema parsing & built-in sources | [src/core/storageschema](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema), [schema_provider.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/schema_provider.go) |
| External reverse-registration client | [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py) |
| External status field builder | [ai_runtime.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/ai_runtime.py) |
| Probe status parser | [probe.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/probe.go) |
| Plugin management service & APIs | [service/app/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand), [api/appstore/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/api/appstore/expand) |

---

<a id="sec-2"></a>
## 2. Common Model and Directory Conventions

<a id="sec-2-1"></a>
### 2.1 Core Identifiers

| Concept | Description |
| --- | --- |
| Plugin ID | `id` in the manifest, globally unique; install/start/stop operations for the same plugin ID are serialized. Only `[A-Za-z0-9_.-]` allowed, length ≤ 128, cannot be `.` or `..`, and cannot contain `..` path segments |
| Plugin Type | `type` in the manifest: `Storage` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| Run Mode | `mode` in the manifest: `managed` (host-managed child process) / `external` (standalone HTTP service) |
| Driver Type | `storage_type`, used only by `Storage` plugins; v1 must declare exactly one valid type (cannot use built-in `local`) |
| Instance Name | Name given to a concrete storage instance in the storage config API, e.g. `dav_demo` |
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
      config.schema.json           # Optional config schema for managed plugins (UTF-8 LF)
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
| `type` | `Storage` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| `name` | Display name; non-empty, UTF-8 length ≤ 32 bytes |
| `version` | Version string (required); for Registry publishing, use SemVer without a `v` prefix or `+build` metadata (e.g., `1.2.0`, `1.3.0-beta.1`), matching the catalog record |
| `mode` | `managed` or `external` |
| `protocol_version` | **Required string**, currently only `"1"` is supported; missing, `null`, empty, whitespace-only, or non-string values are rejected as invalid manifests, and other versions are rejected as incompatible |
| `icon` | Optional, relative path inside package. The official catalog accepts only PNG icons (≤ 1 MiB, dimensions 1..1024 px, valid IHDR); every ZIP with an icon in the same Release must have the same SHA-256 |
| `health` | Health check configuration: `path`, `interval_sec`, `timeout_sec`, `ready_timeout_sec` |
| `compatibility` | Compatibility range: `os`, `arch`, `min_service_version`, `max_service_version` (closed interval; optional `v` prefix and `+build` allowed in manifest, forbidden in Registry `release-assets.json`) |
| `models` | Optional model asset declarations (`bundled` / `external` / `download`). `bundled` must be packed in the ZIP with a real SHA-256; `external` is fetched and verified by the deployer; `managed` forbids `source: "download"` with `required: true` (omitting `required` defaults to `true`) |

`manifest.json` must be UTF-8 encoded and ≤ 256 KiB; the legacy `storage_drivers` array field is no longer accepted.

`health` defaults and upper bounds:

- `interval_sec` (probe interval): default `15`s, max `3600`s
- `timeout_sec` (single probe timeout): default `5`s, max `300`s
- `ready_timeout_sec` (startup readiness timeout): default `120`s, max `3600`s

Except for managed storage plugins, if `health.path` is omitted from the manifest, the host automatically fills in `/model/status`.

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
- Installed `Storage` plugins auto-start with the host only when enabled and `runtime.auto_start = true`.

---

<a id="sec-3"></a>
## 3. Managed Plugins (Storage · gRPC/1/mTLS)

<a id="sec-3-1"></a>
### 3.1 Scope

Currently only `type: "Storage"` + `mode: "managed"` can be published and run. `Storage` data-plane contract `storage_protocol_version` is currently fixed at `"1"`, and transport is fixed at:

```json
{
  "protocol": "grpc",
  "version": "1",
  "security": "mtls"
}
```

<a id="sec-3-2"></a>
### 3.2 Key Manifest Rules

Referencing the [WebDAV plugin manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json), a minimal managed storage plugin manifest looks like:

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
- `config_schema` (optional, strongly recommended): relative path inside the package (e.g., `"config.schema.json"`) pointing to a JSON Schema describing user configuration fields (≤ 32 KiB, ≤ 64 fields, ≤ 16 groups, UTF-8 without BOM with LF line endings, no trailing content, duplicate keys, `NaN`/`Infinity`, or unknown top-level fields). Path traversal and symlinks are forbidden. Any `mode == "managed"` plugin type may declare it (only `external` plugins may not). Manifest parsing only recommends listing it in `runtime.required_files`, but **development and release acceptance require** listing it in `runtime.required_files` and keeping it byte-for-byte SHA-256 identical to the embedded bytes in the binary. The host validates both schema legality and raw-byte SHA-256 during install, local scan, and startup. See [Appendix A §2.3](#sec-app-a-2-3) for field, type, and location-role rules.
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

Reuse the host-provided `storage.RunManagedPlugin`:

```go
package main

import (
    _ "embed"
    "os"

    "lumichera_service/core/storage"
    "lumichera_service/core/storage/driver/acme"
)

//go:embed config.schema.json
var configSchemaRaw []byte

func main() {
    os.Exit(storage.RunManagedPlugin(storage.ManagedPluginConfig{
        PluginID:        "acme_storage",
        Version:         "1.0.0",
        ConfigSchemaRaw: configSchemaRaw,
        DriverCaps: map[string]storage.Caps{
            acme.DriverType: acme.DriverCaps,
        },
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

When `config_schema` is declared in `manifest.json`, Go plugins must pass the exact same bytes as the packaged `config.schema.json` via `ManagedPluginConfig.ConfigSchemaRaw` (`//go:embed` is recommended; official built-in plugins use `storageschema.MustBuiltinRaw(...)`). `RunManagedPlugin` automatically parses and validates the schema and computes its raw-byte SHA-256 during both `--check` and startup, then reports it to the host during the `GetCapabilities` handshake; see [Appendix A §2.3](#sec-app-a-2-3).

`Builders` selects a constructor by `driver_type`. `GRPCPluginServer` automatically performs type assertions on the built instance to detect these optional capability interfaces:

| Interface | Purpose |
| --- | --- |
| `StreamPutter` | Streaming upload with known length |
| `MultipartUploader` | Multipart sessions: `CreateMultipart` / `UploadPart` / `ListParts` / `CompleteMultipart` / `AbortMultipart` |
| `FragmentUploader` | Resumable range uploads: `CreateFragment` / `QueryOffset` / `UploadRange` / `AbortFragment` |
| `ThumbRenderer` | Server-side thumbnail rendering |
| `Sizer` | Object size lookup |

The base `Storage` interface must be implemented (see [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)):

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

> **Tip for Go developers**: If you reuse `storage.RunManagedPlugin` above, bootstrap-frame parsing, mTLS certificate verification, certificate rotation, and the health check framework are all handled automatically. You only need to understand the overall flow; implementing the transport contract item by item per [Appendix A](#sec-appendix-a) is only needed for non-Go languages.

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

1. **Prepare the local plugin package directory** (below uses the repo's built-in WebDAV plugin, whose manifest declares `windows/amd64` only. `acme_storage` in §3.2–§3.3 is a template for creating a new plugin and does not exist in the repo):
   - **Create directory and copy manifest & schema**: under `<app_dir>/expand/`, create a regular folder named `lumichera_storage_webdav` (must match `id` in `manifest.json` exactly), then copy `plugins/storage/webdav/manifest.json` and `plugins/storage/webdav/config.schema.json` into it (keep UTF-8 LF line endings, matching embedded bytes).
   - **Place the executable**: the Windows manifest sets `runtime.command` to `storage-plugin-webdav.exe`. From the repo root, build with CGO disabled directly into the plugin folder (replace `$AppDir` with your actual `<app_dir>`; keep quotes if paths have spaces):
     ```powershell
     $AppDir = 'C:\path\to\app'
     $env:CGO_ENABLED = '0'
     go build -o "$AppDir/expand/lumichera_storage_webdav/storage-plugin-webdav.exe" ./src/cmd/storage-plugin-webdav
     ```
     For local build and self-check on Linux / macOS only, make a separate copy of the manifest, update `compatibility.os` / `arch` to your target platform, and change `storage-plugin-webdav.exe` in `runtime.command` and `runtime.required_files` to `storage-plugin-webdav`, then run (replace `app_dir` with your actual `<app_dir>`):
     ```sh
     app_dir="/path/to/app"
     CGO_ENABLED=0 go build -o "$app_dir/expand/lumichera_storage_webdav/storage-plugin-webdav" ./src/cmd/storage-plugin-webdav
     ```
   - **Run local self-check**: in the plugin directory run `.\storage-plugin-webdav.exe --check` (`./storage-plugin-webdav --check` on Linux / macOS). Exit code should be `0` with output:

```text
ok plugin=lumichera_storage_webdav version=1.0.0 storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

2. Verify `<app_dir>` configuration (`[plugin] app_dir` in `src/app.toml`, or default `./app` under the host working directory).
3. Restart the host so it scans and imports `<app_dir>/expand/lumichera_storage_webdav/`.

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

id=lumichera_storage_webdav&active=true
```

Once enabled, the managed plugin automatically attempts to start; you can also call `POST /appstore/expand/start` directly.

5. **Check runtime status and logs**: confirm status becomes `ready`, and inspect recent output via logs if startup fails:

```http
GET /appstore/expand/status?id=lumichera_storage_webdav
GET /appstore/expand/logs/lumichera_storage_webdav
```

6. **Test and save a storage instance locally**: first call `testconfig` to dry-run candidate settings without persisting:

```http
POST /storage/drivers/dav_demo/testconfig
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Root=photos&Settings.base_url=https%3A%2F%2Fexample.com
```

`testconfig` only validates candidate settings and does not save the instance. Submit the full form to save, then read it back and test the saved instance:

```http
PUT /storage/drivers/dav_demo
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Root=photos&Settings.base_url=https%3A%2F%2Fexample.com

GET /storage/drivers/dav_demo
POST /storage/drivers/dav_demo/test
```

**Managed plugins cannot be started manually like normal services**: passing only `--port` exits immediately with code `2` (missing `--bootstrap-stdin`); passing both `--port` and `--bootstrap-stdin` reads the first stdin frame and exits with code `1` if the pipe closes early, the frame is invalid, or 30 seconds elapse. Use the test harnesses during development:

- In-process real mTLS: see [WebDAV plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go) and `core/storage/plugintest`
- Real child process + bootstrap frame: see `TestManagedPluginProcessServesGRPCOverBootstrapPipe` in [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go)

Run these cross-platform test commands from the repo root (Linux / macOS / Windows):

```sh
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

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

- `FaceDetect`: example [plugins/ai/face/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/ai.py)
- `ImageTextToVector`: example [plugins/ai/imgtext-to-vector/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py)
- `GeoDetect`: probed by the host as an `external` type; no standalone example in this repo yet

External plugins are HTTP services you launch independently—the host does not spawn or supervise them. There are two integration options:
- **Direct reverse registration**: no manifest package; start the service and send a registration request directly to the host (good for quick local integration).
- **Install package then register**: install an `external` manifest package via local scan or Registry so the host stores name, icon, and metadata, then have the external service reverse-register its real URL and key (recommended for formal distribution).

<a id="sec-4-2"></a>
### 4.2 External Manifest Example

The repo contains two different image-text vector plugin manifests—do not mix them up during integration:

| Source | Plugin ID | Purpose |
| --- | --- | --- |
| [plugins/ai/imgtext-to-vector/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/manifest.json) | `image-text-vector` | In-repo AI reference service, also the default ID of the [Python script](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py) |
| [Standalone registration package manifest](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/manifest.json) | `lumichera_plugin_imgtext_to_vector` | Minimal `external` registration package; should update the same record after import |

When testing with the standalone registration package, you must explicitly set `LUMICHERA_PLUGIN_ID=lumichera_plugin_imgtext_to_vector` (or `--plugin-id lumichera_plugin_imgtext_to_vector`) and keep `type=ImageTextToVector` and `protocol_version="1"` consistent. Otherwise, the host creates a second `manual` record under the default ID while the package record remains without a usable URL. Example standalone registration manifest:

```json
{
  "schema_version": 1,
  "id": "lumichera_plugin_imgtext_to_vector",
  "kind": "expand",
  "type": "ImageTextToVector",
  "name": "图文转向量",
  "version": "1.0.0",
  "author": "Lumichera",
  "homepage": "",
  "description": "Converts Chinese text or images into vectors for semantic search and image-text matching.",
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
| `--plugin-id` / `LUMICHERA_PLUGIN_ID` | Plugin ID; defaults are `face-detect-core` for face and `image-text-vector` for vector. Override explicitly to `lumichera_plugin_imgtext_to_vector` when pairing with the standalone registration package |
| `--plugin-name` / `LUMICHERA_PLUGIN_NAME` | Display name |
| `--plugin-version` / `LUMICHERA_PLUGIN_VERSION` | Version string, default `1.0.0` |
| `--icon` / `LUMICHERA_PLUGIN_ICON` | Icon file path; uses built-in SVG when omitted |
| `--allow-insecure-no-auth` | Allowed only for local debugging when `--service-url` is not configured |

Any launch method works as long as the auth token, host URL, plugin reachable URL (and optional model directory) are passed. Below are **cross-platform direct CLI examples (Linux / macOS / Windows)** (substitute `python3` if needed):

**1. Start the face reference service**:

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8001
```

**2. Start the image-text vector reference service** (without `--model-path`, it stays `idle` until you call `POST /model/load`):

- Using the reference service's default plugin ID (`image-text-vector`):

```sh
python plugins/ai/imgtext-to-vector/ai.py --host 127.0.0.1 --port 8002 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8002 --model-path "<local Chinese-CLIP model dir>"
```

- Pairing with the standalone registration package `lumichera_plugin_imgtext_to_vector` (add `--plugin-id` so reverse registration updates the same record):

```sh
python plugins/ai/imgtext-to-vector/ai.py --host 127.0.0.1 --port 8002 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8002 --model-path "<local Chinese-CLIP model dir>" --plugin-id lumichera_plugin_imgtext_to_vector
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
- Python implementations can reuse [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py).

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
  "id": "face-detect-core",
  "name": "Face Detect",
  "type": "FaceDetect",
  "url": "http://127.0.0.1:8001",
  "key": "unique-bearer-secret",
  "time": "1797380000",
  "icon": "data:image/svg+xml;base64,...",
  "version": "1.0.0",
  "author": "Lumichera",
  "description": "External face detection service",
  "homepage": "",
  "protocol_version": "1"
}
```

- Re-registering an existing ID updates metadata, URL, or runtime state. For `local` or `store` plugins, the host verifies that `type` and `protocol_version` match the original manifest, rejecting mismatches with `ErrIdentityMismatch` or `ErrProtocolVersionMismatch`.
- **Unregister route and method**: the current host exposes `POST /appstore/expand/register/delete` (form field `info`). In the repo, `unregister()` in [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py) still uses the old `DELETE /appstore/expand/register` route, which fails against the current host and breaks URL/token rotation flows relying on unregistration; until that reference client is updated (separate code fix), callers must use `POST`.
- **Unregister behavior**: `manual` records are deleted completely (including icon and runtime state); `local` / `store` records keep the package directory, catalog entry, version, source, and enabled state, clearing only the active URL and setting runtime state to `stopped` so re-registering the same ID with a new URL resumes service.
- Unregister payloads include `id`, `url`, `key`, and `time` (`protocol_version` is ignored); `url` and `key` must match the currently registered record or the host returns `401`.
- `Storage` cannot be registered manually via `/appstore/expand/register`; managed gRPC plugins do not use HTTP register/unregister endpoints.
- Direct reverse registrations without a package are recorded as `mode = external`, `source = manual`, and their `key` is persisted in `<app_dir>/app.toml`. Use high-entropy random keys and tighten config file permissions in production.

<a id="sec-4-6"></a>
### 4.6 Business API Contracts

#### FaceDetect

Host call site: [core/ai/facedetect/detect.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/facedetect/detect.go).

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

Host call sites: [textvector/vector.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/textvector/vector.go) and [imagevector/vector.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/imagevector/vector.go).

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

4. Verify the registration record in the host: call `GET /appstore/expand/list` and check `Id`, `Source`, `Url`, and `Activated`. When using `lumichera_plugin_imgtext_to_vector`, verify `Id` matches and no extra `manual` record for `image-text-vector` was created.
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
      "Id": "face-detect-core",
      "Name": "Face Detect",
      "Url": "http://127.0.0.1:8001",
      "Kind": "expand",
      "Type": "FaceDetect",
      "Mode": "external",
      "Source": "manual",
      "Version": "1.0.0",
      "Activated": true,
      "Runtime": {
        "Id": "face-detect-core",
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
    "face-detect-core": {
      "Id": "face-detect-core",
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

<a id="sec-6-1"></a>
### 6.1 Packaging and Versioning

Two package types can currently be published to the Registry:

1. **Managed Storage program package**: ZIP root contains `manifest.json`, the executable referenced by `runtime.command`, and `config.schema.json` referenced by `config_schema` (when declared, it must also appear in `runtime.required_files` and match embedded binary bytes), meeting `grpc/1/mtls` manifest rules. Unix executables must keep executable permission bits.
2. **External registration package**: ZIP root contains `manifest.json` (plus optional PNG icon and deployment docs) to register identity and version metadata; the host does not deploy or launch external services from this ZIP—deployers run and reverse-register them separately.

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

**External example** (consistent with the officially approved `lumichera_plugin_imgtext_to_vector` `1.0.0` registration asset filename):

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "file": "candidate-lumichera_plugin_imgtext_to_vector-1.0.0-any-any.zip",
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

1. **In the `lumichera_plugins_control` repo root**, run single-package and full-release validation. The example below uses the currently supported **External** package (matching §6.2 asset naming; change `--no-prerelease` to `--prerelease` for prereleases):

```powershell
python -m app.cli inspect .\dist\candidate-lumichera_plugin_imgtext_to_vector-1.0.0-any-any.zip --os any
python -m app.cli verify-release --plugin-id lumichera_plugin_imgtext_to_vector --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
```

   `inspect` validates a single ZIP layout and `manifest.json`; `verify-release` also checks Git tag, version, prerelease flag, `release-assets.json`, and multi-package consistency within the same Release. Both commands require `"protocol_version": "1"` explicitly.

> **Storage publishing prerequisite (currently blocked)**: host support for running managed `Storage` plugins does not mean the official catalog is ready to publish them. When tested on 2026-12-20 against local `lumichera_plugins_control` commit `29c323b`, running `inspect` on a `Storage` ZIP exited with code `1` and explicitly rejected `Storage` (currently only `FaceDetect`, `ImageTextToVector`, and `GeoDetect` are accepted). Unblock condition: upgrade the control tool and publishing workflows to commits supporting `Storage` and the new fields, and complete regression acceptance. Until then, do not mark Storage package validation as passed; once unblocked, run acceptance using the IDs and filenames matching §3.2–§3.3 and §6.1–§6.2 (`--plugin-id acme_storage`, `acme_storage-1.0.0-windows-amd64.zip`).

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

For complete Registry admission, TUF signing, upgrade/rollback, and error code details, see [Appendix A](#sec-appendix-a) Chapter 12 and [service/app/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand).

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
| Status `handshake_failed` | Do `PluginControl.Describe` identity/version/type/transport match? Is `grpc.health.v1.Health` SERVING? Are required services registered? Do `StorageInstance.GetCapabilities` `drivers` and `config_schema_version`/`config_schema_sha256` match? | Fix `NewGRPCPluginServer` config and manifest; ensure embedded schema bytes match packaged file exactly (LF endings); do not invent an HTTP health path |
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

- [ ] `--check` exits 0 and outputs `transport=grpc/1/mtls` (and `config_schema_version=1` when `ConfigSchemaRaw` is set)
- [ ] Manifest includes `transport: grpc/1/mtls`, `--bootstrap-stdin`, and `${PORT}`, with no `health.path`, `--token`, `${TOKEN}`, or `--service-url`
- [ ] When `config_schema` is declared, `config.schema.json` is UTF-8 LF, ≤ 32 KiB, listed in `runtime.required_files`, byte-for-byte SHA-256 identical to embedded binary bytes, and correctly sets `secret`/`managed` and `location_role`
- [ ] `runtime.env_type`, `command`, and `required_files` resolve cleanly in preflight
- [ ] First frame read within 30s; subsequent rotation frames handled; process exit/pipe error triggers shutdown
- [ ] Required gRPC services and `Describe` identity/version/drivers match completely
- [ ] mTLS, session token, 4 MiB message limit, streaming frames, and error details conform to spec
- [ ] Two instances bound to the same plugin stay isolated; object R/W, range read, delete, resume/OAuth (if supported) pass E2E
- [ ] Logs never leak keys/certs; business data written only to `LUMICHERA_PLUGIN_DATA_DIR`

<a id="sec-8-sub3"></a>
### External Plugins

- [ ] All 4 `/model/status` fields are strings, status enum valid, clear `error_code` on failure
- [ ] Bearer token strictly enforced; registration key matches service token
- [ ] Reverse registration encryption, timestamp, and icon follow spec; unregistration uses `POST /appstore/expand/register/delete`; reference client's legacy `DELETE` limitation noted; **verify unregistration by source**: `manual` deletes the entire record, `local`/`store` keeps install record, version, source, and enabled state while clearing URL and setting runtime state to `stopped`
- [ ] First manual registration defaults to disabled; verify `Id`, `Source`, `Url`, `Activated` in `GET /appstore/expand/list`, enable via `PATCH /appstore/expand/active`, and verify `ready` + `Online=true` in `GET /appstore/expand/status`
- [ ] Standalone registration package and reference service use matching plugin IDs; `lumichera_plugin_imgtext_to_vector` creates no extra `manual` record
- [ ] Business API shapes, dimensions/stream format, and timeouts pass host validation; actual host-side business call verified
- [ ] Listen address, advertise address, and Service URL are all reachable in cross-host setups
- [ ] Status endpoint exposes model-load failures and recovers to `ready` after fix

<a id="sec-8-sub4"></a>
### Security

- [ ] Never commit or log private keys, mTLS certs, session tokens, or Bearer tokens
- [ ] Managed plugins do not read external `.env` files or CLI flags for secrets; use stdin bootstrap frames exclusively
- [ ] Management endpoints protected with admin/operator permissions and never exposed to untrusted networks
- [ ] Production restricts access to `<app_dir>/app.toml` and Registry config

<a id="sec-8-sub5"></a>
### Release Acceptance

- [ ] Record target host version, OS/arch platform, plugin version, and asset SHA-256 for this acceptance run
- [ ] `manifest.json` sits at ZIP root; static checks (`inspect` / `verify-release` in `lumichera_plugins_control` and local checks in `lumichera_plugin_registry`) all pass; **current blocker**: official catalog publishing of `Storage` is blocked until control tooling and workflows supporting `Storage` finish regression (host support for running `Storage` does not imply catalog publishing readiness)
- [ ] `Storage` plugin passes positive and negative mTLS acceptance: valid client cert connects and passes gRPC `Health.Check`; missing or invalid/untrusted certs are rejected on both connection and health check
- [ ] `External` plugin unregistration verified by source: `manual` deletes record completely; `local`/`store` preserves record/version/source/enabled state, clears URL, sets `stopped`
- [ ] After upgrade and rollback on target host version/platform, existing business data (`LUMICHERA_PLUGIN_DATA_DIR` or remote storage) remains readable
- [ ] Revoked versions from the official catalog are blocked from install (or enable) on target host, and remain blocked after host restart
- [ ] GitHub asset identity verification (`asset_id` and `download_url` from real Release) explicitly passed in review logs with no degraded/skipped warnings

---

<a id="sec-9"></a>
## 9. References

- [Storage Plugin Development and Integration Specification](#sec-appendix-a)
- [Storage Plugin Development Guide (Playbook)](#sec-appendix-b)
- [Storage Driver Pluginization Implementation Record](#sec-appendix-c)
- [Storage Plugin Config Schema Plan](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-plugin-config-schema-plan.md)
- [Storage Plugin Config Schema Implementation and Verification](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-plugin-config-schema-implementation.md)
- [Storage OAuth Authorization Frontend Guide](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-oauth-frontend-guide.md)
- [Storage Config Schema Core Package and Built-in Sources](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema)
- [Managed Transport and Bootstrap Frames](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport)
- [Managed Storage gRPC Client/Server](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage)
- [Plugin Catalog and Manifest Validation](https://github.com/Lumichera/lumichera_service/tree/main/src/core/app)
- [Plugin Business Service and Reverse Registration](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand)
- [Plugin Management API Routes](https://github.com/Lumichera/lumichera_service/tree/main/src/api/appstore/expand)
- [AI External Plugin Examples](https://github.com/Lumichera/lumichera_service/tree/main/plugins/ai)
- [AI External Plugin Tests](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/test_ai_plugins.py)
- [Official Plugin Registry Daily Operations Manual (`lumichera_plugin_registry`)](./operations.en.md)
- [Official Plugin Registry Local Validation (`lumichera_plugin_registry`)](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/README.md#本地校验)

---

<a id="sec-appendix-a"></a>
## Appendix A: Storage Plugin Development and Integration Specification (Managed gRPC · `storage_protocol_version: "1"`)

> **Audience**: Storage driver plugin developers, plugin packagers and Registry publishers, integration and ops engineers.
> **Protocol Sources of Truth**:
> - Plugin process and bootstrap frames: [plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go)
> - gRPC server: [plugin_grpc_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go)
> - gRPC client and streaming frames: [plugin_grpc_client.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go)
> - Host proxy and retry: [plugin_proxy_grpc.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy_grpc.go)
> - Error model: [plugin_errors.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_errors.go)
> - Config Schema parsing and built-in sources: [core/storageschema](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema)
> - Transport layer (mTLS, bootstrap frames, rotation, callback listener): [core/plugintransport](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport)
> - Protocol definitions: [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) · [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)
> **Companion Content**: The [Storage Plugin Development Guide (Playbook)](#sec-appendix-b) is integrated as Appendix B; remaining historical docs are not retained in the current repo.

This document defines the complete contract for developing, self-checking, packaging, registering, installing, and binding **managed storage plugins** (`type: "Storage"` + `mode: "managed"` + `transport: grpc/1/mtls`). All rules follow the current source code; when conflicts occur, source code wins.

> **Transport model completely replaced**: Managed plugins expose **native gRPC over HTTP/2 + TLS 1.3 mutual auth (mTLS)** only—there is no REST/JSON listener, and `Authorization: Bearer <token>` and `/storage/v1/*` routes are no longer used. The legacy HTTP prototype (`PluginServer` in `plugin_server.go`) remains solely for historical unit tests; **do not** build new plugins on it.
>
> **v1 official support scope**: Managed v1 officially supports **Go** plugin development only (reusing `core/storage`, `core/plugintransport`, and generated code in `src/proto/plugin/**`). No cross-language SDK is provided and non-Go implementations are not officially certified; if another language is required, implement the full transport contract yourself per [Table A-2](#sec-app-a-appendix-b).

---

<a id="sec-app-a-0"></a>
### 0. Scope and Immutable Boundaries

| Owner | Responsibility | Notes |
|---|---|---|
| **Plugin process** | Driver implementation, plugin-side gRPC server, own OAuth refresh, in-instance session cache | Deliverable of this specification |
| **Host (Lumichera Service)** | `blob`/`cache` routing, logical object keys, replica tables, resumable upload session tables, local hot cache/temp files, local thumbnail persistence, OAuth token persistence, instance binding & switching, policy & revocation, mTLS sessions & cert rotation | Plugin **must not** take over |
| **Transport layer** | Per-session ephemeral CA, mTLS certs, anonymous pipe bootstrap frames, session token, cert rotation & shared callback trust set | Implemented in `core/plugintransport`; Go plugins get it automatically via `RunManagedPlugin` |
| **Permanently built-in** | `local` driver, WebDAV local-directory mode ([webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go)) | Cannot be split out or bound to `plugin_id` |

Hard constraints:

1. `type == "Storage"` extensions in v1 **allow only** `mode: "managed"`, and `runtime.auto_start` must be `true`.
2. `storage_type` must declare **exactly one** driver type (lowercase, unique after deduplication), and **must not** be `"local"`; declaring multiple distinct types returns `ErrMultipleStorageDrivers`.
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

Actual layout of existing implementations in the repo:

```text
src/
├── cmd/storage-plugin-<type>/main.go        # Plugin process entrypoint (main package)
├── core/storage/driver/<type>/              # Driver implementation, unit tests / plugin_e2e_test.go
└── proto/plugin/
    ├── common/v1/{common.proto,common.pb.go,common_grpc.pb.go}
    └── storage/v1/{storage.proto,storage.pb.go,storage_grpc.pb.go}
plugins/storage/<type>/manifest.json         # Release manifest
```

The repo root has `go.work` (`use ./src`), so from the repo root you can run `go build ./src/cmd/storage-plugin-<type>` directly.

**Standalone repository development**: the Go module path is `lumichera_service`, **not** a publicly `go get`-able module. If developing in a separate repo:

1. Include this repo's `src/` as a local module (or vendored copy) and add to `go.mod`:

```go
require lumichera_service v0.0.0

replace lumichera_service => ../lumichera_service/src
```

2. Also depend on `google.golang.org/grpc`, `google.golang.org/protobuf`, `github.com/google/uuid`, etc. (matching versions in `src/go.mod`).
3. Alternatively, add `<type>` directly inside the main repo following the layout above and maintain `plugins/storage/<type>/manifest.json`.

<a id="sec-app-a-1-2"></a>
#### 1.2 Process Entrypoint

Reuse `storage.RunManagedPlugin`: it handles `--port` / `--bootstrap-stdin` / `--check` parsing, reading bootstrap frames, creating the mTLS session, wiring `GRPCPluginServer`, handling cert rotation frames, and graceful shutdown.

```go
package main

import (
	_ "embed"
	"os"

	"lumichera_service/core/storage"
	mydriver "lumichera_service/core/storage/driver/<type>"
)

//go:embed config.schema.json
var configSchemaRaw []byte

func main() {
	os.Exit(storage.RunManagedPlugin(storage.ManagedPluginConfig{
		PluginID:        "lumichera_storage_<type>",
		Version:         "1.0.0",
		ConfigSchemaRaw: configSchemaRaw,
		DriverCaps: map[string]storage.Caps{
			mydriver.DriverType: mydriver.DriverCaps,
		},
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

Note: `ManagedPluginConfig` has **no** `HealthPath` field; process health is reported by gRPC `grpc.health.v1.Health`, and `health.path` is neither needed nor allowed in the manifest. If `config_schema` is declared in the manifest, `ConfigSchemaRaw` must come from compile-time embedded bytes (e.g., `//go:embed config.schema.json`; official built-in plugins reuse `storageschema.MustBuiltinRaw(...)`)—never read an external file from disk at runtime.

`Builders` maps driver type → instance constructor. `GRPCPluginServer` looks up the constructor by `driver_type` and **automatically** asserts optional interfaces (`StreamPutter` / `MultipartUploader` / `FragmentUploader` / `ThumbRenderer` / `Sizer`) without a manual capability list. `AllowThumbRender *bool` allows disabling `ThumbRenderer` per instance (S3 uses it for the `render_thumb` switch).

<a id="sec-app-a-1-3"></a>
#### 1.3 Required Interface

`Storage` is the only required interface (see [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)):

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
| `storage_type` | Yes | **Exactly one** normalized driver type (`^[a-z][a-z0-9_-]{0,63}$`, no `"local"`); missing `ErrStorageDriversRequired`, invalid `ErrInvalidStorageDriver`, multiple distinct `ErrMultipleStorageDrivers` |
| `config_schema` | No (strongly recommended) | Relative in-package path (e.g., `"config.schema.json"`); allowed on any `mode == "managed"` plugin (not on `external`); `Storage` additionally requires schema `driver_type` to match `storage_type[0]`; no `..`, absolute paths, or symlinks/reparse points; valid UTF-8 JSON (LF recommended) ≤ 32 KiB; see [§2.3](#sec-app-a-2-3) |
| `mode` | Yes | `"managed"` only; `external` returns `ErrStorageModeUnsupported` |
| `transport` | Yes (new plugins) | Fixed `{"protocol":"grpc","version":"1","security":"mtls"}` (trimmed/lowercased). Under strict admission: missing returns `ErrTransportRequired`, non-`grpc/1/mtls` returns `ErrUnsupportedTransport`, non-managed Storage returns `ErrTransportNotAllowed` (see note below for legacy transition) |
| `compatibility.os` / `.arch` | No | Blank means any; official managed currently certifies `windows` / `amd64` only—test each platform before declaring |
| `compatibility.min_service_version` | **Yes** (with `transport`) | Valid SemVer `>= 1.5.0` (`ManagedFirstGRPCHostVersion`), missing/lower returns `ErrManagedMinVersionRequired`; must also match catalog artifact `min_service_version` |
| `compatibility.max_service_version` | No | Closed SemVer interval upper bound; must satisfy `min <= max` |
| `health.path` | **Forbidden** | Setting `health.path` on a managed `Storage` package with `transport` returns `ErrLegacyManagedArg` (probing uses gRPC). **Must be omitted** |
| `health.interval_sec` / `timeout_sec` / `ready_timeout_sec` | No | Defaults 15 / 5 / 120; caps 3600 / 300 / 3600. `timeout_sec` governs periodic gRPC probes, `ready_timeout_sec` governs startup handshake |
| `runtime.env_type` | Yes | `"binary"` (recommended) / `"venv"` / `"system"`; `binary`/`venv` resolve only inside package dir, never falling back to `PATH` |
| `runtime.command` | Yes | Resolved per `env_type`: `binary`/`venv` are relative to package dir (subdirs allowed, e.g., `bin/storage-plugin-<type>.exe`; no `PATH` fallback; Windows tries `PATHEXT` if extensionless, Unix checks exec bit); `system` is a bare name without `/` or `\` resolved via merged `PATH` |
| `runtime.args` | Yes (functional) | Must contain `--bootstrap-stdin` and `${PORT}` (runtime must pass `--port ${PORT}`), recommended `["--port","${PORT}","--bootstrap-stdin"]`. Legacy REST args (`--token`, `-token`, `--token=…`, `-token=…`, anything containing `${TOKEN}`, `--service-url`, `${SERVICE_URL}`, `--register`) return `ErrLegacyManagedArg` |
| `runtime.required_files` | Recommended | At least the executable; include `config.schema.json` when `config_schema` is declared; each entry must exist, be a non-dir, with no absolute paths or `..` |
| `runtime.check_args` | Recommended | `["--check"]`; run during staging and every startup preflight, 5s timeout with process-tree isolation; no `${PORT}`/`${TOKEN}` substitution |
| `runtime.auto_start` | No (default `true`) | Omit for `true`; `Storage` cannot set `false` (returns `ErrStorageAutoStartRequired`) |
| `runtime.env` | No | Extra env vars; **never** put secrets here (persisted into config) |
| `models` | No | Typically not needed for storage plugins |

> `ParseManifest` keeps transitional parsing for legacy packages lacking `transport`. Install staging calls `ValidateManagedTransport()` strictly whenever **either the catalog or the package declares `transport`** (legacy REST prototype packages where neither declares it are still provisionally allowed during transition). New plugins must declare `transport` and `--bootstrap-stdin` completely and must not rely on this fallback.

<a id="sec-app-a-2-2"></a>
#### 2.2 Recommended Manifest (Aligned with `plugins/storage/onedrive/manifest.json`)

```json
{
  "schema_version": 1,
  "id": "lumichera_storage_<type>",
  "kind": "expand",
  "type": "Storage",
  "name": "<Type> Storage Driver",
  "version": "1.0.0",
  "author": "Lumichera",
  "homepage": "https://github.com/Lumichera/lumichera_service",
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

Managed storage plugins ship a static `config.schema.json` (identical raw UTF-8 LF bytes embedded in the binary) to declare the user config form, front-end/pre-flight validation rules, secret/managed key classification, and backend location roles for rebinding. Legacy plugins without `config_schema` continue running with `version = 0`, `sha256 = ""`; new plugins are strongly encouraged to declare it.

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
| `driver_type` | Required for `Storage` and must match `storage_type[0]` (`^[a-z][a-z0-9_-]{0,63}$`); optional for other `managed` types (same format when set) |
| `auth_mode` | Optional: `"none"` / `"static"` / `"oauth"`, default `"static"` |
| `root` | Optional `{ supported, required, label, label_i18n, description, description_i18n, placeholder }`; defaults to `supported=true, required=false`. Submitting non-empty `Root` when `supported=false` returns `400 InvalidSetting (root/unsupported)`; empty `Root` when `required=true` returns `400 InvalidSetting (root/required)` |

##### Field Keys, Types, Security Classification, and Location Constraints

| Rule | Authoritative Contract (aligned with [schema.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storageschema/schema.go)) |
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
| `1` | `--check` failed (`PluginID` empty, `Builders` empty, or `ConfigSchemaRaw` invalid); failed/timed out reading first frame; `NewServerSession` failed; `NewGRPCPluginServer` failed; listen failed; abnormal `Serve` exit |
| `2` | Flag parse error; missing `--port`; missing `--bootstrap-stdin` |

> Passing `--port` without `--bootstrap-stdin` exits immediately with code `2` without attempting to read stdin. Only when both are provided does the process read the first frame, exiting with code `1` on read error, premature EOF, or 30-second timeout.

Fixed `--check` success output (omits trailing `config_schema_version=1` when `ConfigSchemaRaw` is empty):

```text
ok plugin=<plugin_id> version=<version> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

`--check` validates only non-empty `PluginID`, non-empty `Builders`, and valid `ConfigSchemaRaw` (if non-empty)—it does not instantiate drivers or read remote credentials.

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
   * `StorageInstance.GetCapabilities`: `storage_protocol_version` matches manifest, normalized `drivers` equals manifest `storage_type` (exactly one item).
5. On handshake success, ready; if process exits before handshake completes (e.g., port race), host retries up to 3 times (50ms backoff); other failures become `handshake_failed`.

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
| `StorageInstance` | `GetCapabilities` | `GetCapabilitiesRequest` → `GetCapabilitiesResponse` | Plugin ID, version, `storage_protocol_version`, `drivers`, `driver_caps`; `config_schema_version` / `config_schema_sha256` have bidirectional verification (`0` / `""` when undeclared) |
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
    S->>P: mTLS GetCapabilities (check protocol version & drivers)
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
drivers=[...], driver_caps={...},
config_schema_version=1, config_schema_sha256="<64-hex-sha256>"
```

* Sorted `drivers` must exactly match manifest `storage_type` (currently a single type).
* `storage_protocol_version` must equal the manifest value (currently `"1"`).
* `driver_caps` is **informational** (capability preview); runtime capabilities come from `CreateInstanceResponse.caps`.
* `config_schema_version` / `config_schema_sha256` (strict bidirectional verification enabled):
  * If manifest omits `config_schema` (legacy compatibility), both must return `0` and `""`;
  * If manifest declares `config_schema`, return `config_schema_version` (currently `1`) and the 64-char lowercase hex `config_schema_sha256` of the raw UTF-8 LF `config.schema.json` bytes. The host verifies both sides during startup handshake and candidate validation; any mismatch or one-sided omission blocks `Ready`;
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

* Definitions live in [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) and [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto); Go generated files live in `src/proto/plugin/{storage,common}/v1/*.pb.go`.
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

**Plugin drivers must set `LocalPath` to `false`** (remote objects are never local paths); local directory semantics belong exclusively to built-in `local` and WebDAV local-directory mode.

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

Needed only by OAuth drivers (OneDrive, Google Drive, and similar). Currently the host enables session callback credentials only for `onedrive` and `googledrive` (`driversNeedCallback`); new OAuth types require adding that toggle plus authorization, callback, and persistence support on the host.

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
* Go SDK: construct `storage.NewPluginOAuthWriteback(pluginID, req, nil)` inside your builder (see `src/cmd/storage-plugin-onedrive/main.go`); `GRPCPluginServer` injects the session's mTLS callback channel into `req.CallbackWriter`. Bypassing the SDK with a bare loopback address and no `CallbackWriter` returns `ErrOAuthWritebackRequiresGRPC`—falling back to HTTP is **forbidden**.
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

Compile the plugin as a standalone executable and run `--check` to verify. Storage plugins do not depend on host CGO (`ffmpeg` / `magick` / `vips`), so static builds with CGO disabled are recommended:

- **Linux / macOS**:

```sh
CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o storage-plugin-<type> ./src/cmd/storage-plugin-<type>
./storage-plugin-<type> --check
```

- **Windows (PowerShell)**:

```powershell
$env:CGO_ENABLED = "0"
go build -trimpath -ldflags "-s -w" -o storage-plugin-<type>.exe ./src/cmd/storage-plugin-<type>
.\storage-plugin-<type>.exe --check
```

* `--check` must exit `0` and output (with `config_schema_version=1` when `ConfigSchemaRaw` is set):

```text
ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

* `--check` does not read stdin, listen on ports, or access remote backends.
* For multi-platform releases, cross-compile per platform (e.g., `GOOS=linux GOARCH=amd64`) and verify process-tree cleanup and real plugin execution on each platform before declaring it in manifest `compatibility`.
* See §1.1 for standalone repo module setup.

<a id="sec-app-a-12-2"></a>
#### 12.2 ZIP Package

* Allows at most one top-level wrapper directory; must contain `manifest.json` and the executable matching `runtime.command` (relative to package root); if `config_schema` is declared, include the exact UTF-8 LF file at that relative path, 100% byte-identical to embedded binary bytes.
* Download and extracted total size cap: **512 MiB**; entry count cap: **10,000**; symlinks, absolute paths, and traversal are forbidden.
* During install staging, the host runs strict `LoadManifestConfigSchema` validation (rejecting missing, escaped, symlinked, > 32 KiB, or invalid schemas before replacing the old version) and atomically backfills old schema protection snapshots onto existing bound instances before overwriting the old Catalog record.
* Manifest `id` / `type` / `version` / `mode` / `storage_type` / `storage_protocol_version` / `transport` must match the Registry catalog version record (`storage_type` as normalized set, protocol versions trimmed, `transport` normalized), or installation fails with `IdentityMismatchError`.
* Whenever **either the catalog or the package declares `transport`**, staging enforces strict rules: `grpc`/`1`/`mtls`, `runtime.args` includes `--bootstrap-stdin` and `${PORT}` with no legacy REST args, `compatibility.min_service_version >= 1.5.0`, empty `health.path`, and catalog artifact `min_service_version` matching manifest `compatibility.min_service_version`. Packages where neither declares `transport` (legacy REST prototypes) are provisionally allowed during transition, but new plugins must not rely on this.

<a id="sec-app-a-12-3"></a>
#### 12.3 Registry Version Record

In signed `catalog.json`, `type == "Storage"` versions must declare version-level metadata (`transport` is allowed to be omitted on historical versions during transition, mandatory for new releases, and becomes required once REST is retired):

```json
{
  "plugin_id": "lumichera_storage_<type>",
  "type": "Storage",
  "name": "<Type> Storage Driver",
  "repo": "Lumichera/lumichera_service",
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
          "download_url": "https://github.com/Lumichera/lumichera_service/releases/download/v1.0.0/storage-plugin-<type>-1.0.0-windows-amd64.zip",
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
* Managed currently supports `Storage` only; non-Storage `managed` versions return `ErrManagedNonStorage` and are marked un-installable.
* Legacy Managed versions without `transport` parse as REST prototypes during transition (forbidden for new plugins); structurally valid future protocol versions remain forward-compatible in parsing but marked `Compatible: false`.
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
#### 12.5 Binding to a Storage Instance

In `app.toml`:

```toml
[storage.drivers.<name>]
type = '<type>'
root = 'lumichera'
plugin_id = 'lumichera_storage_<type>'

[storage.drivers.<name>.settings]
# driver-private settings
```

* `plugin_id` has **tri-state** semantics on update forms: omitted = keep current binding; empty string `""` (explicit `PluginID=`) = unbind back to a registered compatible static implementation (rejected if no static implementation exists, preserving binding); non-empty = bind/switch. Plugin-only drivers (like `acme` with no static fallback) cannot roll back via `PluginID=`; roll back to a verified compatible plugin version or switch to a compatible plugin keeping instance name, driver type, and backend location identical. Tri-state applies to updates only; omitting `PluginID` on create selects the static implementation.
* Built-in `local` and local-directory `webdav` **cannot** bind `plugin_id` (rejected at config layer).
* Prefer online switching via `PUT /storage/drivers/:name`; the host executes these safe steps (any failure preserves the old binding, restores write admission and old proxy, returns `409` on conflict):
  1. Initialize candidate instance with an ephemeral handle and validate config;
  2. Sample `Stat` on existing objects and probe connectivity;
  3. Pause new business writes for this instance, wait for admitted writes and DB transactions to finish, and drain in-flight requests on the old proxy;
  4. **Once writes are completely quiescent**, paginate through all open (`false` and `committing`) `Multipart` / `Fragment` upload sessions verifying they can resume with existing credentials;
  5. Atomically write config to disk and hot-swap the runtime proxy.
  When a compatible static implementation exists, explicit `PluginID=` rolls back; otherwise recover with a compatible plugin version or plugin swap.
* Stopping, disabling, or uninstalling a plugin still bound to any instance is forbidden (`409 Conflict`).
* Before upgrading, the new version must cover **all** currently bound driver types with compatible protocol/transport, or staging rejects it and the old version keeps serving.

---

<a id="sec-app-a-13"></a>
### 13. Acceptance Test Checklist

<a id="sec-app-a-13-1"></a>
#### 13.1 Unit / Integration (Go)

| Item | Approach |
|---|---|
| Driver interface | Cover normal, `ErrNotExist`, and `ctx` cancel for every `Storage` method |
| gRPC E2E | Follow [driver/webdav/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go): `plugintest.Start` (in-process real mTLS server) + `Dial` + `CreateInstanceGRPC` + `NewGRPCPluginClient` + `NewPluginProxyCore`/`WrapPluginProxy` |
| Process bootstrap frame | Follow [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go): `plugintransport.StartWithBootstrap` + child `RunManagedPlugin` |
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
| Self-check | `<bin> --check` exits 0 and outputs `ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls` (plus `config_schema_version=1` when `ConfigSchemaRaw` set) |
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
2. After `PUT /storage/drivers/:name`, `GET /storage/drivers` `Diagnostics` starts as `ready` / `bound` / `ready` / `unknown`; after `POST /storage/drivers/:name/test` passes, `BackendHealth` updates to `healthy`;
3. Round-trip large-file multipart upload + resume through `blob` routing;
4. Stop plugin process → instance enters offline diagnostic state and reads fall back to replicas; restart → auto-recovers;
5. When a compatible static implementation is registered, explicit `PluginID=` unbinds successfully; when none exists, unbind is rejected preserving the binding; plugin-only drivers recover via compatible plugin version or swap;
6. Restart host → plugin re-handshakes over bootstrap frame and restores binding automatically.

> **Known limitation**: `/storage/support`'s capability matrix comes from in-host `storage.DriverCapsOf` (static registration) and is **not** backfilled from handshake `driver_caps`. Thus a plugin-only new driver type without static registration may show empty `Caps` there. Runtime behavior uses `CreateInstanceResponse.caps` and is unaffected.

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
| `capabilities ...` fails (`Unsupported`) | `GetCapabilities.storage_type` mismatches manifest, `storage_protocol_version` ≠ `"1"`, or schema version/sha256 mismatch | Check `Builders` keys and manifest `storage_type`; verify `ConfigSchemaRaw` matches UTF-8 LF `config.schema.json` byte-for-byte |
| `config_schema_invalid` / `config_schema_mismatch` or `503 SchemaUnavailable` / `SchemaDigestMismatch` | Packaged `config.schema.json` missing, traversed, symlinked, > 32 KiB, invalid, tampered, or converted to CRLF | Restore exact UTF-8 LF file matching embedded bytes or rebuild; never edit only on disk |
| Process `ready` but instance `init_failed` | `CreateInstance` failed; missing `settings` key; bad remote creds; builder error; ephemeral with `oauth_callback` | Reproduce via `POST /storage/drivers/:name/testconfig`; check `Diagnostics.Message` |
| Host reports `ErrPluginUnavailable` with clean plugin logs | Bare gRPC status code (`Unimplemented` / `ResourceExhausted` / `Unavailable` / `Internal` without `PluginError`), message > 4 MiB, or RPC mismatch vs `GetCapabilities` | Return errors via `PluginStatusError` (with `PluginError` detail); verify chunks < 4 MiB |
| Large upload rejected `ResourceExhausted` | Single message > 4 MiB | Chunk at 256 KiB |
| Cannot resume after interrupted upload | Session state kept only in memory; `upload_id`/`upload_url` depends on in-process map | Use remote/persistent resumable tokens |
| `UploadRange` returns `InvalidArgument` + `field=fragment_size` | Range exceeds strategy cap (`max(default,min,max)`, unset=0, `0` or >1 GiB→1 GiB), or byte count ≠ `end-start+1` | Check strategy values and client range slicing |
| OAuth writeback rejected in `CreateInstance` (`InvalidArgument`) | Ephemeral instance has lease, `oauth_callback.endpoint` mismatches session endpoint/identity, or session lacks callback capability | Ensure driver is in host callback allowlist (`onedrive`/`googledrive`), non-ephemeral, endpoint from session |
| OAuth writeback rejected `FailedPrecondition` / `PermissionDenied` / `Unauthenticated` | `stale_generation`/`stale_handle`/`stale_auth_generation`/`stale_token_version`; lease bound to another session; bad callback token | Follow persist-before-publish; never reuse client across handles/sessions; do not retry host rejection codes (§10.2) |
| Plugin policy-blocked / upgrade failed | Hit `revocations.json`; new version omits bound driver type or breaks protocol/transport; drain timeout | Lift revocation and re-enable; ensure new package covers bound instances; check stuck open streams |
| Windows tests fail with `0xc0000135` | Main program tests need FFmpeg DLLs not in `PATH` | Add `plugins\ffmpeg\n7.0.2\bin` to `PATH` (pure `CGO_ENABLED=0` plugin builds unaffected) |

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

| Plugin ID | Driver Type | Entrypoint | Driver | Manifest | Config Schema |
|---|---|---|---|---|---|
| `lumichera_storage_webdav` | `webdav` | [src/cmd/storage-plugin-webdav/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go) | [src/core/storage/driver/webdav](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/webdav) | [plugins/storage/webdav/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json) | [plugins/storage/webdav/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/config.schema.json) |
| `lumichera_storage_s3` | `s3` | [src/cmd/storage-plugin-s3/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) | [src/core/storage/driver/s3](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/s3) | [plugins/storage/s3/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json) | [plugins/storage/s3/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/config.schema.json) |
| `lumichera_storage_onedrive` | `onedrive` | [src/cmd/storage-plugin-onedrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go) | [src/core/storage/driver/onedrive](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/onedrive) | [plugins/storage/onedrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/manifest.json) | [plugins/storage/onedrive/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/config.schema.json) |
| `lumichera_storage_googledrive` | `googledrive` | [src/cmd/storage-plugin-googledrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-googledrive/main.go) | [src/core/storage/driver/googledrive](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/googledrive) | [plugins/storage/googledrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/manifest.json) | [plugins/storage/googledrive/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/config.schema.json) |

All four share the same entrypoint pattern: `storage.RunManagedPlugin` + `Builders` + `ConfigSchemaRaw: storageschema.MustBuiltinRaw(...)` + `plugins/storage/<type>/manifest.json` (with `config_schema`, `transport: grpc/1/mtls`, and `--bootstrap-stdin`); the single source of truth for built-in schemas is [src/core/storageschema/builtin](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema/builtin). The `webdav` plugin rejects local directory paths (handled permanently by host [webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go)).

---

<a id="sec-app-a-appendix-b"></a>
### Table A-2: Cross-Language Implementation Policy and Checklist

<a id="sec-app-a-b-1"></a>
#### B.1 Official Policy

* **v1 officially supports Go plugin development only**: reuse `lumichera_service/core/storage` (`RunManagedPlugin`, `PluginBuiltInstance`, `Storage`, optional interfaces) and `lumichera_service/core/plugintransport` (sessions, mTLS, bootstrap frames, rotation, callback client) so transport, rotation, error mapping, and OAuth writeback come free from the SDK.
* No cross-language SDK is provided and non-Go implementations are not certified in v1. Other languages must independently implement the full frozen contract below and assume compatibility/security verification costs.

<a id="sec-app-a-b-2"></a>
#### B.2 Transport and Protocol Contract Non-Go Implementations Must Match

1. **Startup flags & stdin frames**: [plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) + [bootstrap.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/bootstrap.go). `--port`, `--bootstrap-stdin`, `--check` (outputs `transport=grpc/1/mtls`); 4-byte BE length + `BootstrapEnvelope` protobuf (≤ 256 KiB, `version=1`, increasing `sequence`), `INIT` within 30s; handle `ROTATE_*` and `UPDATE_CALLBACK_TRUST`; shut down on pipe failure.
2. **mTLS & session auth**: [server_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/server_session.go), [cert.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/cert.go), [tls.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/tls.go). TLS 1.3 + ALPN `h2`; URI SAN role/generation checks; constant-time `x-lumichera-session-token`; 4 MiB message cap; keepalive settings.
3. **Status details & error mapping**: [plugin_errors.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_errors.go) and [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto). Return gRPC status + `PluginError` detail (`reason`/`stage`/`side_effect_uncertain`/`field`/`message`) and handle streaming post-commit semantics.
4. **All plugin-side services**: `StorageInstance`, `StorageObject`, `StorageMultipart`, `StorageFragment`, `StorageOAuth` in [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto); `PluginControl` (`Describe`/`GetTransportStatus`/`Shutdown`; `VerifyTransport` always false on prod server) in [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto); `grpc.health.v1.Health` (`""`, SERVING/NOT_SERVING); streaming frame rules.
5. **OAuth callbacks**: `CallbackPersistToken` / `CallbackVerifyRotation` / `PerformStagedCallbackVerification` / `PerformCallbackTrustVerification` in [server_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/server_session.go), plus `HostOAuth.PersistToken` / `VerifyCallback` and `StorageOAuth.PushTokenUpdate` (§10).
6. **ConfigValue**: preserve string/bool/int64/double/list/map/explicit null and 64-bit integer precision (§4.5).
7. **Process & data dir**: `LUMICHERA_PLUGIN_DATA_DIR`, stdout/stderr logs, exit codes, 30s first-frame deadline, graceful/forced shutdown (§3).
8. **Config Schema embedding & handshake digest**: when `config_schema` is declared, embed raw bytes identical to packaged UTF-8 LF `config.schema.json`, compute lowercase hex SHA-256, return `config_schema_version=1` and `config_schema_sha256` from `GetCapabilities` (`0` and `""` when undeclared); never read external disk files at runtime (§2.3, §5.1).

<a id="sec-app-a-b-3"></a>
#### B.3 Go Plugin Review Checklist

- [ ] Uses `storage.RunManagedPlugin` with no `HealthPath`; entrypoint `PluginID`/`Version` match manifest
- [ ] Manifest includes `transport: grpc/1/mtls`, `min_service_version >= 1.5.0`, `args: ["--port","${PORT}","--bootstrap-stdin"]`, no `health.path`/`--token`/`${TOKEN}`, exactly one `storage_type`
- [ ] If `config_schema` declared: UTF-8 LF, ≤ 32 KiB, listed in `runtime.required_files`, byte-identical to `ManagedPluginConfig.ConfigSchemaRaw` (`//go:embed`), proper `secret`/`managed`, `location_role`, and `ui.visible_when`
- [ ] `CGO_ENABLED=0` build passes; `--check` outputs `transport=grpc/1/mtls` (and `config_schema_version=1` if schema set)
- [ ] Driver builds isolated instances, `Get` honors `offset`/`length`, `ErrNotExist` is `os.ErrNotExist`, `Health` has no write side effects, `Caps().LocalPath=false`
- [ ] Only actually implemented optional interfaces are exposed; sensible `MultipartStrategy`/`FragmentStrategy` values (considering `UploadRange` cap)
- [ ] Errors wrap `storage` sentinels; streaming failures auto-tag `PostCommit`/`SideEffectUncertain`; no bare `status.Error`
- [ ] OAuth drivers use `storage.NewPluginOAuthWriteback` and implement `PluginOAuthUpdater`; never write back on ephemeral instances or publish before confirmation
- [ ] Passes §13.1 Go E2E (`plugintest`) and §13.2 real-process bootstrap/shutdown tests
- [ ] No REST/HTTP listeners or legacy `/storage/v1` routes

---

<a id="sec-appendix-b"></a>
## Appendix B: Storage Plugin Development Guide (Playbook)

Applies to `type = Storage`, `mode = managed`, `transport = grpc/1/mtls`, `storage_protocol_version = "1"`. This playbook walks through building, testing, packaging, and binding remote WebDAV, then explains how to add your own backend. All steps are cross-platform (run from the repo root with Go 1.26; the currently certified runtime platform is `windows/amd64`, and Linux / macOS can build, self-check, and cross-compile).

> Full protocol details (gRPC services, streaming frames, error model and `Stage` semantics, OAuth mTLS writeback, manifest/catalog fields, prohibitions) are governed by [Appendix A](#sec-appendix-a); this appendix focuses on copy-pasteable steps. Managed plugins use native gRPC over HTTP/2 + mTLS exclusively—**no** REST/JSON, `/storage/v1/*` routes, `--token`, or `health.path`.

<a id="sec-app-b-1"></a>
### 1. Define Plugin Boundaries First

The host owns driver instance configuration, `blob` / `cache` routing, replicas, upload sessions, temp files, local thumbnail caching, OAuth authorization & persistence, managed sessions, and mTLS/cert rotation. Plugins map logical keys to remote objects and implement single-object R/W, stat, single-object delete, and declared optional operations (`List` and `DeletePrefix` are no longer required or present in the protocol). `local` and local-directory WebDAV are handled by the host and cannot bind a plugin.

| Identifier | WebDAV Example | Scope |
| --- | --- | --- |
| Plugin ID | `lumichera_storage_webdav` | Shared across store, manifest, handshake, and cert identity; keep stable across upgrades |
| Driver Type | `webdav` | Selects constructor; v1 manifests declare exactly one driver type |
| Instance Name | `dav_demo` | Admin-assigned name referenced by routes, replicas, and resume tables |
| `instance_handle` | Host-assigned opaque value | Addressing key for one instance initialization; live and test instances can coexist |

Pick your own plugin ID for new plugins. If replacing an existing implementation, preserve driver type, setting semantics, object keys, and backend session format. If adding a new type (e.g., `acme`), use it consistently in the manifest, `DriverCaps`, `Builders`, optional host static capability registration, and save forms, specifying `PluginID` explicitly when creating instances.

New types should also ship `config.schema.json` (see [Appendix A §2.3](#sec-app-a-2-3)) declaring `location_role` (`endpoint` / `container` / `prefix`), `secret: true` (static secrets), and `managed: "oauth"` (OAuth tokens). The host uses this for form rendering, pre-flight type/range validation, masking & alias-group merging, rebind location comparison, and minimal-exposure field projection on cross-plugin rebinding (falling back to legacy [location comparison](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/backend_location.go) only when neither side declares a schema). New OAuth providers still require host-side authorization, callback allowlist (currently `onedrive` / `googledrive`), callback, and persistence support.

<a id="sec-app-b-2"></a>
### 2. Build and Verify the Reference Plugin

Using the repo's [WebDAV entrypoint](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go), [WebDAV driver](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/webdav), and [WebDAV manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json), this section produces a standalone distributable ZIP in a temp folder (without installing or modifying host config).

The bundled WebDAV manifest declares `windows/amd64` only with `runtime.command = "storage-plugin-webdav.exe"`. Thus only the Windows steps directly produce an installable/distributable ZIP; Linux / macOS steps are for local build and `--check` self-check only. Before publishing Unix artifacts, prepare a platform-specific manifest (`compatibility.os`/`arch`, `runtime.command`, `runtime.required_files`) and package separately.

Follow these 4 steps:

1. **Create a temp directory and copy manifest & schema**: create an empty folder (e.g., `dist/webdav`) and copy `plugins/storage/webdav/manifest.json` and `plugins/storage/webdav/config.schema.json` verbatim (preserving UTF-8 LF line endings).
2. **Statically compile into that directory** from the repo root with CGO disabled:
   - Windows (PowerShell, directly usable for `windows/amd64` packaging):
     ```powershell
     $env:CGO_ENABLED = "0"
     go build -o dist/webdav/storage-plugin-webdav.exe ./src/cmd/storage-plugin-webdav
     ```
   - Linux / macOS (local build and self-check only; to package for release, first update the copied manifest to target platform and change `runtime.command` / `runtime.required_files` to extensionless `storage-plugin-webdav`):
     ```sh
     CGO_ENABLED=0 go build -o dist/webdav/storage-plugin-webdav ./src/cmd/storage-plugin-webdav
     ```
3. **Run self-check**: run with `--check` (`.\dist\webdav\storage-plugin-webdav.exe --check` on Windows; `./dist/webdav/storage-plugin-webdav --check` on Linux / macOS). Exit code should be `0` with output:

```text
ok plugin=lumichera_storage_webdav version=1.0.0 storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

4. **Package as ZIP and compute SHA-256**:
   - **Zip**: on Windows, pack `manifest.json`, `config.schema.json`, and `storage-plugin-webdav.exe`, e.g.:
     ```powershell
     Compress-Archive -Path dist/webdav/manifest.json, dist/webdav/config.schema.json, dist/webdav/storage-plugin-webdav.exe -DestinationPath webdav-windows-amd64.zip
     ```
     On Linux / macOS, package only after preparing a matching platform manifest and extensionless binary (e.g., `zip -j webdav-linux-amd64.zip dist/webdav/manifest.json dist/webdav/config.schema.json dist/webdav/storage-plugin-webdav`); never mix with the Windows manifest. The ZIP root must contain `manifest.json`, `config.schema.json`, and the executable (or at most one wrapper top-level folder).
   - **SHA-256** (for Registry publishing): `sha256sum webdav-linux-amd64.zip` on Linux, `shasum -a 256 webdav-linux-amd64.zip` on macOS, `Get-FileHash webdav-windows-amd64.zip -Algorithm SHA256` on Windows PowerShell.

`--check` validates non-empty `PluginID`, non-empty `Builders`, and embedded `ConfigSchemaRaw` (if non-empty)—it does not read stdin, listen on ports, or contact remotes. Real gRPC handshakes and R/W must also be tested.

<a id="sec-app-b-h1"></a>
#### Cannot Be Started Manually Like a Normal Service

Managed plugins require the host (or `StartWithBootstrap` in tests) to send an `INIT` bootstrap frame (with per-session mTLS certs and session token) over the stdin anonymous pipe. Passing only `--port` exits immediately with code `2` (missing `--bootstrap-stdin`); passing both `--port` and `--bootstrap-stdin` without a valid frame exits with code `1` on failure or 30s timeout. Test using Go harnesses instead:

- **In-process real mTLS E2E**: see [WebDAV switch test](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go), using `core/storage/plugintest` to start `GRPCPluginServer` with `CreateInstanceGRPC` + `NewGRPCPluginClient` + `NewPluginProxyCore`;
- **Real child process + anonymous pipe bootstrap frame**: see `TestManagedPluginProcessServesGRPCOverBootstrapPipe` in [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go), sending `INIT` with `plugintransport.StartWithBootstrap` then dialing for `Describe`, `Health`, `GetCapabilities`, `CreateInstance`, and `Shutdown`.

Run from the repo root (Linux / macOS / Windows):

```sh
# Reference plugin in-process E2E (no host CGO required)
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
# Real child-process bootstrap frame, mTLS handshake, and forced shutdown
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

<a id="sec-app-b-3"></a>
### 3. Create Your Own Go Plugin

<a id="sec-app-b-3-1"></a>
#### 3.1 Prepare the Manifest

Copy the [WebDAV manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json) to `plugins/storage/<type>/manifest.json`. Using `acme` as an example, update the fields below while keeping all remaining template fields. See [Appendix A](#sec-appendix-a) for complete constraints.

| Field | Example or Constraint |
| --- | --- |
| `schema_version`, `kind`, `type`, `mode` | `1`, `expand`, `Storage`, `managed` |
| `id`, `version` | `acme_storage`, `1.0.0`, matching process entrypoint; update name, author, homepage, and description |
| `protocol_version`, `storage_protocol_version` | Both string `"1"` (extension protocol and storage data protocol) |
| `storage_type` | `["acme"]`, non-empty, normalized to **exactly one** type matching `^[a-z][a-z0-9_-]{0,63}$`, no `local` |
| `config_schema` | `"config.schema.json"` (optional, strongly recommended); UTF-8 LF file inside package ≤ 32 KiB, see [Appendix A §2.3](#sec-app-a-2-3) |
| `transport` | `{"protocol":"grpc","version":"1","security":"mtls"}`; required for new plugins |
| `compatibility.os`, `compatibility.arch` | `["windows"]`, `["amd64"]`, matching release artifact |
| `compatibility.min_service_version` | `"1.5.0"` or higher (hard floor for `transport`, matching catalog artifact `min_service_version`) |
| `health` | Only `interval_sec` / `timeout_sec` / `ready_timeout_sec`; **never set `health.path`** (triggers `ErrLegacyManagedArg`) |
| `runtime.env_type`, `runtime.auto_start` | `binary`, `true` |
| `runtime.command`, `runtime.required_files` | `storage-plugin-acme.exe`, `["storage-plugin-acme.exe", "config.schema.json"]` (include any extra dependencies) |
| `runtime.args`, `runtime.check_args` | `["--port","${PORT}","--bootstrap-stdin"]`, `["--check"]`; no `--token` / `${TOKEN}` / `--service-url` / `${SERVICE_URL}` |

<a id="sec-app-b-3-2"></a>
#### 3.2 Implement the Driver and Constructor

Implement [storage.Storage](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go) under `src/core/storage/driver/acme/`, and create package `main` under `src/cmd/storage-plugin-acme/`. Reuse [RunManagedPlugin](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) and [GRPCPluginServer](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go). Entrypoint skeleton (assuming your package provides `acme.New`, `acme.DriverType`, and `acme.DriverCaps`):

```go
package main

import (
    _ "embed"
    "os"

    "lumichera_service/core/storage"
    "lumichera_service/core/storage/driver/acme"
)

//go:embed config.schema.json
var configSchemaRaw []byte

func main() {
    os.Exit(storage.RunManagedPlugin(storage.ManagedPluginConfig{
        PluginID:        "acme_storage",
        Version:         "1.0.0",
        ConfigSchemaRaw: configSchemaRaw,
        DriverCaps:      map[string]storage.Caps{acme.DriverType: acme.DriverCaps},
        Builders:        map[string]storage.PluginDriverBuilder{acme.DriverType: build},
    }))
}

func build(req storage.InstanceInitRequest) (storage.PluginBuiltInstance, error) {
    drv, err := acme.New(req.DriverName, storage.Options{
        Type: acme.DriverType, Root: req.Root, Settings: req.Settings,
    })
    if err != nil {
        return storage.PluginBuiltInstance{}, err
    }
    return storage.PluginBuiltInstance{Driver: drv}, nil
}
```

`ManagedPluginConfig` has **no** `HealthPath` field; if `config_schema` is declared, ensure `//go:embed config.schema.json` matches the on-disk UTF-8 LF file byte-for-byte. Build an isolated instance per call with separate connections, caches, and auth state; do not reuse mutable instances keyed only by `DriverName`. The framework manages handles, ephemeral TTLs, and instance close; release your own background tasks and connections when closed.

> Standalone repo development: the main module path is `lumichera_service` (not `go get`-able). Add `require lumichera_service v0.0.0` and `replace lumichera_service => ../lumichera_service/src` to your `go.mod`, aligning `google.golang.org/grpc` and `google.golang.org/protobuf` with `src/go.mod`; see [Appendix A](#sec-appendix-a).

<a id="sec-app-b-3-3"></a>
#### 3.3 Implement Base Behavior

| Method | Implementation and Acceptance Notes |
| --- | --- |
| `Name`, `Caps`, `Health` | Return instance name and actual capabilities. Use a lightweight check for backend health. Remote objects never set `LocalPath`. `Health` must have no write side effects and honor `ctx` |
| `Put` | Write full object from `io.Reader`, handle zero-byte and unknown length `size = -1`, propagate cancellation and timeouts |
| `Get` | Return a closable stream. `offset < 0` reads from start, `length <= 0` to EOF. Seek and slice even when `RangeRead=false` |
| `Stat`, `Exists` | Return logical `Key`, byte `Size`, Unix seconds `ModTime`, optional `ETag`. When missing: `Stat` returns `storage.ErrNotExist` (`os.ErrNotExist`), `Exists` returns `false, nil`. Return auth errors |
| `Delete` | Delete a single object strictly within the instance root; return `storage.ErrNotExist` or `nil` if already absent (both treated as idempotent success). Internal path-to-ID lookups (Google Drive / OneDrive) are fine, but do not expose listing or prefix deletion |
| `Materialize` | Required by Go interface to return local path and cleanup func. Cross-process downloads are landed by the host/client via `GetObject` without passing plugin file paths |

Use POSIX logical keys uniformly. Keys from the host may keep leading `./` (e.g., `./file/Files/...`, for built-in `local` compatibility); remote drivers **must strip leading `./` and `.` segments** when mapping object keys or drive paths to avoid 404s, while returning the caller's original logical key in `ObjectInfo.Key`. For example, with `Root=photos` and `key=u1/a.jpg`, prepend `photos/u1/a.jpg` once at the driver boundary and return `u1/a.jpg` from `Stat`. Apply the same mapping to thumbnail checks, deletes, and resumes.

Error handling: wrap `storage` sentinels with `%w` (`ErrNotExist`, `ErrUnsupported`, `ErrUploadSessionGone`, `ErrThumbUnsupported`, `ErrThumbTooLarge`, `ErrInstancePendingAuth`, `remote.ErrUnreachable`, `ErrClosed`, `context.Canceled`, `context.DeadlineExceeded`, etc.). `PluginStatusError` converts them into gRPC status + `PluginError` details (`reason` / `message` / `stage` / `side_effect_uncertain` / `field`). **Never** return bare `status.Error(...)` bypassing details, or the host classifies it as plugin unavailable. Use `storage.FieldError("settings.endpoint", err)` for field-level config errors. Strip credentials, signed URLs, and sensitive config from error messages.

<a id="sec-app-b-4"></a>
### 4. Debug Storage Protocol v1 (gRPC)

All calls run over mTLS gRPC (TLS 1.3 + ALPN `h2`) on `127.0.0.1:<port>` with metadata `x-lumichera-session-token`. Fields and messages are governed by [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto), [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto), and [Appendix A](#sec-appendix-a).

| Service / RPC | Meaning |
| --- | --- |
| `PluginControl.Describe` | Returns plugin ID, type, version, protocol version, transport (`grpc/1/mtls`), services, session ID; verified by host |
| `grpc.health.v1.Health.Check` | Service `""`: `SERVING` / `NOT_SERVING` (flipped to `NOT_SERVING` before shutdown) |
| `StorageInstance.GetCapabilities` | Returns `plugin_id`, `version`, `storage_protocol_version`, `drivers`, `driver_caps`, etc. |
| `StorageInstance.CreateInstance` | Takes `instance_handle`, `driver_name`, `driver_type`, `root`, `settings` (`ConfigValue`), generations, `ephemeral` / `ttl_seconds`, optional `oauth_callback`; returns `caps`, `optional`, `multipart_strategy` / `fragment_strategy` |
| `StorageInstance.CheckInstance` | Calls driver `Health` to diagnose remote config errors independently |
| `StorageInstance.CloseInstance` | Releases instance; unknown handle succeeds idempotently |
| `StorageObject.PutObject` | Client streaming: `PutObjectHeader` (`mode`: `PUT` or `PUT_STREAM`, optional `size`) + 256 KiB `chunk`s; returns `PutObjectResponse.size` |
| `StorageObject.GetObject` | Unary request with `offset` / `length`; server streaming: `GetObjectHeader` first (even for empty objects), then `chunk`s |
| `StorageObject.Stat` / `Exists` / `Size` / `DeleteObject` | Single-object stat/exists/size/delete; `Size` requires `Sizer` |
| `StorageObject.RenderThumbnail` | Server streaming `GetObjectResponse` (header `content_type` = requested `format`); requires `ThumbRenderer` |
| `StorageMultipart.*` | `CreateMultipart`, `UploadPart`(stream), `ListParts`, `CompleteMultipart`, `AbortMultipart`; requires `MultipartUploader` |
| `StorageFragment.*` | `CreateFragment`, `QueryOffset`, `UploadRange`(stream), `AbortFragment`; requires `FragmentUploader` |
| `StorageOAuth.PushTokenUpdate` | Host pushes `REFRESH` / `CLEAR` with latest generation/token |
| `PluginControl.Shutdown` | Graceful/forced shutdown; sets `NOT_SERVING` then exits asynchronously |

Reverse writeback after `PushTokenUpdate` calls the host's shared callback listener (`HostOAuth.PersistToken` / `VerifyCallback`) over session-scoped mTLS—there is no HTTP callback endpoint.

<a id="sec-app-b-h2"></a>
#### Transport and Streaming Highlights

- Flags are `--port <port> --bootstrap-stdin`; first `INIT` frame must arrive on stdin within 30s; `ROTATE_*` / `UPDATE_CALLBACK_TRUST` are handled by `RunManagedPlugin`, and pipe errors trigger shutdown.
- Single gRPC message limit is 4 MiB; host chunks at 256 KiB both ways. Keep custom `chunk` frames well below 4 MiB or gRPC rejects them with bare `ResourceExhausted`.
- Streaming requests must start with exactly one header frame; declared `size` mismatches return `InvalidArgument`; failures after bytes were consumed or during drain are tagged `Stage=AFTER_DRIVER` + `side_effect_uncertain=true` and are not auto-retried as pre-commit failures.
- `UploadRange` buffers the entire `[start,end]` payload in plugin server memory, capped at the strategy max (`max(default,min,max)`, unset=0, `0` or >`1 GiB`→`1 GiB`); out-of-range/oversized returns `InvalidArgument` with `field=fragment_size`.
- Legacy HTTP prototype (`PluginServer` in `plugin_server.go`, `/storage/v1/*`, `--token`, `health.path`) stays only for historical tests—**never** build new plugins on it.

<a id="sec-app-b-h3"></a>
#### Protocol Version and Upgrade/Rollback Constraints

- Managed v1 fixes `storage_protocol_version = "1"` over gRPC + mTLS; manifests must set `transport: {"protocol":"grpc","version":"1","security":"mtls"}` and `compatibility.min_service_version >= "1.5.0"`.
- **Old REST host + new gRPC plugin is unsupported**: old hosts do not send stdin bootstrap frames or open mTLS sessions. Install gRPC plugins only on hosts `>= 1.5.0`.
- **New host + legacy REST package**: transitional parsing still accepts historical Managed versions lacking `transport`, but new plugins must not use this; `ValidateManagedTransport` rejects missing/unsupported `transport` on admission. Upgrade host to `>= 1.5.0` before installing/upgrading gRPC plugins; on rollback, restore compatible plugins before downgrading the host.
- Upgrade/downgrade targets must cover all bound driver types with compatible protocol/transport, or staging rejects before stopping the old process.
- Because object listing and prefix deletion are not in the protocol, interrupted uploads or timed-out deletes may leave orphan objects or open upload sessions. The host makes a best effort to abort open sessions and logs ops events; configure remote lifecycle rules (e.g., S3 Lifecycle to abort stale multipart uploads). Local temp files continue to be swept by host `autoclear`.

<a id="sec-app-b-h4"></a>
#### Preserving Error Semantics

Go drivers wrap convention errors with `%w`, `PluginStatusError` emits gRPC status + `commonv1.PluginError` detail, and host `DecodePluginError` restores `errors.Is`. Custom gRPC servers must attach `PluginError` details.

| `ErrorReason` | gRPC Status Code | How the Host Distinguishes It |
| --- | --- | --- |
| `NOT_EXIST` | `NotFound` | Object does not exist |
| `INSTANCE_NOT_FOUND` / `UPLOAD_SESSION_GONE` / `PENDING_AUTH` | `FailedPrecondition` | Missing handle (rebuild) / expired upload session / awaiting auth |
| `UNSUPPORTED` / `THUMB_UNSUPPORTED` | `Unimplemented` | Unsupported op / thumbnail unsupported |
| `THUMB_TOO_LARGE` | `ResourceExhausted` | Source too large; fall back locally |
| `BACKEND_UNREACHABLE` / `CLOSED` | `Unavailable` | Remote backend unreachable (replica fallback/defer) / driver closed |
| `CANCELED` / `DEADLINE_EXCEEDED` | `Canceled` / `DeadlineExceeded` | Canceled or timed out |
| `INVALID_ARGUMENT` / `CONFLICT` / `UNAUTHORIZED` / `INTERNAL` | `InvalidArgument` / `Aborted` / `Unauthenticated` (`PermissionDenied` for authz) / `Internal` | Arg, conflict, auth/authz, or internal error |

Bare `Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted` without `PluginError` details are all classified as `ErrPluginUnavailable`—use `INTERNAL` (`Internal`) for internal faults.

<a id="sec-app-b-5"></a>
### 5. Add Capabilities as Needed

`Caps` describes base features. The server asserts Go interfaces on the built `Driver` to produce the `optional` snapshot, which the host uses to pick proxy interfaces. Implement only interfaces you truly support—do not stub them returning `ErrUnsupported`.

| Interface | Protocol & Implementation Notes | Reference |
| --- | --- | --- |
| `StreamPutter` | `PutObject` with `mode=PUT_MODE_PUT_STREAM`, explicit header `size`, streaming input | [GRPCPluginServer](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go) |
| `MultipartUploader` | `CreateMultipart`, `UploadPart`(stream), `ListParts`, `CompleteMultipart`, `AbortMultipart`; retain backend upload ID, part numbers, ETags; return `MultipartStrategy` | [S3 entrypoint](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) |
| `FragmentUploader` | `CreateFragment`, `QueryOffset`, `UploadRange`(stream), `AbortFragment`; retain upload URL, expiry, next offset; return `FragmentStrategy` | [OneDrive](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go), [Google Drive](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-googledrive/main.go) |
| `ThumbRenderer` | `RenderThumbnail` streams image; disable per instance via `AllowThumbRender`. Qiniu rendering ships with S3; OneDrive has built-in rendering | [S3 render](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/render.go) |
| `Sizer` | `Size` returns byte length | [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) |

The host computes part sizes locally via `UploadStrategy.ComputePartSize`. Test around the simple-upload threshold and with large files; remember `UploadRange`'s single-range cap is the strategy max hard-capped at 1 GiB. Uploads must resume after restarts using backend sessions saved by the host, not old `instance_handle`s or in-memory maps.

<a id="sec-app-b-h5"></a>
#### OAuth Token Rotation

1. The host owns user authorization and persistence. Non-ephemeral instances receive `OAuthCallbackLease` (`callback_token`, `auth_generation`, `token_version`, `endpoint`) in `CreateInstanceRequest.oauth_callback`; ephemeral instances never receive a lease. Currently only `onedrive` / `googledrive` sessions receive callback credentials.
2. Following the [OneDrive constructor](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go), create a writeback helper with `storage.NewPluginOAuthWriteback`. `GRPCPluginServer` injects the session's mTLS callback channel into `InstanceInitRequest.CallbackWriter`; without it, writeback returns `ErrOAuthWritebackRequiresGRPC`—HTTP fallback is **forbidden**.
3. After refreshing, call [PersistBeforePublish](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go) over mTLS `HostOAuth.PersistToken` before publishing the new token. Reuse the same `update_id` across retries; only `Unavailable` / `DeadlineExceeded` / `Internal` / `ResourceExhausted` are retryable—other status codes abort immediately without publishing.
4. Implement `PluginOAuthUpdater` for `StorageOAuth.PushTokenUpdate` (`REFRESH` / `CLEAR`), rejecting stale pushes (`storage.IsStaleOAuthPush` / `TryAdvanceFromHostPush`). Verify that late refresh results after clearing authorization cannot restore old credentials.
5. Cert rotation and callback trust updates are handled automatically by `RunManagedPlugin` + `plugintransport.ServerSession`; never persist or log private keys or certs.

<a id="sec-app-b-6"></a>
### 6. Publish, Enable, and Bind

1. **Publish artifacts.** Compute byte size and lowercase SHA-256 of the final ZIP, declare `storage_type` (exactly one), `storage_protocol_version`, and `transport: {"protocol":"grpc","version":"1","security":"mtls"}` in `plugins[].versions[]` of the signed Registry; register platform, download URL, digest, size, and host range (`min_service_version >= 1.5.0` matching manifest `compatibility.min_service_version`). Store persistent data under `LUMICHERA_PLUGIN_DATA_DIR` because upgrades replace the install directory.
2. **Install and enable.** Sync the catalog and install via store UI or `POST /appstore/expands/:id/install`. First-time installs default to disabled. Enable via `PATCH /appstore/expand/active` with `id=lumichera_storage_webdav&active=true`. Check `GET /appstore/expand/status?id=lumichera_storage_webdav` (becomes `ready` only after `Describe`, `Health`, and `GetCapabilities` pass), or call `POST /appstore/expand/start` if needed. `Storage` cannot reverse-register manually.

> **Version gate for local host source builds**: `src/version/version.go` defaults to `Version = "1.5.0"`, already satisfying Managed gRPC `>= 1.5.0`. Only if running an older host below `compatibility.min_service_version` do you need to upgrade or inject a higher version via `go build -ldflags "-X lumichera_service/version.Version=<higher>" ...` per [§3.5](#sec-3-5); otherwise local packages are skipped with `service version ... is lower than required min ...` and registered entries show `incompatible_host`.

3. **Test candidate config.** Submit the form below as admin (example assumes anonymous access; replace URL and add URL-encoded `Settings.username` / `Settings.password` as needed). Runs on an ephemeral handle without persisting:

```http
POST /storage/drivers/dav_demo/testconfig HTTP/1.1
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Settings.base_url=https%3A%2F%2Fdav.example.com%2Fdav&Root=photos
```

4. **Save and verify.** Submit the same form to `PUT /storage/drivers/dav_demo`, call `POST /storage/drivers/dav_demo/test` on the saved instance, and inspect binding/state via `GET /storage/drivers/dav_demo`. Installing and saving do not automatically migrate traffic; configure purpose routes separately.
5. **Switch or roll back.** Update forms use tri-state `PluginID`:

| Scenario | Action and Expected Result |
| --- | --- |
| Update config keeping current binding | Omit `PluginID` |
| Compatible static implementation exists | Explicitly send `PluginID=`; returns to static driver after switch checks pass |
| Plugin-only implementation | Host rejects `PluginID=` preserving binding; roll back to a verified compatible plugin version or switch to a compatible plugin keeping instance name, driver type, and backend location unchanged |

Omitting `PluginID` on create selects the static implementation. Rebinding keeps instance name, type, and backend location. `Force=true` skips only remote connectivity checks—binding, protocol, handshake, and location checks still apply.

Upgrade/downgrade targets must cover all bound instance types (including offline ones) with compatible `grpc/1/mtls` transport. Before switching, the host stops new admissions and drains in-flight streams and transactions; if drain times out with `409`, inspect long-lived open read streams and retry. Bound plugins cannot be stopped, disabled, or uninstalled; remove routes, backups, and data references before deleting an instance.

<a id="sec-app-b-7"></a>
### 7. Acceptance and Troubleshooting

The tests below spin up a local HTTP server simulating remote WebDAV, covering static writes, plugin range reads, unknown-length writes, exists, single-object deletes, and static read-back over in-process real mTLS gRPC. Run from repo root (Linux / macOS / Windows):

```sh
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

> **Windows tip**: when also running tests linking host CGO (FFmpeg), enable CGO and add FFmpeg DLLs to `PATH` (e.g., `$env:PATH = "$PWD\plugins\ffmpeg\n7.0.2\bin;$env:PATH"` in PowerShell) to avoid `0xc0000135`.

When writing a new backend, adapt the [WebDAV switch test](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go). Before releasing, check off these items on an isolated test instance:

- [ ] Bind two instances to the same plugin writing different content to the same key; verify isolation and that `testconfig` does not replace the live instance.
- [ ] Verify empty objects, unknown length, range reads, special-character keys, single-object deletes, and mid-transfer cancellations freeing connections.
- [ ] Real install and restart: bootstrap handshake, stale handle recovery, old objects readable, routes retained while offline; distinguish `ProcessState`, `BindingState`, `InstanceState`, and `BackendHealth`.
- [ ] With resumable uploads: restart, rebind, and roll back mid-upload checking final size and bytes. With OAuth: cover re-auth, clear, and restart recovery.
- [ ] Complete write/read/delete cycle under an isolated prefix; confirm data written by plugin stays readable after rollback (or via compatible prior plugin version for plugin-only drivers).
- [ ] `--check` outputs `transport=grpc/1/mtls` (plus `config_schema_version=1` when `ConfigSchemaRaw` is set); manifest includes `transport` and `--bootstrap-stdin` without `health.path`/`--token`/`${TOKEN}`.
- [ ] If `config_schema` is declared: UTF-8 LF, bundled and listed in `runtime.required_files`, byte-identical SHA-256 to embedded bytes, `GET /storage/schema` returns schema with working `ETag`/`304`.

| Symptom | Check First |
| --- | --- |
| Preflight passes but startup fails or exits after 30s | Missing `--bootstrap-stdin`? Bootstrap frame sent via stdin? Calls `RunManagedPlugin`? Check logs and exit code |
| Install reports `ErrTransportRequired` / `ErrLegacyManagedArg` / `ErrManagedMinVersionRequired` | Manifest has `transport: grpc/1/mtls`, `min_service_version >= 1.5.0`, `--bootstrap-stdin` + `${PORT}`, no `health.path`/`--token` |
| Install/start reports `config_schema_invalid` / `config_schema_mismatch` or `GET /storage/schema` returns `503 SchemaUnavailable` | Packaged `config.schema.json` missing, symlinked, > 32 KiB, invalid, converted to CRLF, or edited without rebuilding embedded bytes |
| Process `ready` but instance `init_failed` | Builder map key, request type, `Root`, `Settings`; ephemeral instance carrying `oauth_callback`? Reproduce with `testconfig` |
| Instance `pending_auth` | Complete host authorization first; check auth generation and callback result (only `onedrive`/`googledrive` have callback creds) |
| Host reports `ErrPluginUnavailable` | Bare gRPC status without `PluginError` detail? Message > 4 MiB? Services/RPCs mismatch `GetCapabilities`? |
| `UploadRange` returns `field=fragment_size` | Range exceeds strategy cap (`max(default,min,max)`, unset=0, `0` or >`1 GiB`→`1 GiB`)? Bytes ≠ `end-start+1`? |
| `IdentityMismatchError` or version unselectable | Check version-level `storage_type`/`transport`, manifest, platform, host range, both protocol versions, and artifact `min_service_version` |
| Extra path prefix level or object not found | Check `Root`/prefix concatenation count and logical key normalization returned by `Stat` |
| Windows tests fail with `0xc0000135` | Add FFmpeg DLL directory to current process `PATH` (`CGO_ENABLED=0` plugin builds unaffected) |

---

<a id="sec-appendix-c"></a>
## Appendix C: Storage Driver Pluginization Implementation Flow and Verification Records

- Implementation date: 2026-12-10
- Current repo: `Lumichera/lumichera_service`
- Review basis: Storage driver pluginization plan review
- Synced docs: Expand Manifest Contract, GitHub Registry Integration, Remote Storage: Features & Flows, Remote Storage Config API

This appendix records the full implementation flow, code locations, defect fixes, verification results, and transition constraints for pluginizing remote storage drivers (`webdav`, `s3`, `onedrive`, `googledrive`) in the repo.

> **Historical stage notice**: This appendix records the 2026-12-10 HTTP/REST prototype implementation and verification snapshot. Identifiers such as `/storage/v1/health`, `/storage/v1/instances`, `PluginServer`, and `RunStoragePlugin` are retired historical implementations; current Managed Storage transport has migrated entirely to native gRPC over HTTP/2 + mTLS (`RunManagedPlugin`) as described in [Appendix A](#sec-appendix-a). Refer to Appendix A, Appendix B, and current source code for the active contract.

---

<a id="sec-app-c-1"></a>
### 1. Pre-Implementation Checks and Baseline Confirmation

1. Confirmed immutable contracts and boundaries against the plan and second review round:
   - Reuse existing `expand` store, Manifest, Catalog, Supervisor, HealthMonitor, RuntimeStore, and revocation infrastructure;
   - Keep `local` driver permanently built in, sharing the same `storage.Registry` as managed storage plugins;
   - Permanently retain WebDAV local-directory mode (`LocalPath = true` + merged layout) in the host without importing static remote `driver/webdav`;
   - Host keeps ownership of `blob`/`cache` routing, logical keys, replica tables, resumable upload session tables, local hot cache/temp files, local thumbnail persistence, and OAuth persistence;
   - Preserve strict acyclic imports: `service/app/expand` → `core/app` → `config` → `core/storage` → `core/remote` (cross-layer wiring via hooks/interfaces in `src/main.go`);
   - Retain static remote driver imports in `src/main.go` during transition for per-instance rollback; guard removal with upgrade preflight checks.
2. Configured Windows FFmpeg / ImageMagick / Vips DLL paths and confirmed existing tests pass across `core/app`, `core/storage`, `config`, `service/app/expand`, `service/storage`, `service/userfile`, etc.

---

<a id="sec-app-c-2"></a>
### 2. Phased Implementation Flow and Code Locations

<a id="sec-app-c-2-1"></a>
#### 2.1 Phase 1: Protocol Freeze and Expand Framework Integration

1. **New public expand type and Manifest validation**:
   - Added `TypeStorage PluginType = "Storage"` to `IsPublicExpandType`.
   - Froze `SupportedStorageProtocolVersion = "1"` and sentinel errors (`ErrStorageProtocolVersionRequired`, `ErrUnsupportedStorageProtocolVersion`, `ErrStorageDriversRequired`, `ErrInvalidStorageDriver`, `ErrStorageModeUnsupported`, `ErrStorageAutoStartRequired`).
   - Enforced in `ParseManifest` / `CheckCompatibility` / `ToInstance`: `Storage` v1 allows only `mode == "managed"` and `runtime.auto_start == true`, requires valid `storage_protocol_version` and exactly one normalized lowercase `storage_type` (forbidding `"local"` and multiple types `ErrMultipleStorageDrivers`); non-`Storage` extensions cannot declare these fields.
   - Persisted `storage_type` and `storage_protocol_version` backward-compatibly in Catalog `AppInstance`.
2. **Store catalog, installer, and probing**:
   - Added version-level `storage_type` and `storage_protocol_version` to `registryVersion`, `StoreItem`, and `RegistryVersionView`, plus `Registry.InstallableStoragePlugins()`.
   - Accepted structurally valid future `Storage + external` versions and legacy entries missing storage metadata during sync, marking them `Compatible: false` at selection/preview time.
   - Installer staging verifies storage metadata matches between catalog and packaged `manifest.json` (`IdentityMismatchError` on mismatch); first-time `Storage` installs stay `activated == false` and do not auto-start, while upgrades preserve `activated == true` and restart.
   - Rejected manual `/appstore/expand/register` for `Storage`; `Expand.PingStatus` reads each plugin's `health.path` (e.g., `/storage/v1/health`) and `timeout_sec` via `Supervisor.ManifestOf`.
3. **Frozen storage data-plane protocol and error encoding**:
   - Shared `storage.ErrThumbTooLarge` (aliased in `driver/s3`).
   - Defined loopback HTTP data-plane endpoints, `PluginCapabilitiesResponse`, `InstanceInitRequest`/`Response`, `OptionalCapabilities`, in-memory `UploadStrategy.ComputePartSize`, 4D `InstanceDiagnostics`, deferrable sentinels, and `WireError` preserving `errors.Is`.

Code locations:
- [src/config/plugin.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/plugin.go)
- [src/core/app/protocol.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/protocol.go), [src/core/app/manifest.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/manifest.go), [src/core/app/index.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/index.go)
- [src/service/app/expand/registry_catalog.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/registry_catalog.go), [src/service/app/expand/store.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/store.go), [src/service/app/expand/registry_store.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/registry_store.go), [src/service/app/expand/installer.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/installer.go), [src/service/app/expand/expand.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/expand.go)
- [src/core/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go), [src/core/storage/plugin_protocol.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_protocol.go)
- Tests: [src/core/app/storage_manifest_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/storage_manifest_test.go), [src/core/storage/plugin_protocol_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_protocol_test.go), [src/service/app/expand/storage_expand_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/storage_expand_test.go)

---

<a id="sec-app-c-2-2"></a>
#### 2.2 Phase 2: Host Proxy, Config Model, Concurrency Coordination, and Scanner Integration

1. **Host proxy and reusable plugin server**:
   - Implemented `OfflinePluginDriver` (base `Storage` + diagnostics only).
   - Implemented `PluginProxyCore` (no global `http.Client.Timeout`, `DisableCompression: true`, temp-file staging for unknown-length `Put`, `trackedReadCloser` in-flight counting until `Close()`, `BeginDrain`/`ResumeFromDrain`/`ForceCancel`/`MarkPolicyBlocked`, cursor-paginated `List` early exit, singleflight rebuild on `instance_not_found`).
   - Implemented 32-combination static wrapper `WrapPluginProxy` matching handshake `optional` snapshot, with zero-RPC `MultipartPartSize`/`FragmentPartSize`.
   - Implemented reusable authenticated loopback `PluginServer` and standalone process runner `RunStoragePlugin`.
2. **Registry, config model, and runtime lifecycle coordination**:
   - `storage.Registry`: added `Options.PluginID`, `SetPluginDriverOpener`, `SwapDriver`, `InstanceDiagnostics`.
   - `core/config`: added `SetSilent`; `config/storage.go`: added tri-state `PluginID`/`PluginIDSet`, `StorageConfigRevision`, `WithStorageConfigLock`, `UpsertStorageDriverLocked`, `DeleteStorageDriverLocked`, `statebackup` reference protection, and forbidden `plugin_id` binding for `local`/local-dir `webdav`.
   - `core/app`: added `RuntimeStore.AddChangeListener`, `Supervisor` `StopReason` (`Normal`/`Upgrade`/`Restart`/`Shutdown`/`ForcePolicy`), and `SetPreStopHook`.
   - `service/app/expand/storage_hooks.go`: `StorageExpandCoordinator` blocks disabling/stopping/uninstalling bound plugins, double-checks driver coverage and protocol compatibility during upgrade/downgrade, drains outside commit lock, and force-stops on policy revocation.
3. **Admission control, DB reference queries, API, and scanner integration**:
   - `model/file`: added `QueryDriverDBReferences` and `SampleDriverReadyObjectKeys`, plus `AcquireInstanceWrite` admission hook.
   - `service/storage`: implemented `AdmissionCoordinator`, `BackendLocation` comparison, `PluginManager`, and ordered lock coordination for `PutDriver`/`DeleteDriver`/`PatchSettings`/`PutRoutes`.
   - `api/storage` & `controllers/storage`: wired tri-state `PluginID` and `409 Conflict`.
   - `service/userfile`: added `NotifyStorageDriverReady`, deferred unready targets while preserving open sessions, and wired `streamToTarget` admission control.
   - Reordered `src/main.go` startup: `WatchStorageConfig()` → `StartRuntime()` & `registry.Start()` → `StartPromoteScanner()`.

Code locations:
- [src/core/storage/plugin_proxy.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go), [src/core/storage/plugin_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_server.go), [src/core/storage/plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go), [src/core/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/admission.go), [src/core/storage/registry.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/registry.go)
- [src/core/config/core.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/config/core.go), [src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go)
- [src/core/app/runtime.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/runtime.go), [src/core/app/supervisor.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/supervisor.go), [src/service/app/expand/storage_hooks.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/storage_hooks.go)
- [src/model/file/driver_refs.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs.go), [src/model/file/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/wrapper.go), [src/model/file/storage/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/wrapper.go), [src/model/file/storage/part/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/part/wrapper.go)
- [src/service/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/admission.go), [src/service/storage/backend_location.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/backend_location.go), [src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go), [src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go)
- [src/api/storage/form.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/form.go), [src/api/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/storage.go), [src/api/storage/callback.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/callback.go), [src/controllers/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/controllers/storage/storage.go)
- [src/service/userfile/scan.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/scan.go), [src/service/userfile/promote.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/promote.go), [src/service/userfile/resume.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/resume.go), [src/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/main.go)
- Tests: [src/core/storage/plugin_proxy_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy_test.go), [src/service/storage/plugin_coord_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_coord_test.go), [src/service/userfile/plugin_promote_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/plugin_promote_test.go)

---

<a id="sec-app-c-2-3"></a>
#### 2.3 Phase 3: WebDAV Managed Plugin Pilot and Host Local-Directory Adapter

1. Landed [src/core/storage/webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go) preserving local-directory WebDAV mapping without importing static remote `driver/webdav`.
2. Delivered [src/cmd/storage-plugin-webdav/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go) and [plugins/storage/webdav/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json).
3. Fixed missing `d.pathPrefix()` on non-recursive `List` (`Recursive: false`) in [src/core/storage/driver/webdav/webdav.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/webdav.go).

Tests: [src/core/storage/webdav_local_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local_test.go), [src/core/storage/driver/webdav/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go)

---

<a id="sec-app-c-2-4"></a>
#### 2.4 Phase 4: S3 Managed Plugin and Qiniu Render Fix

1. Fixed double prefixing in `rejectIfTooLargeForRender` in [src/core/storage/driver/s3/render.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/render.go) by passing the logical `key` to `d.Stat`.
2. Added `RenderThumbEnabled()` and `DefaultMultipartStrategy()` to S3 driver so `ThumbRenderer` is exposed only when enabled.
3. Delivered [src/cmd/storage-plugin-s3/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) and [plugins/storage/s3/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json).

Test: [src/core/storage/driver/s3/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/plugin_e2e_test.go)

---

<a id="sec-app-c-2-5"></a>
#### 2.5 Phase 5: OneDrive / Google Drive OAuth Loopback Writeback and Plugin Delivery

1. **Plugin writeback helper**: [src/core/storage/plugin_oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go) (`PluginOAuthWriteback`) implementing persist-before-publish, idempotent retries with shared `update_id`, and host push generation advancement.
2. **Host OAuth coordinator**: [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) (`OAuthCoordinator`) verifying identity/generation fields, serializing per-instance silent writebacks, supporting idempotent replay and active pushes, and providing `RefreshForCandidateSwitch` without leaking live `refresh_token` to ephemeral probes.
3. **Driver adapters and standalone plugins**: unified `expiresin`/`expires_in` and `acquiredat`/`acquired_at` parsing, implemented `NewForPlugin`/`FragmentStrategy`/`ApplyOAuthUpdate`, and delivered `storage-plugin-onedrive` and `storage-plugin-googledrive`.

Code locations:
- [src/core/storage/plugin_oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go), [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go), [src/service/storage/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth.go)
- [src/core/storage/driver/onedrive/config.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/config.go), [refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/refresh.go), [onedrive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/onedrive.go)
- [src/core/storage/driver/googledrive/config.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/config.go), [refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/refresh.go), [drive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/drive.go)
- [src/service/drive/onedrive/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/onedrive/oauth.go), [src/service/drive/google/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/google/oauth.go)
- Tests: [src/service/storage/oauth_coordinator_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator_test.go), [src/core/storage/driver/onedrive/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/plugin_e2e_test.go), [src/core/storage/driver/googledrive/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/plugin_e2e_test.go)

---

<a id="sec-app-c-2-6"></a>
#### 2.6 Phase 6: Compatibility Rollback Drills, Upgrade Preflight, and Doc Sync

1. **Upgrade preflight**: [src/service/storage/preflight.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/preflight.go) provides `CheckStaticRemoteDriversMigrated` and `PreflightCheckStaticRemoteMigration`, exempting `local` and local-directory `webdav`, returning `*StaticRemoteDriversUnmigratedError` when unmigrated static remote instances remain.
2. **Compatibility, switch, rollback, and replica fallback drills**: [src/service/storage/compat_drill_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/compat_drill_test.go).
3. **Four historical docs synced** (now consolidated into this guide): `docs/expand-manifest-spec.md`, `docs/github-registry-integration.md`, `docs/remote-storage.md`, `docs/storage-config-api.md`.

---

<a id="sec-app-c-3"></a>
### 3. Issues Found and Fixed During Implementation

1. **WebDAV non-recursive `List` missing prefix**: fixed in `driver/webdav/webdav.go` to prepend `d.pathPrefix()` consistently.
2. **S3 Qiniu thumbnail size precheck double prefix**: fixed in `driver/s3/render.go` to pass logical `key` to `d.Stat`.
3. **Standalone plugin zero-CGO isolation**: main program links CGO libs (FFmpeg/ImageMagick/Vips); all four `src/cmd/storage-plugin-*` build cleanly with `CGO_ENABLED=0`.

<a id="sec-app-c-3-1"></a>
#### 3.1 Review Round 1 (5 P1 Fixes)

1. **Eliminated deadlock between OAuth writeback and config reload**: made `storageOAuthTokenLock` a leaf lock and added deferred notify (`WithStorageConfigLockDeferredNotify`, `NotifyChanged`, `SetStorage*Silent`). Regression: `TestP1_OAuthWritebackAndConfigReloadNoDeadlock`.
2. **CAS publishing on runtime reconcile and stale handle cleanup**: added `SwapDriverCAS`, `AdvanceBindingGeneration`, and `RevokeCallbackHandle`. Regression: `TestP1_StaleReconcileDoesNotOverwriteSwitchOrRollback`.
3. **Unified write drain and open upload session verification on rebind**: added `MarkSwitching`/`ClearSwitching`/`IsSwitching` and `ListDriverOpenUploadSessions`. Regression: `TestP1_SwitchDrainsBusinessWritesAndChecksOpenSessions`.
4. **`Force=true` keeps candidate instance init check mandatory**: added `validateCandidateInstanceInit`, skipping only remote connectivity probe. Regression: `TestP1_ForceTrueRejectsFailedInstanceInitAndPreservesPendingOAuth`.
5. **Unified resume after abort following drain**: added `defer` calling `ResumePluginInstances` verifying policy and `RuntimeGeneration`. Regressions: `TestP1_UpgradeAbortAfterDrainResumesOldProxy`, `TestP1_ResumePluginInstancesChecksPolicyAndGeneration`.

<a id="sec-app-c-3-2"></a>
#### 3.2 Review Round 2 (4 P1 + 2 P2 Fixes, `p2_round2_fixes_test.go`)

1. **P1 #1 Candidate generation pinned end-to-end**: `OpenCandidateDriverPinned` rejects with `409 PluginGenerationChanged` if generation switches before commit (`TestR2_P1_CandidateGenerationSwitchBlocksForceCommit`).
2. **P1 #2 Nested model commits reuse outer `WriteLease`**: wired through `model/file` and `service/userfile` (`TestR2_P1_AdmittedWriteNestedCommitAllowedWhileNewWritesBlocked`).
3. **P1 #3 Full paginated verification of open upload sessions**: `ForEachDriverOpenUploadSessions` removes the 20-item cap and covers `false` and `committing` (`TestR2_P1_SwitchVerifiesOpenSessionsBeyond20AndCommitting`).
4. **P1 #4 Two-phase OAuth leases (`pendingLeases` vs `activeLease`)**: `PrepareCallbackConfig` / `ActivateCallbackLease` / `DiscardCallbackLease` (`TestR2_P1_UnpublishedOrFailedOAuthHandlePreservesActiveLease`).
5. **P2 #5 Decoupled structural config revision from silent OAuth token writes** (`TestR2_P2_OfflineOAuthRollbackSucceedsInSingleCallAfterHostRefresh`).
6. **P2 #6 Full upfront validation in `PatchSettings`** before writing any field (`TestR2_P2_PatchSettingsValidationFailureLeavesDiskAndRuntimeUnchanged`).

<a id="sec-app-c-3-3"></a>
#### 3.3 Review Round 3 (4 P1 + 1 P2 Fixes)

1. **P1 #1 All `PutDriver` commits recheck config revision and `PluginID`** (`TestR3_P1_ConcurrentEditRejectedAfterSwitchBinding`, [p3_round3_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p3_round3_fixes_test.go)).
2. **P1 #2 Atomic `token_version` check on replacement OAuth handle activation** via `TryActivateCallbackLease` (`TestR3_P1_ReplacementOAuthHandleDetectsTokenRotationAndResyncs`).
3. **P1 #3 Keyset cursor pagination (`id > afterID`)** replacing `LIMIT/OFFSET` (`TestR3_P1_RealSQLOpenSessionCursorSkipsNothingOnConcurrentDeleteAndComplete`, [driver_refs_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs_test.go)).
4. **P1 #4 Promote re-resolves live driver after acquiring `WriteLease`** (`TestR3_P1_PromoteReResolvesLiveDriverAfterWriteLease`, [plugin_promote_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/plugin_promote_test.go)).
5. **P2 #5 Single-snapshot atomic persistence in `PatchSettings`** (including `statebackup`) via `MergeAndSaveAtomic` (`TestR3_P2_PatchSettingsSaveFailureRollsBackBothDiskAndMemory`).

<a id="sec-app-c-3-4"></a>
#### 3.4 Review Round 4 Fixes

- OAuth instance init re-reads saved token under the writeback lock and issues matching generation/version; RPC runs unlocked and rejects stale replacement handles on activation.
- Normal and batch TOML saves share the storage lock, serializing snapshot build, disk write, and in-memory publish.
- After rebind closes write admission, new promote tasks defer on draining state; admin API maps the same admission error to `409 Conflict`.

<a id="sec-app-c-3-5"></a>
#### 3.5 Review Round 5 Fixes

- Coordinated user OAuth clear, re-auth persistence, and plugin callback writebacks under the same per-instance OAuth lock (`ClearStorageOAuthTokenDeferredNotify`, `ClearOAuthWith`, `CommitOAuthReauthorized`). Regressions in [p5_round5_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p5_round5_fixes_test.go).
- Validated binding/auth/runtime generations and persisted config in `reinitInstanceFromHost` before activating leases or publishing endpoints; rejected endpoint overwrites on closed/policy-blocked proxies in `UpdateEndpoint`.

<a id="sec-app-c-3-6"></a>
#### 3.6 Review Round 6 Fixes

- Blocked old proxy immediately via `MarkAuthOffline` on `CommitOAuthReauthorized`, recovering only when `PushOAuthUpdate` succeeds (or after `ReconcileDriver` rebuild), with `RetryOAuthPush` recovery. Regression in [p6_round6_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p6_round6_fixes_test.go).
- Enforced monotonic `(auth_generation, token_version)` checks across `TryAdvanceFromHostPush`, `IsStaleOAuthPush`, OneDrive, Google Drive, and host `pushMu` serialization.

<a id="sec-app-c-3-7"></a>
#### 3.7 Review Round 7 Fixes

- Strict gate/generation comparison in `PluginProxyCore.UpdateEndpoint` and `reinitOnce`, plus `MarkBindingSuperseded` in `AdvanceBindingGeneration` ([p7_round7_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p7_round7_fixes_test.go)).
- Prevented late OAuth push success from overwriting runtime offline states in `PushOAuthUpdate`.
- Added deduplicated, backoff-controlled `scheduleRetryOAuthPush` automatic retry and manual `RetryOAuthPush` trigger in `Service.TestDriver`.

<a id="sec-app-c-3-8"></a>
#### 3.8 Review Round 8 Fixes

- Added persistent `bindingSuperseded` flag on `PluginProxyCore` so late OAuth push successes can never re-enable superseded bindings ([p8_round8_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p8_round8_fixes_test.go)).

<a id="sec-app-c-3-9"></a>
#### 3.9 Review Round 9 Fixes

- Decoupled `Registry.Reload` candidate preparation from publication via two-phase commit/rollback (`PluginReloadLifecycle` `Begin`/`Commit`/`Abort` and `reloadMu`) ([p9_round9_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p9_round9_fixes_test.go)).

<a id="sec-app-c-3-10"></a>
#### 3.10 Review Round 10 Fixes

- Added candidate runtime and policy re-verification at the commit boundary in `PluginManager.commitCandidates`, plus post-publish check closing the window with async `OnRuntimeChanged` ([p10_round10_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p10_round10_fixes_test.go)).

<a id="sec-app-c-3-11"></a>
#### 3.11 Review Round 11 Fixes

- Extended binding/auth/runtime/config commit checks to offline candidates (`PendingAuth`, `Starting`/`Offline`, `InitFailed`) using `canPreserveExistingLiveProxy` ([p11_round11_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p11_round11_fixes_test.go)).

<a id="sec-app-c-3-12"></a>
#### 3.12 Review Round 12 Fixes

- Fixed `Registry.Reload`, `SwapDriver`, and `SwapDriverCAS` retiring drivers still referenced in the new table by adding `isDriverReferencedIn` / `sameDriverInstance` and rechecking before closing in `sweepRetiredLocked` ([p12_round12_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p12_round12_fixes_test.go)).

---

<a id="sec-app-c-4"></a>
### 4. Verification Records and Results

#### 4.1 Historical Implementation Verification Record

- Date: 2026-12-10
- Git commit: `d0efaf88bb57542250f035024adc14a1b4bdba30` (dirty workspace during implementation)
- Host version: `src/version/version.go` default `1.4.0`; target first Managed gRPC host version `1.5.0` (`ManagedFirstGRPCHostVersion`)
- Platform: Windows AMD64, Go 1.26 (`src/go.mod` declares `go 1.26.0`), PowerShell
- Note: Historical records below were **not re-run during the 2026-12-16 guide review**.

| Check | Command / Scope | Result |
|---|---|---|
| Full workspace build | `go build ./...` in `src/` | Passed (exit 0) |
| Standalone plugins `windows/amd64` build & self-check | `$env:CGO_ENABLED = '0'; go build ...` + `--check` (`webdav`/`s3`/`onedrive`/`googledrive`) | All passed (`storage_protocol=1`) |
| Standalone plugins `linux/amd64` cross-compile | `$env:CGO_ENABLED = '0'; $env:GOOS = 'linux'; $env:GOARCH = 'amd64'; go build ...` | All passed |
| 4 release manifests validation | `TestShippedStoragePluginManifestsAreValid` | All passed |
| Unit & cross-process integration tests | `go test -count=1 ./core/app/... ./core/storage/... ./config/... ./model/file/... ./service/app/expand/... ./service/storage/... ./service/userfile/... ./service/thumb/... ./service/drive/... ./controllers/storage/... ./api/storage/...` | All passed (0 failures) |

#### 4.2 Current Version Acceptance Records (Post 2026-12-16 Review)

The 2026-12-16 guide review did not re-run deployments, model loading, or full E2E tests. Pending items:

| Item | Status | Recording Requirement |
|---|---|---|
| Managed WebDAV full integration | Not executed | Record date, Git commit, host version, platform, Go version, cwd, expected vs actual |
| External image-text vector full integration | Not executed | Record package source, plugin ID, enabled state, real business call & result |
| Plugin-only driver rollback restriction | Not executed | Verify explicit `PluginID=` is rejected keeping binding; compatible plugin version restores R/W |
| Guide links & JSON examples check | Done (2026-12-16 static check) | Local Markdown links and anchors valid; 11 JSON blocks parse cleanly |
| Reference client unregister route fix (separate code item) | Not executed | Update `plugins/ai/service_register.py` `unregister()` from `DELETE /appstore/expand/register` to `POST /appstore/expand/register/delete` |

---

<a id="sec-app-c-5"></a>
### 5. Transition Retentions and Next Release Steps

1. **Retained static remote implementations**: `src/main.go` keeps static imports for `webdav`, `s3`, `onedrive`, and `googledrive` for canary switching and rollback.
2. **Before removing static remote imports**:
   - Package, sign, and publish all four plugin binaries + manifests to GitHub Registry (`storage_type` and `storage_protocol_version: "1"` in `catalog.json`);
   - Wire `service/storage.PreflightCheckStaticRemoteMigration()` into upgrade entrypoints to block upgrades while unbound static remote instances remain;
   - Keep built-in `local` and [src/core/storage/webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go).
3. **Certified platform scope**: officially `windows/amd64` only; add other platforms like Linux only after verifying end-to-end process-tree cleanup (including abnormal host exit).

---

<a id="sec-appendix-d"></a>
## Appendix D: External Image-Text Vector Registration Package

<a id="sec-appendix-d-1"></a>
### D.1 Registration Package Description (README)

<a id="sec-app-d1-title"></a>
#### Image-Text to Vector (`lumichera_plugin_imgtext_to_vector`) External Registration Package

Minimal `external` registration package for Lumichera / `lumichera_service`, declaring extension identity and deployment instructions only—no Python/Go source, runtime, model weights, or credentials included.

<a id="sec-app-d1-h1"></a>
##### Plugin Identity (Single Source of Truth: `manifest.json`)

| Field | Value |
| --- | --- |
| `id` | `lumichera_plugin_imgtext_to_vector` |
| `kind` | `expand` |
| `type` | `ImageTextToVector` |
| `mode` | `external` |
| `protocol_version` | `"1"` |
| `health.path` | `/model/status` |

<a id="sec-app-d1-h2"></a>
##### Architecture

- **Registration package**: supplies extension metadata, icon, and deployment docs; formal builds include the [Apache-2.0 License](https://github.com/Lumichera/lumichera_service/tree/main/src/app/expand/lumichera_plugin_imgtext_to_vector/LICENSE) via `--include-license`.
- **Standalone inference service**: Python Chinese-CLIP service and Go management panel are installed, started, and maintained by the deployer from a separate repo; see [DEPLOYMENT.md](#sec-appendix-d-2).
- **Mandatory auth & recoverable failures**: requires `Authorization: Bearer <token>`; keeps listening with `status: "failed"` on model load failure and recovers to `ready` via `POST /model/load`.

<a id="sec-app-d1-h3"></a>
##### Compatibility Statement

> Current build is a **Candidate**. Do not declare untested platform or host-version compatibility before completing real installation, registration, reconnect, Token/URL rotation, offline real-model load, and rollback acceptance on the target Lumichera host version.

---

<a id="sec-appendix-d-2"></a>
### D.2 Standalone Deployment Guide

<a id="sec-app-d2-title"></a>
#### Standalone Deployment Guide for Image-Text to Vector External Service

Explains how to deploy, verify, and register `lumichera_plugin_imgtext_to_vector` (`type=ImageTextToVector`, `mode=external`, `protocol_version="1"`).

> **Source and working directory**: Transcribed from [src/app/expand/lumichera_plugin_imgtext_to_vector/README.md](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/README.md) and [DEPLOYMENT.md](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/DEPLOYMENT.md). `setup_env.py`, `bootstrap.py`, and the Go management panel belong to a separate project whose source is not in this repo—run those commands from that project's root. Do not mix with the in-repo reference service [plugins/ai/imgtext-to-vector/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py), which uses `--model-path` / `LUMICHERA_CLIP_MODEL` rather than `models.json` + `bootstrap.py`.
>
> **Compatibility note**: Candidate artifact pending full host acceptance before declaring compatibility ranges.

---

<a id="sec-app-d2-h1"></a>
##### 1. Deployment Boundaries

- Lumichera host installs only the minimal `external` registration ZIP (`manifest.json`, `icon.png`, `README.md`, `DEPLOYMENT.md`, and optionally `LICENSE`).
- Python inference service, venv, local model weights, and Go management panel are maintained separately—never pack them into the registration ZIP.
- Never write real tokens, `lumichera_service` URLs, `panel-config.json`, or model paths into logs or artifacts.

---

<a id="sec-app-d2-h2"></a>
##### 2. Controlled Local Model Directory and `models.json`

The inference service accepts only preconfigured model aliases—never arbitrary filesystem paths or remote downloads at load time.

Prepare a controlled model root (e.g., `./models/`) and `models.json`:

```json
{
  "models_root": "./models",
  "models": [
    {
      "name": "chinese-clip-vit-base-patch16",
      "local_dir": "chinese-clip-vit-base-patch16",
      "weight_file": "model.safetensors",
      "model_weight_sha256": "<64-char lowercase hex SHA-256>",
      "model_version": "1.0.0"
    }
  ]
}
```

<a id="sec-app-d2-h3"></a>
###### Selecting and Switching Models in the Management Panel

Save the model mapping config in the panel, select an alias from the dropdown, and click "Save Deployment Config" to set it as the auto-load target on next startup.

While running, select a model and click "Load Selected Model" (or "Restart and Load Selected Model" if one is already loaded). Switching briefly interrupts inference and applies only to the current run; digest/version overrides may be supplied in the panel.

<a id="sec-app-d2-h4"></a>
###### Model Directory Layout Requirements

1. `local_dir` and `weight_file` must be relative paths; no `..`, absolute paths, or symlink escapes.
2. Each `local_dir` must contain **exactly one identifiable** weight file (e.g., single `model.safetensors` or `pytorch_model.bin`); dual weights, format conflicts, and sharded indexes (`*.index.json`) are rejected.
3. When either the request or `models.json` provides `model_weight_sha256`, the service verifies the digest before loading, loads strictly with `local_files_only=True`, and re-verifies after load to mitigate TOCTOU.
4. If the request passes `sha256` that cannot be bound to the unique local weight, fail-closed with `model_sha256_unverifiable`.
5. If neither side provides `model_weight_sha256`, loading proceeds in explicit unverified mode: logs a warning, sets `sha256_verified: false` and `model_weight_sha256: ""` in `/model/status`, and never fabricates a digest (still checking unique layout and load-time TOCTOU).

---

<a id="sec-app-d2-h5"></a>
##### 3. Keep the Three SHA-256 Types Strictly Separate

| Digest Field | Object Verified | Purpose |
| --- | --- | --- |
| `dependency_lock_sha256` | `requirements.lock.txt` | Python venv fingerprint |
| `model_weight_sha256` | Actual model weight file in controlled local dir | Model integrity & load binding |
| `artifact_sha256` | Registration ZIP / Release asset | Registry & release artifact identity |

Never substitute one digest type for another.

---

<a id="sec-app-d2-h6"></a>
##### 4. Install and Start the Python Service Independently

<a id="sec-app-d2-h7"></a>
###### 4.1 Prepare Python Environment (Python 3.10–3.13)

```bash
python setup_env.py --device auto
python setup_env.py --check
```

<a id="sec-app-d2-h8"></a>
###### 4.2 Start the External Inference Service

`--token` is required (empty token fails immediately; only `--check-env` is exempt):

```bash
python bootstrap.py \
  --host 0.0.0.0 \
  --port 18080 \
  --token "<64-char random hex token>" \
  --models-config /path/to/models.json \
  --auto-load \
  --model-name chinese-clip-vit-base-patch16
```

- Exits logging the conflicting address/port if already in use (Windows allows only one listener per address:port).
- Keeps HTTP listening on model-load failure, returning `status="failed"`, stable `error_code`, and sanitized `error` on `/model/status`.
- After fixing the model dir or `models.json`, call `POST /model/load` to recover to `ready` without restarting.

---

<a id="sec-app-d2-h9"></a>
##### 5. Manage Registration Lifecycle with the Go Panel

```bash
go run . --listen 127.0.0.1:18090 --config panel-config.json --pkg-dir src
```

- While running, "Start Service" shows "Service Running" (disabled); use "Restart" or "Unregister & Stop". Check model readiness on the status card.
- `src/manifest.json` is the single source of truth for plugin identity; invalid manifests block registration.
- `panel-config.json` uses strict JSON decoding rejecting unknown/removed legacy fields (`nas_targets`, `nas_url`, `plugin_id`, `plugin_name`, `description`, `author`, `homepage`, `registered`, `legacy_registered`, `legacy_confirmation_required`).
- When upgrading from legacy non-empty target lists, clear old remote registrations or convert snapshots manually to `lumichera_service_targets`, `lumichera_service_url`, `desired_state`, `current_state`, `auto_restore`.
- When token, advertise URL, or manifest changes, strictly follow: unregister via `POST /appstore/expand/register/delete` using the frozen old snapshot (never legacy `DELETE /appstore/expand/register`) → after success, `POST` register with the new snapshot.
- Before stopping or exiting, the panel cancels retries and unregisters all registered targets using old snapshots within a shared timeout.
- After graceful shutdown timeout, the panel force-kills the process tree (Job Object on Windows).

---

<a id="sec-app-d2-h10"></a>
##### 6. Upgrade, Migration, and Rollback

Migrating from old `managed` mode to same-ID `external` mode is a breaking change requiring strict preconditions (host and Registry approval, unused new SemVer, backup and rollback drill).
