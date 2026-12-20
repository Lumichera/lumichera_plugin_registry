# Lumichera 插件开发与调试指南

**语言**: 中文 | [English](./lumichera-plugin-development-debugging-guide.en.md)

本指南覆盖 Lumichera 当前支持的全部插件形式，帮助你从选型、开发、本地接入、调试一路走到排查上线。目前宿主支持两类公开插件：

- **存储插件（`Storage` · `managed`）**：由宿主自动拉起、监控和关闭的本地子进程，通过加密 gRPC（HTTP/2 + mTLS）通信，用于接入远端存储后端。
- **AI / 地理插件（`FaceDetect` / `ImageTextToVector` / `GeoDetect` · `external`）**：由你自己独立启动和运维的 HTTP 服务，使用 Bearer Token 鉴权，通过 `/model/status` 上报状态并向宿主“报到”（反向注册）。

### 按角色快速导航

- **只想开发一个 Go 存储插件**：看 [第 1–3 章](#sec-1) + [附录 B（操作手册）](#sec-appendix-b)；需要查底层协议细节时再翻 [附录 A](#sec-appendix-a)。
- **只想接入一个外部 AI / 地理 HTTP 服务**：看 [第 1、2、4、5、7 章](#sec-1) 即可，附录 A–C 可跳过。
- **只想部署现成的图文向量登记包**：看 [第 4.2 节](#sec-4-2) + [附录 D](#sec-appendix-d)。
- **准备打包并发布插件到官方目录**：看 [第 2 章](#sec-2)、[第 6 章](#sec-6) 和 [第 8 章（发布验收）](#sec-8-sub5)；运维审批、撤销与签名发布见[官方目录日常运维手册](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/docs/operations.md)。
- **排查历史改造或维护宿主本身**：参考 [附录 C](#sec-appendix-c)。

### 高频术语大白话

| 术语 | 大白话含义 |
| --- | --- |
| **宿主** | Lumichera 主程序（`lumichera_service`），负责管理插件并调用插件能力 |
| **插件清单（`manifest.json`）** | 放在插件包根目录里的“身份证”，告诉宿主你是谁、支持什么系统、怎么启动 |
| **Catalog（登记表）** | 宿主在 `<app_dir>/app.toml` 中维护的“已登记插件名册”，由宿主自动读写，不要手动修改 |
| **反向注册** | 外部插件自己启动后，主动发加密 HTTP 请求向宿主“报到”，提交自己的访问地址和密钥 |
| **启动帧（Bootstrap Frame）** | 宿主拉起托管存储插件后，通过标准输入（stdin）悄悄塞给它的加密配置（含临时证书和会话密钥），避免密钥暴露在命令行里 |
| **熔断（`circuit_open`）** | 托管插件在 5 分钟内连续崩溃 5 次时，宿主暂停自动重启以防拖垮系统，修好后由管理员手动重启即可恢复 |

> **文档维护约定**：正文保留最短接入流程；附录 A 集中维护存储协议、参数、退出码和错误语义；附录 B 提供可复制的操作步骤。正文与附录 B 引用具体约束时以附录 A 为准；文档与源码冲突时以当前源码为准。

---

## 目录

- [1. 插件形式总览](#sec-1)
  - [1.1 形式矩阵](#sec-1-1)
  - [1.2 选型流程](#sec-1-2)
  - [1.3 参考入口索引](#sec-1-3)
- [2. 通用模型与目录约定](#sec-2)
  - [2.1 核心标识](#sec-2-1)
  - [2.2 `app_dir` 与目录布局](#sec-2-2)
  - [2.3 插件清单（`manifest.json`）通用约束](#sec-2-3)
  - [2.4 本地扫描导入](#sec-2-4)
- [3. Managed 插件（Storage · gRPC/1/mTLS）](#sec-3)
  - [3.1 适用范围](#sec-3-1)
  - [3.2 插件清单关键规则](#sec-3-2)
  - [3.3 进程入口与驱动实现](#sec-3-3)
  - [3.4 启动握手与通信流程](#sec-3-4)
  - [3.5 本地开发与联调](#sec-3-5)
  - [3.6 迭代、打包与数据目录](#sec-3-6)
- [4. External 插件（HTTP · Bearer · `/model/status`）](#sec-4)
  - [4.1 适用类型与示例](#sec-4-1)
  - [4.2 External 插件清单示例](#sec-4-2)
  - [4.3 进程启动与参数约定](#sec-4-3)
  - [4.4 `/model/status` 协议](#sec-4-4)
  - [4.5 反向注册与注销](#sec-4-5)
  - [4.6 业务接口契约](#sec-4-6)
  - [4.7 外部插件调试步骤](#sec-4-7)
- [5. 插件管理与运行态调试](#sec-5)
  - [5.1 管理接口总览](#sec-5-1)
  - [5.2 运行态状态与字段](#sec-5-2)
  - [5.3 日志与数据目录](#sec-5-3)
- [6. Registry 发布与安装](#sec-6)
  - [6.1 打包与版本](#sec-6-1)
  - [6.2 发布附件清单（`release-assets.json` V1）](#sec-6-2)
  - [6.3 本地检查与 Release](#sec-6-3)
  - [6.4 首次登记与审批](#sec-6-4)
  - [6.5 安装与运行验收](#sec-6-5)
- [7. 常见故障排查](#sec-7)
- [8. 开发验收清单](#sec-8)
  - [通用](#sec-8-sub1)
  - [Managed Storage](#sec-8-sub2)
  - [External 插件](#sec-8-sub3)
  - [安全](#sec-8-sub4)
  - [发布验收](#sec-8-sub5)
- [9. 参考资料](#sec-9)
- [附录 A：存储插件开发与接入规范（Managed gRPC · `storage_protocol_version: "1"`）](#sec-appendix-a)
  - [0. 适用范围与不可变边界](#sec-app-a-0)
  - [1. 快速开始（Go，最小可运行插件）](#sec-app-a-1)
  - [2. Manifest 契约](#sec-app-a-2)
  - [3. 进程与运行时契约](#sec-app-a-3)
  - [4. 协议总览](#sec-app-a-4)
  - [5. 握手与实例初始化](#sec-app-a-5)
  - [6. 数据面语义](#sec-app-a-6)
  - [7. 流式帧协议与 protobuf 契约](#sec-app-a-7)
  - [8. 可选能力与分片策略](#sec-app-a-8)
  - [9. 错误模型](#sec-app-a-9)
  - [10. OAuth 回环写回与主动推送](#sec-app-a-10)
  - [11. 并发、流式与资源约束](#sec-app-a-11)
  - [12. 打包、注册与接入](#sec-app-a-12)
  - [13. 验收测试清单](#sec-app-a-13)
  - [14. 常见故障排查](#sec-app-a-14)
  - [15. 禁止事项速查](#sec-app-a-15)
  - [附表 A-1：现有托管存储插件与入口对照](#sec-app-a-appendix-a)
  - [附表 A-2：跨语言实现策略与检查表](#sec-app-a-appendix-b)
- [附录 B：存储插件开发指南（操作手册）](#sec-appendix-b)
  - [1. 先确定插件边界](#sec-app-b-1)
  - [2. 构建并验证参考插件](#sec-app-b-2)
  - [3. 创建自己的 Go 插件](#sec-app-b-3)
  - [4. 调试存储协议 v1（gRPC）](#sec-app-b-4)
  - [5. 按需增加能力](#sec-app-b-5)
  - [6. 发布、启用和绑定](#sec-app-b-6)
  - [7. 验收与排错](#sec-app-b-7)
- [附录 C：存储驱动插件化实施流程与验证记录](#sec-appendix-c)
  - [1. 实施前检查与基线确认](#sec-app-c-1)
  - [2. 分阶段实施流程与代码落点](#sec-app-c-2)
  - [3. 实施过程中发现并修复的问题](#sec-app-c-3)
  - [4. 验证记录与结果](#sec-app-c-4)
  - [5. 过渡期保留项与后续发布步骤](#sec-app-c-5)
- [附录 D：外部图文向量登记包说明](#sec-appendix-d)
  - [D.1 登记包说明（README）](#sec-appendix-d-1)
  - [D.2 独立部署指南](#sec-appendix-d-2)

<a id="sec-1"></a>
## 1. 插件形式总览

<a id="sec-1-1"></a>
### 1.1 形式矩阵

| 形式 | `type` | `mode` | 宿主发现方式 | 运行与通信 | 当前仓库示例 |
| --- | --- | --- | --- | --- | --- |
| 托管存储插件 | `Storage` | `managed` | 本地包目录扫描或 Registry 安装 | 宿主拉起可执行子进程；stdin 启动帧下发 mTLS 凭据；本地 gRPC/HTTP2 + mTLS | [webdav](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json)、[s3](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json)、[onedrive](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/manifest.json)、[googledrive](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/manifest.json) |
| 外部人脸插件 | `FaceDetect` | `external` | 反向注册，或先导入 `external` 包再注册端点 | 独立 HTTP 服务；Bearer Token；`/model/status` + `/detect_faces` | [face manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/manifest.json)、[face/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/ai.py) |
| 外部图文向量插件 | `ImageTextToVector` | `external` | 同外部人脸插件 | 独立 HTTP 服务；Bearer Token；`/model/status` + `/text_to_vector` + `/image_to_vector` | [imgtext manifest](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/manifest.json)、[imgtext/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py)、[外部登记包示例](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/manifest.json) |
| 外部地理转换插件 | `GeoDetect` | `external` | 同外部插件 | 独立 HTTP 服务；按 `/model/status` 探活 | 当前仓库无独立示例实现 |
| 内置存储驱动 | — | — | 宿主静态代码 | 进程内调用，不是插件 | [local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/local.go) 等 |
| `Backup` | `Backup` | — | 已收回宿主内置 | 不再作为公开插件类型 | — |

说明：

- `Storage` 插件必须由宿主从本地包目录或 Registry 安装并托管拉起，不能自己发 HTTP 请求反向注册。
- 目前只有 `Storage` 支持 `managed` 托管子进程模式；其他类型的插件包如果声明 `managed`，会在兼容性检查阶段被拒绝（`ErrManagedNonStorage`）。
- `local` 等内置存储驱动直接写在宿主代码里，不是插件，不能绑定 `PluginID`。

<a id="sec-1-2"></a>
### 1.2 选型流程

```mermaid
flowchart TD
    A[要开发插件] --> B{是否接入远端存储后端?}
    B -- 是 --> C[Storage + managed + grpc/1/mtls]
    C --> D[本地 expand 包开发调试<br/>或发布到 Registry]
    B -- 否 --> E{服务类型}
    E --> F[FaceDetect / ImageTextToVector / GeoDetect]
    F --> G[external HTTP 服务<br/>反向注册或 external manifest 包]
    G --> H[健康检查 /model/status<br/>业务接口按类型实现]
```

<a id="sec-1-3"></a>
### 1.3 参考入口索引

| 用途 | 参考文件 |
| --- | --- |
| 托管存储进程入口 | [plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) |
| gRPC 服务端 / 客户端 | [plugin_grpc_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go)、[plugin_grpc_client.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go) |
| 驱动接口 | [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go) |
| 传输层（启动帧、mTLS、证书轮换） | [src/core/plugintransport](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport) |
| 托管会话 / Supervisor | [managed_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/managed_session.go)、[supervisor_transport.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/supervisor_transport.go) |
| 存储配置 Schema 解析与内置源 | [src/core/storageschema](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema)、[schema_provider.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/schema_provider.go) |
| 外部反向注册客户端 | [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py) |
| 外部状态字段构造 | [ai_runtime.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/ai_runtime.py) |
| 探活状态解析 | [probe.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/probe.go) |
| 插件管理服务与接口 | [service/app/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand)、[api/appstore/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/api/appstore/expand) |

---

<a id="sec-2"></a>
## 2. 通用模型与目录约定

<a id="sec-2-1"></a>
### 2.1 核心标识

| 概念 | 说明 |
| --- | --- |
| 插件 ID | 插件清单中的 `id`，全局唯一；同一个插件 ID 的安装、启停等操作会排队串行执行。只允许 `[A-Za-z0-9_.-]`、长度 ≤ 128，不能是 `.` 或 `..`，也不能包含 `..` 路径段 |
| 插件类型 | 插件清单中的 `type`：`Storage` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| 运行模式 | 插件清单中的 `mode`：`managed`（宿主托管子进程）/ `external`（独立 HTTP 服务） |
| 驱动类型 | 仅 `Storage` 插件使用的 `storage_type`，v1 必须且只能声明一个合法类型（不能用内置的 `local`） |
| 实例名 | 在存储配置接口里给具体存储实例起的名字，例如 `dav_demo` |
| 来源 `source` | `manual`（直接反向注册）、`local`（本地目录扫描导入）、`store`（从 Registry 商店安装） |

<a id="sec-2-2"></a>
### 2.2 `app_dir` 与目录布局

宿主配置文件里的 `[plugin] app_dir` 指定了插件根目录，没配时默认是宿主工作目录下的 `./app`。当前仓库 `src/app.toml` 中的配置为：

```toml
[plugin]
app_dir = './app'
```

插件根目录主要包含以下内容：

```text
<app_dir>/
  app.toml                         # 宿主自动维护的插件登记表（Catalog），不要手工修改
  expand/
    <manifest.id>/                 # 插件包目录，文件夹名必须与 manifest.json 里的 id 完全一致
      manifest.json                # 插件清单
      config.schema.json           # 托管（managed）插件可选配置 Schema（UTF-8 LF）
      ...可执行文件或静态资源...
    icon/                          # 宿主统一保存的插件图标
  data/
    <manifest.id>/                 # 托管插件的持久数据目录（升级/卸载都会保留）
```

通用规则：

- 插件包根目录必须放一份 `manifest.json`。
- 文件夹名必须和插件清单里的 `id` 完全一致；软链接、快捷方式（如 symlink / 重解析点）以及 `.install-*`、`.old-*` 临时目录都不会被导入。
- 插件清单里的相对路径（`icon`、`config_schema`、`runtime.workdir`、`runtime.required_files`、`models[].path`）都只能指向插件包内部，不能用 `../` 越界访问外部目录。
- **不要往插件包目录里写业务数据**：升级、回滚或卸载时宿主会整体替换或删除插件包目录。托管插件需要持久化保存的数据，请写到环境变量 `LUMICHERA_PLUGIN_DATA_DIR` 指向的 `<app_dir>/data/<id>`。

<a id="sec-2-3"></a>
### 2.3 插件清单（`manifest.json`）通用约束

| 字段 | 说明 |
| --- | --- |
| `schema_version` | 固定填数字 `1` |
| `id` | 插件唯一 ID，必须与所在文件夹名完全一致 |
| `kind` | 固定填 `"expand"` |
| `type` | `Storage` / `FaceDetect` / `ImageTextToVector` / `GeoDetect` |
| `name` | 显示名称，不能为空，且 UTF-8 长度不超过 32 字节 |
| `version` | 版本号（必填）；发布到 Registry 时须使用不含 `v` 前缀和 `+build` 构建信息的 SemVer（如 `1.2.0`、`1.3.0-beta.1`），并与目录记录一致 |
| `mode` | `managed` 或 `external` |
| `protocol_version` | **必填字符串**，当前只支持 `"1"`；缺失、`null`、空串、纯空白或非字符串会被当成无效清单拒绝，其他版本号会按不兼容拒绝 |
| `icon` | 可选，包内相对路径。官方目录仅接受 PNG 图标（≤ 1 MiB、宽高 1..1024 像素、IHDR 合法）；同一 Release 中所有含图标的 ZIP 其 SHA-256 必须一致 |
| `health` | 健康检查配置：`path`、`interval_sec`、`timeout_sec`、`ready_timeout_sec` |
| `compatibility` | 兼容性范围：`os`、`arch`、`min_service_version`、`max_service_version`（闭区间；清单内允许可选 `v` 前缀与 `+build`，发布到 Registry 的 `release-assets.json` 禁止） |
| `models` | 可选的模型资产声明（`bundled` / `external` / `download`）。`bundled` 须打入 ZIP 并填真实 SHA-256；`external` 由部署方获取与校验；`managed` 禁止 `source: "download"` 且 `required: true`（省略 `required` 默认 `true`） |

`manifest.json` 必须使用 UTF-8 编码且不超过 256 KiB；旧字段 `storage_drivers` 数组不再接受。

`health` 缺省值与上限：

- `interval_sec`（探活间隔）：默认 `15` 秒，上限 `3600` 秒
- `timeout_sec`（单次超时）：默认 `5` 秒，上限 `300` 秒
- `ready_timeout_sec`（启动就绪超时）：默认 `120` 秒，上限 `3600` 秒

除托管存储插件外，如果插件清单没写 `health.path`，宿主会自动补上默认值 `/model/status`。

<a id="sec-2-4"></a>
### 2.4 本地扫描导入

宿主每次启动时，都会自动扫描 `<app_dir>/expand/*/manifest.json`：

1. 跳过非法文件夹名、软链接/重解析点，以及 `icon` / `.install-*` / `.old-*` 等保留目录。
2. 读取并校验 `manifest.json`，要求文件夹名与清单里的 `id` 完全一致。
3. 检查当前宿主的系统、架构和版本是否兼容：新发现的不兼容包会跳过并在启动日志记告警；以前已经登记过的记录会保留。
4. 校验通过后写入 `<app_dir>/app.toml`，新导入的插件来源标记为 `source = "local"`。
5. 如果登记表里已有同 ID 记录，会保留它原来的启用状态（`activated`）和来源（`source`）；托管插件每次启动都会随机分配本地端口，因此登记表里只保留占位地址和占位密钥，不会落盘真实端口与密钥。

注意：

- 本地扫描只在**宿主启动时**执行；新增或修改本地插件包后，需要重启宿主才会重新扫描。
- 首次扫描导入的插件默认处于**未启用**状态，需要调用管理接口 `PATCH /appstore/expand/active` 手动启用。
- 已安装的 `Storage` 插件只有在“已启用”且 `runtime.auto_start = true` 时，才会随宿主启动自动拉起。

---

<a id="sec-3"></a>
## 3. Managed 插件（Storage · gRPC/1/mTLS）

<a id="sec-3-1"></a>
### 3.1 适用范围

目前只有 `type: "Storage"` + `mode: "managed"` 可以发布和运行。`Storage` 数据面契约版本 `storage_protocol_version` 当前固定为 `"1"`，传输固定为：

```json
{
  "protocol": "grpc",
  "version": "1",
  "security": "mtls"
}
```

<a id="sec-3-2"></a>
### 3.2 插件清单关键规则

参考 [WebDAV 插件清单](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json)，一个最小托管存储插件清单如下：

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

关键校验：

- `mode` 只能是 `managed`；声明 `external` 返回 `ErrStorageModeUnsupported`。
- `storage_protocol_version` 必须等于 `"1"`。
- `storage_type` 规范化后恰好一个类型，匹配 `^[a-z][a-z0-9_-]{0,63}$`，禁止 `local`。
- `config_schema`（可选，强烈推荐）：包内相对路径（例如 `"config.schema.json"`），指向描述用户配置项的 JSON Schema 文件（≤ 32 KiB、最多 64 个字段、最多 16 个分组、UTF-8 无 BOM 且统一使用 LF 换行，禁止尾随内容、重复键、`NaN`/`Infinity` 与未知顶层字段）。禁止路径穿越与符号链接，`mode == "managed"` 的任意插件类型均可声明（仅 `external` 插件不可声明）。清单解析阶段仅建议加入 `runtime.required_files`，但**开发与发布验收要求**同步列入 `runtime.required_files` 并确保与二进制编译期内嵌字节 SHA-256 一致。安装、本地扫描与启动前宿主均会校验文件合法性与原始字节 SHA-256。详细字段、类型与位置角色规范见[附录 A §2.3 配置 Schema 规范](#sec-app-a-2-3)。
- `transport` 必须是 `grpc/1/mtls`。
- `compatibility.min_service_version` 必须是合法 SemVer 且 `>= 1.5.0`；缺省或低于下界返回 `ErrManagedMinVersionRequired`。
- `health.path` 必须省略（声明 `transport` 的托管 Storage 写 `health.path` 返回 `ErrLegacyManagedArg`；示例也不要写空字符串）。
- `runtime.env_type` 必填：`binary` / `venv` / `system`。
  - `binary` / `venv`：`command` 是相对包根目录的路径，不回退 `PATH`。
  - `system`：`command` 必须是不含 `/`、`\`、`:` 的裸命令名，从合并后的环境 `PATH` 查找。
- `runtime.args` 必须包含 `--bootstrap-stdin` 与 `${PORT}`；禁止旧参数 `--token`、`-token`、`--service-url`、`${SERVICE_URL}`、`--register`、`${TOKEN}`。
- `runtime.check_args` 建议 `["--check"]`，安装暂存期与每次启动预检执行，超时 5 秒；不得包含 `${PORT}` / `${TOKEN}` / `${SERVICE_URL}` 或旧 REST 参数。
- `runtime.auto_start` 省略默认 `true`；Storage 不允许显式设为 `false`。

<a id="sec-3-3"></a>
### 3.3 进程入口与驱动实现

推荐直接复用宿主提供的 `storage.RunManagedPlugin`：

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

`ManagedPluginConfig` 没有 `HealthPath` 字段；进程健康通过标准 gRPC `grpc.health.v1.Health` 上报。

当插件在 `manifest.json` 中声明了 `config_schema` 时，Go 插件需通过 `ManagedPluginConfig.ConfigSchemaRaw` 传入与包内 `config.schema.json` 字节完全一致的内容（推荐使用 `//go:embed`，官方内置插件统一引用 `storageschema.MustBuiltinRaw(...)`）。`RunManagedPlugin` 在 `--check` 自检和正式启动阶段都会自动解析校验该 Schema 并计算原始字节 SHA-256，然后在 `GetCapabilities` 握手中上报给宿主核对；具体写法见[附录 A §2.3](#sec-app-a-2-3)。

`Builders` 按 `driver_type` 选择构造函数。`GRPCPluginServer` 会自动对构造结果做类型断言，检测以下可选能力接口：

| 接口 | 用途 |
| --- | --- |
| `StreamPutter` | 已知长度的流式上传 |
| `MultipartUploader` | 分片会话：`CreateMultipart` / `UploadPart` / `ListParts` / `CompleteMultipart` / `AbortMultipart` |
| `FragmentUploader` | 逐段续传：`CreateFragment` / `QueryOffset` / `UploadRange` / `AbortFragment` |
| `ThumbRenderer` | 服务端缩略图渲染 |
| `Sizer` | 对象大小查询 |

基础 `Storage` 接口必须实现（见 [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)）：

- `Name` / `Caps` / `Health`
- `Put` / `Get` / `Stat` / `Exists` / `Delete`
- `Materialize`

实现注意：

- **清理 key 前缀**：宿主传来的逻辑路径 `key` 可能带开头的 `./`（例如 `./file/Files/a.jpg`），映射到对象存储或网盘路径前先把开头的 `./` 去掉，否则远端 API 容易报 404。
- **按区间读取**：`Get` 必须遵守 `offset` / `length`；`offset < 0` 表示从头读，`length <= 0` 表示一直读到末尾。
- **复用标准“不存在”错误**：对象不存在时直接返回或包装 `os.ErrNotExist`（宿主别名为 `storage.ErrNotExist`），不要自己造新的字符串错误。
- **每次返回独立实例**：构造函数每次都要返回彼此隔离的新实例，能安全应对并发读写；实例关闭时一并释放它自己的连接和后台任务。
- **不要返回裸 gRPC 状态码**：返回错误时请优先包装 `storage` 包里的标准错误（由 `GRPCPluginServer` 自动转成带 `PluginError` 详情的 gRPC 状态）；如果直接手写裸状态码（`Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted`），宿主会把普通业务错误误判为“插件不可用”（`ErrPluginUnavailable`）。

<a id="sec-3-4"></a>
### 3.4 启动握手与通信流程

> **给 Go 开发者的省心提示**：如果你复用了上面的 `storage.RunManagedPlugin`，下面这些启动帧解析、mTLS 证书校验、证书轮换和健康检查框架都已经帮你自动做好了——你只需要了解大致流程，不用自己写底层通信代码；只有打算用非 Go 语言开发时，才需要按 [附录 A](#sec-appendix-a) 逐项实现。

```mermaid
sequenceDiagram
    participant S as Lumichera Service
    participant P as Managed Plugin
    S->>S: 扫描本地包 / 校验插件清单 / 预检
    S->>P: 启动子进程: command --port <port> --bootstrap-stdin
    S->>P: stdin 匿名管道写入 INIT 启动帧<br/>（mTLS 证书材料、session_id、session_token）
    P->>P: 读取首帧、建立 ServerSession、启动 gRPC Server
    P->>P: 监听 127.0.0.1:<port>
    S->>P: mTLS 连接 1: PluginControl.Describe
    S->>P: mTLS 连接 2: plugin Health.Check
    S->>P: StorageInstance.GetCapabilities
    P-->>S: 校验通过后发布 ready
    loop 运行期
        S->>P: StorageObject / StorageMultipart / StorageFragment / StorageOAuth RPC
        S->>P: Health.Check / 证书轮换启动帧
    end
```

关键点：

- 宿主会随机挑一个本机空闲端口替换 `${PORT}`，插件只监听 `127.0.0.1:<port>`，不对外暴露端口。
- 宿主通过 stdin 管道发启动帧（`4 字节大端长度 + protobuf(commonv1.BootstrapEnvelope)`，单帧正文上限 256 KiB，`version = 1`，`sequence` 递增）。
- 第一帧必须是 `BOOTSTRAP_ACTION_INIT`，插件必须在 30 秒内读完；超时或首帧非法会以退出码 `1` 退出。
- 运行期间的证书轮换与回调信任更新也走同一根 stdin 管道（`ROTATE_PREPARE` / `ROTATE_ACTIVATE` / `ROTATE_RETIRE` / `ROTATE_ABORT` / `UPDATE_CALLBACK_TRUST`）。
- 通信全程强制 TLS 1.3 + ALPN `h2` + mTLS，且每次 RPC 请求头（metadata）都要携带 `x-lumichera-session-token`。
- 单条 gRPC 消息上限 4 MiB；插件写到 stdout/stderr 的内容只当日志收集，宿主保留最近 200 行。
- 托管存储插件不提供任何 HTTP 接口，也不使用 `/model/load`、`/model/status`、`/shutdown`；健康检查完全通过 gRPC `Health.Check` 完成。

<a id="sec-3-5"></a>
### 3.5 本地开发与联调

1. **准备本地插件包目录**（下面直接使用仓库自带的 WebDAV 插件；其清单仅声明 `windows/amd64`。§3.2、§3.3 中的 `acme_storage` 是自行创建新插件时的模板，仓库中不存在对应的清单和命令目录）：
   - **建目录并放清单与 Schema**：在 `<app_dir>/expand/` 下新建普通文件夹 `lumichera_storage_webdav`（必须与 `manifest.json` 里的 `id` 完全一致），再把 `plugins/storage/webdav/manifest.json` 与 `plugins/storage/webdav/config.schema.json` 复制进去（保持 UTF-8、LF 换行，并与编译期内嵌字节一致）。
   - **放入可执行文件**：Windows 清单的 `runtime.command` 为 `storage-plugin-webdav.exe`。在仓库根目录关闭 CGO 构建并直接输出到插件目录（运行前先将 `$AppDir` 替换为实际 `<app_dir>`；路径含空格时保留双引号）：
     ```powershell
     $AppDir = 'C:\path\to\app'
     $env:CGO_ENABLED = '0'
     go build -o "$AppDir/expand/lumichera_storage_webdav/storage-plugin-webdav.exe" ./src/cmd/storage-plugin-webdav
     ```
     若仅需在 Linux / macOS 上本地构建与自检，先另存一份清单，修改 `compatibility.os` / `arch` 为目标平台，并将 `runtime.command` 与 `runtime.required_files` 中的 `storage-plugin-webdav.exe` 改为 `storage-plugin-webdav`，然后执行（运行前先将 `app_dir` 替换为实际 `<app_dir>`；路径含空格时保留双引号）：
     ```sh
     app_dir="/path/to/app"
     CGO_ENABLED=0 go build -o "$app_dir/expand/lumichera_storage_webdav/storage-plugin-webdav" ./src/cmd/storage-plugin-webdav
     ```
   - **运行本地自检**：在插件目录执行 `.\storage-plugin-webdav.exe --check`（Linux / macOS 为 `./storage-plugin-webdav --check`），退出码应为 `0` 且输出：

```text
ok plugin=lumichera_storage_webdav version=1.0.0 storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

2. 确认 `<app_dir>` 配置（`src/app.toml` 的 `[plugin] app_dir`，或宿主实际运行工作目录下的默认 `./app`）。
3. 重启宿主，让宿主扫描并导入 `<app_dir>/expand/lumichera_storage_webdav/`。

   > **本地源码构建宿主的两个注意点**：
   > - **版本号门禁**：当前源码 `src/version/version.go` 默认 `Version = "1.5.0"`，已满足 Managed gRPC 插件 `>= 1.5.0` 的最低要求，直接构建即可。仅当实际宿主版本低于插件清单的 `compatibility.min_service_version` 时，才需要升级宿主，或临时通过 `-ldflags` 注入足够高的版本号（例如 `-ldflags "-X lumichera_service/version.Version=1.5.0"`）；否则新包会被扫描跳过并报 `service version ... is lower than required min ...`，已登记插件启动时会报 `incompatible_host`。
   > - **启用 CGO**：宿主本身依赖 CGO；如果前面在当前终端把环境变量 `CGO_ENABLED` 设成了 `0`，编译或运行宿主前需改回 `1`（或取消该变量）。
   >
   > Linux / macOS：
   > ```sh
   > CGO_ENABLED=1 go build -o lumichera_service ./src
   > ```
   >
   > Windows（PowerShell）：
   > ```powershell
   > Remove-Item Env:CGO_ENABLED -ErrorAction SilentlyContinue   # 或 $env:CGO_ENABLED = '1'
   > go build -o lumichera_service.exe ./src
   > ```
   >
   > 用 `go run` 启动宿主时同样需要确保已启用 CGO；只有宿主版本低于插件要求时，才需追加 `-ldflags "-X lumichera_service/version.Version=1.5.0"`。
4. **启用插件**：可在管理界面开启，或用任意 HTTP 工具（如 `curl` / Postman）发送以下请求：

```http
PATCH /appstore/expand/active
Content-Type: application/x-www-form-urlencoded

id=lumichera_storage_webdav&active=true
```

启用后托管插件会自动尝试启动；也可以调用 `POST /appstore/expand/start` 单独启动。

5. **查看运行态与日志**：确认插件状态变为 `ready`，如有启动失败可通过日志接口查看最近输出：

```http
GET /appstore/expand/status?id=lumichera_storage_webdav
GET /appstore/expand/logs/lumichera_storage_webdav
```

6. **本地测试并保存存储实例**：先通过管理界面或 HTTP 接口调用 `testconfig` 试跑候选配置（不落盘）：

```http
POST /storage/drivers/dav_demo/testconfig
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Root=photos&Settings.base_url=https%3A%2F%2Fexample.com
```

`testconfig` 只验证候选配置，不会保存实例。确认后仍需提交完整表单保存，再读取配置并调用已保存实例的测试接口：

```http
PUT /storage/drivers/dav_demo
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Root=photos&Settings.base_url=https%3A%2F%2Fexample.com

GET /storage/drivers/dav_demo
POST /storage/drivers/dav_demo/test
```

**不能像普通服务一样手动启动托管插件**：仅传 `--port` 会因缺少 `--bootstrap-stdin` 立即以退出码 `2` 退出；同时提供 `--port` 与 `--bootstrap-stdin` 后才会读取 stdin 首帧，若管道提前关闭、首帧非法或等待超过 30 秒，则以退出码 `1` 退出。开发期间使用测试工具：

- 进程内真实 mTLS：参考 [WebDAV plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go) 与 `core/storage/plugintest`
- 真实子进程 + 启动帧：参考 [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go) 中的 `TestManagedPluginProcessServesGRPCOverBootstrapPipe`

在仓库根目录运行以下跨平台测试命令（Linux / macOS / Windows 通用）：

```sh
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

<a id="sec-3-6"></a>
### 3.6 迭代、打包与数据目录

- 替换可执行文件：先 `POST /appstore/expand/stop` 停止，更新文件后 `POST /appstore/expand/restart` 或 `start`。
- 插件清单或配置 Schema 变更：重启宿主触发本地重新扫描（或通过商店升级）；已存在条目会保留原有启用状态与来源，且宿主会在覆盖旧 Catalog 前自动回填历史字段保护快照。修改 `config.schema.json` 时必须保持 UTF-8 LF 换行并重新编译内嵌同一字节的插件二进制。
- 日志写到 `stdout` / `stderr`，由宿主采集；不要输出会话令牌、私钥、证书材料。
- 业务数据写入 `LUMICHERA_PLUGIN_DATA_DIR` 指向的 `<app_dir>/data/<id>`；包目录不要写业务数据。
- ZIP 包根目录放 `manifest.json`、可执行文件以及 `config_schema` 指向的 `config.schema.json`（与 `runtime.required_files` 及 `runtime.command` 一致）；上传/发布时计算 SHA-256 并在 Registry 制品的 `os` / `arch` / `min_service_version` 中如实声明。

更多打包、Registry 字段、错误模型、OAuth 回调与并发约束见[附录 A](#sec-appendix-a) 第 9–12 章。

---

<a id="sec-4"></a>
## 4. External 插件（HTTP · Bearer · `/model/status`）

<a id="sec-4-1"></a>
### 4.1 适用类型与示例

当前公开的 `external` 类型：

- `FaceDetect`：示例 [plugins/ai/face/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/face/ai.py)
- `ImageTextToVector`：示例 [plugins/ai/imgtext-to-vector/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py)
- `GeoDetect`：宿主按 external 类型探活，仓库暂无独立示例实现

外部插件是由你自己独立启动的 HTTP 服务，宿主不会替你拉起或守护它的进程。接入有两种方式：
- **直接反向注册**：不准备插件清单，启动后直接发请求向宿主“报到”（适合本地快速联调）。
- **先装包再注册**：先通过本地扫描或 Registry 安装一份 `external` 插件包，让宿主保存名称、图标等元数据，外部服务启动后再反向注册真实的访问地址和密钥（推荐用于正式分发）。

<a id="sec-4-2"></a>
### 4.2 External 插件清单示例

仓库内存在两份不同的图文向量插件清单，联调时不要混用：

| 来源 | 插件 ID | 用途 |
| --- | --- | --- |
| [plugins/ai/imgtext-to-vector/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/manifest.json) | `image-text-vector` | 仓库内 AI 参考服务，也是 [Python 默认参数](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py) 的默认 ID |
| [独立登记包 manifest](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/manifest.json) | `lumichera_plugin_imgtext_to_vector` | 最小 `external` 登记包；导入后应更新同一条记录 |

使用独立登记包联调时，启动参考服务必须显式设置 `LUMICHERA_PLUGIN_ID=lumichera_plugin_imgtext_to_vector`（或 `--plugin-id lumichera_plugin_imgtext_to_vector`），并保持 `type=ImageTextToVector`、`protocol_version="1"` 一致。否则宿主会按默认 ID 另外新建一条 `manual` 记录，原来的登记包记录还是没有可用地址。独立登记包的插件清单示例如下：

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
  "description": "把中文文本或图片转成向量，供主程序做语义检索与图文匹配。",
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

规则：

- `external` 包不得声明 `runtime.env_type`、`transport`、`config_schema`。
- `storage_protocol_version`、`storage_type` 只允许出现在 `Storage` 上。
- `runtime` 字段不需要；外部服务的启动、守护和进程管理由部署方负责。建议在登记包中附上基本部署说明，大型模型、数据库和服务数据由部署方管理。
- `icon` 是包内相对路径（发布包时由宿主加载到图标目录）。
- 扫描导入的 external 包初始 `source = "local"`；从 Registry 安装的为 `source = "store"`；直接反向注册没有包记录的为 `source = "manual"`。

<a id="sec-4-3"></a>
### 4.3 进程启动与参数约定

以仓库中两个 Python 参考服务为例，启动脚本为 `start.ps1` / `start.sh`。常用参数和环境变量：

| 参数 / 环境变量 | 说明 |
| --- | --- |
| `--host` / `LUMICHERA_AI_HOST` | 监听地址，默认 `127.0.0.1`；跨机部署设为 `0.0.0.0` 或网卡地址。`LUMICHERA_AI_HOST` 仅由启动脚本 `start.ps1` / `start.sh` 读取并转为 `--host`，直接运行 `ai.py` 时请传 `--host` |
| `--port` / `LUMICHERA_AI_PORT` | 监听端口，人脸默认 `8001`，向量默认 `8002`。`LUMICHERA_AI_PORT` 仅由启动脚本读取并转为 `--port`，直接运行 `ai.py` 时请传 `--port` |
| `--token` / `LUMICHERA_AI_TOKEN` | Bearer Token；必填，除显式启用无鉴权的本地调试模式外 |
| `--service-url` / `LUMICHERA_SERVICE_URL` | Lumichera Service 地址，如 `http://127.0.0.1:8962`；配置后会自动反向注册 |
| `--advertise-url` / `LUMICHERA_ADVERTISE_URL` | 上报给宿主服务的本插件可达地址；跨主机时必须为对方可达地址 |
| `--plugin-id` / `LUMICHERA_PLUGIN_ID` | 插件 ID；人脸默认 `face-detect-core`，向量参考服务默认 `image-text-vector`。对接独立登记包 `lumichera_plugin_imgtext_to_vector` 时须显式覆盖为 `lumichera_plugin_imgtext_to_vector` |
| `--plugin-name` / `LUMICHERA_PLUGIN_NAME` | 显示名称 |
| `--plugin-version` / `LUMICHERA_PLUGIN_VERSION` | 版本号，默认 `1.0.0` |
| `--icon` / `LUMICHERA_PLUGIN_ICON` | 图标文件路径；不传时使用内置 SVG |
| `--allow-insecure-no-auth` | 仅允许在未配置 `--service-url` 的本地调试场景显式关闭鉴权 |

启动方式不限：只要把鉴权 Token、宿主地址、本插件可达地址（以及可选的模型目录）传给服务即可。下面给出**跨平台通用（Linux / macOS / Windows 均适用）的直接命令行启动方式**（若系统把 Python 命令命名为 `python3`，替换 `python` 即可）：

**1. 启动人脸参考服务**：

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8001
```

**2. 启动图文向量参考服务**（不传 `--model-path` 时启动后保持 `idle`，需再手工 `POST /model/load`）：

- 使用参考服务默认插件 ID（`image-text-vector`）：

```sh
python plugins/ai/imgtext-to-vector/ai.py --host 127.0.0.1 --port 8002 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8002 --model-path "<Chinese-CLIP 本地模型目录>"
```

- 对接独立登记包 `lumichera_plugin_imgtext_to_vector` 时，额外加上 `--plugin-id` 覆盖默认 ID（确保反向注册更新同一条记录）：

```sh
python plugins/ai/imgtext-to-vector/ai.py --host 127.0.0.1 --port 8002 --token "<unique-bearer-secret>" --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8002 --model-path "<Chinese-CLIP 本地模型目录>" --plugin-id lumichera_plugin_imgtext_to_vector
```

> **使用启动脚本或环境变量**：仓库还提供了一键包装脚本（Linux / macOS 用 `plugins/ai/<name>/start.sh`，Windows 用 `plugins/ai/<name>/start.ps1`），也支持通过 Docker / systemd 注入上表同名环境变量（`LUMICHERA_AI_TOKEN`、`LUMICHERA_SERVICE_URL`、`LUMICHERA_ADVERTISE_URL`、`LUMICHERA_CLIP_MODEL`、`LUMICHERA_PLUGIN_ID` 等）后直接启动，无需在命令行重复传参。

跨主机部署注意：

- 若 `LUMICHERA_ADVERTISE_URL` 是非回环地址，而监听地址仍是回环地址，参考启动脚本会直接报错退出；此时需设置 `LUMICHERA_AI_HOST=0.0.0.0` 或实际网卡地址。
- 上报给宿主的 `url` 必须是宿主能直接访问到的地址；不要上报 `0.0.0.0` 或仅本机可访问的回环地址。

<a id="sec-4-4"></a>
### 4.4 `/model/status` 协议

宿主统一在 `GET {url}/model/status` 上探活（URL 末尾斜杠会被清理）。请求会携带：

- `Accept: application/json`
- `Authorization: Bearer <key>`（key 非空时）
- `Origin: <配置的 origin>`

响应必须是 JSON 对象，且 **4 个字段都必须是字符串**（允许附带额外诊断字段）：

```json
{
  "status": "ready",
  "error": "",
  "error_code": "",
  "model_version": "blaze_face_full_range+arcface-1.0"
}
```

`status` 取值：`idle` / `loading` / `ready` / `failed`。大小写按去空白小写处理。

行为约定：

- 注册前探活对 `FaceDetect` / `ImageTextToVector` / `GeoDetect` 统一使用 `PolicyAlive`：`idle` / `loading` / `ready` 都视为进程存活且鉴权通过，可完成注册。
- `ready` 才会被运行态标记为 `Online = true`，并供业务调度使用；`idle` / `loading` 可被观察但不在线。独立探活函数 `service/app/expand/geo.go` 的 `PingApiStatus` 只接受 `ready`，仅用于单独探活路径，不代表注册条件不同。
- `failed` 返回错误码与摘要；补充字段可用于界面展示（如 `device`）。
- 缺少 `status` / `error` / `error_code` / `model_version` 任一字段、字段类型非字符串、非法 JSON、非 2xx 都会进入相应失败状态（`invalid_response` / `http_error` / `unreachable` / `unauthorized`）。
- 状态接口必须做 Bearer 鉴权；鉴权失败返回 `401` / `403`，宿主标记 `unauthorized`。
- 状态响应正文会按 UTF-8 安全截断；`error` 摘要上限 512 字节，`error_code` / `model_version` 上限 64 字节。

<a id="sec-4-5"></a>
### 4.5 反向注册与注销

直接反向注册适合没有插件清单包的本地/临时联调；正式分发仍建议提供 `external` 插件清单包。

```mermaid
sequenceDiagram
    participant P as External Plugin
    participant S as Lumichera Service
    P->>P: 启动 HTTP 服务并监听地址
    P->>S: GET /config/rsa/publickey
    S-->>P: Data.publickey (PEM)
    P->>P: 生成 16B AES key，构造 JSON<br/>AES-128-CBC(IV=key, PKCS7) + RSA-OAEP(SHA-256)
    P->>S: POST /appstore/expand/register<br/>form: info=<keyB64>.<dataB64>
    S->>P: GET {url}/model/status（带 Bearer）
    P-->>S: idle / loading / ready
    S->>S: 写入 Catalog 与运行态
    loop HealthMonitor 周期探活
        S->>P: GET {url}/model/status
    end
    P->>S: POST /appstore/expand/register/delete<br/>form: info=<keyB64>.<dataB64>
```

**公钥**：

```http
GET /config/rsa/publickey
```

返回结构：

```json
{
  "Data": {
    "publickey": "-----BEGIN PUBLIC KEY----- ..."
  }
}
```

**加密载荷**：

- AES-128-CBC，随机 16 字节密钥，IV 等于该 AES 密钥，PKCS7 填充。
- 用宿主 RSA 公钥以 OAEP（MGF1-SHA256 / SHA-256）封装 AES 密钥。
- `info = base64(encryptedAesKey) + "." + base64(ciphertext)`。
- 请求体为 `application/x-www-form-urlencoded`，字段名为 `info`。
- Python 实现可直接复用 [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py)。

**注册 JSON 字段**（解密后的 `info` 明文）：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 插件 ID |
| `name` | 是 | 显示名 |
| `type` | 是 | `FaceDetect` / `ImageTextToVector` / `GeoDetect`；`Storage` 不允许 |
| `url` | 是 | 宿主可访问的基础 URL，不能为空或占位值 |
| `key` | 是 | Bearer 密钥，不能为空或占位值 |
| `time` | 是 | Unix 秒时间戳；与服务器时间偏差超过 300 秒返回时间戳过期 |
| `icon` | 是（新注册） | 合法图片 base64 或 `data:image/...;base64,...` |
| `version` | 是 | 版本号，如 `1.0.0` |
| `author` / `description` / `homepage` | 否 | 展示元数据 |
| `protocol_version` | 是（注册） | 必须为字符串 `"1"` |

注册/注销注意事项：

- `POST /appstore/expand/register` 的明文示例（最终必须加密进 `info`）：

```json
{
  "id": "face-detect-core",
  "name": "人脸识别",
  "type": "FaceDetect",
  "url": "http://127.0.0.1:8001",
  "key": "unique-bearer-secret",
  "time": "1797380000",
  "icon": "data:image/svg+xml;base64,...",
  "version": "1.0.0",
  "author": "Lumichera",
  "description": "外部人脸检测服务",
  "homepage": "",
  "protocol_version": "1"
}
```

- 已存在同 ID 记录时，再次注册会更新元信息、访问地址或运行态；如果是通过本地目录导入（`local`）或商店安装（`store`）的插件，宿主会校验注册请求里的 `type` 和 `protocol_version` 与原插件清单一致，冲突时拒绝（返回 `ErrIdentityMismatch` 或 `ErrProtocolVersionMismatch`）。
- **注销路由与方法**：当前宿主提供的注销接口为 `POST /appstore/expand/register/delete`（表单字段 `info`）。仓库内 [service_register.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/service_register.py) 的 `unregister()` 仍使用旧路由 `DELETE /appstore/expand/register`，直连当前宿主会注销失败，依赖注销完成的地址或令牌轮换也会中断；在该参考客户端完成适配（独立代码修复项）前，调用方需改发 `POST` 注销。
- **注销行为**：直接反向注册（`manual`）的记录注销后会整条删除（含图标和运行态）；通过本地目录或商店安装（`local` / `store`）的记录注销时会保留插件包目录、登记记录、版本、来源和启用状态，只清空实际访问地址并把运行态置为 `stopped`，下次用新地址重新注册同一 ID 即可恢复业务。
- 注销请求的载荷包含 `id`、`url`、`key`、`time` 等字段（会忽略 `protocol_version`）；`url` 和 `key` 必须与宿主当前登记的记录一致，否则返回 `401`。
- `Storage` 类型不能通过 `/appstore/expand/register` 手工注册；托管 gRPC 插件也不走 HTTP 注册/注销接口。
- 没放插件包、直接反向注册进来的插件，宿主会记为 `mode = external`、`source = manual`；它的 `key` 会持久化保存到 `<app_dir>/app.toml`，生产环境请使用高强度随机密钥并收紧配置文件权限。

<a id="sec-4-6"></a>
### 4.6 业务接口契约

#### FaceDetect

宿主调用入口见 [core/ai/facedetect/detect.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/facedetect/detect.go)。

| 项目 | 约定 |
| --- | --- |
| `POST {url}/detect_faces` | 请求体为原始图片字节；`Content-Type: application/octet-stream`；`Authorization: Bearer <key>` |
| 成功响应 | `200`，响应头 `X-Face-Stream-Format: FD01` |
| 流格式 | `[u32be header_len][header_json]`，随后重复 `[u32be meta_len][meta_json][u32be image_len][image_bytes]` 直到 EOF |
| `header` | `{"status":"success","image_size":{"width":W,"height":H}}`，宽高必须 >0 |
| 每个 face | `bounding_box` 合法；`confidence_score` ∈ [0,1]；`keypoints` 恰好 6 个；`embedding` 恰好 512 维；`face_image_format: "jpeg"`；带 JPEG 人脸图字节 |
| 超时 | 宿主请求超时 5 分钟 |

模型加载辅助接口（参考实现提供，宿主调试和运维可直接调用）：

- `POST /model/load`，JSON 字段 `min_detection_confidence`、`min_suppression_threshold`（均 0..1）。
- `GET /model/status` 的取值变化：加载失败保持进程监听并返回 `failed`，修复模型后重新 `POST /model/load` 恢复 `ready`。
- `POST /shutdown` 请求优雅关闭。

#### ImageTextToVector

宿主调用入口见 [textvector/vector.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/textvector/vector.go) 和 [imagevector/vector.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/ai/imagevector/vector.go)。

| 接口 | 请求 | 响应 |
| --- | --- | --- |
| `POST {url}/text_to_vector` | JSON `{"text":"..."}` | JSON `{"vector":[float,...]}` |
| `POST {url}/image_to_vector` | 原始图片字节，`Content-Type: application/octet-stream` | JSON `{"vector":[float,...]}` |
| `POST /model/load` | JSON 字段 `model_name`（必填）、`sha256`、`model_version` | 加载结果状态 |
| `POST /shutdown` | — | 请求优雅关闭 |

向量校验：

- `vector` 非空、长度恰好 512。
- 每个值为有限浮点数；L2 范数必须在 1 的 `±0.001` 范围内。
- 文本请求超时 60 秒；图片请求超时 60 秒。
- 模型未加载时业务接口返回 `503`；修复模型后可调用 `/model/load` 恢复，无需重启进程。

#### GeoDetect

当前仓库中 `GeoDetect` 作为公开 `external` 类型保留：注册与其他 external 类型一样使用统一 `/model/status` 契约并允许 `idle/loading/ready` 完成注册；单独的 `service/app/expand/geo.go` `PingApiStatus` 只接受 `ready`，用于业务就绪探活。参考插件提供 `POST /reverse` 与 `POST /reverse/batch`（JSON 坐标输入、`Place` 对象返回），请求需携带 Bearer 令牌且 `Origin` 请求头与登记时一致；具体字段定义以对应参考插件仓库的 `docs/api.md` 为准。

<a id="sec-4-7"></a>
### 4.7 外部插件调试步骤

1. **本地无宿主启动**（仅调试 HTTP 接口时，按需要二选一；以下命令行参数在 Linux / macOS / Windows 通用，如系统命令为 `python3` 请自行替换）：

   启动前先确认当前终端没有残留 `LUMICHERA_SERVICE_URL` 环境变量（否则服务会读取该变量并尝试向宿主注册，无鉴权模式还会直接启动失败；Linux / macOS 可执行 `unset LUMICHERA_SERVICE_URL`，Windows PowerShell 可执行 `Remove-Item Env:LUMICHERA_SERVICE_URL -ErrorAction SilentlyContinue`）。

- **带鉴权**（推荐，与步骤 3 的探活示例配套）：

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token dev-token
```

- **无鉴权**（仅限未配置 `--service-url` 且未设置 `LUMICHERA_SERVICE_URL` 的本地调试）：除清除 `LUMICHERA_SERVICE_URL` 外，还需确保当前终端没有残留 `LUMICHERA_AI_TOKEN` 环境变量（Linux / macOS 可执行 `unset LUMICHERA_AI_TOKEN`，Windows PowerShell 可执行 `Remove-Item Env:LUMICHERA_AI_TOKEN -ErrorAction SilentlyContinue`），再启动：

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --allow-insecure-no-auth
```

注意：只要 `--token` 或环境变量 `LUMICHERA_AI_TOKEN` 非空，`require_auth_token` 就会启用 Bearer 鉴权并忽略 `--allow-insecure-no-auth`；配置了 `--service-url` 或环境变量 `LUMICHERA_SERVICE_URL` 时不允许跳过 Token。

2. **连接宿主联调**：若已执行步骤 1，请先停止步骤 1 中监听 `127.0.0.1:8001` 的进程（例如在对应终端按 `Ctrl+C`），避免端口冲突，再把鉴权 Token、宿主地址和本插件可达地址一起传给服务（或改用同名环境变量配合 `start.sh` / `start.ps1`），服务启动后会自动向宿主发起反向注册：

```sh
python plugins/ai/face/ai.py --host 127.0.0.1 --port 8001 --token dev-token --service-url http://127.0.0.1:8962 --advertise-url http://127.0.0.1:8001
```

3. **手工检查状态**：用任意 HTTP 工具（如 `curl` / Postman）带上 `Authorization: Bearer <token>` 请求 `GET /model/status`，确认状态接口通畅（Windows PowerShell 5.1 中需用 `curl.exe` 避免命中 `Invoke-WebRequest` 别名）：

```sh
curl -H "Authorization: Bearer dev-token" http://127.0.0.1:8001/model/status
```

返回必须包含四个字符串字段，且模型就绪时 `status` 为 `ready`。

4. 核对宿主列表中的登记记录：调用 `GET /appstore/expand/list`，确认目标记录的 `Id`、`Source`、`Url`、`Activated`；若使用独立登记包 `lumichera_plugin_imgtext_to_vector`，确认 `Id` 一致且没有额外生成 `image-text-vector` 的 `manual` 记录。
5. 启停状态：首次手工注册默认 `activated=false`，不会参与业务调度。使用具备操作权限的账号调用 `PATCH /appstore/expand/active`，表单提交 `id=<插件 ID>&active=true`；同 ID 重注册会保留原启用状态。
6. 核对运行态：调用 `GET /appstore/expand/status?id=<插件 ID>`，确认该 ID 对应快照的 `Status` 为 `ready`、`Online` 为 `true`；外部端点从列表项的 `Url` 读取。
7. 业务验证：从宿主侧对应业务接口实际发起一次请求（人脸检测或向量提取），确认实际调用目标插件且响应正常；仅访问插件自身 `/model/status` 不能证明宿主已启用并可调度该插件。
8. **运行参考测试**（跨平台通用）：

```sh
python plugins/ai/test_ai_plugins.py
```

---

<a id="sec-5"></a>
## 5. 插件管理与运行态调试

<a id="sec-5-1"></a>
### 5.1 管理接口总览

以下接口位于 `/appstore/expand` 域；读取类接口一般要求登录态，写操作与 `GET /appstore/expand/logs/:id` 需要管理员/操作员权限（`logs/:id` 普通登录态返回 `403`）：

| 方法 | 路径 | 作用 | 参数 |
| --- | --- | --- | --- |
| `POST` | `/appstore/expand/register` | 外部插件反向注册 | 表单 `info`（混合加密） |
| `POST` | `/appstore/expand/register/delete` | 外部插件注销 | 表单 `info`（混合加密） |
| `GET` | `/appstore/expand/list` | 列出已登记插件 | Query `type`、`activated` 可选 |
| `GET` | `/appstore/expand/status` | 返回运行态快照 | Query `id` 可重复；省略返回全部 |
| `POST` | `/appstore/expand/ping` | 手动探活并更新运行态 | Form `id`（可重复） |
| `PATCH` | `/appstore/expand/active` | 启停开关 | Form `active` + `id`（可重复） |
| `POST` | `/appstore/expand/start` | 启动 `managed` 插件 | Form `id`（可重复） |
| `POST` | `/appstore/expand/stop` | 停止 `managed` 插件 | Form `id`（可重复） |
| `POST` | `/appstore/expand/restart` | 重启 `managed` 插件并重置熔断 | Form `id`（可重复） |
| `GET` | `/appstore/expand/logs/:id` | 返回托管插件最近 200 行日志（需管理员/操作员权限，普通登录态返回 `403`） | Path `id` |
| `POST` | `/appstore/expand/uninstall` | 卸载插件并清理包目录 | Form `id` |
| `POST` | `/appstore/registry/refresh` | 刷新 Registry 目录 | — |
| `GET` | `/appstore/registry/status` | Registry 同步状态 | — |
| `GET` | `/appstore/expands` | 浏览 Registry 列表 | Query `name` / 分页 |
| `GET` | `/appstore/expands/:id` | Registry 详情 | Path `id`，Query `version` |
| `POST` | `/appstore/expands/:id/install` | 从 Registry 安装 | JSON `version`、`artifactSha256`、可选 `allowDowngrade` |

说明：

- `external` 插件不由宿主管进程，对它调用 `start/stop/restart` 会返回 `ErrNotManaged`（`must be started externally`）。
- `Storage` 插件如果还绑定着存储实例，无法直接停止、停用或卸载，宿主会返回冲突拒绝。
- 本地开发调试只需放好插件包后重启宿主触发扫描，不需要走 Registry 安装接口。

<a id="sec-5-2"></a>
### 5.2 运行态状态与字段

`GET /appstore/expand/status` 返回以插件 ID 为键的运行态快照字典；`GET /appstore/expand/list` 返回插件列表数组（每项包含 `Id`、`Source`、`Url`、`Activated` 以及嵌套的 `Runtime` 快照）。运行态字段含义如下：

| 字段 | 说明 |
| --- | --- |
| `Id` / `Mode` / `Status` | 插件 ID、运行模式、标准化状态 |
| `Online` | 是否在线可用；外部插件只有 `ready` 时为 `true` |
| `Pid` | 托管子进程 PID；为 0 时省略 |
| `RestartCount` | 崩溃重启次数 |
| `LastError` / `ErrorCode` | 最近错误摘要与错误码；为空时省略 |
| `CircuitOpen` | 是否熔断；为 false 时省略 |
| `ModelVersion` | 外部 `/model/status` 上报的 `model_version`；为空时省略 |
| `LastCheckedAt` / `LastSeenAt` / `StartedAt` | 探活与启动时间戳；`StartedAt` 为 0 时省略 |
| `Transport` / `SessionId` | 托管 gRPC 的传输标记和会话 ID（不含凭据）；非托管时省略 |
| `Url` | 托管插件运行时的临时地址（外部插件此处通常为空并省略）；**查看外部插件地址请读取 `/appstore/expand/list` 列表项里的 `Url`** |

示例：

```json
{
  "Data": [
    {
      "Id": "face-detect-core",
      "Name": "人脸识别",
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

> 外部插件的 `RuntimeSnapshot` 不携带 `Key`（`json:"-"`），`Url` 也可能被省略；业务入口和端点管理请使用列表项的 `Url` 与 `PATCH /appstore/expand/active` 后的运行态状态。

状态枚举：

- `stopped`：未运行或尚未启动
- `starting`：托管进程启动中（在 `ready_timeout_sec` 内）
- `idle` / `loading`：外部模型尚未就绪，在线为 false
- `ready`：健康探活通过，在线为 true
- `failed`：预检、启动、握手或外部 `/model/status` 失败
- `unauthorized`：外部 Bearer 鉴权失败
- `unreachable`：连接失败或网关错误
- `registry_blocked`：Registry 身份/撤销/策略阻断

常见 `ErrorCode`：

- `invalid_manifest` / `incompatible_host` / `preflight_failed`
- `start_failed` / `handshake_failed`
- `process_exited` / `circuit_open`
- `unreachable` / `unauthorized` / `http_error` / `invalid_response`
- `registry_blocked`

托管进程退避与熔断：非主动退出后按约 1 秒起、上限 30 秒指数退避重启；5 分钟内崩溃 5 次触发熔断（`circuit_open`），需要管理员排查后调用 `restart`。

<a id="sec-5-3"></a>
### 5.3 日志与数据目录

- 托管插件日志：写 `stdout` / `stderr`，宿主在内存保留最近 200 行；通过 `GET /appstore/expand/logs/:id` 获取。
- 托管插件持久数据：`LUMICHERA_PLUGIN_DATA_DIR` = `<app_dir>/data/<plugin_id>`；宿主以 `0o700` 创建，升级、回滚、撤销、卸载均保留。
- 外部插件日志由部署方自行收集；宿主只通过 `/model/status` 读取运行态。
- 不要在工作日志中输出 Token、密钥、私钥、证书材料或带签名 URL。

---

<a id="sec-6"></a>
## 6. Registry 发布与安装

> **适用阶段说明**：本节描述插件作者将插件打包、检查、发布到官方目录（`lumichera_plugin_registry`）并完成安装验收的完整流程。官方目录维护者的日常审批、目录与撤销文件格式、TUF 签名发布、续签及异常恢复见[日常运维手册](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/docs/operations.md)。宿主支持 `Storage` 不代表官方目录已具备正式发布条件；控制仓库固定提交的升级状态与阻塞项以运维手册的核验记录为准。

<a id="sec-6-1"></a>
### 6.1 打包与版本

当前有两类包可发布到 Registry：

1. **Managed Storage 托管程序包**：ZIP 根目录放置 `manifest.json`、`runtime.command` 指向的可执行文件以及 `config_schema` 指向的 `config.schema.json`（若声明，须同时列入 `runtime.required_files` 并与二进制编译期内嵌字节一致），满足 `grpc/1/mtls` 清单规则。面向 Unix 的托管程序须保留可执行位。
2. **External 外部登记包**：ZIP 根目录放置 `manifest.json`（以及可选 PNG 图标和部署说明），用于登记插件身份与版本元信息；宿主不会用该 ZIP 部署或启动外部服务，部署方须另行部署并反向注册。

ZIP 层级与体积约束：

- **官方上架示例统一将 `manifest.json` 放在 ZIP 根目录**（宿主安装与本地 `inspect` / `verify-release` 允许单层顶层目录，但官方目录自动发现程序不接受额外外层目录，避免发现失败）。
- ZIP 压缩后与解压后总大小均不得超过 **512 MiB**，条目总数不得超过 **10,000**；禁止符号链接、绝对路径、盘符路径、重名条目和 `..` 路径穿越。
- `manifest.json` 使用 UTF-8 编码且不超过 **256 KiB**；必须显式声明 `"schema_version": 1`、`"kind": "expand"` 与 `"protocol_version": "1"`。
- **图标**：官方目录仅接受 PNG 图标（≤ 1 MiB、宽高 1..1024 像素、IHDR 合法）；同一 Release 中所有含图标的 ZIP 其 SHA-256 必须一致。不合格或缺失时目录显示占位图；候选包验包会拒绝不合规图标。
- **模型与配置文件**：`bundled` 模型须打入 ZIP 并填写真实 SHA-256（建议填写非零文件大小）；`external` 模型由部署方另行获取与校验；`managed` 插件不得设置 `source: "download"` 且 `required: true`（省略 `required` 默认 `true`）。`Storage` 声明 `config_schema` 时须为包内相对路径、UTF-8 无 BOM、LF 换行、≤ 32 KiB，详情见[附录 A §2.3](#sec-app-a-2-3)。

版本、标签与预发布一致性：

- 包内 `manifest.version` 必填，使用不带 `v` 前缀和 `+build` 构建信息的 SemVer（如 `1.0.0`、`1.3.0-beta.1`）。
- Git 标签必须以小写 `v` 开头（如 `v1.0.0`、`v1.3.0-beta.1`），去掉 `v` 后须与 `manifest.version` 完全一致。
- GitHub Release 的 `Pre-release` 标记必须与版本号是否包含预发布后缀（如 `-beta.1`）一致；草稿 Release 不会进入自动发现。
- 同一 GitHub Release 中的所有 ZIP，其 `id`、`type`、`version`、`mode`、`schema_version`、`protocol_version`、`name` 必须一致；附件名建议采用 `<id>-<version>-<os>-<arch>.zip`，不得使用 GitHub 自动生成的源码压缩包。

```text
acme_storage-1.0.0-windows-amd64.zip
├── manifest.json
├── config.schema.json
└── storage-plugin-acme.exe
```

<a id="sec-6-2"></a>
### 6.2 发布附件清单（`release-assets.json` V1）

每个 GitHub Release 须随 ZIP 一并上传 UTF-8 编码的 `release-assets.json`（第 1 版对象格式）。它仅供官方目录审核使用，不是客户端最终读取的 `catalog.json`。

**Storage（`managed`）示例**（与 §3.2、§3.3 的 `id: "acme_storage"` 保持一致；实际发布须满足 §6.3 的 Storage 发布前提）：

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

**External 示例**（与官方目录已批准的 `lumichera_plugin_imgtext_to_vector` `1.0.0` 登记附件名保持一致）：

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

填写规则：

- `schema_version` 固定为整数 `1`；`artifacts` 至少一条记录。
- `file` 为唯一纯文件名（以 `.zip` 结尾，不含路径分隔符、冒号、`\0` 或 `..`），须与 Release 附件名完全一致。
- **平台范围**：`os` 与 `arch` 须为 1–32 位小写 token（`[a-z0-9_-]`）。官方上架附件填写具体的 `os/arch`；仅 `external` 经兼容性验证后可使用 `any/any`（`os=any` 与 `arch=any` 必须成对）。不要将 `windows/any` 等组合作为官方可发布示例。宿主运行时仍按 `os/arch` → `os/any` → `any/any` 优先级选包，但官方目录自动发现与发布校验以具体平台或 `external` 的 `any/any` 为准。
- **兼容版本范围**：`min_service_version` 与 `max_service_version` 为闭区间，填写时**必须是字符串，不能使用 `null`**，且非空值不得带 `v` 前缀或 `+build`。无界时在 `release-assets.json` 中省略该字段或填空字符串 `""`；最终生成的 `catalog.json` 会显式包含两个字段，无界值使用 `null`。
- **区间不重叠**：同一版本、同一 `(os, arch)` 的宿主兼容闭区间不得重叠（一个范围的上限等于另一个范围的下限也算重叠）。附件声明的平台与宿主版本范围不得超出包内 `manifest.json` 的 `compatibility`。
- **Storage 额外约束**：`min_service_version` 必填、不低于 `1.5.0`，且与包内 `compatibility.min_service_version` 按 SemVer 语义一致。

最终 `catalog.json` 的版本记录与字段要求见[附录 A §12.3](#sec-app-a-12-3) 与[日常运维手册](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/docs/operations.md)。

<a id="sec-6-3"></a>
### 6.3 本地检查与 Release

静态检查命令需从**对应的仓库根目录**运行（以下示例假定 ZIP 和 `release-assets.json` 位于当前目录的 `dist` 下）：

1. **在 `lumichera_plugins_control` 仓库根目录**运行单包与整版校验。以下示例使用当前控制工具已支持的 **External** 包（与 §6.2 示例附件名一致；预发布版本将 `--no-prerelease` 改为 `--prerelease`）：

```powershell
python -m app.cli inspect .\dist\candidate-lumichera_plugin_imgtext_to_vector-1.0.0-any-any.zip --os any
python -m app.cli verify-release --plugin-id lumichera_plugin_imgtext_to_vector --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
```

   `inspect` 检查单个 ZIP 结构和 `manifest.json`；`verify-release` 额外检查 Git 标签、版本、预发布标记、`release-assets.json` 及同一 Release 多包一致性。两条命令均要求包内显式写入 `"protocol_version": "1"`。

> **Storage 发布前提（当前阻塞）**：宿主支持运行 `Storage` 托管插件不代表官方目录已具备发布条件。2026-12-20 实测本地 `lumichera_plugins_control` 提交 `29c323b` 时，对 `Storage` ZIP 运行 `inspect` 退出码为 `1`，工具明确拒绝 `Storage` 类型（当前仅接受 `FaceDetect`、`ImageTextToVector`、`GeoDetect`）。解除条件：控制工具与对应发布工作流升级到支持 `Storage` 及新版字段的提交并完成回归验收。在此之前不要将 Storage 验包命令标为已通过；待解除后，使用 §3.2–3.3 与 §6.1–6.2 一致的 ID 和文件名（`--plugin-id acme_storage`、`acme_storage-1.0.0-windows-amd64.zip`）执行验收。

2. **在 `lumichera_plugin_registry` 仓库根目录**运行登记与修订本地检查：见 [Registry README 的本地校验](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/README.md#本地校验)（`scripts/check_registration.py`、`scripts/check_revision.py` 及单测，需先更新 `origin/main` 基线）。

3. **静态检查与运行验收的区别**：上述 CLI 只检查文件结构、清单与发布元数据，**不会启动插件**。`runtime.check_args` 的实际运行、mTLS 握手、gRPC `Health.Check`、配置 Schema 摘要比对以及 `external` 的 `/model/status` 与业务接口，仍须在目标宿主环境中完成真实运行验收。

4. **上传 Release**：将所有目标平台 ZIP 和 `release-assets.json` 上传到同一 GitHub Release（确保不是 Draft）。**已批准版本的 ZIP 文件和内容不得原地更改**；如需修复，必须递增版本号并发布新版本。

<a id="sec-6-4"></a>
### 6.4 首次登记与审批

1. **首次登记**：每个插件对应一个 GitHub 代码仓库。首次接入时在 `lumichera_plugin_registry` 提交 PR，新增 `registry/plugins/<plugin-id>.yaml` 将插件 ID 与代码仓库绑定（初始可填 `versions: []` 并递增 `catalog_revision`）。
2. **自动发现**：合并登记 PR 后，插件发布新 GitHub Release 无需手动登记；Registry 的 `discover` 工作流会定时（或手动）发现新版本、下载附件初验并创建/更新候选 PR，记录 `commit_sha`、`release_id`、`asset_id`、文件大小与 `sha256`。
3. **审核与附件身份核验**：只有校验日志明确显示真实 Release 的 `asset_id` 和 `download_url` 核验通过时，维护者才可批准合并；若因查询失败或 `gh` 不可用导致降级为警告、跳过身份核验，**不得批准**。
4. **批准后可见性与撤销**：候选 PR 合并并经维护者在受保护环境完成签名发布（`sign-publish`）后，新版本才会出现在签名 `catalog.json` 与公开面板中，未批准版本不会对宿主可见。若某版本存在问题，维护者会通过 `revocations.json` 发布撤销规则阻止宿主安装或启用；撤销的登记、解除与签名恢复流程见[日常运维手册](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/docs/operations.md)。

<a id="sec-6-5"></a>
### 6.5 安装与运行验收

管理员可在管理端商店界面操作，也可按以下接口顺序调用：

```text
POST /appstore/registry/refresh -> 轮询 GET /appstore/registry/status
GET  /appstore/expands/{id}?version=...  -> 获取版本与 artifactSha256
POST /appstore/expands/{id}/install     -> JSON {version, artifactSha256}
PATCH /appstore/expand/active            -> 启用（首次安装默认未启用）
GET  /appstore/expand/status?id=...      -> 确认 ready
```

安装并启用后按模式完成运行验收：

- **External 插件**：确认宿主已记录登记包信息后，另行部署并启动外部服务，通过 `POST /appstore/expand/register` 反向注册（`id` 与登记包一致）；核对 `GET /appstore/expand/list` 中的 `Source="store"`、`Url` 与 `Activated=true`，确认 `/model/status` 返回 `ready` 且宿主可调用业务接口；分别验收 `manual` 与 `local`/`store` 的注销结果（见 §4.5）。
- **Managed Storage 插件**：验证宿主已成功拉起进程、完成 stdin 启动帧握手、`mTLS` 双向认证（有效证书通过、无效/缺失证书被拒）及 gRPC `Health.Check` 返回 `SERVING`；检查 `GET /appstore/expand/status` 为 `ready`，并按 §3.5 绑定存储实例测试读写。

Registry 准入、TUF 签名、升级回滚和错误码的完整细节见[附录 A](#sec-appendix-a) 第 12 章及 [service/app/expand](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand) 源码。

---

<a id="sec-7"></a>
## 7. 常见故障排查

| 现象 | 优先检查 | 处理 |
| --- | --- | --- |
| 本地放了包但列表里没有 | `<app_dir>` 是否正确；文件夹名是否等于 `manifest.json` 里的 `id`；是否重启宿主；目录是否为软链接/重解析点；启动日志是否出现 `skip incompatible local manifest ...: service version <当前版本> is lower than required min <最低版本>` | 修正目录并重启宿主；若实际宿主版本低于插件 `compatibility.min_service_version`，升级宿主，或按 §3.5 恢复 CGO 并临时用 `-ldflags` 注入足够高的 `lumichera_service/version.Version` 后重新构建运行宿主 |
| 插件清单校验失败 | `schema_version=1`、`kind=expand`、`protocol_version="1"`、`type` 是否为公开插件类型 | 对照示例修正 `manifest.json`；Storage 检查 `storage_type` / `storage_protocol_version` |
| 托管插件启动状态 `incompatible_host` / 日志 `service version ... is lower than required min ...` | 宿主版本低于插件 `compatibility.min_service_version`（Managed gRPC 要求 `>= 1.5.0`）；当前源码默认 `version.Version = "1.5.0"` | 当前源码直接构建即可；若实际运行宿主版本低于插件要求，升级宿主，或按 §3.5 用 `-ldflags` 注入足够高的版本后重启 |
| 安装/启动返回 `ErrTransportRequired` / `ErrLegacyManagedArg` / `ErrManagedMinVersionRequired` | `transport` 是否为 `grpc/1/mtls`；`args` 是否含 `--bootstrap-stdin` 与 `${PORT}`；是否残留 `health.path`、`--token`、`--service-url`；`min_service_version >= 1.5.0` | 按第 3.2 节修正插件清单 |
| 托管插件预检成功但启动失败或 30 秒后退出 | 是否用 `RunManagedPlugin`；是否缺少 `--bootstrap-stdin`；是否监听 `127.0.0.1:<port>`；是否在 30 秒内读取首帧 | 查看 `/appstore/expand/logs/:id` 与退出码；用进程启动帧测试复现 |
| 状态 `handshake_failed` | `PluginControl.Describe` 身份/版本/type/transport 是否匹配；`grpc.health.v1.Health` 是否 SERVING；必需服务是否已注册；`StorageInstance.GetCapabilities` 的 `drivers` 与 `config_schema_version`/`config_schema_sha256` 是否匹配 | 修正插件 `NewGRPCPluginServer` 配置与插件清单，确保编译期内嵌 Schema 字节与包内文件完全一致（注意 LF 换行），不要自制 HTTP 健康路径 |
| 状态 `config_schema_invalid` / `config_schema_mismatch` 或接口报 `503 SchemaUnavailable` / `SchemaDigestMismatch` | 包内 `config.schema.json` 缺失、为符号链接、体积超 32 KiB、JSON 非法，或磁盘文件在安装后被修改/转为 CRLF 导致与 Catalog 摘要不一致 | 恢复与二进制一致的 UTF-8 LF 原版 `config.schema.json`，或重新打包并重启/升级；禁止仅修改磁盘文件而不重编二进制 |
| 状态 `preflight_failed` | `runtime.env_type` / `runtime.command` 解析；`required_files` 是否存在；`check_args` 是否 5 秒内以 0 退出 | 修改插件清单或包文件；先单独执行 `--check` 验证 |
| `process_exited` 后不断重试 | 运行期 panic、日志、配置/远端连接；5 分钟内失败次数 | 修复后调用 `POST /appstore/expand/restart` 重置熔断 |
| 外部注册返回 `401` | `time` 是否在 300 秒内；`key` 是否与已登记一致；注销时 `url`/`key` 是否匹配 | 重新获取时间戳并按宿主 `app.toml` 当前配置核对 |
| 外部注册返回 `400` / `ErrProtocolVersionRequired` | JSON 载荷是否加密正确；`protocol_version` 是否为字符串 `"1"`；`icon` 是否合法 base64；是否误注册 `Storage` | 使用 `service_register.py` 或按第 4.5 节校验字段 |
| 外部注册返回 `503` / 状态 `unreachable` | 广告地址 `LUMICHERA_ADVERTISE_URL` 是否宿主可达；服务是否只监听回环；防火墙；`--service-url` 是否指向正确服务 | 修正监听地址与广告地址；跨主机设置 `LUMICHERA_AI_HOST` 为可达网卡地址 |
| 外部状态一直 `idle`/`loading` 不在线 | `/model/status` 是否返回 `ready`；模型是否加载失败；`error_code` / `error` 内容 | 修复模型文件/路径后调用 `/model/load` 或重启外部服务 |
| 外部状态 `invalid_response` | `/model/status` 是否返回 JSON；四个必填字段是否都是字符串；是否缺少 `model_version` | 按第 4.4 节返回完整四字段 |
| 外部状态 `unauthorized` | `/model/status` 是否校验 Bearer；注册 key 与外部插件启动时的 token 是否一致 | 统一 `LUMICHERA_AI_TOKEN` / `--token` |
| 请求存储实例失败/对象路径多一层 | `Root` 与 key 前缀拼接次数；插件是否剥离前导 `./` 后映射对象键 | 按附录 A（存储插件开发与接入规范）key 映射规则修正 |
| 错误 `ErrPluginUnavailable` | 插件是否返回裸 gRPC 状态码；单条消息是否超过 4 MiB；服务/RPC 是否与 `Describe` 一致 | 返回带 `PluginError` 详情的业务错误；拆分分片消息 |
| `GET /appstore/expand/logs/:id` 为空 | 日志是否写 `stdout`/`stderr`；进程是否已存在；日志是否被宿主按 200 行截断 | 检查进程状态与日志输出通道 |
| 启用/停用/重启返回 busy 或冲突 | 同 ID 是否有安装/卸载/生命周期操作进行中；Storage 是否仍绑定实例 | 等待操作结束；先解除绑定或路由再停用/卸载 |
| 状态 `registry_blocked` | Registry 策略/撤销/身份校验或安装恢复日志 | 按错误信息处理 Registry 策略或恢复安装事务后再试 |

---

<a id="sec-8"></a>
## 8. 开发验收清单

<a id="sec-8-sub1"></a>
### 通用

- [ ] 插件 ID、类型、模式、版本与插件清单（`manifest.json`）及协议入口一致
- [ ] `protocol_version` 显式声明为字符串 `"1"`
- [ ] 插件清单中无绝对路径或 `..` 路径越界；包目录为普通目录且目录名等于 ID
- [ ] `health` 周期/超时/就绪超时在允许范围内
- [ ] 本地包通过宿主启动扫描导入，且经过启用后状态正确

<a id="sec-8-sub2"></a>
### Managed Storage

- [ ] `--check` 退出码 0 且输出 `transport=grpc/1/mtls`（声明 `ConfigSchemaRaw` 时含 `config_schema_version=1`）
- [ ] 插件清单包含 `transport: grpc/1/mtls`、`--bootstrap-stdin`、`${PORT}`，无 `health.path`、`--token`、`${TOKEN}`、`--service-url`
- [ ] 声明 `config_schema` 时，`config.schema.json` 使用 UTF-8 LF 编码、体积 ≤ 32 KiB、已列入 `runtime.required_files`，与二进制编译期内嵌字节 SHA-256 一致，且正确声明 `secret` / `managed` 与 `location_role`
- [ ] `runtime.env_type`、`command`、`required_files` 可被预检解析
- [ ] 首帧 30 秒内读取，后续启动帧轮换可处理；进程退出/管道异常触发停机
- [ ] gRPC 必需服务与 `Describe` 身份/版本/drivers 全部匹配
- [ ] mTLS、会话令牌、4 MiB 消息上限、流式分片与错误详情符合规范
- [ ] 同一插件绑定两个实例互不影响；对象读写、区间读、删除、续传/OAuth（如支持）通过 E2E
- [ ] 日志不泄露密钥/证书；业务数据只写 `LUMICHERA_PLUGIN_DATA_DIR`

<a id="sec-8-sub3"></a>
### External 插件

- [ ] `/model/status` 四字段均为字符串，状态取值合法，失败时返回明确 `error_code`
- [ ] Bearer Token 强制校验，注册 key 与服务 token 一致
- [ ] 反向注册加密格式、时间戳、图标符合约定；使用 `POST /appstore/expand/register/delete` 注销；参考客户端旧 `DELETE` 限制已标明；**按来源分别验收注销结果**：`manual` 记录整条删除，`local`/`store` 记录保留安装记录、版本、来源及启用状态，清空访问地址且运行态变为 `stopped`
- [ ] 首次手工注册默认未启用；在宿主 `GET /appstore/expand/list` 核对 `Id`、`Source`、`Url`、`Activated`，若未启用则 `PATCH /appstore/expand/active`，再核对 `GET /appstore/expand/status` 为 `ready` 且 `Online=true`
- [ ] 独立登记包与参考服务使用正确的插件 ID；登记包 `lumichera_plugin_imgtext_to_vector` 未额外生成 `manual` 记录
- [ ] 业务接口响应结构、维度/流格式和超时满足宿主校验；已从宿主侧发起实际业务请求验证调度成功
- [ ] 跨主机部署时监听地址、广告地址、Service 地址三者可达
- [ ] 状态接口可在模型加载失败时暴露失败信息，并在修复后恢复到 `ready`

<a id="sec-8-sub4"></a>
### 安全

- [ ] 不把私钥、mTLS 证书、会话令牌、Bearer Token 写入日志、代码仓库或截图
- [ ] 托管插件不自行读取外部 `.env` 或命令行获取凭据；仅使用 stdin 启动帧机制
- [ ] 管理接口按管理员/操作员权限配置，不将管理端点暴露给不可信网络
- [ ] 生产环境限制 `<app_dir>/app.toml` 与 Registry 配置访问权限

<a id="sec-8-sub5"></a>
### 发布验收

- [ ] 记录本次验收的目标宿主版本号、操作系统和架构平台，以及所验收的插件版本与附件 SHA-256
- [ ] `manifest.json` 位于 ZIP 根目录，静态检查（`lumichera_plugins_control` 下的 `inspect` / `verify-release` 与 `lumichera_plugin_registry` 本地检查）全部通过；**当前阻塞项**：在支持 `Storage` 的控制工具及对应工作流完成回归前，`Storage` 官方目录发布处于阻塞状态（宿主能运行 `Storage` 不代表官方目录已可发布）
- [ ] `Storage` 插件完成 mTLS 正反向验收：有效客户端证书可连接并通过 gRPC `Health.Check`；缺少证书或使用无效/不受信证书时连接与健康检查必须被拒绝
- [ ] `External` 插件按来源分别验收注销：`manual` 注销后整条记录被删除，`local`/`store` 注销后保留安装记录、版本、来源和启用状态，清空访问地址且运行态变为 `stopped`
- [ ] 在目标宿主版本和平台上验证插件升级与回退后，原有业务数据（`LUMICHERA_PLUGIN_DATA_DIR` 或远端存储数据）仍可正常读取
- [ ] 确认官方目录中已撤销的版本在目标宿主上被阻止安装（或启用），且宿主重启后仍保留撤销阻止状态
- [ ] 确认 GitHub 附件身份核对（真实 Release 的 `asset_id` 与 `download_url`）在审核日志中明确通过，无降级或跳过告警

---

<a id="sec-9"></a>
## 9. 参考资料

- [存储插件开发与接入规范](#sec-appendix-a)
- [存储插件开发指南（操作手册）](#sec-appendix-b)
- [存储驱动插件化实施记录](#sec-appendix-c)
- [存储插件配置 Schema 开发方案](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-plugin-config-schema-plan.md)
- [存储插件配置 Schema 实施流程与验证记录](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-plugin-config-schema-implementation.md)
- [存储 OAuth 授权前端接入说明](https://github.com/Lumichera/lumichera_service/blob/main/docs/storage-oauth-frontend-guide.md)
- [存储配置 Schema 核心包与内置源](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema)
- [托管传输与启动帧](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport)
- [托管 Storage gRPC 客户端/服务端](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage)
- [插件登记表（Catalog）与插件清单校验](https://github.com/Lumichera/lumichera_service/tree/main/src/core/app)
- [插件业务服务与反向注册](https://github.com/Lumichera/lumichera_service/tree/main/src/service/app/expand)
- [插件管理 API 路由](https://github.com/Lumichera/lumichera_service/tree/main/src/api/appstore/expand)
- [AI 外部插件示例](https://github.com/Lumichera/lumichera_service/tree/main/plugins/ai)
- [AI 外部插件测试](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/test_ai_plugins.py)
- [官方插件目录日常运维手册（`lumichera_plugin_registry`）](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/docs/operations.md)
- [官方插件目录本地校验说明（`lumichera_plugin_registry`）](https://github.com/Lumichera/lumichera_plugin_registry/blob/main/README.md#本地校验)

---

<a id="sec-appendix-a"></a>
## 附录 A：存储插件开发与接入规范（Managed gRPC · `storage_protocol_version: "1"`）

> **面向**：存储驱动插件开发者、插件打包与 Registry 发布者、接入与运维人员。
> **协议事实源**：
> - 插件进程与启动帧：[plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go)
> - gRPC 服务端：[plugin_grpc_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go)
> - gRPC 客户端与流式帧：[plugin_grpc_client.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_client.go)
> - 宿主代理与重试：[plugin_proxy_grpc.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy_grpc.go)
> - 错误模型：[plugin_errors.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_errors.go)
> - 配置 Schema 解析与内置源：[core/storageschema](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema)
> - 传输层（mTLS、启动帧、轮换、回调监听器）：[core/plugintransport](https://github.com/Lumichera/lumichera_service/tree/main/src/core/plugintransport)
> - 协议定义：[storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) · [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)
> **配套内容**：[存储插件开发指南（操作手册）](#sec-appendix-b) 已整合为附录 B；其余历史文档未随当前仓库保留。

本文定义**托管存储插件**（`type: "Storage"` + `mode: "managed"` + `transport: grpc/1/mtls`）从零开发、自检、打包、注册、安装到绑定实例的完整契约。所有规则均以当前源码为准；与源码冲突时以源码为准。

> **传输模型已整体换代**：托管插件只提供**原生 gRPC over HTTP/2 + TLS 1.3 双向认证（mTLS）**，不存在 REST/JSON 监听器，也不再使用 `Authorization: Bearer <token>` 或 `/storage/v1/*` 路由。仓库中仍保留的历史 HTTP 原型（`plugin_server.go` 的 `PluginServer`）仅供历史单元测试使用，**不要**据此开发新插件。
>
> **v1 官方支持范围**：Managed v1 仅官方支持 **Go** 插件开发（复用 `core/storage`、`core/plugintransport` 与 `src/proto/plugin/**` 生成代码）。不提供跨语言 SDK，也不对非 Go 实现做官方认证；确有跨语言需求时须自行实现完整传输层契约，见[附表 A-2](#sec-app-a-appendix-b)。

---

<a id="sec-app-a-0"></a>
### 0. 适用范围与不可变边界

| 归属 | 内容 | 说明 |
|---|---|---|
| **插件进程** | 驱动实现、插件侧 gRPC 服务、自身 OAuth 刷新、实例内会话缓存 | 本规范的交付物 |
| **宿主（Lumichera Service）** | `blob`/`cache` 路由、对象逻辑 key、副本表、断点续传会话表、本地热缓存/临时文件、本地缩略图落盘、OAuth 令牌持久化、实例绑定与切换、策略与撤销、mTLS 会话与证书轮换 | 插件**不得**接管 |
| **传输层** | 每会话临时 CA、mTLS 证书、匿名管道启动帧、会话令牌、证书轮换与共享回调信任集 | 由 `core/plugintransport` 实现；Go 插件通过 `RunManagedPlugin` 自动获得 |
| **永久内置** | `local` 驱动、WebDAV 本地目录模式（[webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go)） | 禁止拆分、禁止绑定 `plugin_id` |

硬性约束：

1. `type == "Storage"` 的扩展 v1 **只允许** `mode: "managed"`，`runtime.auto_start` 必须为 `true`。
2. `storage_type` 必须恰好声明**一个**驱动类型（小写、去重后唯一），且**禁止**包含 `"local"`；声明多个不同类型返回 `ErrMultipleStorageDrivers`。
3. 新插件**必须声明** `transport: {"protocol":"grpc","version":"1","security":"mtls"}`，且 `compatibility.min_service_version` 必须存在且不低于 `1.5.0`（首个支持 Managed gRPC 的宿主版本）。
4. 禁止通过 `POST /appstore/expand/register` 手工注册 `Storage` 类型。
5. 插件只监听 `127.0.0.1:${PORT}`，不提供也不能提供 REST 监听器；宿主对托管插件也不会再分配 HTTP 端点或 `--token`。
6. 插件持久化数据只能写入 `LUMICHERA_PLUGIN_DATA_DIR`，不得写入包目录（升级/回滚会替换或删除包目录）。
7. 私钥、会话令牌、回调凭据只能经匿名管道启动帧获取或由 SDK 持有，禁止写入命令行、环境变量、日志、快照或配置文件。

---

<a id="sec-app-a-1"></a>
### 1. 快速开始（Go，最小可运行插件）

<a id="sec-app-a-1-1"></a>
#### 1.1 目录结构与模块接入

仓库内现有实现的实际布局：

```text
src/
├── cmd/storage-plugin-<type>/main.go        # 插件进程入口（main 包）
├── core/storage/driver/<type>/              # 驱动实现与单测 / plugin_e2e_test.go
└── proto/plugin/
    ├── common/v1/{common.proto,common.pb.go,common_grpc.pb.go}
    └── storage/v1/{storage.proto,storage.pb.go,storage_grpc.pb.go}
plugins/storage/<type>/manifest.json         # 发布清单
```

仓库根存在 `go.work`（`use ./src`），位于仓库根目录时可直接 `go build ./src/cmd/storage-plugin-<type>`。

**独立仓库开发方式**：Go 模块路径是 `lumichera_service`，**不是**可 `go get` 的公开模块。若插件在独立仓库开发，需要：

1. 将本仓库 `src/` 作为本地模块（或 vendor 副本）引入，在其 `go.mod` 中增加：

```go
require lumichera_service v0.0.0

replace lumichera_service => ../lumichera_service/src
```

2. 独立仓库同样需要依赖 `google.golang.org/grpc`、`google.golang.org/protobuf`、`github.com/google/uuid` 等（版本与 `src/go.mod` 保持一致）。
3. 或者直接在主仓库内按上述布局新增 `<type>`，并在 `plugins/storage/<type>/manifest.json` 维护清单。

<a id="sec-app-a-1-2"></a>
#### 1.2 进程入口

复用宿主提供的运行器 `storage.RunManagedPlugin`：它负责 `--port` / `--bootstrap-stdin` / `--check` 参数解析、读取启动帧、建立 mTLS 会话、装配 `GRPCPluginServer`、处理证书轮换帧与优雅停机。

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
		MultipartStrategy: mydriver.DefaultMultipartStrategy(), // 可选：仅实现 MultipartUploader 时提供
	}, nil
}
```

注意：`ManagedPluginConfig` **没有** `HealthPath` 字段；进程健康由 gRPC `grpc.health.v1.Health` 上报，不需要也不允许在清单中配置 `health.path`。若清单声明了 `config_schema`，`ConfigSchemaRaw` 必须来自编译期内嵌字节（如 `//go:embed config.schema.json`，官方内置插件统一复用 `storageschema.MustBuiltinRaw(...)`），严禁运行期偷读外部磁盘文件。

`Builders` 是「驱动类型 → 实例构造函数」映射。`GRPCPluginServer` 会按 `driver_type` 查表构建实例，并**自动**用类型断言探测实例实现了哪些可选接口（`StreamPutter` / `MultipartUploader` / `FragmentUploader` / `ThumbRenderer` / `Sizer`），无需手写能力清单。`AllowThumbRender *bool` 可在构建结果中按实例配置关闭 `ThumbRenderer` 声明（S3 用于 `render_thumb` 开关）。

<a id="sec-app-a-1-3"></a>
#### 1.3 必须实现的接口

`Storage` 是唯一必选接口（见 [storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)）：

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

实现约定：

* `key` 一律是 POSIX 逻辑路径，且**宿主会保留前导 `./`**（如 `./file/Files/<md5>/12.0.chunk.task`），这是为了兼容内置 `local` 驱动。远端插件在映射真实对象键或网盘路径时**必须剥离前导 `./` 与 `.` 路径段**（如 S3 使用 `strings.TrimPrefix(storage.Join(key), "./")` 并去掉多余前导 `/`；OneDrive 图路径解析同理），否则对象存储/网盘 API 会直接返回 404；但在 `ObjectInfo.Key` 中应原样回传调用方传入的逻辑 `key`。不要假设 key 以 `/` 开头。
* `Get` 必须遵守 `offset`/`length` 语义：`offset < 0` 表示从头读，`length <= 0` 表示读到末尾。`Caps().RangeRead == false` **不**表示可以忽略 `offset`，此时仍需在内部落地后定位。
* 所有方法必须尊重 `ctx` 的取消与超时；返回的 `ReadCloser` 由调用方关闭。
* 驱动必须可被并发调用（同一实例会被多个 goroutine 同时读写）。
* `ErrNotExist` 必须复用 `os.ErrNotExist` 语义（宿主已将其别名化为 `storage.ErrNotExist`），否则上层 `errors.Is` 判定与错误映射会失效。
* `Materialize` 落到 `tmpDir`（为空时应使用系统临时目录），返回的清理函数可能被多次或不被调用，必须幂等。
* 构建函数每次必须返回独立实例（隔离连接、缓存与授权状态）；不要以 `DriverName` 为唯一键复用可变实例。

---

<a id="sec-app-a-2"></a>
### 2. Manifest 契约

<a id="sec-app-a-2-1"></a>
#### 2.1 字段表（仅列存储插件必填/关键字段）

| 字段 | 必填 | 取值与校验 |
|---|---|---|
| `schema_version` | 是 | 整数 `1` |
| `id` | 是 | 与 Registry `plugin_id`、`app.toml` 实例 `plugin_id`、目录名一致；满足 `IsValidAppID`（`[A-Za-z0-9_.-]`，≤128，禁止 `..`） |
| `kind` | 是 | `"expand"` |
| `type` | 是 | `"Storage"` |
| `name` / `version` | 是 | `name` ≤32 UTF-8 字节；`version` 必填且与 Registry 版本记录一致 |
| `protocol_version` | 是 | 必填字符串，解析阶段去首尾空白并要求非空（省略、`null`、空串、纯空白或非字符串按无效 Manifest 拒绝）；当前宿主仅支持 `"1"`，其余值（如 `"1.0"`、`"2"`）在兼容性校验阶段返回 `ErrIncompatible` + `ErrUnsupportedProtocolVersion` |
| `storage_protocol_version` | 是 | 精确等于 `"1"`；缺失 `ErrStorageProtocolVersionRequired`，不支持版本 `ErrIncompatible` + `ErrUnsupportedStorageProtocolVersion` |
| `storage_type` | 是 | 恰好**一个**规范化驱动类型（首字符 `a-z`，其余 `a-z0-9_-`，≤64，禁止 `"local"`）；缺失 `ErrStorageDriversRequired`，非法项 `ErrInvalidStorageDriver`，多个不同项 `ErrMultipleStorageDrivers` |
| `config_schema` | 否（强烈推荐） | 包内相对路径（如 `"config.schema.json"`）；所有 `mode == "managed"` 托管插件均可声明（不限插件 `type`），`external` 清单不可声明；`Storage` 插件额外要求 Schema 中 `driver_type` 与 `storage_type[0]` 一致；禁止 `..`、绝对路径与符号链接/重解析点；文件须为合法 UTF-8 JSON（推荐 LF 换行）且 ≤ 32 KiB；详情见 [§2.3](#sec-app-a-2-3) |
| `mode` | 是 | 仅 `"managed"`；声明 `external` 返回 `ErrStorageModeUnsupported` |
| `transport` | 是（新插件） | 固定填 `{"protocol":"grpc","version":"1","security":"mtls"}`（规范化去空白/小写）。严格准入校验下：缺失返回 `ErrTransportRequired`，非 `grpc/1/mtls` 返回 `ErrUnsupportedTransport`，非托管 Storage 声明返回 `ErrTransportNotAllowed`（历史过渡兼容说明见表下方） |
| `compatibility.os` / `.arch` | 否 | 留空表示任意；官方托管当前只认证 `windows` / `amd64`，跨平台发布须逐平台实测后再声明 |
| `compatibility.min_service_version` | **是**（声明 transport 时） | 必须为合法 SemVer 且 `>= 1.5.0`（`ManagedFirstGRPCHostVersion`），缺失或低于下界返回 `ErrManagedMinVersionRequired`；亦应与目录制品 `min_service_version` 保持一致 |
| `compatibility.max_service_version` | 否 | 受限 SemVer 闭区间；需满足 `min <= max` |
| `health.path` | **禁止** | 声明 `transport` 的托管 Storage 包若填写 `health.path` 返回 `ErrLegacyManagedArg`（探活已改为 gRPC）。**必须省略** |
| `health.interval_sec` / `timeout_sec` / `ready_timeout_sec` | 否 | 缺省 15 / 5 / 120；上限 3600 / 300 / 3600。`timeout_sec` 用于周期 gRPC 探活，`ready_timeout_sec` 为启动握手总期限 |
| `runtime.env_type` | 是 | `"binary"`（推荐）/ `"venv"` / `"system"`；`binary`/`venv` 只能在包目录内解析命令，不回退 `PATH` |
| `runtime.command` | 是 | 按 `runtime.env_type` 解析：`binary` / `venv` 为相对包目录的路径（允许子目录，如 `bin/storage-plugin-<type>.exe`；不回退 `PATH`，Windows 无后缀按 `PATHEXT` 尝试、Unix 检查可执行位）；`system` 为不含 `/` 或 `\` 的裸命令名（禁止绝对路径），从合并后的环境 `PATH` 查找 |
| `runtime.args` | 是（功能必需） | 必须包含 `--bootstrap-stdin` 与 `${PORT}`（清单校验检查存在 `${PORT}` 占位符；运行时必须以 `--port ${PORT}` 传入端口），即推荐 `["--port","${PORT}","--bootstrap-stdin"]`。禁止声明旧 REST 原型参数：`--token`/`-token`/`--token=…`/`-token=…`、任何包含 `${TOKEN}` 的项、`--service-url`/`${SERVICE_URL}`、`--register`；违反任一项返回 `ErrLegacyManagedArg` |
| `runtime.required_files` | 建议 | 至少包含可执行文件；声明 `config_schema` 时应同步列入（如 `["storage-plugin-<type>.exe","config.schema.json"]`）；每项必须存在且非目录，禁止绝对路径与 `..` |
| `runtime.check_args` | 建议 | `["--check"]`；安装暂存期与每次启动预检执行，5 秒超时，依赖进程树隔离；不做 `${PORT}`/`${TOKEN}` 占位替换 |
| `runtime.auto_start` | 否（缺省 `true`） | 可省略（缺省视为 `true`）；Storage 要求不能为 `false`，仅显式设为 `false` 时返回 `ErrStorageAutoStartRequired` |
| `runtime.env` | 否 | 追加环境变量；**不要**在此写入密钥（会被持久化到配置） |
| `models` | 否 | 存储插件通常不需要 |

> `ParseManifest` 对缺失 `transport` 的历史包保持过渡解析。安装暂存期仅在**目录或包内任一方声明 `transport`** 时才调用 `ValidateManagedTransport()` 做严格校验（双方均未声明的历史 REST 原型包在过渡期仍暂放行）。因此新插件必须完整声明 `transport` 与 `--bootstrap-stdin`，不得依赖该过渡期放行。

<a id="sec-app-a-2-2"></a>
#### 2.2 推荐清单（与 `plugins/storage/onedrive/manifest.json` 对齐）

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

> 一个 Storage 插件 v1 只能声明一个驱动类型；需要多个后端时拆分为多个插件。

<a id="sec-app-a-2-3"></a>
#### 2.3 配置 Schema 规范（`config.schema.json` · v1）

托管存储插件通过随包静态交付的 `config.schema.json`（与二进制编译期内嵌同一份原始 UTF-8 LF 字节）向宿主及前端声明用户配置表单、前置校验规则、脱敏/托管键分类以及换绑后端位置角色。未声明 `config_schema` 的历史插件继续以 `version = 0`、`sha256 = ""` 兼容运行；新插件强烈建议声明。

##### 完整示例（第三方 `acme` 插件）

```json
{
  "schema_version": 1,
  "driver_type": "acme",
  "auth_mode": "static",
  "root": {
    "supported": true,
    "required": false,
    "label": "根目录前缀（Root）",
    "placeholder": "lumichera"
  },
  "groups": [
    { "id": "connection", "label": "连接与认证", "order": 10 },
    { "id": "advanced", "label": "高级传输", "order": 20, "collapsible": true }
  ],
  "fields": [
    {
      "key": "endpoint",
      "aliases": ["url", "base_url"],
      "type": "string",
      "required": true,
      "location_role": "endpoint",
      "validation": { "format": "url", "max_length": 512 },
      "ui": { "group": "connection", "order": 10, "widget": "text", "label": "服务端地址" }
    },
    {
      "key": "account_id",
      "type": "integer",
      "required": true,
      "default": 1001,
      "location_role": "container",
      "validation": { "min": 1 },
      "ui": { "group": "connection", "order": 20, "widget": "number", "label": "账号 ID" }
    },
    {
      "key": "api_secret",
      "aliases": ["secret"],
      "type": "string",
      "required": true,
      "secret": true,
      "ui": { "group": "connection", "order": 30, "widget": "password", "label": "API 密钥" }
    },
    {
      "key": "use_tls",
      "type": "boolean",
      "default": true,
      "ui": { "group": "advanced", "order": 10, "widget": "switch", "label": "启用 TLS" }
    },
    {
      "key": "scopes",
      "type": "string_array",
      "ui": {
        "group": "advanced",
        "order": 20,
        "widget": "text",
        "label": "权限范围（JSON 字符串数组）",
        "visible_when": { "field": "use_tls", "eq": true }
      }
    }
  ]
}
```

##### 容量上限与顶层结构约束

| 维度 | 规范与硬上限 |
| --- | --- |
| 编码与换行 | 合法 UTF-8 JSON，严格启用 `DisallowUnknownFields` 且禁止尾随内容；统一使用 **LF** 换行（`.gitattributes` 强制 `*.schema.json eol=lf`） |
| 体积与数量上限 | 文件 ≤ **32 KiB（32,768 字节）**；`fields` ≤ **64**；`groups` ≤ **16**；每字段 `aliases` ≤ **8**；`enum_options` ≤ **64**；`pattern` ≤ **256 字节**；`label`/`placeholder` ≤ **128 字节**；`description` ≤ **512 字节** |
| `schema_version` | 必填，当前仅允许 `1` |
| `driver_type` | `Storage` 插件必填且与 `storage_type[0]` 一致（匹配 `^[a-z][a-z0-9_-]{0,63}$`）；其他 `managed` 插件类型可省略（若填写则须满足相同格式） |
| `auth_mode` | 可选，`"none"` / `"static"` / `"oauth"`，缺省 `"static"` |
| `root` | 可选 `{ supported, required, label, label_i18n, description, description_i18n, placeholder }`；省略时默认 `supported=true, required=false`。`supported=false` 时提交非空 `Root` 返回 `400 InvalidSetting (root/unsupported)`；`required=true` 时空 `Root` 返回 `400 InvalidSetting (root/required)` |

##### 字段键名、类型、安全分类与位置约束

| 规则项 | 权威约定（对齐 [schema.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storageschema/schema.go)） |
| --- | --- |
| `key` 与 `aliases` | `key` 必填且匹配 `^[a-z][a-z0-9_]{0,63}$`；`aliases` 大小写不敏感匹配同一规则；所有字段的 `key` + `aliases` 在**大小写不敏感**意义下全局唯一；**禁止**在 `key` 或 `aliases` 中声明系统保留键 `statebackup_enabled` |
| 6 种字段 `type` | `string` / `integer` / `number` / `boolean` / `enum` / `string_array`。`testconfig` 与 `PUT` 会将表单字符串转为强类型 Go 值（`string` / `int64` / `float64` / `bool` / `[]string`）再下发 `CreateInstance` 并落盘 |
| `string_array` 表单编码 | `application/x-www-form-urlencoded` 统一传合法 JSON 字符串数组（如 `Settings.scopes=["a,b","c"]`）；`"[]"` 表示显式空数组；空串 `""` 表示清空/删除该键；省略表示保留原值；非合法 JSON 字符串数组报 `400 InvalidSetting` |
| 重复键与别名冲突 | 同一请求中同一 `Settings.<key>`（含大小写变体）或指向同一规范键的不同别名提交不同值时，直接在解析/合并阶段拒绝并返回 `400 InvalidSetting`（`duplicate_key` / `alias_conflict`） |
| `default` 语义 | 仅作文档、前端预填与第三方位置回退参考；`Parse` 会静态校验 `default` 的原始 JSON 类型与 `validation` 规则，但宿主在新建、更新或清空时**绝不自动将 `default` 写盘** |
| `validation` | `min` / `max`（且 `min <= max`）、`multiple_of`（正整数）、`min_length` / `max_length`（非负且 `min_length <= max_length`；`string` 按 Unicode 码点数、`string_array` 按元素个数）、`pattern`（合法 Go RE2 正则）、`format`（`url` / `uri` / `hostname`）、`enum_options`（`type == "enum"` 必填） |
| `secret` 与 `managed` | **二者严格互斥**（不可同时设置 `secret: true` 与 `managed: "oauth"`）。`secret: true` 读取掩码为 `******`，更新传空串或 `******` 按别名组优先级保留原值；`managed: "oauth"` 读取时剔除、表单写入忽略、清除授权时按策略一并清理 |
| 双层保护快照与最小暴露投影 | 宿主在 Catalog 与驱动实例 `schema_protection` 双层持久化 `secret_keys` / `managed_keys`（含全部别名），升级或本地重扫覆盖旧 Catalog 前自动回填；跨插件换绑下发 `CreateInstance` 时，宿主默认排除「旧自定义受保护且未被目标 Schema 声明」的字段（目标为无 Schema 旧插件且残留旧自定义受保护键时拒绝换绑） |
| `location_role` | 可选 `""` / `"endpoint"` / `"container"` / `"prefix"`。`endpoint` 与 `prefix` 各最多 1 个且**仅允许 `string`**；`container` 可声明多个构成有序元组，**仅允许标量类型**（`string` / `enum` / `integer` / `boolean`，禁止 `number` / `string_array`），可配 `location_case_insensitive: true`。第三方驱动必须至少声明一个 `location_role` 且双边维度与有效值一致方可换绑 |
| `ui.visible_when` | 单字段条件 `{ "field": "<已定义非托管key>", "eq": <scalar>, "not_empty": <bool> }`：禁止自引用、禁止引用 `managed: "oauth"` 字段、`eq` 与 `not_empty` 至少填一项、`eq` 仅允许 JSON 标量（禁止对象/数组） |

##### 对外查询与运行时校验行为

* `GET /storage/support` 在 `Drivers[]` 与 `StoragePlugins[]` 返回 `HasConfigSchema`、`ConfigSchemaVersion` 与 `ConfigSchemaSHA256` 摘要。
* `GET /storage/schema?type=...&plugin_id=...` 在每次请求时实时校验磁盘 `config.schema.json` 原始字节 SHA-256 与 Catalog 摘要一致后再命中编译缓存，正常返回 `Data.DriverType` / `PluginID` / `Version` / `SHA256` / `Schema` 及 `ETag`（匹配 `If-None-Match` 时返回 `304`）；文件缺失或摘要漂移直接返回 `503 SchemaUnavailable` / `SchemaDigestMismatch`，**绝不返回陈旧 `304`**。

---

<a id="sec-app-a-3"></a>
### 3. 进程与运行时契约

<a id="sec-app-a-3-1"></a>
#### 3.1 启动参数与退出码

| 参数 | 必填 | 说明 |
|---|---|---|
| `--port` | 运行期必填 | 宿主分配的随机端口，插件必须监听 `127.0.0.1:<port>` |
| `--bootstrap-stdin` | 运行期必填 | 声明从 stdin 匿名管道读取启动帧（含 mTLS 材料、会话 ID、会话令牌、可选回调凭据） |
| `--check` | 自检 | 只做本地配置检查并退出，**不得**监听端口、不得读取 stdin、不得访问远端 |

已移除的旧参数：`--token`（REST 原型占位符）不再存在。

`RunManagedPlugin` 的退出码：

| 退出码 | 场景 |
|---|---|
| `0` | `--check` 通过；或运行期收到 `PluginControl.Shutdown` / `SIGINT` / `SIGTERM` 后正常退出 |
| `1` | `--check` 时 `PluginID` 为空、`Builders` 为空或 `ConfigSchemaRaw` 解析校验失败；读取首帧失败/超时；`NewServerSession` 失败；`NewGRPCPluginServer` 失败；监听失败；`Serve` 异常退出 |
| `2` | 参数解析失败；缺少 `--port`；缺少 `--bootstrap-stdin` |

> 仅传 `--port` 而未提供 `--bootstrap-stdin` 属于缺参，进程会立即以退出码 `2` 退出，不会进入首帧读取；只有同时提供 `--port` 与 `--bootstrap-stdin` 后才会读取 stdin 首帧，首帧读取失败、管道提前关闭或等待超过 30 秒时以退出码 `1` 退出。

`--check` 成功输出固定格式并退出（未声明 `ConfigSchemaRaw` 时不含尾部 `config_schema_version=1`）：

```text
ok plugin=<plugin_id> version=<version> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

`--check` 只校验 `PluginID` 非空、`Builders` 非空以及 `ConfigSchemaRaw`（若非空）合法性，不实例化驱动、不读取远端凭据。

<a id="sec-app-a-3-2"></a>
#### 3.2 传输与鉴权（mTLS + 会话令牌）

* 每个插件会话由宿主生成**一次性临时根证书**，签发两张叶证书：插件业务服务端（`plugin-server`）与宿主调用客户端（`host-client`）。证书身份写在 URI SAN：`spiffe://lumichera/plugin/{pluginID}/session/{sessionID}/{role}`（解析时强制 `Scheme == "spiffe"` 且 `Host == "lumichera"`）；角色集合为 `host-client` / `plugin-server` / `callback-client` / `callback-server`。
* 插件 gRPC 服务端只接受 **TLS 1.3 + ALPN `h2` + mTLS**；客户端证书必须由当前会话根签发、角色为 `host-client`、`plugin_id`/`session_id` 匹配且证书代次处于 active（或轮换窗口内的 staged/retiring）状态。
* 每次 RPC 还必须在 metadata 中携带会话令牌：`x-lumichera-session-token: <session_token>`。服务端通过 `UnarySessionAuth` / `StreamSessionAuth` 拦截器做常量时间比较，并同时校验证书身份。令牌缺失或错误返回 gRPC `Unauthenticated`；身份/角色/代次不符返回 `PermissionDenied`。
* 宿主显式回环拨号并禁用环境代理（`grpc.WithNoProxy()`），仅允许 TLS 1.3 + ALPN `h2`。
* 单条 gRPC 消息上限 **4 MiB**（`plugintransport.MaxMessageSize`）；宿主与插件均按 4 MiB 设置收发上限。
* 连接采用统一 keepalive：时间 30s、超时 10s、服务端最小 ping 间隔 10s、允许无活跃流时 ping。
* 私钥仅经 stdin 启动帧下发，进程内由 `ServerSession` 持有；禁止落盘、写日志或出现在任何 RPC 响应中。

<a id="sec-app-a-3-3"></a>
#### 3.3 启动帧协议（stdin 匿名管道）

宿主以匿名管道作为子进程 stdin 单向下发指令，stdout/stderr 仅作为日志（宿主保留最近 200 行）。

**帧格式**：`4 字节大端长度` + `protobuf(commonv1.BootstrapEnvelope)`；单帧正文上限 **256 KiB**；`version = 1`；`sequence` 单调递增（重发使用新序号）。

| Action | 时机 | 插件行为（Go SDK 自动处理） |
|---|---|---|
| `BOOTSTRAP_ACTION_INIT` | 进程启动后首帧 | 必须在 **30 秒内**读取；首个动作必须是 INIT，`plugin_id` 必须等于自身 ID，`session_id` 非空，`init.transport_version = 1`，`init.server_credential` 与 `init.session_token` 必填；若 `init.callback_client_credential` 存在则必须同时提供 `init.callback_endpoint` |
| `ROTATE_PREPARE` / `ROTATE_ACTIVATE` / `ROTATE_RETIRE` / `ROTATE_ABORT` | 会话证书轮换 | `ServerSession.ApplyEnvelope` 暂存/激活/退役/中止新证书材料；`RunManagedPlugin` 在 PREPARE 后用待激活回调客户端凭据执行只读 `VerifyCallback` 探测（5 秒超时） |
| `UPDATE_CALLBACK_TRUST` | 共享回调监听器轮换信任集 | 更新回调信任根与阶段；`RunManagedPlugin` 在 PREPARE/ACTIVATE 阶段用当前回调客户端执行只读 `VerifyCallback` 探测 |

* 首帧读取超时（30 秒）或内容非法 → 直接以退出码 `1` 退出。
* 后续帧只应由 `plugintransport.ServerSession` 处理；重复帧按 `action` + `rotation_id` + 阶段幂等收敛，序号不大于已处理序号（stale sequence）被拒绝。
* **管道异常即停机**：读取后续帧失败（包括 `ErrFrameTruncated`/EOF）时，运行器立即停止准入并触发优雅停机，不再继续服务。
* `--check` 不读取启动帧，也不监听端口。

<a id="sec-app-a-3-4"></a>
#### 3.4 启动握手总时序

宿主启动会话后依次执行（任一失败都不发布 `ready`）：

1. 分配回环端口，生成会话 ID、临时根、插件服务端叶证书、宿主客户端叶证书、会话令牌；如需回调能力，同时生成回调客户端根/叶与共享回调端点，并登记到 `CallbackServer`。
2. 以 `--port <port> --bootstrap-stdin` 启动进程，经匿名管道写入 `INIT` 首帧（10 秒写入期限）。
3. 进程读取首帧 → `NewServerSession` → `NewGRPCPluginServer` → 监听 `127.0.0.1:<port>` → 开始 gRPC 服务。
4. 宿主建立**控制连接与数据连接**（两条独立 mTLS 连接，均携带会话令牌），在 `health.ready_timeout_sec`（缺省 120 秒）内完成：
   * `PluginControl.Describe`：核对 `plugin_id`、`session_id`、`plugin_type`（`Storage`）、`package_version`、`protocol_version`、`storage_protocol_version`、`transport` 字段（`grpc`/`1`/`mtls`），以及必需服务已申报（`StorageInstance`、`StorageObject`、`PluginControl`、`grpc.health.v1.Health`）；
   * `grpc.health.v1.Health.Check`：服务名 `""` 返回 `SERVING`；
   * `StorageInstance.GetCapabilities`：`storage_protocol_version` 与清单一致，`drivers` 规范化集合等于清单的 `storage_type`（当前恰好一项）。
5. 握手成功后；若进程在握手完成前提前退出（如端口抢占），宿主最多重试 3 次（间隔 50ms）；其余失败记为 `handshake_failed`。

<a id="sec-app-a-3-5"></a>
#### 3.5 关闭、崩溃与生命周期

**插件侧**（`RunManagedPlugin` 行为）：

* `PluginControl.Shutdown(force)`：在返回应答前同步调用 `SetNotServing()`（将 gRPC 健康状态改为 `NOT_SERVING`），随后 RPC 立即返回；插件主协程异步停止服务：
  * `force == false`：有界优雅停止，最长 **5 秒** `GracefulStop`，超时后 `Stop()` 强制中断；
  * `force == true`：有界优雅停止 **200ms** 后强制中断（同样先让 `ShutdownResponse` 刷出）。
* `SIGINT` / `SIGTERM`：与 `force == false` 相同（先 `NOT_SERVING`，最长 5 秒）。
* 启动帧管道读失败：请求优雅停机。
* 优雅停机后返回退出码 `0`。

**宿主侧**：

* `ManagedSession.Close()` 先经控制连接发送 `Shutdown(force=false)`（默认宽限 5 秒，`DefaultShutdownGrace`），随后在宽限期内等待进程退出，最后调用 `ForceClose()` 终止进程树（Windows Job Object / Unix 进程组）并关闭连接。
* 策略吊销或强制停机路径可直接 `ForceClose()` 立即终止进程树；插件不得依赖「永不退出」保活。
* 非主动退出会触发监管器按 `1s` 起、上限 `30s` 的指数退避重启；**5 分钟内崩溃 5 次**触发熔断（`status: failed`、`error_code: circuit_open`），需管理员排查后重启。
* 崩溃重启前 fail-closed 重读 `manifest.json`，不兼容则记 `invalid_manifest` / `incompatible_host` 且不再重试。

**数据目录与日志**：

| 项 | 规则 |
|---|---|
| 持久数据 | 环境变量 `LUMICHERA_PLUGIN_DATA_DIR` = `<app_dir>/data/<plugin_id>`；宿主仅在新建目录时以 `0o700` 调用 `os.MkdirAll`，目录已存在时不会收紧权限，实际权限受操作系统与 ACL 语义影响；升级、回滚、撤销、卸载均保留该目录 |
| 包目录 | `<app_dir>/expand/<plugin_id>`，升级/回滚会被整体替换，卸载会删除，**不可写业务数据** |
| 日志 | 写 `stdout` / `stderr`；宿主保留最近 200 行（`GET /appstore/expand/logs/:id`）。**禁止**输出会话令牌、私钥、证书材料或带签名 URL |

<a id="sec-app-a-3-6"></a>
#### 3.6 进程级健康检查

进程级健康使用标准 **`grpc.health.v1.Health`**（服务名 `""`）：

* `GRPCPluginServer` 创建成功并开始服务时置为 `SERVING`；
* 收到停机信号（`Shutdown` RPC、`SIGINT`/`SIGTERM`、管道失败）时立即置为 `NOT_SERVING`；
* 宿主 `HealthMonitor` 对托管 gRPC 插件通过控制连接执行 `ProbeManagedSession`（`Health.Check`，超时取清单 `health.timeout_sec`，缺省 5 秒），**不再发起 HTTP 探活**；
* 因此清单中的 `health.path` 被明确禁止（声明 `transport` 时填写会报 `ErrLegacyManagedArg`）；`health.interval_sec` / `timeout_sec` / `ready_timeout_sec` 仍然有效。

---

<a id="sec-app-a-4"></a>
### 4. 协议总览

<a id="sec-app-a-4-1"></a>
#### 4.1 服务与 RPC

插件进程暴露以下 gRPC 服务（`package lumichera.plugin.storage.v1` / `lumichera.plugin.common.v1`，另有标准健康服务）：

| 服务 | RPC | 请求 → 响应 | 说明 / 依赖能力 |
|---|---|---|---|
| `StorageInstance` | `GetCapabilities` | `GetCapabilitiesRequest` → `GetCapabilitiesResponse` | 插件 ID、版本、`storage_protocol_version`、`drivers`、`driver_caps`；`config_schema_version` / `config_schema_sha256` 已启用双向一致性校验，未声明 Schema 的插件分别返回 `0` / 空字符串 |
| `StorageInstance` | `CreateInstance` | `CreateInstanceRequest` → `CreateInstanceResponse` | 创建实例并返回握手能力快照与分片策略 |
| `StorageInstance` | `CloseInstance` | `CloseInstanceRequest` → `CloseInstanceResponse` | 释放实例；未知句柄幂等成功 |
| `StorageInstance` | `CheckInstance` | `CheckInstanceRequest` → `CheckInstanceResponse` | 调用驱动 `Health`，可单独定位远端配置错误 |
| `StorageObject` | `PutObject` | **client streaming** `PutObjectRequest` → `PutObjectResponse` | 首帧 header + 数据帧；`mode` 区分 `PUT` 与 `PUT_STREAM`（后者仅 `StreamPutter`） |
| `StorageObject` | `GetObject` | `GetObjectRequest` → **server streaming** `GetObjectResponse` | 响应首帧固定 header，后续 chunk；`offset < 0` 从头、`length <= 0` 到末尾 |
| `StorageObject` | `Stat` | `StatObjectRequest` → `StatObjectResponse` | 返回 `ObjectInfo` |
| `StorageObject` | `Exists` | `ExistsObjectRequest` → `ExistsObjectResponse` | 存在性 |
| `StorageObject` | `Size` | `SizeObjectRequest` → `SizeObjectResponse` | 需 `Sizer` |
| `StorageObject` | `DeleteObject` | `DeleteObjectRequest` → `DeleteObjectResponse` | 单对象幂等删除 |
| `StorageObject` | `RenderThumbnail` | `RenderThumbnailRequest` → **server streaming** `GetObjectResponse` | 需 `ThumbRenderer`；首帧 header 的 `content_type` 填请求 `format`，后续 chunk |
| `StorageMultipart` | `CreateMultipart` / `UploadPart`(stream) / `ListParts` / `CompleteMultipart` / `AbortMultipart` | 见 §6.2 | 需 `MultipartUploader` |
| `StorageFragment` | `CreateFragment` / `QueryOffset` / `UploadRange`(stream) / `AbortFragment` | 见 §6.3 | 需 `FragmentUploader` |
| `StorageOAuth` | `PushTokenUpdate` | `PushTokenUpdateRequest` → `PushTokenUpdateResponse` | 宿主向插件推送 `REFRESH` / `CLEAR` |
| `PluginControl` | `Describe` / `GetTransportStatus` / `VerifyTransport` / `Shutdown` | 见 `common.proto` | 进程身份、传输状态、轮换诊断与停机。`VerifyTransport` 在正式服务端固定返回 `verified=false`（仅轮换临时监听器可用） |
| `grpc.health.v1.Health` | `Check` | `HealthCheckRequest` → `HealthCheckResponse` | 服务名 `""`；`SERVING` / `NOT_SERVING` |
| `HostOAuth`（监听器在宿主，不在插件进程） | `PersistToken` / `VerifyCallback` | 见 §10 | 插件通过会话专属 mTLS 回调客户端调用宿主共享回调监听器 |

`RunManagedPlugin` 在 `DescribeResponse.services` 中申报：`StorageInstance`、`StorageObject`、`StorageMultipart`、`StorageFragment`、`StorageOAuth`、`PluginControl`、`grpc.health.v1.Health` 的全限定服务名。宿主启动握手必需的服务集合是 `StorageInstance`、`StorageObject`、`PluginControl`、`grpc.health.v1.Health` 的全限定名。

> v1 **不存在** `GET …/list` 与 `DELETE …/prefix`（也不再存在任何 HTTP 路由）。对象列举与前缀删除语义已从协议中移除。

<a id="sec-app-a-4-2"></a>
#### 4.2 生命周期时序

```mermaid
sequenceDiagram
    participant S as Supervisor
    participant P as Plugin 进程
    participant H as 宿主编排（PluginManager）
    participant R as storage.Registry

    S->>S: 预检（--check 等）
    S->>P: 启动 --port <port> --bootstrap-stdin
    S->>P: stdin 写入 INIT 启动帧（mTLS 材料/session_token）
    P->>P: NewServerSession → NewGRPCPluginServer → 监听 127.0.0.1:<port>
    S->>P: mTLS Describe / Health.Check(SERVING)
    S->>P: mTLS GetCapabilities（校验协议版本与 drivers）
    H->>P: mTLS CreateInstance(handle, driver_type, settings…)
    P-->>H: caps / optional / multipart_strategy / fragment_strategy
    H->>R: 发布 PluginProxy（按 optional 选择静态包装器）
    R-->>H: 业务读写经 gRPC 客户端调用实例 RPC
    S->>P: PluginControl.Shutdown（graceful）
    P-->>S: 立即应答并置 NOT_SERVING，主协程 ≤5s 优雅退出
```

<a id="sec-app-a-4-3"></a>
#### 4.3 实例句柄语义（重要）

* `instance_handle` 由宿主为「一次发布代次」生成（UUID），插件只把它当作**键**，不得解析其内容。
* 同一 `handle` 重复 `CreateInstance` 是幂等操作：插件必须返回首次构建的能力快照（从实例表缓存读取），并**关闭**本次新建的驱动实例。服务端实例表负责去重；并发重复构建的副实例会被关闭。
* 未知 `handle` 的实例级操作返回 `ERROR_REASON_INSTANCE_NOT_FOUND`，gRPC 状态码 `FailedPrecondition`，并带 `Stage = BEFORE_DRIVER`（服务端 `instance()` 返回错误前自动加入 `ErrPreCommit`）。宿主据此对该实例执行 singleflight 重建，并以**新** `handle` 重试一次。
* 宿主若在实例初始化期间发现代次过期，会主动调用 `CloseInstance` 释放句柄。
* 上传会话的续传状态（S3 `uploadId`、OneDrive/Google Drive `uploadUrl`）必须由远端/持久化保存，不能只存在内存里；句柄换代与进程重启后必须仍能续传。

<a id="sec-app-a-4-4"></a>
#### 4.4 临时实例（候选探测）

`CreateInstanceRequest.ephemeral == true` 的句柄只用于「先测后切」的连通性/初始化探测：

* 插件必须按 `ttl_seconds`（缺省 60；服务端每 5 秒回收一次）自动释放；过期访问视为 `instance_not_found`（`FailedPrecondition` + `BEFORE_DRIVER`）。
* **临时实例不得携带 `oauth_callback` 租约**：服务端收到 `ephemeral && oauth_callback != nil` 时在调用驱动 builder 之前即以 `ERROR_REASON_INVALID_ARGUMENT`（`InvalidArgument`）拒绝。
* 宿主对候选探测只下发不含 `refresh_token` 的 `settings`；临时句柄不参与 OAuth 写回，不得轮换或覆盖线上正在使用的 `refresh_token`。
* 临时实例的构造与 `CheckInstance` 必须**无远端写入副作用**；需要在远端创建目录/前缀的驱动应延迟到首次真实写入。

<a id="sec-app-a-4-5"></a>
#### 4.5 `settings` 的线上编码（ConfigValue）

`CreateInstanceRequest.settings` 是 `map<string, ConfigValue>`，递归保真类型，避免 JSON 浮点导致 `int64` 精度丢失：

| TOML/Go 值类型 | `ConfigValue.kind` |
|---|---|
| `string` | `string_value` |
| `bool` | `bool_value` |
| `int`/`int32`/`int64`/`uint*`（不超过 `int64` 正范围） | `int_value` |
| `float32`/`float64` | `double_value` |
| `[]any` / `[]string` | `list_value`（`ConfigList`） |
| `map[string]any` | `map_value`（`ConfigMap`） |
| `nil` | `null_value = EXPLICIT_NULL_VALUE`（显式空值与未设置区分） |

Go 插件的 `GRPCPluginServer` 已负责 `SettingsFromWire` ↔ `map[string]any` 转换；超出 `int64` 范围或 `time.Time` 等不支持值会在 `CreateInstance` 阶段以 `InvalidArgument` 拒绝。

---

<a id="sec-app-a-5"></a>
### 5. 握手与实例初始化

<a id="sec-app-a-5-1"></a>
#### 5.1 `Describe` 与 `GetCapabilities`

`PluginControl.Describe`（由 `ServerSession` 提供）返回：

```text
plugin_id / plugin_type / package_version / protocol_version / storage_protocol_version
transport_protocol="grpc" / transport_version="1" / transport_security="mtls"
services=[...] / session_id
```

宿主逐项核对，并校验必需服务已在 `services` 中申报。`VerifyTransport` 在正式服务端固定返回 `verified=false`，仅用于轮换准备窗口内由宿主验证临时监听器。

`StorageInstance.GetCapabilities` 返回：

```text
plugin_id, version, storage_protocol_version="1",
drivers=[...], driver_caps={...},
config_schema_version=1, config_schema_sha256="<64-hex-sha256>"
```

* `drivers` 排序后必须与清单 `storage_type` 完全一致（当前清单只允许一个类型）。
* `storage_protocol_version` 必须等于清单声明值（当前仅 `"1"`）。
* `driver_caps` 为**信息性**字段（能力预览），宿主不会用它替换运行期能力；运行期能力以 `CreateInstanceResponse.caps` 为准。
* `config_schema_version` / `config_schema_sha256`（已启用双向强校验）：
  * 若清单未声明 `config_schema`（兼容旧版插件），二者必须返回 `0` 与 `""`；
  * 若清单声明了 `config_schema`，插件必须返回与包内 `config.schema.json` 原始字节（UTF-8、LF）一致的 `config_schema_version`（当前为 `1`）与 64 位小写十六进制 `config_schema_sha256`。宿主在启动握手与候选插件校验时会进行双向一致性比对，任一不一致或单边缺失均拒绝发布 `Ready`；
  * Go 插件通过 `ManagedPluginConfig.ConfigSchemaRaw`（`//go:embed`）自动完成校验与上报；跨语言插件应将同一份 LF 编码的 `config.schema.json` 嵌入或随包打包，并对其原始字节计算 SHA-256 填入响应。

<a id="sec-app-a-5-2"></a>
#### 5.2 `CreateInstance`

请求字段（`CreateInstanceRequest`）：

| 字段 | 说明 |
|---|---|
| `instance_handle` | 宿主生成的句柄；去空白后不能为空，否则 `InvalidArgument` |
| `driver_name` | 实例名（管理员命名，路由/副本引用） |
| `driver_type` | 驱动类型；去空白转小写，必须命中 `Builders` 中的键，否则 `Unsupported` |
| `root` | 驱动根前缀语义（对象存储前缀 / 网盘根目录） |
| `settings` | §4.5 的 `ConfigValue` 映射（含密钥明文），驱动不得写日志或包目录 |
| `binding_generation` / `runtime_generation` | 宿主绑定与运行代次，仅用于诊断/OAuth 租约 |
| `ephemeral` / `ttl_seconds` | 临时句柄及其 TTL（缺省 60 秒） |
| `oauth_callback` | `OAuthCallbackLease`（仅正式实例且会话具备回调能力时下发；见 §10） |

响应字段（`CreateInstanceResponse`）：

```text
instance_handle, driver_type, caps, optional,
multipart_strategy?, fragment_strategy?
```

服务端行为（Go SDK 已实现；跨语言实现需自行复刻）：

* `settings` 解码失败 → `InvalidArgument`。
* `driver_type` 不在 `Builders` 中 → `Unsupported`；`builder` 返回错误按其包装的哨兵映射（见 §9）。
* 重复 `handle` → 返回既有实例快照，本次新建驱动被关闭。
* 临时实例 + `oauth_callback` 非空 → `InvalidArgument`。
* 正式实例 `oauth_callback`：`callback_token` 必填；`endpoint` 必须与会话已认证的回调端点一致（地址规范化 + 服务端身份完全一致），否则以 `InvalidArgument`（`INVALID_ARGUMENT`，前置失败 `BEFORE_DRIVER`）拒绝。
* 实例被构建但插入失败/重复时，多余驱动实例必须关闭。服务关闭后新建实例返回 `CLOSED`（`Unavailable`）。
* `optional` 由服务端对 `Driver` 做接口断言得出：

| `optional` 字段 | 对应接口 | 结果端点 |
|---|---|---|
| `stream_putter` | `StreamPutter` | `PutObject` mode=`PUT_STREAM` |
| `multipart_uploader` | `MultipartUploader` | `StorageMultipart` |
| `fragment_uploader` | `FragmentUploader` | `StorageFragment` |
| `thumb_renderer` | `ThumbRenderer`（且 `AllowThumbRender` 不为 false） | `RenderThumbnail` |
| `sizer` | `Sizer` | `Size` |

**声明即实现**：宿主按 `optional` 静态选择代理暴露的 Go 接口集合（32 种组合）；标为 true 的能力必须真的实现，否则业务层走快路径后失败。未实现对应接口时，手动调用 RPC 返回 `Unsupported`（`Unimplemented`），`RenderThumbnail` 返回 `THUMB_UNSUPPORTED`。

**分片策略零 RPC**：`multipart_strategy` / `fragment_strategy` 由宿主缓存；宿主的 `MultipartPartSize` / `FragmentPartSize` 调用纯内存 `UploadStrategy.ComputePartSize`，不会再回到插件进程。

<a id="sec-app-a-5-3"></a>
#### 5.3 `CheckInstance` 与 `CloseInstance`

* `CheckInstance`：查找句柄（不存在返回 `INSTANCE_NOT_FOUND` + `BEFORE_DRIVER`），调用 `driver.Health(ctx)`，错误按 §9 映射。用于初始化后/运维期单独定位远端配置错误。
* `CloseInstance`：删除并关闭实例；**未知句柄幂等成功**（空响应），不报错。删除后该句柄的后续实例级请求返回 `INSTANCE_NOT_FOUND`。

---

<a id="sec-app-a-6"></a>
### 6. 数据面语义

<a id="sec-app-a-6-1"></a>
#### 6.1 单对象读写

| RPC | 宿主调用方式 | 插件必须做到 |
|---|---|---|
| `PutObject`（`mode=PUT_MODE_PUT`） | 客户端以 256 KiB chunk 流式发送；已知长度在 header 声明 `size`，未知长度时宿主先在 `storage.TempDir()` 暂存后以已知长度发送；空对象仍发送 header（`size=0` 或省略）后直接半关闭 | 按 header 的 `size` 读取正文（缺省为未知长度 `-1`），写完后对象整体可见；结束时服务端校验实际字节与声明一致并返回 `PutObjectResponse.size` |
| `PutObject`（`mode=PUT_MODE_PUT_STREAM`） | 仅当 `optional.stream_putter=true` 时使用；要求 header 显式提供 `size`；正文是不可回绕的连续流 | 不得为满足单次 PUT 而把全文落盘；按驱动自己的分片规则顺序写入 |
| `GetObject` | 一元请求携带 `instance_handle`、`key`、`offset`、`length`；响应流首帧固定为 header（空对象也先发 header），后续为 chunk | 严格遵守 `[offset, offset+length)`；`offset<0` 从头、`length<=0` 读到末尾；**先返回响应流（首帧 header）再流式写正文** |
| `Stat` | 只读元数据 | 返回 `ObjectInfo`；不存在必须返回 `os.ErrNotExist` 语义 |
| `Exists` | 存在性判断 | 不存在返回 `false, nil`，不要返回错误 |
| `DeleteObject` | 幂等删除 | 对象不存在时可返回成功或 `NOT_EXIST`（宿主均按成功处理）；不要返回 `Internal` |
| `RenderThumbnail` | `key`、`width`、`format` | 返回图片字节流；首帧 header 的 `content_type` 填 `format` |

`ObjectInfo` 字段：`key`、`size`、`mod_time_unix`（Unix **秒**）、`etag`（不可用时为空串）。

<a id="sec-app-a-6-2"></a>
#### 6.2 分片会话（S3 类：`MultipartUploader`）

* `MultipartPartSize(size)`：`size <= 0` 返回 `0` 表示不走可续传会话；否则返回本对象应使用的片大小。宿主按握手下发的 `multipart_strategy` 在本地计算，**不**再 RPC 调用该函数；插件仍需实现以提供桶策略参数并支持静态驱动/单测。
* `CreateMultipart`：创建远端会话返回 `upload_id`。宿主只在本地无有效会话记录时创建；插件应容忍同一对象存在多个未完成会话，并依赖 `upload_id` 精确恢复。
* `UploadPart`：client streaming，首帧 `UploadPartHeader`（`instance_handle`、`key`、`upload_id`、`part_number`、可选 `size`），后续 chunk；`part_number` 从 1 开始；响应 `etag`（不含首尾引号）。`size` 若提供，服务端必须校验实际字节数，不足/超长都判 `InvalidArgument`。
* `ListParts`：返回 `repeated UploadPart`（`number`、`etag`、`size`）；宿主使用 `NextPartNumber` 推导连续完成片的下一序号，插件无需自行计算。
* `CompleteMultipart` / `AbortMultipart`：重复 `Complete`（网络重试）建议在对象已存在且大小匹配时返回成功；`Abort` 对不存在会话建议返回成功。
* 会话已失效（远端 NoSuchUpload / 404）→ 返回 `ErrUploadSessionGone`（见 §9），宿主据此重建会话而非误判为空对象。

<a id="sec-app-a-6-3"></a>
#### 6.3 逐段续传（OneDrive / Google Drive 类：`FragmentUploader`）

* `CreateFragment` → `upload_url` 与 `expire_unix`（Unix 秒，0 表示未知）。`upload_url` 必须是插件可再次解析的稳定凭证（不要依赖进程内内存短 ID）。
* `QueryOffset`（请求带 `upload_url`）→ `next`（下一字节偏移）与 `expire_unix`。
* `UploadRange`：client streaming，首帧 `UploadRangeHeader`（`instance_handle`、`upload_url`、`start`、`end`、`total`），后续为原始字节 chunk。
  * `total >= 0`、`start >= 0`、`start <= end < total`，否则 `InvalidArgument`。
  * 期望字节数 `want = end - start + 1`；服务端将整个区间的 chunk **在内存中累积**（不是 gRPC 单帧；每帧仍受 4 MiB 上限约束，宿主客户端按 256 KiB 分帧）后再调用 `PutFragmentRange`。
  * 区间上限由实例分片策略决定：`max(default_part_size, min_part_size, max_part_size)`，无策略或超过硬上限时封顶 **1 GiB**（`MaxFragmentBytes`）；超限返回 `InvalidArgument` 并附带 `PluginError.field = "fragment_size"`。
  * 字节数必须恰好等于 `want`（超出或不足均 `InvalidArgument`）；响应 `done`（整个对象完成）与 `expire_unix`。
* `AbortFragment`（请求带 `upload_url`）：中止会话；不存在时建议幂等成功。
* 分片对齐由驱动保证（如 OneDrive 320 KiB、Google Drive 256 KiB）；宿主不替驱动对齐。会话过期或不存在按 §9 返回对应原因，宿主会重建。

<a id="sec-app-a-6-4"></a>
#### 6.4 服务端缩略图（`ThumbRenderer`）

* 仅在实例响应 `optional.thumb_renderer == true` 时，宿主才会调用 `RenderThumbnail`。
* 返回原始图片字节流；`format` 形如 `avif` / `webp` / `jpg`，首帧 header 的 `content_type` 填 `format`。
* 超出同步渲染上限 → `ErrThumbTooLarge`（`ResourceExhausted` + `THUMB_TOO_LARGE`），宿主回退本地生成并只记录原因。
* 不具备渲染能力 → 不要声明该能力；若运行期无法渲染，返回 `ErrThumbUnsupported`（`Unimplemented` + `THUMB_UNSUPPORTED`），宿主静默回退本地生成。
* 其它渲染失败（Unauthenticated/5xx 等）宿主也会回退本地生成，但会打印原因日志；不要把「正常的不可渲染」做成 500 噪音。
* 缩略图**永远落本地缓存**，插件只需返回字节，不要尝试写入宿主缓存目录。

<a id="sec-app-a-6-5"></a>
#### 6.5 候选实例的只读性

`ephemeral=true` 的实例会被用于：构造驱动并执行 `CheckInstance`、对既有对象抽样 `Stat`、校验未完成的 `Multipart` / `Fragment` 会话能否沿用。因此临时实例的构造与健康检查必须**无写入副作用**；需要预热的驱动应在首次真实写入时才创建远端目录/桶内前缀。

---

<a id="sec-app-a-7"></a>
### 7. 流式帧协议与 protobuf 契约

<a id="sec-app-a-7-1"></a>
#### 7.1 帧结构与规则

流式 RPC 全部使用 `oneof frame { XxxHeader header = 1; bytes chunk = 2; }`：

| RPC | 帧消息 | 首帧 | 后续帧 | 结束方式 |
|---|---|---|---|---|
| `PutObject` | `PutObjectRequest` | 必须为 `PutObjectHeader`（且只能出现一次） | 仅允许 `chunk` | 客户端半关闭（`CloseAndRecv`）→ 服务端返回 `PutObjectResponse` |
| `UploadPart` | `UploadPartRequest` | 必须为 `UploadPartHeader` | 仅允许 `chunk` | 同上 → `UploadPartResponse` |
| `UploadRange` | `UploadRangeRequest` | 必须为 `UploadRangeHeader` | 仅允许 `chunk` | 同上 → `UploadRangeResponse` |
| `GetObject` | `GetObjectResponse` | 服务端固定先发 `GetObjectHeader`（空对象也先发） | 仅允许 `chunk` | 服务端正常返回 → 客户端读到流 EOF |
| `RenderThumbnail` | `GetObjectResponse` | 服务端固定先发 `GetObjectHeader`（`content_type=format`） | 仅允许 `chunk` | 同上 |

规则：

* 首帧缺失 header、重复 header、在 header 之前出现 chunk，或已声明长度但实际发送字节数少于/多于声明值，均返回 `InvalidArgument`。
* `size` 语义：`PutObjectHeader.size` / `UploadPartHeader.size` 为 `optional int64`；缺省表示未知长度（`-1`，仅普通 `PUT` 允许省略），显式 `0` 表示空对象，负数非法。`PUT_MODE_PUT_STREAM` 必须显式提供 `size`。
* 流式写入的副作用标注：服务端把收到的字节交给驱动。**只要驱动已经消费过任何字节（`count > 0`）后再失败，或收尾 drain 阶段失败**，服务端会把错误与 `ErrPostCommit`、`ErrSideEffectUncertain` 连接并以 `Stage = AFTER_DRIVER` + `side_effect_uncertain = true` 返回；若尚未消费任何字节就失败，则保留原始错误（可能 `BEFORE_DRIVER`）。驱动自身不应在方法内部取消远端会话（瞬时失败交给上层重试/续传）。
* 客户端流结束边界：宿主生成客户端在 `stream.Send` 返回 `io.EOF` 时会调用 `CloseAndRecv()` 取回真实 gRPC 状态（见 `decodeSendError`）；因此插件服务端应通过**非 OK 的 gRPC status + `PluginError` 详情**表达失败，不要依赖连接中断。若客户端收到首帧 header 以外的帧、或响应缺少 header，宿主归类为 `ErrPluginUnavailable`（协议违例）。
* chunk 建议大小：宿主两端统一 **256 KiB**（`UploadChunkSize` / `TransferChunkSize`）；自定义实现的插件必须保证单个 `bytes` 字段加上 protobuf 开销不超过 **4 MiB** 上限，否则 gRPC 会以 `ResourceExhausted` 拒绝整条消息（该裸状态会被宿主视为插件不可用，见 §9.4）。

<a id="sec-app-a-7-2"></a>
#### 7.2 protobuf 契约与序列化要点

* 协议定义位于 [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) 与 [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)，Go 生成代码位于 `src/proto/plugin/{storage,common}/v1/*.pb.go`。
* 线上**只有 protobuf 二进制**；不再存在 JSON 结构体字段名（旧 Wire JSON）兼容问题。
* 枚举零值非法并要求显式填写：`PutMode`（`PUT_MODE_UNSPECIFIED` 被拒）、`OAuthUpdateAction`、`CallbackVerifyScope`、`BootstrapAction` 等。
* `ConfigValue` 保留显式 `null`（`EXPLICIT_NULL_VALUE`）与 64 位整数精度；`TokenSnapshot.expires_in` / `ext_expires_in` 为 `int32`，`acquired_at_unix` 为 `int64`；`ObjectInfo.mod_time_unix` 为 Unix 秒；`UploadPart` 含 `number`/`etag`/`size`。
* 错误不使用 JSON 错误体，而是标准 gRPC `status` + `commonv1.PluginError` 详情（见 §9）。跨语言（或直接手写 gRPC 服务端）必须附带该详情，不能只返回状态码。
* 历史 HTTP 原型（`plugin_server.go` 的 `PluginServer`、`plugin_protocol.go` 中的旧 `WireError` 字符串常量）仍在仓库供历史单元测试使用，但 `RunManagedPlugin` 与新宿主都不再使用它们；新插件不得实现 REST 端点。

---

<a id="sec-app-a-8"></a>
### 8. 可选能力与分片策略

<a id="sec-app-a-8-1"></a>
#### 8.1 能力位（`Caps`）

| 字段 | 含义 | 缺失时的宿主行为 |
|---|---|---|
| `range_read` | 底层能高效区间读 | 仍会传 `offset`，由驱动内部落地后定位（上层不做分支） |
| `append` | 支持追加写 | 追加退化为「读全量 + 重写」 |
| `atomic_move` | 支持原子改名 | HLS 切片落盘改为「直接写目标 key」 |
| `local_path` | 对象本身是本地文件，可把真实路径交给 vips / ffmpeg | `false` 时必须能 `Materialize` 出本地文件 |

**插件驱动的 `LocalPath` 必须为 `false`**（远端对象不可能是本地路径）；本地目录语义只属于宿主内置 `local` 与 WebDAV 本地目录适配。

<a id="sec-app-a-8-2"></a>
#### 8.2 可选接口与宿主包装

| 接口 | 方法 | RPC |
|---|---|---|
| `StreamPutter` | `PutStream` | `PutObject`（`mode=PUT_MODE_PUT_STREAM`） |
| `MultipartUploader` | `MultipartPartSize` / `CreateMultipart` / `UploadMultipartPart` / `ListMultipartParts` / `CompleteMultipart` / `AbortMultipart` | `StorageMultipart` 各 RPC |
| `FragmentUploader` | `FragmentPartSize` / `CreateFragmentSession` / `QueryFragmentOffset` / `PutFragmentRange` / `AbortFragmentSession` | `StorageFragment` 各 RPC |
| `ThumbRenderer` | `RenderThumb` | `RenderThumbnail` |
| `Sizer` | `Size` | `Size` |

宿主 `WrapPluginProxy` 依据 `optional` 快照生成 32 种静态接口组合。`MultipartPartSize` / `FragmentPartSize` **只**由宿主按策略在本地计算，不走 RPC；插件仍需实现它们以提供构建期策略并支持静态驱动与单元测试。

<a id="sec-app-a-8-3"></a>
#### 8.3 分片策略字段

| 字段 | 含义 | 示例 |
|---|---|---|
| `algorithm` | 策略版本标识 | `s3_v1` / `onedrive_v1` / `googledrive_v1` |
| `simple_upload_max_size` | ≤ 该阈值时不走续传会话（返回 0） | OneDrive `4 MiB` |
| `default_part_size` | 默认片大小 | S3 `16 MiB` |
| `min_part_size` / `max_part_size` | 片大小上下界 | S3 `5 MiB` / `5 GiB` |
| `alignment` | 对齐粒度 | OneDrive `320 KiB`、Google Drive `256 KiB` |
| `max_parts` | 最大片数 | S3 `10000` |

宿主 `ComputePartSize` 的顺序是：阈值短路 → 取默认值 → 按 `max_parts` 放大 → 抬到 `min_part_size` → 按 `alignment` 向上取整 → 压到 `max_part_size`（并按对齐向下取整）。

与传输相关的上限：

* **单条 gRPC 消息**上限为 4 MiB（含 protobuf 字段开销）；宿主客户端按 256 KiB 切帧，因此策略中的片大小不受单消息上限约束，但自定义客户端实现必须保证自己发送的每个 `chunk` 帧小于 4 MiB。
* **单次 `UploadRange` 整段数据**会在插件服务端内存中完整累积后再交给 `PutFragmentRange`；允许的最大区间为 `max(default_part_size, min_part_size, max_part_size)`，其中未设置的字段按 `0` 参与计算；若结果为 `0` 或超过硬上限 `1 GiB`，则按 `1 GiB` 处理。超出会被 `InvalidArgument`（`field=fragment_size`）拒绝。请据此设置合理分片大小，避免单次区间过大导致内存压力。

---

<a id="sec-app-a-9"></a>
### 9. 错误模型

<a id="sec-app-a-9-1"></a>
#### 9.1 线上错误结构

失败通过 gRPC `status` 返回，并**必须**在详情中附带 `commonv1.PluginError`：

| `PluginError` 字段 | 说明 |
|---|---|
| `reason` | 稳定业务原因（`ErrorReason` 枚举，零值 `UNSPECIFIED` 禁止） |
| `message` | 脱敏摘要，可直接展示；最长 512 字节；禁止包含密钥、令牌、签名 URL 或配置正文 |
| `stage` | `EXECUTION_STAGE_UNSPECIFIED` / `BEFORE_DRIVER` / `AFTER_DRIVER` |
| `side_effect_uncertain` | 流式写入可能已在远端产生副作用 |
| `field` | 字段级错误时的配置/请求字段路径（如 `fragment_size`、自定义配置键） |

Go 插件通常只需返回包装了 `storage` 哨兵的错误；`GRPCPluginServer` 的 `PluginStatusError` 负责转换为携带详情的 status：

* `ErrNotExist`、`ErrUnsupported`、`ErrThumbUnsupported`、`ErrThumbTooLarge`、`remote.ErrUnreachable`、`ErrClosed`、`context.Canceled`、`context.DeadlineExceeded`、`ErrUploadSessionGone`、`ErrInstancePendingAuth`、`ErrInvalidRequest` 按表映射；
* 自定义 `*WireCodedError`（如 `invalid_argument`、`conflict`、`unauthorized`、`permission_denied`）按 `Code` 映射；若同时设置了 `Field`，`PluginStatusError` 会一并写入 `PluginError.Field`；
* `PluginFieldError`（可直接构造或 `storage.FieldError(field, err)`）把 `Field` 写入详情；
* 其余错误统一 `ERROR_REASON_INTERNAL` + `codes.Internal`。

<a id="sec-app-a-9-2"></a>
#### 9.2 映射表

| `ErrorReason` | gRPC 状态码 | 宿主哨兵（`errors.Is`） | 含义 |
|---|---|---|---|
| `NOT_EXIST` | `NotFound` | `ErrNotExist`（`os.ErrNotExist`） | 对象不存在 |
| `INSTANCE_NOT_FOUND` | `FailedPrecondition` | `ErrInstanceNotFound` | 实例句柄不存在（触发宿主重初始化） |
| `UPLOAD_SESSION_GONE` | `FailedPrecondition` | `ErrUploadSessionGone` | 上传会话已失效，需重建 |
| `PENDING_AUTH` | `FailedPrecondition` | `ErrInstancePendingAuth` | OAuth 网盘未完成授权 |
| `THUMB_TOO_LARGE` | `ResourceExhausted` | `ErrThumbTooLarge` | 超出同步渲染上限（宿主回退本地） |
| `THUMB_UNSUPPORTED` | `Unimplemented` | `ErrThumbUnsupported` | 不具备服务端渲染（宿主静默回退本地） |
| `UNSUPPORTED` | `Unimplemented` | `ErrUnsupported` | 不支持该操作/能力 |
| `BACKEND_UNREACHABLE` | `Unavailable` | `remote.ErrUnreachable` | **远端后端**不可达（非插件进程不可达） |
| `CLOSED` | `Unavailable` | `ErrClosed` | 驱动/连接已释放 |
| `CANCELED` | `Canceled` | `context.Canceled` | 客户端取消 |
| `DEADLINE_EXCEEDED` | `DeadlineExceeded` | `context.DeadlineExceeded` | 超时 |
| `INVALID_ARGUMENT` | `InvalidArgument` | —（`WireCodedError` code=`invalid_argument`） | 参数/请求/能力非法 |
| `CONFLICT` | `Aborted` | —（`conflict`） | 状态冲突 |
| `UNAUTHORIZED` | `Unauthenticated`（权限细分使用 `PermissionDenied`） | —（`unauthorized` / `permission_denied`） | 未认证 / 无权限 |
| `INTERNAL` | `Internal` | —（`internal`） | 其他内部错误 |
| `UNSPECIFIED` | — | — | 禁止下发；宿主视为无业务详情 |

<a id="sec-app-a-9-3"></a>
#### 9.3 `Stage`、字段定位与副作用语义

* `PluginStatusError` 的 `stage` 计算规则：
  * 错误链包含 `ErrSideEffectUncertain` 或 `ErrPostCommit` → `AFTER_DRIVER`，并置 `side_effect_uncertain=true`（仅当包含 `ErrSideEffectUncertain`）。
  * 否则若包含 `ErrPreCommit`，或映射后的 `reason == INVALID_ARGUMENT` → `BEFORE_DRIVER`。
  * 其余保持 `UNSPECIFIED`。
* 服务端对「调用驱动前的校验」自动包装：未知句柄为 `ErrPreCommit + ErrInstanceNotFound`；空句柄/类型、非法 `put mode`、重复 header、声明长度不符等均为 `INVALID_ARGUMENT`（自动 `BEFORE_DRIVER`）。
* 流式写入（`PutObject` / `UploadPart`）若驱动已消费字节后失败或 drain 校验失败，服务端返回 `errors.Join(err, ErrPostCommit, ErrSideEffectUncertain)` → `AFTER_DRIVER` 且 `side_effect_uncertain=true`。**宿主不会把此类失败当成可安全重试的前置失败**；机械层重试判定看 `Stage`（见 §9.5），上层业务也会据此认为远端可能已产生副作用。
* 驱动配置校验希望定位表单字段时返回 `storage.FieldError("settings.endpoint", err)`（或带 `Field` 的 `&storage.WireCodedError{Code: storage.WireErrInvalidArgument, Field: "settings.endpoint", Message: "..."}` / `&PluginFieldError{}`）；在 `CreateInstance` 或 `CheckInstance`（`Health`）阶段返回带非空 `Field` 的错误时，宿主在 `PUT /storage/drivers/:name` 与 `POST /storage/drivers/:name/testconfig` 均会统一映射为 HTTP `400 InvalidSetting`（携带 `Code`/`Field`/`Rule`/`Detail`）。
* 驱动若返回 `ErrPostCommit`/`ErrSideEffectUncertain`（例如自身已完成远端写入但本地收尾失败），应显式包装，避免被当作前置失败重试。

<a id="sec-app-a-9-4"></a>
#### 9.4 裸状态码与缺失详情（重要）

`DecodePluginError` 在**未找到 `PluginError` 详情或 `reason == UNSPECIFIED`** 时按状态码兜底：

| 裸状态码 | 宿主归类 |
|---|---|
| `NotFound` | `ErrNotExist` |
| `Canceled` / `DeadlineExceeded` | 对应上下文错误 |
| `Unauthenticated` | `WireCodedError{unauthorized}` |
| `PermissionDenied` | `WireCodedError{permission_denied}` |
| `Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted` | **`ErrPluginUnavailable`**（视为服务缺失/传输或限额问题，**不得**冒充业务错误） |
| 其他 | `WireCodedError{internal}` |

因此跨语言实现或直接手写 gRPC 服务端**必须**附带 `PluginError` 详情；Go 插件不要绕过 `PluginStatusError` 直接返回 `status.Error(...)`，否则 `Unsupported` 会变成「插件不可用」、`BACKEND_UNREACHABLE` 会无法被副本回退识别等。

同样，**不要用 `Unavailable` 表示插件内部故障**（`Internal` 才是内部错误）。`BACKEND_UNREACHABLE`（`Unavailable` + `reason=BACKEND_UNREACHABLE`）专指插件到远端后端不可达，用于触发副本回退与延后晋升。生命周期类哨兵（`ErrPluginStarting` / `ErrPluginOffline` / `ErrPluginUnavailable` / `ErrPluginPolicyBlocked` / `ErrPluginDraining` / `ErrInstanceNotFound` / `ErrInstancePendingAuth`）被 `IsDeferrableError` 识别为可延后，不计入 30 分钟失败冷却。

`ErrNotExist` 必须是 `os.ErrNotExist` 语义；返回自造字符串错误会被映射成 `Internal`，导致「文件不存在」被当成故障。

<a id="sec-app-a-9-5"></a>
#### 9.5 重试与幂等

宿主通过 `grpcCall(ctx, replayable, fn)` 统一处理「调用驱动前的句柄缺失」：仅当错误满足 `errors.Is(err, ErrInstanceNotFound)` 且 `Stage` 不是 `AFTER_DRIVER`（`BEFORE_DRIVER` 或 `UNSPECIFIED`；无类型化元信息时保守允许）时，执行 singleflight 重建并**重试一次**。

| RPC | 宿主是否可能因 `instance_not_found`（前置）自动重试一次 |
|---|---|
| `CheckInstance`（Health）、`Stat`、`Exists`、`Size`、`DeleteObject`、`CreateMultipart`、`ListParts`、`CompleteMultipart`、`AbortMultipart`、`CreateFragment`、`QueryOffset`、`AbortFragment`、`UploadRange` | **是**（`replayable=true`；区间数据已在宿主机内存中，可重发） |
| `GetObject`、`RenderThumbnail` | **是**（仅在首帧/响应流建立前、尚未向业务层交出读取器时） |
| `PutObject`（普通 `PUT`） | 仅当宿主持有可回绕的临时文件（**未知长度** `Put` 先暂存）时重试一次；已知长度直传不重试 |
| `PutObject`（`PUT_MODE_PUT_STREAM`）、`UploadPart` | **否**（正文是不可回绕的流，`replayable=false`） |

因此所有会被重试的 RPC 都应尽量幂等：

| RPC | 建议 |
|---|---|
| `CompleteMultipart` | 目标对象已存在且大小匹配时返回成功 |
| `AbortMultipart` / `AbortFragment` | 会话不存在时返回成功 |
| `DeleteObject` | 对象不存在时返回成功或 `NOT_EXIST`（宿主均视为成功） |
| `CreateMultipart` / `CreateFragment` | 允许重复创建新会话（宿主以本地会话表去重；旧会话由 abort 或 TTL 清理） |
| `UploadRange` | 按 `[start,end]` 幂等覆盖写入；同一区间重复上传不得产生重复数据或长度错误 |
| `GetObject` / `RenderThumbnail` 长流 | RPC 只可能在尚未返回首帧 header 前被重试；已开始流式写正文后的中断由业务层按 Range 续读 |

---

<a id="sec-app-a-10"></a>
### 10. OAuth 回环写回与主动推送

仅 OAuth 类驱动（OneDrive / Google Drive 及同类）需要。当前宿主只为驱动类型 `onedrive` 与 `googledrive` 在会话启动时启用回调客户端凭据（`driversNeedCallback`）；新增 OAuth 驱动类型需在宿主侧补充该开关以及授权、回调与持久化支持。

<a id="sec-app-a-10-1"></a>
#### 10.1 回调租约与传输

* 共享回调监听器是由宿主启动的**回环 mTLS gRPC 服务**（`HostOAuth`），不是 HTTP 回调。每个插件会话在 `INIT` 启动帧中按需获得独立的 `callback_client_credential`（角色 `callback-client`）与 `callback_endpoint`（地址、服务端身份 `callback-server`、信任根 PEM）。共享监听器为每个会话登记独立根与代次，首次写回时绑定会话身份。
* 正式实例的 `CreateInstanceRequest.oauth_callback` 为 `OAuthCallbackLease`：

| 字段 | 说明 |
|---|---|
| `callback_token` | 宿主生成的租约令牌（必填，非空） |
| `auth_generation` / `token_version` | 授权代次与令牌版本 |
| `endpoint` | `commonv1.CallbackEndpoint`，必须与会话已认证的回调端点一致（地址 + 服务端身份），否则 `CreateInstance` 以 `InvalidArgument`（`INVALID_ARGUMENT`，`BEFORE_DRIVER`）拒绝 |

* **临时实例（`ephemeral=true`）永不下发租约**；服务端收到即拒绝。候选探测也不下发 `refresh_token`。
* 插件侧 Go SDK：构建函数中使用 `storage.NewPluginOAuthWriteback(pluginID, req, nil)`（参考 `src/cmd/storage-plugin-onedrive/main.go`），`GRPCPluginServer` 会把会话的 mTLS 回调通道注入 `req.CallbackWriter`。若绕过 SDK 且仅有裸回环地址（无 scheme）而没有 `CallbackWriter`，写回会返回 `ErrOAuthWritebackRequiresGRPC`，**禁止**回落到 HTTP。
* Go 插件**无需手写**回调客户端拨号、证书轮换或信任集更新；`plugintransport.ServerSession` 已处理 `ROTATE_*` / `UPDATE_CALLBACK_TRUST` 帧并在收到后执行只读 `VerifyCallback` 探测（探测失败只记录诊断，宿主依据记录决定是否继续切换）。

<a id="sec-app-a-10-2"></a>
#### 10.2 写回 RPC（`HostOAuth.PersistToken`）

刷新令牌后必须**先写回、再发布**（persist-before-publish）。写回经 `HostOAuth.PersistToken`（mTLS，使用会话专属 `callback-client` 凭据）：

请求 `PersistTokenRequest`：

```text
plugin_id, runtime_generation, instance_handle, driver_name,
binding_generation, auth_generation, token_version,
update_id, callback_token, token(TokenSnapshot)
```

响应 `PersistTokenResponse`：`accepted`、`token_version`。

宿主按以下顺序逐项校验，全部通过后才写盘并将 `token_version` 递增 1，返回 `accepted=true, token_version=<new>`：

1. `callback_token` 必须命中活跃租约（常量时间比较）；
2. `plugin_id` 必须与客户端证书身份一致；
3. `runtime_generation`、`instance_handle`、`driver_name`、`binding_generation` 必须与租约记录一致；
4. 租约首次写回时绑定当前会话，后续只允许同一会话继续写回；
5. 租约必须仍是该实例的活跃租约，且句柄与运行代次匹配；
6. `auth_generation` 必须等于当前授权代次；
7. **幂等重放**：同一租约内收到相同 `update_id` 时，直接返回已提交的 `token_version`；
8. `token_version` 必须等于当前版本。

错误映射（gRPC 状态码）：

| 宿主内部错误码 | gRPC 状态码 | 含义 |
|---|---|---|
| `invalid_token` | `Unauthenticated` | 租约令牌无效 |
| `session_mismatch` | `PermissionDenied` | 租约已绑定到其它会话或证书身份不符 |
| `stale_generation` / `stale_handle` / `stale_auth_generation` / `stale_token_version` | `FailedPrecondition` | 旧代次/旧句柄/授权代次过期/版本冲突 |
| `invalid_payload`（含缺 `update_id`、缺 `access_token`） | `InvalidArgument` | 载荷字段缺失 |
| `persist_failed` 或宿主内部 5xx | `Internal` | 落盘失败 |
| 其他 | `Aborted` | 通用拒绝 |

插件写回客户端（`PluginOAuthWriteback.PersistBeforePublish`）的重试规则：

* 每次刷新生成唯一 `update_id`；对同一次写回最多尝试 3 次（第 2/3 次前分别等待 150ms×attempt），**重试必须复用同一个 `update_id`**。
* **可重试**（白名单）：`Unavailable`、`DeadlineExceeded`、`Internal`、`ResourceExhausted`。
* **明确拒绝，立即中止且不得发布新令牌**：`Unauthenticated`、`PermissionDenied`、`InvalidArgument`、`FailedPrecondition`、`Aborted`、`OAuthWritebackRejected`，以及 `ErrOAuthWritebackRequiresGRPC` / `ErrSessionClosed` / `ErrCallbackNotConfigured` 等本地致命错误。
* 未收到成功应答（含上下文取消）视为未持久化，不得把新令牌用于后续请求。

<a id="sec-app-a-10-3"></a>
#### 10.3 宿主主动推送（`StorageOAuth.PushTokenUpdate`）

宿主在用户重新授权或清除凭据时调用 `StorageOAuth.PushTokenUpdate`：

```text
instance_handle, action(REFRESH|CLEAR), auth_generation, token_version, token?
```

* 动作枚举零值 `UNSPECIFIED` 被拒绝（`InvalidArgument`）。
* 驱动实现 `PluginOAuthUpdater.ApplyOAuthUpdate` 后才会被调用；未实现时插件仍返回成功（空操作语义）。
* 插件必须先做**乱序与动作冲突拒绝**：`auth_generation` 更小的推送、同代次下 `token_version` 更小的推送、同代次同版本但动作不同（`refresh` vs `clear`）均视为冲突，**必须返回冲突错误而不得静默成功**——即返回 `&storage.WireCodedError{Code: storage.WireErrConflict}`（经 `PluginStatusError` 编码为 `ERROR_REASON_CONFLICT` + gRPC `Aborted`）。参考驱动在 `storage.IsStaleOAuthPush` 或 `PluginOAuthWriteback.TryAdvanceFromHostPush` 失败时都返回该冲突错误。
* `action=clear` 时必须清空内存令牌与刷新状态。宿主在发送 `clear` 前会先置代理门控，因此对外表现为 `pending_auth`；内置参考驱动在清空后读写时返回包内 `ErrTokenUnavailable`，`PENDING_AUTH` 语义由宿主门控承担。新驱动建议在清空后额外返回 `ErrInstancePendingAuth`（`PENDING_AUTH` + `FailedPrecondition`）作为纵深防御；重启后以宿主最新快照重建实例。
* 推送会推进授权代次/令牌版本，宿主此时拒绝旧会话迟到写回的 `stale_auth_generation` / `stale_token_version`。

<a id="sec-app-a-10-4"></a>
#### 10.4 禁止事项

* 不得把 `refresh_token` 交由候选临时实例使用或写回。
* 不得在插件进程上暴露 OAuth 回调监听器；回调服务只存在于宿主共享 mTLS 监听器。
* 不得自行持久化令牌到包目录；令牌持久化归宿主（`[storage.drivers.<name>.settings]`）。
* 不得在未收到 `PersistToken` 成功确认前发布新令牌快照。
* 不得把私钥、证书材料、`callback_token` 或会话令牌写入日志/错误消息。

---

<a id="sec-app-a-11"></a>
### 11. 并发、流式与资源约束

1. **单消息上限**：gRPC 收发单条消息上限 4 MiB（`plugintransport.MaxMessageSize`）。宿主客户端按 256 KiB 分块发送上传、服务端按 256 KiB 分块发送下载/缩略图；自定义实现的插件必须让每个 `chunk` 帧（含 protobuf 开销）显著低于 4 MiB，否则会被 gRPC 以裸 `ResourceExhausted` 拒绝（宿主归类 `ErrPluginUnavailable`）。
2. **连接参数**：keepalive 时间 30s / 超时 10s / 服务端最小 ping 间隔 10s 且允许无活跃流时 ping；流控初始窗口 1 MiB、连接窗口 16 MiB。宿主回环拨号禁用环境代理。
3. **流控与背压**：`PutObject` / `UploadPart` / `UploadRange` 服务端边收边处理（`UploadRange` 例外：整段累积在内存后调用驱动）；`GetObject` / `RenderThumbnail` 先返回 header 帧再流式写正文。插件不得先把整个对象读入内存再返回（大文件 GB 级）。
4. **取消与超时**：所有 RPC 必须尊重 `stream.Context()` / `ctx`；客户端关闭下载流会取消 RPC，服务端应尽快释放远端读取器。取消/超时映射 `CANCELED` / `DEADLINE_EXCEEDED`，不得吞掉 `context.Canceled`。
5. **在途跟踪与排空**：宿主按代理读取器 `Close()` 释放在途计数；换绑/升级/策略吊销时先排空在途请求，超时后 `ForceCancel`（取消根上下文，所有在途 RPC 立即取消）。插件不得挂起不响应取消的调用。
6. **并发**：同一实例的并发调用必须安全；除会话映射外，不要在实例上持有跨请求可变状态。
7. **内存与磁盘**：
   * 普通未知长度 `Put` 由宿主暂存到 `storage.TempDir()`；`PUT_MODE_PUT_STREAM` 由插件按自己的分片规则流式处理，**禁止**整份落盘/驻留内存。
   * `UploadRange` 单次区间在插件服务端内存中完整累积（`want = end-start+1`），允许上限为策略最大值（见 §6.3）且硬上限 1 GiB；应按策略切分区间，避免大区间内存压力。
   * 控制类 RPC（`settings` 等）同样受 4 MiB 单消息上限约束。
8. **数据与配置大小**：`settings` 中敏感值不写入日志；禁止在错误 `message` 中返回配置正文或证书材料。

---

<a id="sec-app-a-12"></a>
### 12. 打包、注册与接入

<a id="sec-app-a-12-1"></a>
#### 12.1 构建与自检

目标是将插件编译为独立可执行文件，并运行一次 `--check` 确认自检通过。存储插件不依赖宿主的 CGO（`ffmpeg` / `magick` / `vips`），推荐关闭 CGO 做纯静态编译：

- **Linux / macOS**：

```sh
CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o storage-plugin-<type> ./src/cmd/storage-plugin-<type>
./storage-plugin-<type> --check
```

- **Windows（PowerShell）**：

```powershell
$env:CGO_ENABLED = "0"
go build -trimpath -ldflags "-s -w" -o storage-plugin-<type>.exe ./src/cmd/storage-plugin-<type>
.\storage-plugin-<type>.exe --check
```

* `--check` 必须退出码为 `0` 且输出（声明 `ConfigSchemaRaw` 时带 `config_schema_version=1`）：

```text
ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

* `--check` 不读取 stdin、不监听端口、不访问远端。
* 需要多平台发布时逐平台交叉编译（如 `GOOS=linux GOARCH=amd64`），并在对应平台完成进程树回收与真实插件进程测试后再在 Manifest 的 `compatibility` 中声明。
* 独立仓库开发的模块接入见 §1.1。

<a id="sec-app-a-12-2"></a>
#### 12.2 ZIP 包

* 允许顶层带一层目录；包内必须包含 `manifest.json`，且可执行文件路径与 `runtime.command` 一致（相对包根解析）；声明了 `config_schema` 的包必须一并将对应的 UTF-8 LF 文件打入包内相对路径，且与二进制编译期内嵌字节 100% 一致。
* 下载与解压总量上限 **512 MiB**，条目上限 **10,000**；禁止符号链接、绝对路径与目录穿越。
* 安装暂存阶段宿主会执行 `LoadManifestConfigSchema` 强校验（缺失、越界、符号链接、超 32 KiB 或非法 Schema 均在替换旧版本前拒绝）；升级覆盖旧 Catalog 记录前，宿主会自动将旧版 Schema 保护快照原子回填至存量绑定实例。
* 包内 `manifest.json` 的 `id` / `type` / `version` / `mode` / `storage_type` / `storage_protocol_version` / `transport` 必须与 Registry 目录版本记录一致（`storage_type` 按规范化集合比较，协议版本按去空白字符串比较，`transport` 按规范化字段比较），否则安装以 `IdentityMismatchError` 拒绝。
* 当目录或包内任一方声明 `transport` 时，安装暂存阶段执行严格校验：必须为 `grpc`/`1`/`mtls`，`runtime.args` 必须含 `--bootstrap-stdin` 与 `${PORT}` 且无旧 REST 参数，`compatibility.min_service_version` 必须 `>= 1.5.0`，`health.path` 必须为空；并且目录制品 `min_service_version` 必须与包内 `compatibility.min_service_version` 一致。若目录与包内**双方都未声明** `transport`（历史 REST 原型包），过渡期暂放行，但新插件禁止依赖此路径。

<a id="sec-app-a-12-3"></a>
#### 12.3 Registry 版本记录

在签名 `catalog.json` 中，`type == "Storage"` 的版本必须声明版本级元数据（当前 `transport` 在过渡期允许历史版本缺失，新发布版本必须声明；REST 下线后转必填）：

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
      "commit_sha": "<40 位小写十六进制>",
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
          "sha256": "<64 个十六进制字符的小写 SHA-256>"
        }
      ]
    }
  ]
}
```

要点：

* `storage_type` 必须恰好一个规范化类型，禁止 `"local"`；`storage_protocol_version` 当前仅为 `"1"`；二者只能出现在 Storage 版本上。
* `transport` 仅允许出现在 `managed` 版本上，三者必须非空（规范化去空白/小写），支持的值为 `grpc`/`1`/`mtls`；声明当前支持的 `grpc/1/mtls` 时，每条制品必须显式声明 `min_service_version >= 1.5.0`（`null`/`""` 不接受），且与包内 `compatibility.min_service_version` 一致。
* 当前 Managed 仅支持 `Storage`；非 Storage 的 `managed` 版本在兼容评估阶段返回 `ErrManagedNonStorage` 并标记不可安装。
* 未声明 `transport` 的历史 Managed 版本在过渡期按 REST 原型解析（新插件禁止沿用）；目录解析对结构合法的未来协议版本保持前向兼容，但运行时标记 `Compatible: false` 不可安装。
* 每条制品必须显式声明 `min_service_version` 与 `max_service_version`（无界写 `null` 或 `""`）；`download_url` 使用 `https://github.com/{owner}/{repo}/releases/download/v{version}/{file}` 且查询串为空；`file` 必须是纯文件名且以 `.zip` 结尾。
* `managed` 插件**禁止**用 `os: "any"` 泛化（`any` 只能搭配 `arch: "any"` 且仅适用于 `external`）；同一 `version` 下同一 `os`/`arch` 的制品主机版本区间不得重叠；`size` 必须 `> 0` 且不超过 512 MiB。
* 发布后按 TUF 规范签名 `catalog.json` / `revocations.json`（可选 `icons/...`）。

<a id="sec-app-a-12-4"></a>
#### 12.4 安装与启用

1. `POST /appstore/registry/refresh` → 轮询 `GET /appstore/registry/status` 至 `refreshing: false`；
2. `GET /appstore/expands/{id}` 读取 `Data.selected.Version` 与 `artifactSha256`；
3. `POST /appstore/expands/{id}/install`，正文 `{"version":"1.0.0","artifactSha256":"<64 hex>"}`；暂存阶段执行 Manifest/transport 校验与 `--check` 预检；
4. **首次安装 `Storage` 插件默认 `activated == false` 且不会自动启动**，必须在扩展管理中启用（`PATCH /appstore/expand/active`）；
5. 等待进入 `ready`（`GET /appstore/expand/status`）：托管 gRPC 会话只有在 `Describe`、`Health`、`GetCapabilities` 全部通过后才发布 `Ready`。

本地开发联调可跳过 Registry：把包解压到 `<app_dir>/expand/<id>/`（目录名必须等于 `manifest.id`），由服务启动扫描导入后同样需要显式启用；Storage 不支持手工反向注册。

<a id="sec-app-a-12-5"></a>
#### 12.5 绑定到存储实例

在 `app.toml` 中：

```toml
[storage.drivers.<name>]
type = '<type>'
root = 'lumichera'
plugin_id = 'lumichera_storage_<type>'

[storage.drivers.<name>.settings]
# 驱动私有配置
```

* `plugin_id` 是更新表单的**三态**语义：省略 = 保持原绑定；空串 `""`（显式提交 `PluginID=`）= 解绑回已注册且兼容的静态实现，若宿主没有对应静态实现则配置校验拒绝并保留原绑定；非空 = 绑定/切换。纯插件驱动（如仅由插件提供的 `acme`）在无静态实现时不能通过 `PluginID=` 回滚，应回退到已验证的兼容插件版本，或切换到兼容插件并保持实例名、驱动类型和后端位置一致。三态语义仅适用于更新表单，新建时省略 `PluginID` 表示使用静态实现。
* 内置 `local` 与「本地目录模式 webdav」**禁止**绑定 `plugin_id`（配置层直接拒绝）。
* 推荐使用管理 API 在线切换（`PUT /storage/drivers/:name`），宿主会自动按以下顺序安全切换（任一步失败都会保留原绑定并恢复写入准入与旧代理，冲突返回 `409`）：
  1. 用临时句柄初始化候选实例并校验配置；
  2. 对既有对象抽样 `Stat` 并做连通性探测；
  3. 暂停该实例的新业务写入，等待已准入的写入和数据库事务结束，并排空旧代理在途请求；
  4. **写入完全静止后**，分页全量核验所有未完成（`false` 与 `committing`）的 `Multipart` / `Fragment` 上传会话都能沿用原凭证恢复；
  5. 原子写盘并热替换运行态代理。
  存在已注册且兼容的静态实现时，显式提交 `PluginID=` 可回滚；仅有插件实现时需通过兼容插件版本或切换兼容插件恢复。
* 插件被任一实例绑定时，禁止停用 / 停止 / 卸载（`409 Conflict`）。
* 升级前必须保证新版本覆盖该插件当前已绑定的**全部**驱动类型且协议兼容，否则在暂存期即拒绝，旧版本继续服务；升级/降级目标包缺少 `transport` 或与已绑定实例不兼容时按 §12.2 拒绝。

---

<a id="sec-app-a-13"></a>
### 13. 验收测试清单

<a id="sec-app-a-13-1"></a>
#### 13.1 单元 / 集成（Go）

| 项 | 做法 |
|---|---|
| 驱动接口 | 对 `Storage` 的每个方法覆盖正常、`ErrNotExist`、`ctx` 取消 |
| gRPC 端到端 | 参考 [driver/webdav/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go)：`plugintest.Start`（进程内真实 mTLS 服务端）+ `Dial` + `CreateInstanceGRPC` + `NewGRPCPluginClient` + `NewPluginProxyCore`/`WrapPluginProxy` |
| 进程级启动帧 | 参考 [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go)：`plugintransport.StartWithBootstrap` + 子进程 `RunManagedPlugin` |
| 可选能力一致性 | 断言 `OptionalCapabilities` 与实际接口实现一致（声明即实现） |
| 流式帧协议 | 首帧 header、重复 header 拒绝、声明长度不足/超出拒绝、空对象 `GetObject` 仍先返回 header、超长 chunk 被 gRPC 拒绝的行为 |
| 错误模型 | `PluginStatusError` / `DecodePluginError` 双向保持 `errors.Is` 语义与 `Stage`/`Field`/`SideEffectUncertain`；裸 `Unimplemented`/`ResourceExhausted` 被归为不可用 |
| 前置失败重试 | 未知句柄 + `BEFORE_DRIVER` 触发一次重建重试；`AFTER_DRIVER` 或 `side_effect_uncertain` 不重试；`PutStream`/`UploadPart` 不重试；未知长度 `Put` 借助暂存重试 |
| 分片续传 | 关闭/重建代理后沿用同一 `upload_id` / `upload_url` 完成上传；`UploadRange` 越界与超限返回 `InvalidArgument` + `field=fragment_size` |
| 临时句柄 | `ephemeral=true` 在 TTL 后不可用；携带 `oauth_callback` 被拒绝；不获得回调能力 |
| 清单校验 | `app.ParseManifest` 通过；`ValidateManagedTransport` 通过；缺失 `transport`、旧 `--token`/`${TOKEN}`、`health.path`、`min_service_version < 1.5.0`、多个 `storage_type`、`external` 清单声明 `config_schema` 均应失败 |
| 配置 Schema 与握手 | 校验包内 `config.schema.json`、二进制内嵌字节、Catalog 与 `GetCapabilities` 四方 SHA-256 一致；LF→CRLF 漂移被拒绝；`CreateInstance`/`CheckInstance` 返回带 `Field` 的错误在 HTTP 接口映射为 `400 InvalidSetting` |
| OAuth | 租约端点不一致被拒；幂等重放同一 `update_id`；宿主拒绝码不重试；可重试码同 `update_id` 重试；`clear` 后 `pending_auth`；乱序推送被拒绝 |
| 大文件流式 | 大文件（> 20 MiB）`Put`/`PutStream`/multipart/fragment/`GetObject` 全程按 256 KiB 分帧，不整份驻留宿主/插件内存（`UploadRange` 区间除外） |

<a id="sec-app-a-13-2"></a>
#### 13.2 进程级

| 项 | 命令/做法 |
|---|---|
| 自检 | `<bin> --check` 退出码 0 且输出 `ok plugin=<id> version=<v> storage_protocol=1 transport=grpc/1/mtls`（声明 `ConfigSchemaRaw` 时尾部附 `config_schema_version=1`） |
| 缺参 | 不带 `--port` 或 `--bootstrap-stdin` 时退出码 2 |
| 无启动帧无法启动 | 直接运行 `<bin> --port <p> --bootstrap-stdin` 且 stdin 无首帧，应在 30 秒内超时并以退出码 1 退出；进程不会监听端口对外服务 |
| 真实子进程握手 | 参考 `TestManagedPluginProcessServesGRPCOverBootstrapPipe`：经匿名管道写入 INIT 帧、mTLS Dial、`Describe`、`Health`、`GetCapabilities`、`CreateInstance`、`Shutdown(force=true)` 后进程退出 |
| 鉴权 | 不带会话令牌或错误客户端证书的 RPC 返回 `Unauthenticated`/`PermissionDenied`；非 TLS 1.3/ALPN h2 握手失败 |
| 关闭 | `Shutdown(force=false)` 应答后 ≤5 秒退出且先置 `NOT_SERVING`；`force=true` 约 200ms 内结束；`SIGTERM` 同优雅路径；关闭 stdin 管道触发优雅停机 |
| 静态编译 | `CGO_ENABLED=0` 构建成功 |
| 交叉编译 | 目标平台 `go build` 成功（发布前还需真机运行） |

<a id="sec-app-a-13-3"></a>
#### 13.3 接入后的运维验证

1. `GET /storage/support` 中该驱动类型的 `InstallablePlugins` / `InstalledPlugins` / `ReadyPlugins` 与 `HasConfigSchema` / `ConfigSchemaVersion` / `ConfigSchemaSHA256` 正确；且 `GET /storage/schema?type=...&plugin_id=...` 能正确返回 Schema、`ETag` 与 `304`；
2. `PUT /storage/drivers/:name` 绑定后，`GET /storage/drivers` 的 `Diagnostics` 四维状态初始为 `ready` / `bound` / `ready` / `unknown`；调用 `POST /storage/drivers/:name/test` 通过后 `BackendHealth` 更新为 `healthy`；
3. `blob` 路由的大文件分片上传 + 断点续传来回验证；
4. 关闭插件进程后实例进入离线诊断态、业务按副本回退，重启后自动恢复；
5. 有已注册且兼容的静态实现时，显式 `PluginID=` 解绑成功；无静态实现时拒绝解绑并保留原绑定（可验证仅插件提供的驱动类型）；纯插件驱动通过兼容的插件版本或切换兼容插件后恢复读写；
6. 重启宿主后插件重新经启动帧握手并自动恢复绑定（无需手工确认）。

> **已知限制**：`/storage/support` 的能力矩阵来自宿主进程内的 `storage.DriverCapsOf`（静态登记），**不会**用插件握手的 `driver_caps` 回填。因此「仅由插件提供、宿主未静态登记」的新驱动类型，其 `Caps` 在该接口中可能为空。业务运行期能力以 `CreateInstanceResponse.caps` 为准，不受影响。若需要管理端展示正确能力矩阵，需在宿主侧为该类型补充静态能力登记，或在文档中说明该字段可缺省。

---

<a id="sec-app-a-14"></a>
### 14. 常见故障排查

| 现象 | 可能原因 | 排查 |
|---|---|---|
| 安装暂存失败 `ErrTransportRequired` / `ErrUnsupportedTransport` | Manifest 未声明 `transport`，或不是 `grpc`/`1`/`mtls` | 对照 §2.2 补齐 `transport`（`grpc`/`1`/`mtls`） |
| 安装暂存失败 `ErrLegacyManagedArg` | 仍声明 `--token` / `${TOKEN}` / `health.path` / `--service-url` 等旧 REST 参数 | 改为 `["--port","${PORT}","--bootstrap-stdin"]`，删除 `health.path`、`--token` |
| 安装暂存失败 `ErrManagedMinVersionRequired` | `compatibility.min_service_version` 缺失或 `< 1.5.0` | 设为 `>= 1.5.0` 且与目录制品 `min_service_version` 一致 |
| 进程启动即失败 `invalid_manifest` | `protocol_version` 缺失/非 `"1"`；Storage 未声明 `storage_type`；声明了多个驱动类型 | 对照第 2 章字段表，先跑 `--check` |
| `preflight failed: command not found` | `runtime.command` 与包内文件名不一致（`binary` 不回退 `PATH`） | 检查 ZIP 内相对路径与 `required_files` |
| `preflight failed: check_args timed out` | `--check` 里做了网络/远端调用或等待 stdin | `--check` 只做本地配置校验，5 秒内退出，不读 stdin、不监听 |
| 进程启动后无任何监听 / 30 秒后退出 `read bootstrap frame: timed out` | 直接手动启动未提供宿主启动帧；或启动参数缺 `--bootstrap-stdin` | 托管插件必须由宿主（或测试中的 `StartWithBootstrap`）经 stdin 管道下发 INIT 帧；不能像普通服务一样手动 `--port` 启动 |
| 握手失败 `handshake_failed` / `describe ...` | `Describe` 的 plugin id、session id、类型、版本、协议版本、transport 或服务声明不符；或进程先退出（端口抢占） | 看 `/appstore/expand/logs/:id` 与宿主错误；确认 `RunManagedPlugin` 的 `PluginID`/`Version` 与清单一致、未被替换 |
| 握手卡在 health | 进程未进入 `SERVING`（未完成 `NewGRPCPluginServer` 或首帧失败）；`grpc.health.v1.Health` 未注册 | 确认使用 `RunManagedPlugin`/`NewGRPCPluginServer`，未自行改写健康服务 |
| `capabilities ...` 校验失败（`Unsupported`） | `GetCapabilities.storage_type` 与清单 `storage_type` 不一致、`storage_protocol_version` 非 `"1"`，或 `config_schema_version`/`config_schema_sha256` 与清单声明不一致 | 检查 `Builders` 键与清单 `storage_type`（恰好一项），并确认 `ConfigSchemaRaw` 与包内 UTF-8 LF `config.schema.json` 逐字节一致 |
| `config_schema_invalid` / `config_schema_mismatch` 或 `503 SchemaUnavailable` / `SchemaDigestMismatch` | 包内 `config.schema.json` 缺失、路径穿越、为符号链接、体积超 32 KiB、Schema 规则不合法，或磁盘文件被外部篡改/转为 CRLF | 恢复与二进制内嵌字节一致的 UTF-8 LF 文件或重新构建打包；不得只改磁盘文件而不重新编译内嵌字节 |
| 进程 `ready` 但实例 `init_failed` | `CreateInstance` 失败；`settings` 缺关键字段；远端凭据无效；`builder` 返回错误；临时实例带了 `oauth_callback` | 用 `POST /storage/drivers/:name/testconfig` 以临时句柄单独复现；查看实例 `Diagnostics.Message`；确认 `driver_type` 命中 builder |
| 宿主报 `ErrPluginUnavailable` 但插件日志无错 | 插件直接返回了裸 gRPC 状态码（尤其 `Unimplemented` / `ResourceExhausted` / `Unavailable` / `Internal` 无详情），未附带 `PluginError`；或消息超过 4 MiB 被 gRPC 拒绝；或实现与 `GetCapabilities` 不匹配的 RPC | 必须经 `PluginStatusError`（或手动附带 `PluginError` 详情）返回业务错误；检查分块是否小于 4 MiB |
| 大文件上传被 gRPC 拒绝 `ResourceExhausted` | 单条消息超过 4 MiB | 客户端分块应 256 KiB；自定义实现同样按小块发送 |
| 上传中断后无法续传 | 会话状态只存在内存；`upload_id` / `upload_url` 依赖进程内映射 | 改为远端/持久化可恢复的凭证 |
| `UploadRange` 返回 `InvalidArgument` 且 `field=fragment_size` | 单次区间超过实例策略上限（取 `max(default,min,max)`，未设置字段按 `0` 计算；结果为 `0` 或超过 `1 GiB` 时按 `1 GiB` 处理）；或字节数与 `[start,end]` 不符 | 检查策略参数与客户端区间切分；确认 chunk 总字节数恰为 `end-start+1` |
| OAuth 写回在 `CreateInstance` 阶段被拒（`InvalidArgument` / `INVALID_ARGUMENT`） | 临时实例带了租约；或 `oauth_callback.endpoint` 与会话回调端点地址/身份不一致；或会话无回调能力 | 确认驱动类型在宿主回调白名单（当前 `onedrive`/`googledrive`）、实例非临时、端点来自会话下发 |
| OAuth 写回被拒 `FailedPrecondition` / `PermissionDenied` / `Unauthenticated` | `stale_generation`/`stale_handle`/`stale_auth_generation`/`stale_token_version`；租约被其它会话使用；回调令牌无效 | 严格 persist-before-publish；不跨句柄/会话复用写回客户端；宿主明确拒绝类 gRPC 状态码（见 §10.2）不要重试 |
| 插件被策略阻断/升级失败 | `revocations.json` 命中；新版本未覆盖已绑定驱动类型或协议/传输不兼容；排空超时 | 解除撤销后由管理员显式重新启用；确认新包覆盖已绑定实例；检查长时间未关闭的流后重试 |
| Windows 测试启动返回 `0xc0000135` | 主程序测试依赖 FFmpeg DLL，当前进程 `PATH` 未包含 | 将 `plugins\ffmpeg\n7.0.2\bin` 等加入当前测试会话 `PATH`（纯插件 `CGO_ENABLED=0` 构建不受影响） |

---

<a id="sec-app-a-15"></a>
### 15. 禁止事项速查

1. 不得监听 `0.0.0.0` 或对外暴露端口；不得保留/新增任何 REST 或 HTTP 业务监听器。
2. 不得自行实现半套传输层（如只做 TLS 不做 mTLS/会话令牌/启动帧/轮换验证）后宣称兼容 Managed v1。
3. 不得在 `--check` 中访问远端、读取 stdin 或监听端口。
4. 不得在包目录写业务数据（用 `LUMICHERA_PLUGIN_DATA_DIR`）。
5. 不得在日志、错误 `message` 或诊断中输出密钥、令牌、私钥、证书材料、带签名的 URL。
6. 不得声明 `local` 驱动，不得声明 `LocalPath: true`；`storage_type` 只能恰好一个类型。
7. 不得在 `Ephemeral` 实例上接收 OAuth 租约、写回令牌或做远端写入。
8. 不得用 `Unavailable` 表示插件内部故障（用 `Internal`）；不得省略 `PluginError` 详情返回裸状态码。
9. 不得返回自造的错误类型表示「对象不存在」（必须 `os.ErrNotExist` 语义）。
10. 不得依赖已被移除的 `GET …/list` / `DELETE …/prefix` 或任何 HTTP 路由。
11. 不得把 `instance_handle` 当作长期存储键或解析其内容。
12. 不得在 Manifest 中声明与 `GetCapabilities.storage_type` 不一致的 `storage_type`，或填写 `health.path`、旧 `--token`/`${TOKEN}` 参数。
13. 不得在会话/回调证书轮换期间复用旧连接上的凭据伪造探测结果；不得写文件持久化私钥。
14. 不得在 OAuth 写回未获确认前发布新令牌；不得对宿主明确拒绝类 gRPC 状态码（见 §10.2）继续重试。
15. 不得在运行期偷读外部磁盘 `config.schema.json` 来计算 SHA-256 上报（必须编译期内嵌并与包内 UTF-8 LF 文件逐字节一致），不得在 Schema 中声明保留键 `statebackup_enabled` 或同时设置 `secret: true` 与 `managed: "oauth"`。

---

<a id="sec-app-a-appendix-a"></a>
### 附表 A-1：现有托管存储插件与入口对照

| 插件 ID | 驱动类型 | 进程入口 | 驱动实现 | 清单 | 配置 Schema |
|---|---|---|---|---|---|
| `lumichera_storage_webdav` | `webdav` | [src/cmd/storage-plugin-webdav/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go) | [src/core/storage/driver/webdav](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/webdav) | [plugins/storage/webdav/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json) | [plugins/storage/webdav/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/config.schema.json) |
| `lumichera_storage_s3` | `s3` | [src/cmd/storage-plugin-s3/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) | [src/core/storage/driver/s3](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/s3) | [plugins/storage/s3/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json) | [plugins/storage/s3/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/config.schema.json) |
| `lumichera_storage_onedrive` | `onedrive` | [src/cmd/storage-plugin-onedrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go) | [src/core/storage/driver/onedrive](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/onedrive) | [plugins/storage/onedrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/manifest.json) | [plugins/storage/onedrive/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/config.schema.json) |
| `lumichera_storage_googledrive` | `googledrive` | [src/cmd/storage-plugin-googledrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-googledrive/main.go) | [src/core/storage/driver/googledrive](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/googledrive) | [plugins/storage/googledrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/manifest.json) | [plugins/storage/googledrive/config.schema.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/config.schema.json) |

现有四个插件共享同一套入口模式：`storage.RunManagedPlugin` + `Builders` + `ConfigSchemaRaw: storageschema.MustBuiltinRaw(...)` + `plugins/storage/<type>/manifest.json`（含 `config_schema`、`transport: grpc/1/mtls` 与 `--bootstrap-stdin`）；官方内置 Schema 唯一源位于 [src/core/storageschema/builtin](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storageschema/builtin)。`webdav` 插件拒绝本地目录路径（本地目录由宿主 [webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go) 永久处理）。

---

<a id="sec-app-a-appendix-b"></a>
### 附表 A-2：跨语言实现策略与检查表

<a id="sec-app-a-b-1"></a>
#### B.1 官方策略

* **v1 仅官方支持 Go 插件开发**：推荐直接复用 `lumichera_service/core/storage`（`RunManagedPlugin`、`PluginBuiltInstance`、`Storage` 接口、可选接口）与 `lumichera_service/core/plugintransport`（会话、mTLS、启动帧、轮换、回调客户端）。这样传输层、证书轮换、错误映射和 OAuth 写回均由 SDK 实现，无需重复开发。
* 不提供跨语言 SDK，也不在 v1 对非 Go 实现做兼容性认证。若确需其它语言实现，必须自行完整实现下列冻结契约并自行承担兼容与安全验证成本；生命周期与传输行为变化以仓库源码为准。

<a id="sec-app-a-b-2"></a>
#### B.2 非 Go 实现必须对齐的传输与协议契约

1. **启动参数与 stdin 帧**：[plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) + [bootstrap.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/bootstrap.go)。`--port`、`--bootstrap-stdin`，`--check`（输出 `transport=grpc/1/mtls`）；stdin 帧为 4 字节大端长度 + `BootstrapEnvelope` protobuf（单帧 ≤ 256 KiB，`version=1`，`sequence` 单调递增），30 秒内读取首帧且必须为 `INIT`；后续处理 `ROTATE_*` 与 `UPDATE_CALLBACK_TRUST`；管道异常停机。
2. **mTLS 与会话鉴权**：[server_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/server_session.go)、[cert.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/cert.go)、[tls.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/tls.go)。TLS 1.3 + ALPN `h2`；证书 URI SAN 角色与代次校验；metadata `x-lumichera-session-token` 常量时间校验；4 MiB 消息上限；keepalive 参数。
3. **Status 详情与错误映射**：[plugin_errors.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_errors.go) 与 [common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto)。必须返回 gRPC 状态 + `PluginError` 详情（`reason`/`stage`/`side_effect_uncertain`/`field`/`message`），并正确处理流式 post-commit 副作用语义。
4. **全部插件侧服务**：[storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) 中的 `StorageInstance`、`StorageObject`、`StorageMultipart`、`StorageFragment`、`StorageOAuth`，[common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto) 中的 `PluginControl`（`Describe`/`GetTransportStatus`/`Shutdown`；`VerifyTransport` 正式服务端恒 false），以及 `grpc.health.v1.Health`（服务名 `""`，SERVING/NOT_SERVING）与流式帧规则（首帧 header、256 KiB 建议分块、长度校验）。
5. **OAuth 回调**：[server_session.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/plugintransport/server_session.go) 的 `CallbackPersistToken` / `CallbackVerifyRotation` / `PerformStagedCallbackVerification` / `PerformCallbackTrustVerification`，以及 `HostOAuth.PersistToken` / `VerifyCallback` 与 `StorageOAuth.PushTokenUpdate`（§10）。
6. **ConfigValue**：`settings` 解码保持字符串/布尔/int64/双精度/列表/字典/显式 null 类型与 64 位整数精度（§4.5）。
7. **进程与数据目录**：`LUMICHERA_PLUGIN_DATA_DIR`、stdout/stderr 日志、退出码与 30 秒首帧期限、优雅/强制停机时序（§3）。
8. **配置 Schema 嵌入与握手摘要**：清单声明 `config_schema` 时，必须在二进制内嵌入与包内 UTF-8 LF `config.schema.json` 完全一致的原始字节，计算 lowercase hex SHA-256 并在 `GetCapabilities` 返回 `config_schema_version=1` 与 `config_schema_sha256`（未声明时返回 `0` 与 `""`）；禁止运行期偷读外部磁盘文件（§2.3、§5.1）。

<a id="sec-app-a-b-3"></a>
#### B.3 Go 插件复查清单

- [ ] 使用 `storage.RunManagedPlugin` 且 `ManagedPluginConfig` 不含 `HealthPath`；入口 `PluginID`/`Version` 与清单一致
- [ ] Manifest 含 `transport: grpc/1/mtls`、`min_service_version >= 1.5.0`、`args: ["--port","${PORT}","--bootstrap-stdin"]`、无 `health.path`/`--token`/`${TOKEN}`，`storage_type` 恰好一项
- [ ] 若声明 `config_schema`：包内文件为 UTF-8 LF、体积 ≤ 32 KiB、已列入 `runtime.required_files`，与 `ManagedPluginConfig.ConfigSchemaRaw`（`//go:embed`）逐字节一致，且正确声明 `secret`/`managed`、`location_role` 与 `ui.visible_when`
- [ ] `CGO_ENABLED=0` 构建成功，`--check` 输出包含 `transport=grpc/1/mtls`（声明 `ConfigSchemaRaw` 时含 `config_schema_version=1`）
- [ ] 驱动每次独立构造、`Get` 遵守 `offset`/`length`、`ErrNotExist` 为 `os.ErrNotExist`、`Health` 无写副作用、`Caps().LocalPath=false`
- [ ] 只声明确实实现的可选接口；未实现时不暴露对应能力；`MultipartStrategy`/`FragmentStrategy` 数值合理（考虑 `UploadRange` 区间上限）
- [ ] 错误经 `storage` 哨兵包装，流式写入失败时自动带 `PostCommit`/`SideEffectUncertain`；未直接返回裸 `status.Error`
- [ ] OAuth 驱动使用 `storage.NewPluginOAuthWriteback` 并实现 `PluginOAuthUpdater`；不在临时实例写回；写回未确认不发布令牌
- [ ] 通过 §13.1 Go 端到端（`plugintest`）与 §13.2 真实进程启动帧/停机测试
- [ ] 未引入任何 REST/HTTP 监听器或旧 `/storage/v1` 路由

---

<a id="sec-appendix-b"></a>
## 附录 B：存储插件开发指南（操作手册）

适用于 `type = Storage`、`mode = managed`、`transport = grpc/1/mtls`、`storage_protocol_version = "1"`。本文用远端 WebDAV 走通构建、测试、发布和绑定，再说明如何接入自己的后端。所有步骤按跨平台方式说明（命令从仓库根目录执行，需 Go 1.26；当前官方认证运行平台为 `windows/amd64`，Linux / macOS 上同样可按步骤开发、自检与交叉编译）。

> 完整协议细节（gRPC 服务、流式帧、错误模型与 `Stage` 语义、OAuth mTLS 写回、清单与目录字段、禁止项）以[存储插件开发与接入规范](#sec-appendix-a)为准；本文侧重可复制的操作步骤。托管插件只使用原生 gRPC over HTTP/2 + mTLS，**不再使用** REST/JSON、`/storage/v1/*` 路由、`--token` 或 `health.path`。

<a id="sec-app-b-1"></a>
### 1. 先确定插件边界

宿主管理驱动实例配置、`blob` / `cache` 路由、副本、上传会话、临时文件、缩略图落地、OAuth 授权与持久化、托管会话与 mTLS/证书轮换。插件将逻辑 key 映射到远端对象，执行单对象读写、元数据查询、单对象删除和所声明的可选操作（不再要求实现 `List` 枚举或 `DeletePrefix` 前缀删除，协议中也不存在对应 RPC）。`local` 和指向本机目录的 WebDAV 由宿主处理，不能绑定插件。

| 标识 | WebDAV 示例 | 使用范围 |
| --- | --- | --- |
| 插件 ID | `lumichera_storage_webdav` | 商店、清单、启动握手与证书身份共用，升级时保持稳定 |
| 驱动类型 | `webdav` | 决定调用哪个构造函数；v1 每个插件清单只能声明一个驱动类型 |
| 实例名 | `dav_demo` | 由管理员命名，路由、副本和续传记录引用它 |
| `instance_handle` | 宿主分配的不透明值 | 一次实例初始化的寻址依据，同名线上实例和测试实例可同时存在 |

开发新插件时使用自己的插件 ID。若替换已有实现，保留驱动类型、配置含义、对象 key 和后端会话格式。若新增类型，例如 `acme`，在清单、`DriverCaps`、`Builders`、宿主静态能力登记（可选）和保存表单中统一使用它，创建实例时显式指定 `PluginID`。

新增类型应一并提供 `config.schema.json`（见[附录 A §2.3](#sec-app-a-2-3)），在其中声明 `location_role`（`endpoint` / `container` / `prefix`）、`secret: true`（静态密钥）与 `managed: "oauth"`（OAuth 令牌）。宿主会自动据此完成表单渲染、前置类型/范围校验、脱敏与别名组合并、换绑位置比对，以及跨插件换绑下发 `CreateInstance` 时的最小暴露字段投影（仅当双边均未声明 Schema 时才回退旧版[位置比较](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/backend_location.go)兼容分支）。新 OAuth 服务商仍需宿主侧授权、回调白名单（当前仅 `onedrive` / `googledrive`）、回调与持久化支持。

<a id="sec-app-b-2"></a>
### 2. 构建并验证参考插件

本节以仓库自带的 [WebDAV 入口](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go)、[WebDAV 驱动](https://github.com/Lumichera/lumichera_service/tree/main/src/core/storage/driver/webdav) 和 [WebDAV 插件清单](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json) 为例，在临时目录里生成一个可分发的独立 ZIP 包（不会安装插件或修改宿主配置）。

仓库自带的 WebDAV 清单仅声明 `windows/amd64`，且 `runtime.command` 为 `storage-plugin-webdav.exe`。因此只有 Windows 步骤可以直接生成可安装、可分发的 ZIP；Linux / macOS 步骤仅用于构建与 `--check` 自检。发布 Unix 制品前，必须另备匹配目标平台的清单（调整 `compatibility.os` / `arch`、`runtime.command` 和 `runtime.required_files`）并单独打包、登记。

按以下 4 步完成（目录创建、复制与压缩均可手动操作）：

1. **建临时目录并放入插件清单与 Schema**：在任意位置新建空文件夹（例如 `dist/webdav`），将 `plugins/storage/webdav/manifest.json` 和 `plugins/storage/webdav/config.schema.json` 原样复制进去（保持 UTF-8 LF 换行）。
2. **静态编译插件到该目录**：从仓库根目录关闭 CGO 编译：
   - Windows（PowerShell，可直接用于打包 `windows/amd64` 制品）：
     ```powershell
     $env:CGO_ENABLED = "0"
     go build -o dist/webdav/storage-plugin-webdav.exe ./src/cmd/storage-plugin-webdav
     ```
   - Linux / macOS（仅用于本地构建与自检；如需打包发行，须先将上述目录中的清单改为目标平台版本，并把 `runtime.command`、`runtime.required_files` 中的文件名改为无后缀的 `storage-plugin-webdav`）：
     ```sh
     CGO_ENABLED=0 go build -o dist/webdav/storage-plugin-webdav ./src/cmd/storage-plugin-webdav
     ```
3. **运行自检**：执行编译出的程序并传入 `--check`（Windows 运行 `.\dist\webdav\storage-plugin-webdav.exe --check`，Linux / macOS 运行 `./dist/webdav/storage-plugin-webdav --check`），退出码应为 `0` 且输出：

```text
ok plugin=lumichera_storage_webdav version=1.0.0 storage_protocol=1 transport=grpc/1/mtls config_schema_version=1
```

4. **打包为 ZIP 并计算 SHA-256**：
   - **打 ZIP**：Windows 可直接将 `manifest.json`、`config.schema.json` 和 `storage-plugin-webdav.exe` 打包，例如：
     ```powershell
     Compress-Archive -Path dist/webdav/manifest.json, dist/webdav/config.schema.json, dist/webdav/storage-plugin-webdav.exe -DestinationPath webdav-windows-amd64.zip
     ```
     Linux / macOS 上只有在准备好匹配目标平台的清单和无后缀可执行文件后，才能独立打包（例如 `zip -j webdav-linux-amd64.zip dist/webdav/manifest.json dist/webdav/config.schema.json dist/webdav/storage-plugin-webdav`），不能与 Windows 清单混用。无论使用哪种工具，ZIP 根目录都必须直接包含 `manifest.json`、`config.schema.json` 和清单 `runtime.command` 指向的可执行文件（或最多包一层顶层目录）。
   - **算 SHA-256**（供发布到 Registry 时填写）：Linux 用 `sha256sum webdav-linux-amd64.zip`，macOS 用 `shasum -a 256 webdav-linux-amd64.zip`，Windows PowerShell 用 `Get-FileHash webdav-windows-amd64.zip -Algorithm SHA256`。

ZIP 根目录应包含 `manifest.json`、`config.schema.json` 和对应的可执行文件。`--check` 校验 `PluginID` 非空、`Builders` 非空以及内嵌 `ConfigSchemaRaw`（若非空）合法性，不读取 stdin、不监听端口、不访问远端。还要验证真实 gRPC 握手和读写。

<a id="sec-app-b-h1"></a>
#### 不能像普通服务一样手动启动

托管插件必须通过宿主（或测试里的 `StartWithBootstrap`）经 stdin 匿名管道下发 `INIT` 启动帧（包含每会话 mTLS 证书与会话令牌）。仅传 `--port` 会因缺少 `--bootstrap-stdin` 立即以退出码 `2` 退出；同时提供 `--port` 与 `--bootstrap-stdin` 但 stdin 无有效首帧时，才会读取首帧并在失败或 30 秒超时后以退出码 `1` 退出。请用下面的 Go 测试方式验证：

- **进程内真实 mTLS 端到端**：参考 [WebDAV 切换测试](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go)，使用 `core/storage/plugintest` 启动 `GRPCPluginServer` 并走 `CreateInstanceGRPC` + `NewGRPCPluginClient` + `NewPluginProxyCore`；
- **真实子进程 + 匿名管道启动帧**：参考 [plugin_grpc_process_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_process_test.go) 的 `TestManagedPluginProcessServesGRPCOverBootstrapPipe`，用 `plugintransport.StartWithBootstrap` 下发 `INIT` 帧，随后 `DialPlugin` 完成 `Describe`、`Health`、`GetCapabilities`、`CreateInstance` 与 `Shutdown`。

在仓库根目录运行（Linux / macOS / Windows 通用）：

```sh
# 参考插件进程内端到端（纯插件不依赖宿主 CGO，可直接运行）
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
# 真实子进程启动帧、mTLS 握手与强制停机
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

<a id="sec-app-b-3"></a>
### 3. 创建自己的 Go 插件

<a id="sec-app-b-3-1"></a>
#### 3.1 准备清单

以 [WebDAV 清单](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json) 为模板，在 `plugins/storage/<类型>/manifest.json` 维护清单。以 `acme` 为例，修改下列字段并保留模板中的其余必填项。完整约束见清单规范与[开发规范](#sec-appendix-a)。

| 字段 | 示例或约束 |
| --- | --- |
| `schema_version`、`kind`、`type`、`mode` | 数字 `1`、`expand`、`Storage`、`managed` |
| `id`、`version` | `acme_storage`、`1.0.0`，与进程入口一致，同时修改名称、作者、主页及描述 |
| `protocol_version`、`storage_protocol_version` | 都是字符串 `"1"`，分别表示扩展协议与存储数据协议 |
| `storage_type` | `["acme"]`，非空、规范化后**恰好一个**类型，匹配 `^[a-z][a-z0-9_-]{0,63}$`，禁止 `local` |
| `config_schema` | `"config.schema.json"`（可选，强烈推荐）；指向包内 UTF-8 LF Schema 文件（≤ 32 KiB），详见[附录 A §2.3](#sec-app-a-2-3) |
| `transport` | `{"protocol":"grpc","version":"1","security":"mtls"}`；新插件必填 |
| `compatibility.os`、`compatibility.arch` | `["windows"]`、`["amd64"]`，与制品目标一致 |
| `compatibility.min_service_version` | `"1.5.0"` 或更高（声明 `transport` 的硬性下界，且与目录制品 `min_service_version` 一致） |
| `health` | 只写 `interval_sec` / `timeout_sec` / `ready_timeout_sec`；**不要写 `health.path`**（会触发 `ErrLegacyManagedArg`） |
| `runtime.env_type`、`runtime.auto_start` | `binary`、`true` |
| `runtime.command`、`runtime.required_files` | `storage-plugin-acme.exe`、`["storage-plugin-acme.exe", "config.schema.json"]`，有额外依赖时一并打包并声明 |
| `runtime.args`、`runtime.check_args` | `["--port","${PORT}","--bootstrap-stdin"]`、`["--check"]`；禁止 `--token` / `${TOKEN}` / `--service-url` / `${SERVICE_URL}` |

<a id="sec-app-b-3-2"></a>
#### 3.2 实现驱动和构造函数

在 `src/core/storage/driver/acme/` 实现 [storage.Storage](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)，在 `src/cmd/storage-plugin-acme/` 创建 `main` 包。可复用仓库内的 [RunManagedPlugin](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go) 和 [GRPCPluginServer](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go)。以下为入口骨架，假定自定义包已提供 `acme.New`、`acme.DriverType` 和 `acme.DriverCaps`。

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

`ManagedPluginConfig` **没有** `HealthPath` 字段；若清单声明了 `config_schema`，须确保 `//go:embed config.schema.json` 与包内磁盘文件（UTF-8 LF）逐字节一致。每次构造独立实例，校验配置并隔离连接、缓存和授权状态；不要以 `DriverName` 为唯一键复用可变实例。框架管理句柄、临时实例 TTL 与实例关闭。自有后台任务和连接需要随实例释放。构建时将第 2 节的命令目录、清单目录、可执行文件名和包名换成自己的值。

> 独立仓库开发：主模块路径为 `lumichera_service`，不是可 `go get` 的公开模块。在独立仓库 `go.mod` 中添加 `require lumichera_service v0.0.0` 与 `replace lumichera_service => ../lumichera_service/src`（路径按实际调整），并保持 `google.golang.org/grpc`、`google.golang.org/protobuf` 与 `src/go.mod` 版本一致；详见[开发规范](#sec-appendix-a)。

<a id="sec-app-b-3-3"></a>
#### 3.3 实现基础行为

| 方法 | 实现和验收要点 |
| --- | --- |
| `Name`、`Caps`、`Health` | 返回实例名和实际能力。用轻量请求验证当前实例的后端可用性。远端对象不声明 `LocalPath`。`Health` 必须无写副作用且尊重 `ctx` |
| `Put` | 从 `io.Reader` 写入完整对象，处理零字节和未知长度 `size = -1`，向后端传递取消与超时 |
| `Get` | 返回调用方可关闭的流。`offset < 0` 表示全量读取，`length <= 0` 读到末尾。即使 `RangeRead=false` 也要正确定位和截取 |
| `Stat`、`Exists` | 返回逻辑 `Key`、字节数 `Size`、Unix 秒 `ModTime` 和可选 `ETag`。对象缺失时 `Stat` 返回 `storage.ErrNotExist`（`os.ErrNotExist` 语义），`Exists` 返回 `false, nil`。鉴权失败要返回错误 |
| `Delete` | 精确删除单个对象，限制操作在实例根位置内；对象已不存在时返回 `storage.ErrNotExist` 或 `nil`（宿主均按幂等成功处理）。驱动内部为单对象路径解析或按路径查找对象 ID（如 Google Drive / OneDrive）所需的后端查询仍可保留，但不对外暴露列表枚举或前缀删除接口 |
| `Materialize` | Go 接口要求提供本地路径和清理函数。跨进程下载由宿主/客户端通过 `GetObject` 落地，不传递插件进程的文件路径 |

统一使用 POSIX 逻辑 key。宿主传入的 key 可能保留前导 `./`（如 `./file/Files/...`，为兼容内置 `local`），远端驱动映射真实对象键或网盘路径时**必须剥离前导 `./` 与 `.` 路径段**，否则对象存储/网盘 API 会 404；但返回 `ObjectInfo.Key` 时原样回传调用方传入的逻辑 key。例如 `Root=photos`、`key=u1/a.jpg` 时，若后端采用前缀映射，只在驱动边界拼接一次 `photos/u1/a.jpg`。`Stat` 返回 `u1/a.jpg`。缩略图预检、删除、续传也要遵守同一映射。

错误处理：用 `%w` 包装 `storage` 哨兵（`ErrNotExist`、`ErrUnsupported`、`ErrUploadSessionGone`、`ErrThumbUnsupported`、`ErrThumbTooLarge`、`ErrInstancePendingAuth`、`remote.ErrUnreachable`、`ErrClosed`、`context.Canceled`、`context.DeadlineExceeded` 等）。服务端 `PluginStatusError` 会转换为 gRPC 状态 + `PluginError` 详情（`reason` / `message` / `stage` / `side_effect_uncertain` / `field`）。**不要**自行返回裸 `status.Error(...)` 绕过详情，否则会被宿主归类为插件不可用。字段级配置错误用 `storage.FieldError("settings.endpoint", err)`。错误消息需去除凭证、签名 URL 和敏感配置。

<a id="sec-app-b-4"></a>
### 4. 调试存储协议 v1（gRPC）

所有调用走 `127.0.0.1:<port>` 的 mTLS gRPC（TLS 1.3 + ALPN `h2`），metadata 需携带 `x-lumichera-session-token`。字段与消息以 [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto)、[common.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/common/v1/common.proto) 和 [开发规范](#sec-appendix-a) 为准。

| 服务 / RPC | 含义 |
| --- | --- |
| `PluginControl.Describe` | 返回插件 ID、类型、版本、协议版本、传输声明（`grpc/1/mtls`）、服务列表、会话 ID；宿主逐项核对 |
| `grpc.health.v1.Health.Check` | 服务名 `""`：`SERVING` / `NOT_SERVING`（停机前先置 `NOT_SERVING`） |
| `StorageInstance.GetCapabilities` | 返回 `plugin_id`、`version`、`storage_protocol_version`、`drivers`、`driver_caps` 等；宿主校验协议版本与驱动集合 |
| `StorageInstance.CreateInstance` | 传入 `instance_handle`、`driver_name`、`driver_type`、`root`、`settings`（`ConfigValue`）、代次、`ephemeral` / `ttl_seconds`、可选 `oauth_callback`；返回 `caps`、`optional` 与 `multipart_strategy` / `fragment_strategy` |
| `StorageInstance.CheckInstance` | 对实例调用驱动 `Health`，可单独发现远端配置错误 |
| `StorageInstance.CloseInstance` | 释放实例；未知句柄幂等成功 |
| `StorageObject.PutObject` | client streaming：首帧 `PutObjectHeader`（`mode` 必填 `PUT` 或 `PUT_STREAM`，可选 `size`）+ 后续 256 KiB `chunk`；返回 `PutObjectResponse.size` |
| `StorageObject.GetObject` | 一元请求带 `offset` / `length`，返回 server streaming：首帧固定 `GetObjectHeader`（空对象也先发 header），后续 `chunk` |
| `StorageObject.Stat` / `Exists` / `Size` / `DeleteObject` | 查询/删除单个对象；`Size` 需 `Sizer` |
| `StorageObject.RenderThumbnail` | 返回 server streaming `GetObjectResponse`（首帧 header 的 `content_type` 为请求 `format`）；需 `ThumbRenderer` |
| `StorageMultipart.*` | `CreateMultipart`、`UploadPart`(stream)、`ListParts`、`CompleteMultipart`、`AbortMultipart`；需 `MultipartUploader` |
| `StorageFragment.*` | `CreateFragment`、`QueryOffset`、`UploadRange`(stream)、`AbortFragment`；需 `FragmentUploader` |
| `StorageOAuth.PushTokenUpdate` | 宿主推送 `REFRESH` / `CLEAR` 与最新代次/令牌 |
| `PluginControl.Shutdown` | 优雅/强制停机；插件先置 `NOT_SERVING` 再异步退出 |

`PushTokenUpdate` 的反向写回由插件通过会话专属 mTLS 凭据调用宿主共享回调监听器的 `HostOAuth.PersistToken` / `VerifyCallback`；不存在 HTTP 回调端点。

<a id="sec-app-b-h2"></a>
#### 传输与流式要点

- 启动参数为 `--port <port> --bootstrap-stdin`；首帧 `INIT` 必须在 30 秒内从 stdin 读到；后续 `ROTATE_*` / `UPDATE_CALLBACK_TRUST` 由 `RunManagedPlugin` 自动处理，管道异常会触发停机。
- 单条 gRPC 消息上限 4 MiB；宿主双向按 256 KiB 分块。自定义实现必须让单个 `chunk` 帧显著小于 4 MiB，否则会被裸 `ResourceExhausted` 拒绝并归类为插件不可用。
- 流式请求首帧必须是 header 且只能出现一次；声明 `size` 时不足/超长均返回 `InvalidArgument`；驱动已消费字节后失败或收尾 drain 失败会被标注 `Stage=AFTER_DRIVER` + `side_effect_uncertain=true`，宿主不会把它当作可安全重试的前置失败。
- `UploadRange` 的整个 `[start,end]` 数据会在插件服务端内存中累积，区间上限取策略最大值（`max(default,min,max)`，未设置字段按 `0` 计算；结果为 `0` 或超过 `1 GiB` 时按 `1 GiB` 处理）；越界/超限返回 `InvalidArgument` 且 `field=fragment_size`。
- 旧的 HTTP 原型（`plugin_server.go` 中的 `PluginServer`、`/storage/v1/*` 路由、`--token`、`health.path`）仅保留给历史测试，**不能**作为新插件的实现依据；宿主的托管 gRPC 会话不会连接任何 HTTP 端点。

<a id="sec-app-b-h3"></a>
#### 协议版本与升级/回滚约束

- Managed v1 固定 `storage_protocol_version = "1"`，但传输要求已切换为 gRPC + mTLS；清单必须声明 `transport: {"protocol":"grpc","version":"1","security":"mtls"}` 且 `compatibility.min_service_version >= "1.5.0"`。
- **旧 REST 宿主 + 新 gRPC 插件不受支持**：旧宿主不会下发 stdin 启动帧，也不会建立 mTLS 会话。托管 gRPC 插件只能在支持 Managed gRPC 的宿主（`>= 1.5.0`）上安装运行。
- **新宿主 + 旧历史 REST 包**：过渡期解析仍接受缺失 `transport` 的历史 Managed 版本，但新发布插件禁止沿用；安装准入会按 `ValidateManagedTransport` 拒绝缺失/不支持的 `transport`。升级/回滚顺序遵循宿主与插件兼容性（宿主先升级到 `>= 1.5.0`，再安装或升级 gRPC 插件；回滚时先恢复兼容插件再降级宿主）。
- 升级或降级的目标版本必须覆盖已绑定的驱动类型并保持协议与传输兼容；否则在暂存期即拒绝，不进入停机与制品替换。
- 由于协议不再提供对象列举与前缀删除，远端上传会话中断或物理删除超时可能留下孤儿对象/临时上传会话；宿主会尽力取消未完成上传会话并记录运维日志，同时建议在远端配置对象生命周期规则（如 S3 Lifecycle 自动清理未完成 Multipart 与过期孤儿对象）。本地瞬态临时文件仍由宿主 `autoclear` 按超龄规则回收。

<a id="sec-app-b-h4"></a>
#### 保留错误语义

Go 驱动用 `%w` 包装约定错误，`PluginStatusError` 自动转换为 gRPC 状态码 + `commonv1.PluginError` 详情；宿主 `DecodePluginError` 通过 `errors.Is` 还原。自行实现 gRPC 服务端时必须附带 `PluginError` 详情，不能只返回裸状态码。

| `ErrorReason` | gRPC 状态码 | 宿主如何区分 |
| --- | --- | --- |
| `NOT_EXIST` | `NotFound` | 对象不存在 |
| `INSTANCE_NOT_FOUND` / `UPLOAD_SESSION_GONE` / `PENDING_AUTH` | `FailedPrecondition` | 句柄缺失需重建 / 上传会话失效 / 等待授权 |
| `UNSUPPORTED` / `THUMB_UNSUPPORTED` | `Unimplemented` | 操作不支持 / 缩略图不支持 |
| `THUMB_TOO_LARGE` | `ResourceExhausted` | 源对象过大，回退本地生成 |
| `BACKEND_UNREACHABLE` / `CLOSED` | `Unavailable` | 远端后端不可达（触发副本回退/延后） / 驱动已关闭 |
| `CANCELED` / `DEADLINE_EXCEEDED` | `Canceled` / `DeadlineExceeded` | 取消或超时 |
| `INVALID_ARGUMENT` / `CONFLICT` / `UNAUTHORIZED` / `INTERNAL` | `InvalidArgument` / `Aborted` / `Unauthenticated`（权限细分 `PermissionDenied`）/ `Internal` | 参数、冲突、认证/权限或内部错误 |

裸状态码（无 `PluginError` 详情）中的 `Unimplemented` / `Unavailable` / `Internal` / `ResourceExhausted` 会被宿主一律归为 `ErrPluginUnavailable`，不得用于表达业务错误；内部故障请返回 `INTERNAL`（`Internal`）。

<a id="sec-app-b-5"></a>
### 5. 按需增加能力

`Caps` 描述基础特性。服务端会对构造结果中的 `Driver` 做 Go 接口断言，生成实例级 `optional` 快照，宿主据此选择代理的方法集。只实现确实支持的接口，避免用一律返回 `ErrUnsupported` 的占位方法误导宿主。

| 接口 | 协议与实现要点 | 参考 |
| --- | --- | --- |
| `StreamPutter` | `PutObject` 的 `mode=PUT_MODE_PUT_STREAM`，要求 header 显式 `size`，支持流式输入 | [GRPCPluginServer](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_grpc_server.go) |
| `MultipartUploader` | `CreateMultipart`、`UploadPart`(stream)、`ListParts`、`CompleteMultipart`、`AbortMultipart`；保留后端 upload ID、分片号和 ETag，返回 `MultipartStrategy` | [S3 入口](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) |
| `FragmentUploader` | `CreateFragment`、`QueryOffset`、`UploadRange`(stream)、`AbortFragment`；保留上传 URL、过期时间及下一偏移，返回 `FragmentStrategy` | [OneDrive](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go)、[Google Drive](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-googledrive/main.go) |
| `ThumbRenderer` | `RenderThumbnail` 返回流式图片；可用 `AllowThumbRender` 按实例关闭。七牛渲染随 S3 交付，OneDrive 自带渲染 | [S3 渲染](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/render.go) |
| `Sizer` | `Size` 返回字节数 | [storage.proto](https://github.com/Lumichera/lumichera_service/blob/main/src/proto/plugin/storage/v1/storage.proto) |

宿主通过 `UploadStrategy.ComputePartSize` 本地计算分片大小。填写简单上传阈值、默认大小、上下限、对齐和最大分片数，测试阈值前后及大文件；注意单次 `UploadRange` 的区间上限取策略最大值且硬上限 1 GiB。进程重启后必须能凭宿主保存的后端会话继续上传，不能依赖旧 `instance_handle` 或仅存在内存中的映射。

<a id="sec-app-b-h5"></a>
#### OAuth 令牌轮换

1. 宿主负责用户授权与持久化。正式实例通过 `CreateInstanceRequest.oauth_callback` 取得 `OAuthCallbackLease`（`callback_token`、`auth_generation`、`token_version`、`endpoint`）；临时实例永不下发租约。当前宿主仅对 `onedrive` / `googledrive` 驱动启用会话回调凭据。
2. 参考 [OneDrive 构造函数](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go)，用 `storage.NewPluginOAuthWriteback` 建立写回对象。`GRPCPluginServer` 会把会话专属 mTLS 回调通道注入 `InstanceInitRequest.CallbackWriter`；若缺少通道且仅有裸回环地址，写回返回 `ErrOAuthWritebackRequiresGRPC`，**禁止**回落 HTTP。
3. 正式实例刷新后先调用 [PersistBeforePublish](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go)，经 mTLS `HostOAuth.PersistToken` 写回宿主；宿主确认落盘后再发布新令牌。写回使用专用回调凭据与 `callback_token`，携带插件、句柄、运行代次、绑定代次、授权代次、令牌版本和 `update_id`。同一次更新重试保留更新标识；仅 `Unavailable` / `DeadlineExceeded` / `Internal` / `ResourceExhausted` 可重试，其余状态码视为明确拒绝立即中止且不得发布新令牌。
4. 实现 `PluginOAuthUpdater` 处理 `StorageOAuth.PushTokenUpdate` 的 `REFRESH` / `CLEAR`，拒绝过期推送（`storage.IsStaleOAuthPush` / `TryAdvanceFromHostPush`）。重启后以宿主最新快照重建实例。验证用户清除授权后，迟到的刷新结果不会恢复旧授权。
5. 证书轮换与共享回调信任集更新由 `RunManagedPlugin` + `plugintransport.ServerSession` 自动完成启动帧处理与只读 `VerifyCallback` 探测，插件无需手动实现；禁止自行把私钥或证书材料落盘、写日志。

<a id="sec-app-b-6"></a>
### 6. 发布、启用和绑定

1. **发布制品。** 对最终 ZIP 计算字节数和小写 SHA-256，在签名 Registry 的 `plugins[].versions[]` 中声明 `storage_type`（恰好一项）、`storage_protocol_version` 与 `transport: {"protocol":"grpc","version":"1","security":"mtls"}`；制品层登记平台、下载地址、摘要、大小及宿主版本范围（声明 gRPC 传输时制品 `min_service_version` 必须 `>= 1.5.0` 且与包内 `compatibility.min_service_version` 一致）。目录和包内清单必须一致，详见 Registry 接入。插件持久数据使用 `LUMICHERA_PLUGIN_DATA_DIR`，升级会替换安装目录。
2. **安装并启用。** 管理员同步目录，从商店安装或调用 `POST /appstore/expands/:id/install`。首次安装默认未启用。调用 `PATCH /appstore/expand/active`，表单为 `id=lumichera_storage_webdav&active=true`。通过 `GET /appstore/expand/status?id=lumichera_storage_webdav` 核对进程（托管 gRPC 会话只有在 `Describe`、`Health`、`GetCapabilities` 全部通过后才发布 `ready`），必要时用 `POST /appstore/expand/start`。Storage 不支持手动反向注册。

> **本地源码宿主的版本门禁**：当前 `src/version/version.go` 默认 `Version = "1.5.0"`，已满足 Managed gRPC 要求的 `>= 1.5.0`，本地直接构建运行宿主即可。仅当实际宿主版本低于插件清单的 `compatibility.min_service_version` 时，才需要升级宿主，或按 [§3.5 本地开发与联调](#sec-3-5) 使用 `go build -ldflags "-X lumichera_service/version.Version=<足够高的版本>" ...` 构建运行宿主；否则本地包会被扫描跳过并报 `service version ... is lower than required min ...`，已登记条目会报 `incompatible_host`。

3. **测试候选配置。** 使用管理员身份提交下方表单。示例假设测试服务器允许匿名访问，实际使用时替换地址，按需添加 URL 编码后的 `Settings.username` 和 `Settings.password`。测试使用独立临时句柄，不落盘。

```http
POST /storage/drivers/dav_demo/testconfig HTTP/1.1
Content-Type: application/x-www-form-urlencoded

Type=webdav&PluginID=lumichera_storage_webdav&Settings.base_url=https%3A%2F%2Fdav.example.com%2Fdav&Root=photos
```

4. **保存并核验。** 将相同表单提交到 `PUT /storage/drivers/dav_demo`。调用 `POST /storage/drivers/dav_demo/test` 测试已保存实例，用 `GET /storage/drivers/dav_demo` 核对绑定和实例状态。安装和保存实例均不会主动把业务流量迁到新实例，按需另行设置用途路由。
5. **切换或回滚。** 更新表单的 `PluginID` 为三态语义：

| 场景 | 操作与预期 |
| --- | --- |
| 更新配置并保留原绑定 | 省略 `PluginID` |
| 存在已注册且兼容的静态实现 | 显式提交 `PluginID=`，通过切换校验后回到静态实现 |
| 仅有插件实现 | 宿主没有对应静态实现时会拒绝 `PluginID=` 解绑并保留原绑定；应回退到已验证的兼容插件版本，或切换至兼容插件，保持实例名、驱动类型和后端位置一致 |

新建时省略 `PluginID` 表示使用静态实现。换绑保持同一实例名、类型和后端位置。`Force=true` 仅跳过远端连通性检查，仍需满足绑定、协议、握手和位置校验。

升级或降级的目标版本必须覆盖所有已绑定实例的类型，包括离线实例，并保持 gRPC/1/mTLS 传输声明兼容。切换前宿主停止接收新操作，等待在途流和事务结束。排空超时返回 `409` 时先检查长时间未关闭的读取流，再重试。仍有绑定时不能直接停止、停用或卸载插件。删除实例前还需解除路由、灾备和已有数据引用。

<a id="sec-app-b-7"></a>
### 7. 验收与排错

以下测试使用本地 HTTP 测试服务器模拟远端 WebDAV，覆盖静态端写入、插件区间读取、未知长度写入、单对象存在性校验、单对象删除和静态端回读；插件侧走进程内真实 mTLS gRPC。在仓库根目录运行（Linux / macOS / Windows 通用）：

```sh
go test ./src/core/storage/driver/webdav -run "^TestWebDAVManagedPluginE2ESwitchAndRollback$" -count=1 -v
go test ./src/core/storage -run "^TestManagedPluginProcessServesGRPCOverBootstrapPipe$" -count=1 -v
```

> **Windows 补充提示**：如果同时运行链接了宿主 CGO（FFmpeg）的测试，需先确保已启用 CGO，并把 FFmpeg 动态库目录加入当前终端 `PATH`（例如 PowerShell 中执行 `$env:PATH = "$PWD\plugins\ffmpeg\n7.0.2\bin;$env:PATH"`），否则启动测试可能报 `0xc0000135`。

开发新后端时可从 [WebDAV 切换测试](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go) 改写。发布前在隔离的测试实例完成以下检查。

- [ ] 同一插件绑定两个实例，使用相同 key 写入不同内容，确认互不影响。同名 `testconfig` 不会替换线上实例。
- [ ] 校验空对象、未知长度、区间读、特殊字符 key 及单对象删除。读写中途取消后可释放连接。
- [ ] 真实安装并重启插件，验证启动帧握手、失效句柄可恢复、旧对象可读、离线时路由仍保留。区分进程 `ProcessState`、绑定 `BindingState`、实例 `InstanceState` 和后端 `BackendHealth`。
- [ ] 有续传能力时，在上传中重启、换绑和回滚，核对最终大小与内容。支持 OAuth 时覆盖重新授权、清除授权和重启恢复。
- [ ] 在隔离前缀完成写入、读取、删除闭环，回滚后能读取插件写入的数据。纯插件类型通过兼容的上一版本验证。
- [ ] `--check` 输出包含 `transport=grpc/1/mtls`（声明 `ConfigSchemaRaw` 时含 `config_schema_version=1`），且清单包含 `transport` 与 `--bootstrap-stdin`、无 `health.path`/`--token`/`${TOKEN}`。
- [ ] 若声明 `config_schema`：`config.schema.json` 使用 UTF-8 LF 编码、已打入包内且列入 `runtime.required_files`，与二进制内嵌字节 SHA-256 完全一致，`GET /storage/schema` 返回正常且 `ETag`/`304` 生效。

| 现象 | 优先检查 |
| --- | --- |
| 预检成功但进程启动失败或 30 秒后退出 | 是否缺少 `--bootstrap-stdin`；启动帧是否经 stdin 下发；插件是否调用 `RunManagedPlugin`；查看进程日志与退出码 |
| 安装报 `ErrTransportRequired` / `ErrLegacyManagedArg` / `ErrManagedMinVersionRequired` | 清单是否声明 `transport: grpc/1/mtls`、`min_service_version >= 1.5.0`、`args` 含 `--bootstrap-stdin` + `${PORT}`，且未保留 `health.path`/`--token` |
| 安装/启动报 `config_schema_invalid` / `config_schema_mismatch` 或 `GET /storage/schema` 报 `503 SchemaUnavailable` | 包内 `config.schema.json` 是否缺失、为符号链接、体积超 32 KiB、Schema 规则非法，或文件被改成 CRLF / 修改后未重新编译内嵌同一字节 |
| 进程 `ready` 但实例 `init_failed` | 构造表键、请求类型、`Root` 和 `Settings`；临时实例是否误带 `oauth_callback`；用 `testconfig` 单独复现 |
| 实例 `pending_auth` | 先完成宿主授权，检查当前授权代次和回调结果（当前仅 `onedrive`/`googledrive` 会话具备回调凭据） |
| 宿主报 `ErrPluginUnavailable` | 插件是否返回了裸 gRPC 状态码而未附 `PluginError` 详情；单条消息是否超过 4 MiB；服务/RPC 是否与 `GetCapabilities` 一致 |
| `UploadRange` 返回 `field=fragment_size` | 区间是否超过实例策略上限（`max(default,min,max)`，未设置字段按 `0` 计算；结果为 `0` 或超过 `1 GiB` 时按 `1 GiB` 处理）；字节数是否恰为 `end-start+1` |
| `IdentityMismatchError` 或版本不可选 | 核对版本级 `storage_type`/`transport`、包内清单、平台、宿主版本范围与两套协议版本；制品 `min_service_version` 是否与包内一致 |
| 对象路径多一层或找不到对象 | 核对 `Root` / 前缀拼接次数及 `Stat` 返回的逻辑 key 归一化规则 |
| Windows 测试启动返回 `0xc0000135` | 检查 FFmpeg DLL 所在目录是否已加入当前测试进程的 `PATH`（纯插件 `CGO_ENABLED=0` 构建不受影响） |

---

<a id="sec-appendix-c"></a>
## 附录 C：存储驱动插件化实施流程与验证记录

- 实施日期：2026-12-10
- 当前仓库：`Lumichera/lumichera_service`
- 评审与方案依据：存储驱动插件化方案审阅
- 同步更新文档：扩展 Manifest 契约、GitHub Registry 接入、远端存储：功能与流程、远端存储配置 API

本文记录远端存储驱动（`webdav`、`s3`、`onedrive`、`googledrive`）插件化在当前仓库的完整实施流程、代码落点、缺陷修复、验证结果及过渡期收尾约束。

> **历史阶段提示**：本附录记录的是 2026-12-10 HTTP/REST 原型阶段的实施过程与验证快照，文中出现的 `/storage/v1/health`、`/storage/v1/instances`、`PluginServer`、`RunStoragePlugin` 等均为已退役的历史实现；当前 Managed Storage 传输已整体迁移为[附录 A](#sec-appendix-a) 所述的原生 gRPC over HTTP/2 + mTLS（`RunManagedPlugin`）。阅读现行契约请以附录 A、附录 B 及当前源码为准。

---

<a id="sec-app-c-1"></a>
### 1. 实施前检查与基线确认

1. 核对方案文档与第二轮审阅结论，确认以下不可变契约与边界：
   - 复用现有 `expand` 扩展商店、Manifest、Catalog、Supervisor、HealthMonitor、RuntimeStore 与撤销策略基础设施；
   - `local` 驱动长期内置并与托管存储插件共用同一个 `storage.Registry`；
   - 宿主永久保留 WebDAV 本地目录模式（`LocalPath = true` + 合并布局），不依赖静态远端 `driver/webdav` 包；
   - 宿主继续持有 `blob`/`cache` 路由、对象逻辑 key、副本表、断点续传会话表、本地热缓存/临时文件、本地缩略图落盘及 OAuth 持久化；
   - 保持严格无环导入方向：`service/app/expand` → `core/app` → `config` → `core/storage` → `core/remote`（跨层协作全部通过钩子/接口在 `src/main.go` 装配）；
   - 过渡期在 `src/main.go` 保留远端静态驱动导入以便按实例回滚，正式移除前须经由升级预检阻断未迁移实例。
2. 在 Windows 环境配置 FFmpeg / ImageMagick / Vips 动态库路径后执行基线测试，确认 `core/app`、`core/storage`、`config`、`service/app/expand`、`service/storage`、`service/userfile` 等既有测试通过。

---

<a id="sec-app-c-2"></a>
### 2. 分阶段实施流程与代码落点

<a id="sec-app-c-2-1"></a>
#### 2.1 阶段一：协议冻结与扩展框架接入

1. **新增公开扩展类型与 Manifest 校验**：
   - 新增 `TypeStorage PluginType = "Storage"` 并纳入 `IsPublicExpandType`。
   - 冻结 `SupportedStorageProtocolVersion = "1"` 及配套哨兵错误（`ErrStorageProtocolVersionRequired`、`ErrUnsupportedStorageProtocolVersion`、`ErrStorageDriversRequired`、`ErrInvalidStorageDriver`、`ErrStorageModeUnsupported`、`ErrStorageAutoStartRequired`）。
   - 在 `ParseManifest` / `CheckCompatibility` / `ToInstance` 中强制约束：`Storage` v1 仅允许 `mode == "managed"` 与 `runtime.auto_start == true`，必填合法 `storage_protocol_version` 与规范化后恰好一个去重小写 `storage_type`（禁止 `"local"` 与多个不同驱动类型 `ErrMultipleStorageDrivers`）；非 `Storage` 扩展禁止声明这两个字段。
   - 在 Catalog 的 `AppInstance` 中向后兼容持久化 `storage_type` 与 `storage_protocol_version`。
2. **接入商店目录、安装器与探活**：
   - 在 `registryVersion`、`StoreItem`、`RegistryVersionView` 中新增版本级 `storage_type` 与 `storage_protocol_version`，新增 `Registry.InstallableStoragePlugins()`。
   - 目录同步接受结构合法的未来 `Storage + external` 版本及缺失存储元数据的历史条目，在选版与详情预览阶段按版本标记 `Compatible: false`。
   - 安装器暂存阶段核对目录与包内 `manifest.json` 的存储元数据一致（不一致以 `IdentityMismatchError` 拒绝）；`Storage` 首次安装保持 `activated == false` 且不自动启动，升级已启用实例时保留 `activated == true` 并重启。
   - 拒绝手工 `/appstore/expand/register` 注册 `Storage` 类型；`Expand.PingStatus` 通过 `Supervisor.ManifestOf` 读取各插件的 `health.path`（如 `/storage/v1/health`）与 `timeout_sec`。
3. **冻结存储数据面协议与错误编码**：
   - 共享 `storage.ErrThumbTooLarge`（在 `driver/s3` 中作为别名复用）。
   - 定义回环 HTTP 数据面端点、握手响应 `PluginCapabilitiesResponse`、实例初始化 `InstanceInitRequest`/`Response`、可选能力快照 `OptionalCapabilities`、纯内存分片计算 `UploadStrategy.ComputePartSize`、四维运行态诊断 `InstanceDiagnostics`、可延后哨兵错误及保留 `errors.Is` 语义的 `WireError` 编解码。

代码落点：
- [src/config/plugin.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/plugin.go)
- [src/core/app/protocol.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/protocol.go)、[src/core/app/manifest.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/manifest.go)、[src/core/app/index.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/index.go)
- [src/service/app/expand/registry_catalog.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/registry_catalog.go)、[src/service/app/expand/store.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/store.go)、[src/service/app/expand/registry_store.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/registry_store.go)、[src/service/app/expand/installer.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/installer.go)、[src/service/app/expand/expand.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/expand.go)
- [src/core/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/storage.go)、[src/core/storage/plugin_protocol.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_protocol.go)
- 测试：[src/core/app/storage_manifest_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/storage_manifest_test.go)、[src/core/storage/plugin_protocol_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_protocol_test.go)、[src/service/app/expand/storage_expand_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/storage_expand_test.go)

---

<a id="sec-app-c-2-2"></a>
#### 2.2 阶段二：宿主代理、配置模型、并发协调与扫描联动

1. **宿主代理与可复用插件服务端**：
   - 实现 `OfflinePluginDriver`（仅实现基础 `Storage` 与诊断接口，避免离线状态误暴露可选能力）。
   - 实现 `PluginProxyCore`：不设全局 `http.Client.Timeout` 以保障大文件流式传输、启用 `DisableCompression: true`、未知长度 `Put` 落盘至 `TempDir()`、`trackedReadCloser` 持有在途计数直至 `Close()`、支持 `BeginDrain`/`ResumeFromDrain`/`ForceCancel`/`MarkPolicyBlocked`、游标分页 `List` 提前退出、以及 `instance_not_found` 的 singleflight 去重重建。
   - 实现 32 组合静态包装器 `WrapPluginProxy`，保证宿主代理向业务层暴露的 Go 可选接口集合（`StreamPutter` / `MultipartUploader` / `FragmentUploader` / `ThumbRenderer` / `Sizer`）与握手快照完全一致，且 `MultipartPartSize` / `FragmentPartSize` 零 RPC 纯内存计算。
   - 实现可复用的带鉴权回环服务端 `PluginServer`（含健康检查、`/shutdown`、能力查询、幂等实例初始化、临时句柄 TTL 回收及全套数据面/分片/缩略图/OAuth 推送端点）与独立进程运行器 `RunStoragePlugin`。
2. **Registry、配置模型与运行时生命周期协调**：
   - `storage.Registry` 新增 `Options.PluginID`、`SetPluginDriverOpener`、`SwapDriver`、`InstanceDiagnostics`；插件运行态不可用时为单实例装配离线句柄并保留路由，结构错误整体拒绝并保持旧表。
   - `core/config` 新增 `SetSilent`（供 OAuth 静默写回，避免触发整表 `Registry.Reload`）；`config/storage.go` 新增三态 `PluginID`/`PluginIDSet`、`StorageConfigRevision`、`WithStorageConfigLock`、`UpsertStorageDriverLocked`、`DeleteStorageDriverLocked`，将 `statebackup` 纳入 `StorageDriverReferences`，并禁止 `local` 与本地目录 `webdav` 绑定 `plugin_id`。
   - `core/app` 新增 `RuntimeStore.AddChangeListener` 与 `Supervisor` 停机原因（`StopReason`：`Normal`/`Upgrade`/`Restart`/`Shutdown`/`ForcePolicy`）及 `SetPreStopHook`。
   - `service/app/expand/storage_hooks.go` 定义 `StorageExpandCoordinator`：阻断已绑定插件的停用/停止/卸载（返回冲突）、在升降级暂存期与提交锁内双重校验在用驱动类型覆盖与协议兼容、在提交锁外执行有界排空、策略吊销时立即回调 `OnPolicyBlocked` 并以 `StopReasonForcePolicy` 强制停机。
3. **准入控制、DB 引用查询、API 与扫描联动**：
   - `model/file` 新增 `QueryDriverDBReferences`（覆盖全状态副本与未完成会话）与 `SampleDriverReadyObjectKeys`，并在写入事务接入 `AcquireInstanceWrite` 准入钩子。
   - `service/storage` 实现 `AdmissionCoordinator`、`BackendLocation` 规范化比对、`PluginManager`（冷启动对账、候选临时探测、运行态监听热替换）及 `PutDriver`/`DeleteDriver`/`PatchSettings`/`PutRoutes` 有序锁协调；`/storage/support` 透出 `StaticSupported`、`InstallablePlugins`、`InstalledPlugins`、`ReadyPlugins` 与 `StoragePlugins`。
   - `api/storage` 与 `controllers/storage` 接入三态 `PluginID` 表单字段与 `409 Conflict` 映射。
   - `service/userfile` 新增 `NotifyStorageDriverReady`（合并唤醒并重置游标 `afterID = 0`），延后非就绪目标且保留离线/取消失败的未完成会话，`streamToTarget` 纳入写准入控制。
   - 调整 `src/main.go` 启动顺序：`WatchStorageConfig()` → `StartRuntime()` 与 `registry.Start()` → `StartPromoteScanner()`。

代码落点：
- [src/core/storage/plugin_proxy.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go)、[src/core/storage/plugin_server.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_server.go)、[src/core/storage/plugin_runner.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_runner.go)、[src/core/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/admission.go)、[src/core/storage/registry.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/registry.go)
- [src/core/config/core.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/config/core.go)、[src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go)
- [src/core/app/runtime.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/runtime.go)、[src/core/app/supervisor.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/app/supervisor.go)、[src/service/app/expand/storage_hooks.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/storage_hooks.go)
- [src/model/file/driver_refs.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs.go)、[src/model/file/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/wrapper.go)、[src/model/file/storage/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/wrapper.go)、[src/model/file/storage/part/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/part/wrapper.go)
- [src/service/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/admission.go)、[src/service/storage/backend_location.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/backend_location.go)、[src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go)、[src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go)
- [src/api/storage/form.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/form.go)、[src/api/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/storage.go)、[src/api/storage/callback.go](https://github.com/Lumichera/lumichera_service/blob/main/src/api/storage/callback.go)、[src/controllers/storage/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/controllers/storage/storage.go)
- [src/service/userfile/scan.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/scan.go)、[src/service/userfile/promote.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/promote.go)、[src/service/userfile/resume.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/resume.go)、[src/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/main.go)
- 测试：[src/core/storage/plugin_proxy_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy_test.go)、[src/service/storage/plugin_coord_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_coord_test.go)、[src/service/userfile/plugin_promote_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/plugin_promote_test.go)

---

<a id="sec-app-c-2-3"></a>
#### 2.3 阶段三：WebDAV 托管插件试点与宿主本地目录适配

1. 在宿主核心落地 [src/core/storage/webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go)，完整保留 `base_url`/`url`/`endpoint`、`path_prefix`/`prefix`、`root`、`IsWebDAVLocalPath` 与 `JoinWebDAVLocalRoot` 映射逻辑，使本地目录模式 `webdav` 在不导入静态远端 `driver/webdav` 时也能直接构造内置 `localDriver`（`LocalPath = true`、支持合并布局、禁止绑定 `plugin_id`）。
2. 交付独立托管插件入口 [src/cmd/storage-plugin-webdav/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-webdav/main.go) 与清单 [plugins/storage/webdav/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/webdav/manifest.json)。
3. 修复 [src/core/storage/driver/webdav/webdav.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/webdav.go) 中非递归 `List`（`Recursive: false`）未拼接 `d.pathPrefix()` 的既有缺陷。

测试：[src/core/storage/webdav_local_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local_test.go)、[src/core/storage/driver/webdav/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/webdav/plugin_e2e_test.go)

---

<a id="sec-app-c-2-4"></a>
#### 2.4 阶段四：S3 托管插件与七牛渲染修复

1. 修复 [src/core/storage/driver/s3/render.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/render.go) 中 `rejectIfTooLargeForRender` 传入已拼接物理键调用 `d.Stat` 导致 `root`/`key_prefix` 重复拼接的问题，改为使用逻辑 `key` 调用 `d.Stat`。
2. 在 S3 驱动中补充 `RenderThumbEnabled()` 与 `DefaultMultipartStrategy()`，确保插件实例仅在开启渲染时暴露 `ThumbRenderer` 接口、关闭时零 RPC 回退本地缩略图。
3. 交付独立托管插件入口 [src/cmd/storage-plugin-s3/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-s3/main.go) 与清单 [plugins/storage/s3/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/s3/manifest.json)。

测试：[src/core/storage/driver/s3/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/s3/plugin_e2e_test.go)（验证静态→插件→重启跨进程沿用原 `uploadId`、ETag 与完成大小、取消清理、>20 MB 拦截及关闭渲染零 RPC 回退）

---

<a id="sec-app-c-2-5"></a>
#### 2.5 阶段五：OneDrive / Google Drive OAuth 回环写回与插件交付

1. **插件侧写回器**：落地 [src/core/storage/plugin_oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go)（`PluginOAuthWriteback`），实现 persist-before-publish、确认丢失时复用同一 `update_id` 的幂等重试以及宿主主动推送时的代次推进。
2. **宿主侧 OAuth 协调器**：落地 [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go)（`OAuthCoordinator`），监听 `127.0.0.1:0` 独立回环端点，校验 7 项身份/代次字段，按实例串行写回（`SetSilent`）、支持幂等重放、支持用户重新授权与清除凭据后的主动推送，并提供 `RefreshForCandidateSwitch` 在原插件离线/吊销且令牌过期时按实例完成一次宿主回退刷新（区分失效需重授权与可重试网络故障，且绝不向候选临时句柄透出线上 `refresh_token`）。
3. **驱动适配与独立插件**：
   - 统一 OneDrive 与 Google Drive 对历史 `expiresin`/`expires_in`、`acquiredat`/`acquired_at` 的配置解析；OneDrive 刷新保留用户配置的自定义 `scope`（仅未配置时使用默认范围）。
   - 在两种驱动中实现 `NewForPlugin`、`FragmentStrategy` 与 `ApplyOAuthUpdate`，并在 OAuth 授权回调与 `src/main.go` 完成挂载。
   - 交付 [src/cmd/storage-plugin-onedrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-onedrive/main.go) + [plugins/storage/onedrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/onedrive/manifest.json) 与 [src/cmd/storage-plugin-googledrive/main.go](https://github.com/Lumichera/lumichera_service/blob/main/src/cmd/storage-plugin-googledrive/main.go) + [plugins/storage/googledrive/manifest.json](https://github.com/Lumichera/lumichera_service/blob/main/plugins/storage/googledrive/manifest.json)。

代码落点：
- [src/core/storage/plugin_oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go)、[src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go)、[src/service/storage/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth.go)
- [src/core/storage/driver/onedrive/config.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/config.go)、[refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/refresh.go)、[onedrive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/onedrive.go)
- [src/core/storage/driver/googledrive/config.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/config.go)、[refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/refresh.go)、[drive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/drive.go)
- [src/service/drive/onedrive/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/onedrive/oauth.go)、[src/service/drive/google/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/google/oauth.go)
- 测试：[src/service/storage/oauth_coordinator_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator_test.go)、[src/core/storage/driver/onedrive/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/plugin_e2e_test.go)、[src/core/storage/driver/googledrive/plugin_e2e_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/plugin_e2e_test.go)

---

<a id="sec-app-c-2-6"></a>
#### 2.6 阶段六：兼容回滚演练、升级预检与文档同步

1. **升级预检**：落地 [src/service/storage/preflight.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/preflight.go)，提供 `CheckStaticRemoteDriversMigrated` 与 `PreflightCheckStaticRemoteMigration`，自动豁免 `local` 与本地目录模式 `webdav`，检出未绑定 `PluginID` 的静态远端实例时返回 `*StaticRemoteDriversUnmigratedError`（包装 `ErrStaticRemoteDriversUnmigrated`）。
2. **兼容、切换、回滚与多副本回退演练**：落地 [src/service/storage/compat_drill_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/compat_drill_test.go)，以历史配置样本验证 `local` 读写、`cache` 路由、`statebackup` 引用保护、无静态 `driver/webdav` 导入下的本地 WebDAV 适配、静态↔插件在线切换与回滚，以及插件停机/离线时的四维诊断与多副本读回退。
3. **四份文档同步（历史文档，已整合归档到本指南）**：
   - docs/expand-manifest-spec.md：补充 `Storage` 清单字段、示例、健康探活路径、首次安装启用位及 `windows/amd64` 认证与 Linux 进程组异常退出差异说明；
   - docs/github-registry-integration.md：补充版本级 `storage_type`/`storage_protocol_version`、兼容同步、暂存一致性校验、升降级绑定覆盖检查与策略吊销规则；
   - docs/remote-storage.md：补充第 9 节存储驱动插件化架构、绑定/切换/回滚、OAuth 写回、冷启动与故障观测、升级预检及排查项；
   - docs/storage-config-api.md：补充 `/storage/support` 新增字段、`Driver.PluginID` 与 `Diagnostics`、三态 `PluginID` 表单语义、`Force=true` 硬校验边界、`409 Conflict` 与 `testconfig` 候选临时句柄隔离说明。

---

<a id="sec-app-c-3"></a>
### 3. 实施过程中发现并修复的问题

1. **WebDAV 非递归 `List` 前缀遗漏**：`driver/webdav/webdav.go` 在 `Recursive: false` 时构造 `prefixPath` 漏拼 `d.pathPrefix()`，导致配置 `root`/`path_prefix` 后浅层列举返回空集；已修复为统一拼接。
2. **S3 七牛缩略图大小预检双重前缀**：`driver/s3/render.go` 中 `rejectIfTooLargeForRender` 传入物理键调用 `d.Stat`（而 `d.Stat` 内部会再次拼接 `root`/`key_prefix`），导致带前缀配置下误报对象不存在或绕过大小拦截；已修复为传逻辑 `key`。
3. **独立插件零 CGO 构建隔离**：主程序因音视频/图像处理依赖 CGO（Windows 运行测试需在 `PATH` 中包含 `plugins\ffmpeg\n7.0.2\bin`、`plugins\magick\n7.1.2`、`plugins\vips\n8.17.1\bin`）；四个存储插件入口 `src/cmd/storage-plugin-*` 刻意不引入主程序 CGO 依赖，均支持 `CGO_ENABLED=0` 纯静态编译。

<a id="sec-app-c-3-1"></a>
#### 3.1 实施审阅 P1 问题修正记录

对照 存储驱动插件化实施审阅 完成全部 5 项 P1 修复并补齐回归用例：

1. **OAuth 写回与配置重载锁序消除死锁**：将 `storageOAuthTokenLock` 严格收口为叶锁（持锁期间绝不触发同步监听重载或网络 I/O）。在 [src/core/config/core.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/config/core.go) 新增 `NotifyChanged` 与 `SwapStoreForTest`，在 [src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go) 新增静默写盘 + 延后通知机制（`WithStorageConfigLock` / `WithStorageConfigLockDeferredNotify` / `SetStorage*Silent`），使 `PutDriver`、`PatchSettings`、`PutRoutes`、`DeleteDriver`、`UpsertStorageDriver`、`DeleteStorageDriver`、`ClearStorageOAuthToken` 均在释放全部配置写锁与 Catalog 提交锁后再派发配置监听重载；回归测试 `TestP1_OAuthWritebackAndConfigReloadNoDeadlock` 验证并发结构配置提交与 OAuth 回环写回均顺利完成。
2. **运行态对账 CAS 发布与过期句柄回收**：在 [src/core/storage/registry.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/registry.go) 新增 `SwapDriverCAS`，在 [src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 新增 `AdvanceBindingGeneration` 与发布前全量复核（当前配置绑定、绑定代次、授权代次、运行代次与策略许可），并在 [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 防止过期代次覆盖活跃租约并支持 `RevokeCallbackHandle`；过期握手结果被拒绝时主动 `Close()` 释放远端句柄并清理租约；回归测试 `TestP1_StaleReconcileDoesNotOverwriteSwitchOrRollback` 覆盖握手挂起期间回滚与释放验证。
3. **换绑统一排空业务写入与未完成会话核验**：在 [src/service/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/admission.go) 新增 `MarkSwitching` / `ClearSwitching` / `IsSwitching` 阻断切换期间新业务写入，在 [src/model/file/driver_refs.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs.go) 新增 `ListDriverOpenUploadSessions`，在 [src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 使静态→插件、插件→静态与跨插件切换统一执行「关闭新写入准入 → 有界等待已准入写入与 DB 事务结束 → 代理排空 → 校验未完成 `Multipart`/`Fragment` 会话可沿用原凭证恢复」，超时或不兼容时保留原绑定并恢复准入与旧代理入口；回归测试 `TestP1_SwitchDrainsBusinessWritesAndChecksOpenSessions` 覆盖全路径。
4. **`Force=true` 保持候选实例初始化硬校验**：在 [src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 新增 `validateCandidateInstanceInit`，无论 `Force` 真假均独立执行临时候选实例初始化（`POST /storage/v1/instances`），仅对未授权 OAuth 实例的 `ErrInstancePendingAuth` 保留待授权语义，`Force=true` 仅控制跳过远端后端连通性探测；回归测试 `TestP1_ForceTrueRejectsFailedInstanceInitAndPreservesPendingOAuth` 覆盖新建、无样本换绑与待授权 OAuth 场景。
5. **升降级排空后中止的统一恢复**：在 [src/service/app/expand/installer.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/app/expand/installer.go) 在 `DrainPluginInstances` 成功后通过统一 `defer` 保证停旧进程前任意复核失败均触发 `ResumePluginInstances`，并在 [src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 的 `ResumePluginInstances` 中核验策略许可与当前 `RuntimeGeneration` 仍一致；回归测试 `TestP1_UpgradeAbortAfterDrainResumesOldProxy` 与 `TestP1_ResumePluginInstancesChecksPolicyAndGeneration` 覆盖注入复核失败与代次/策略门控。

<a id="sec-app-c-3-2"></a>
#### 3.2 第二轮实施复审（4 项 P1 + 2 项 P2）修正记录

对照 存储驱动插件化实施复审（第二轮） 完成全部 6 项修复与回归测试（见 [src/service/storage/p2_round2_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p2_round2_fixes_test.go)）：

1. **P1 #1 候选运行代次全程绑定**：在 [src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 新增 `OpenCandidateDriverPinned`，在 [src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 使能力握手、实例初始化、既有对象抽样、未完成会话校验、连通性探测与提交临界区全程绑定到同一个 `RuntimeGeneration` 快照；若提交前发生代次切换直接返回 `409 PluginGenerationChanged` 并保留原绑定（回归：`TestR2_P1_CandidateGenerationSwitchBlocksForceCommit`）。
2. **P1 #2 已准入写入的嵌套模型提交沿用外层租约**：在 [src/core/storage/admission.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/admission.go) 新增可校验的 `WriteLease` / `AcquireInstanceWriteLease` / `AcquireInstanceWriteWithLease` / `BindWriteLease` / `WithWriteLease`，并接入 [src/model/file/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/wrapper.go)、[src/model/file/storage/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/wrapper.go)、[src/model/file/storage/part/wrapper.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/storage/part/wrapper.go) 及 [src/service/userfile/promote.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/promote.go)、[resume.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/resume.go)、[resume_store.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/resume_store.go)，使换绑期间已准入晋升可沿用外层租约完成模型层提交，同时拒绝未准入新操作与已释放租约（回归：`TestR2_P1_AdmittedWriteNestedCommitAllowedWhileNewWritesBlocked`）。
3. **P1 #3 全量分页核验未完成续传会话**：在 [src/model/file/driver_refs.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs.go) 新增 `ForEachDriverOpenUploadSessions` 按页遍历 `false` 与 `committing` 两种状态的全部记录，移除固定 20 条上限；[src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 的 `verifyAllCandidateOpenSessions` 全量校验全部有效未过期会话（回归：`TestR2_P1_SwitchVerifiesOpenSessionsBeyond20AndCommitting`）。
4. **P1 #4 两阶段 OAuth 租约（待发布与生效分离）**：在 [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 将租约拆分为 `PrepareCallbackConfig`（仅登记 `pendingLeases`）、`ActivateCallbackLease`（仅在确认发布后切换 `activeLease` 并撤销旧凭证）与 `DiscardCallbackLease`（仅清理待发布租约），确保初始化失败或迟到对账丢弃绝不影响线上旧代理写回已轮换的 refresh token（回归：`TestR2_P1_UnpublishedOrFailedOAuthHandlePreservesActiveLease`）。
5. **P2 #5 结构配置修订与 OAuth 令牌轮换解耦**：在 [src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go) 使静默 OAuth 令牌写回（`SetStorageDriversSilent`）不再推进结构配置修订 `storageConfigRevision`，而结构性变更（`Upsert`/`Delete`/`ClearOAuth`/`SetStorageDrivers`）继续推进修订；离线 OAuth 回滚可在单次 `PutDriver` 中完成兜底刷新与切换，并发外部修改仍被 `ConfigRevisionChanged` 拦截（回归：`TestR2_P2_OfflineOAuthRollbackSucceedsInSingleCallAfterHostRefresh`）。
6. **P2 #6 `PatchSettings` 全量前置校验**：在 [src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go) 与 [src/config/statebackup.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/statebackup.go) 导出 `ValidateStorageScannerWaitTime` 与 `ValidateStorageStateBackupPatch`，[src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 的 `PatchSettings` 在写入任何字段前先完整校验全部候选字段（驱动引用、扫描间隔、状态灾备补丁），任一失败时磁盘与运行态均保持旧值（回归：`TestR2_P2_PatchSettingsValidationFailureLeavesDiskAndRuntimeUnchanged`）。

<a id="sec-app-c-3-3"></a>
#### 3.3 第三轮实施复审（4 项 P1 + 1 项 P2）修正记录

对照 存储驱动插件化实施复审（第三轮） 完成全部 5 项修复与真实数据库/并发回归测试：

1. **P1 #1 普通编辑提交全量核对配置修订与绑定一致性**：在 [src/service/storage/service.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 使所有 `PutDriver` 提交（不再限于 `isSwitch`）均在配置写锁内复核 `curRev == revBefore` 及最新 `PluginID` 未变，拦截并发换绑后的过期普通编辑覆盖（回归：`TestR3_P1_ConcurrentEditRejectedAfterSwitchBinding`，[p3_round3_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p3_round3_fixes_test.go)）。
2. **P1 #2 替代 OAuth 句柄激活原子校验 `token_version` 并在轮换后重同步**：在 [src/service/storage/oauth_coordinator.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 为待发布租约记录发放时的 `tokenVersion`，提供 `TryActivateCallbackLease` 在实例 OAuth 锁内原子校验 `lease.tokenVersion == st.tokenVersion` 并执行 `Registry.SwapDriverCAS`；若初始化期间旧句柄已轮换推进版本，则保留旧活跃租约、释放过期替代句柄，由 [src/service/storage/plugin_manager.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 自动重读最新持久化令牌重试初始化（回归：`TestR3_P1_ReplacementOAuthHandleDetectsTokenRotationAndResyncs`）。
3. **P1 #3 主键稳定游标分页查询未完成会话**：在 [src/model/file/driver_refs.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs.go) 以 `WHERE driver = ? AND complate IN ('false', 'committing') AND id > afterID ORDER BY id ASC LIMIT 0, pageSize` 替换 `LIMIT/OFFSET` 分页，并导出 `ForEachDriverOpenUploadSessionsDB`；使用真实 SQLite 数据库在翻页间隙完成并删除第 1 页记录完成回归验证（`TestR3_P1_RealSQLOpenSessionCursorSkipsNothingOnConcurrentDeleteAndComplete`，[driver_refs_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/model/file/driver_refs_test.go)）。
4. **P1 #4 晋升获取 `WriteLease` 后重解析当前运行态驱动**：在 [src/service/userfile/promote.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/promote.go) 的 `streamToTarget` 获取写入准入租约后立即从 `storage.Default().Driver(target.Name)` 重解析当前驱动并复核 `isTargetDeferred`，杜绝换绑后晚到晋升写入退役旧驱动（回归：`TestR3_P1_PromoteReResolvesLiveDriverAfterWriteLease`，[plugin_promote_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/userfile/plugin_promote_test.go)）。
5. **P2 #5 `PatchSettings` 单快照原子落盘（含 `statebackup`）**：在 [src/core/toml/toml.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/toml/toml.go) 新增 `MergeAndSaveAtomic`（先原子写盘成功再更新内存缓存）、在 [src/core/config/core.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/config/core.go) 新增 `SetMapSilentAtomic`、在 [src/config/statebackup.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/statebackup.go) 与 [src/config/storage.go](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go) 新增 `WithStorageStateBackupPatchLocked` / `SetStorageSettingsBatchSilent`，使普通设置与状态灾备补丁通过单次原子写盘提交，保存失败时磁盘、内存与监听均完整保留旧值（回归：`TestR3_P2_PatchSettingsSaveFailureRollsBackBothDiskAndMemory`）。

<a id="sec-app-c-3-4"></a>
#### 3.4 第四轮实施复审修正记录

- OAuth 实例初始化在实例写回锁内重读已保存令牌，并签发同一快照的授权代次和令牌版本。初始化 RPC 在锁外执行。若 RPC 期间旧句柄完成轮换，宿主激活时拒绝该替代句柄并用最新快照重试。[OAuth 协调器](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) · [初始化链路](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go)
- TOML 普通保存与批量保存共享存储锁，批量保存持锁完成快照生成、落盘及内存发布。普通设置、灾备设置和其他配置分节的保存均通过同一存储锁串行落盘。[TOML 存储](https://github.com/Lumichera/lumichera_service/blob/main/src/core/toml/toml.go)
- 换绑关闭写入准入后，新晋升任务按排空状态延后。管理接口继续将同一准入错误映射为 `409 Conflict`。[写入准入](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/admission.go)


<a id="sec-app-c-3-5"></a>
#### 3.5 第五轮实施复审修正记录

- 将用户清除 OAuth、重新授权落盘与插件回调写回纳入同一实例 OAuth 锁协调：[config.ClearStorageOAuthTokenDeferredNotify](https://github.com/Lumichera/lumichera_service/blob/main/src/config/storage.go) 在叶锁内清除并延后派发配置监听；[OAuthCoordinator.ClearOAuthWith](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 与 [OAuthCoordinator.CommitOAuthReauthorized](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 在同一实例锁内先持久化变更再同步推进 `authGen`/`tokenVersion`，解锁后再锁外派发配置监听并推送插件通知；[onedrive/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/onedrive/oauth.go) 与 [google/oauth.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/drive/google/oauth.go) 接入原子提交与清除钩子并由 `SetDefaultOAuthCoordinator` 自动装配（回归：`TestR5_P1_ClearOAuthCoordinationRejectsStaleCallbacksBeforeAndAfterPersist`、`TestR5_P1_ReauthCoordinationRejectsStaleCallbacksBeforeAndAfterPersist`、`TestR5_P1_GoogleReauthAndClearCommitHooks`，[p5_round5_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p5_round5_fixes_test.go)）。
- 在 [PluginManager.reinitInstanceFromHost](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 中激活 OAuth 租约或发布重初始化端点前，通过 `validateReinitResultCurrent`（及 OAuth 实例锁内再次复核）严格校验绑定代次、授权代次、运行代次与当前持久化配置；失效时清理待发布租约并释放远端新句柄、返回可延后错误（`IsDeferrableError`），同时在 [PluginProxyCore.UpdateEndpoint](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 拒绝对已关闭/策略阻断代理覆写端点（回归：`TestR5_P1_ReinitRejectsStaleResultOnBindingAuthAndRuntimeGenChanges`）。


<a id="sec-app-c-3-6"></a>
#### 3.6 第六轮实施复审修正记录

- 修复重授权推送阻塞与失败后旧代理仍可接收请求的问题：在 [CommitOAuthReauthorized](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 提交新授权时立即通过 [PluginProxyCore.MarkAuthOffline](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 阻断旧凭据代理接收新请求；仅当插件确认 `PushOAuthUpdate` 成功（或 `ErrInstanceNotFound` 后经 [PluginManager.ReconcileDriver](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 重建成功）才恢复就绪态；推送失败时保持可恢复的 `ErrPluginOffline` 状态并提供 [OAuthCoordinator.RetryOAuthPush](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 重试恢复路径，同时让 `SetDefaultOAuthCoordinator` 授权提交钩子透传同步失败结果，确保用户可见结果与代理状态一致（回归：`TestR6_P1_ReauthPushBlockingFailureAndRecovery`，[p6_round6_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p6_round6_fixes_test.go)）。
- 修复并发清除/重授权乱序推送时旧更新覆盖新令牌的问题：在 [PluginOAuthWriteback.TryAdvanceFromHostPush](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_oauth.go) 与 `IsStaleOAuthPush` 统一单调代次校验，在 OneDrive（[onedrive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/onedrive.go)、[refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/onedrive/refresh.go)）与 Google Drive（[drive.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/drive.go)、[refresh.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/driver/googledrive/refresh.go)）同一令牌锁内原子校验 `(auth_generation, token_version)` 并拒绝过期更新；宿主侧在 [OAuthCoordinator](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 增加每实例推送串行锁 `pushMu` 与代次复核，并在 [PluginProxyCore.MarkAuthOffline](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) / `PushOAuthUpdate` 拒绝过期代次回退（回归：`TestOneDrivePluginRejectsOutOfOrderOAuthUpdates`、`TestGoogleDrivePluginRejectsOutOfOrderOAuthUpdates`、`TestR6_P1_HostOutOfOrderClearAndReauthCoordination`）。


<a id="sec-app-c-3-7"></a>
#### 3.7 第七轮实施复审修正记录

- 修复迟到的重初始化结果撤销较新授权/绑定/运行门控的问题：在 [PluginProxyCore.UpdateEndpoint](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 锁内严格比较待发布端点与当前门控状态（`closed`、`policyBlocked`、`ready`）及授权/绑定/运行代次，拒绝过期端点；在 [reinitOnce](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 复用既有端点前及 `UpdateEndpoint` 被拒时核对并返回当前门控错误、释放新句柄，并在 [PluginManager.AdvanceBindingGeneration](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 调用 `MarkBindingSuperseded` 同步失效旧代理门控（回归：`TestR7_P1_ReinitOnceRejectsStaleEndpointAfterConcurrentAuthGate`，[p7_round7_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p7_round7_fixes_test.go)）。
- 修复迟到的授权推送成功响应覆盖运行时离线状态的问题：在 [PluginProxyCore.PushOAuthUpdate](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 锁内校验端点身份与代次未变、运行时 `ProcessState == ProcessStateReady` 且当前离线原因确属本授权同步（`oauth_sync_pending` / `oauth_sync_failed` / `PendingAuth`）时才恢复 `ready`，并在 [MarkAuthOffline](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 避免覆盖已发生的运行态故障诊断（回归：`TestR7_P2_LateOAuthPushSuccessDoesNotOverrideRuntimeOfflineOrChangedEndpoint`）。
- 补齐临时推送失败后的生产恢复调用路径：在 [OAuthCoordinator](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 新增按实例去重、受控退避的 `scheduleRetryOAuthPush` 自动重试（在 `Close()` 中优雅停止）并复用 `pushMu` 与 `authGen` 校验防止过期代次覆盖；同时在管理入口 [Service.TestDriver](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/service.go) 对处于 `oauth_sync_failed` / `oauth_sync_pending` 的代理主动调用 `RetryOAuthPush` 触发同步恢复（回归：`TestR7_P2_AutomaticAndManualRetryRecoverAfter503WithoutRestartOrReauth`）。


<a id="sec-app-c-3-8"></a>
#### 3.8 第八轮实施复审修正记录

- 修复迟到的 OAuth 推送成功响应重新启用已失效旧绑定的问题：在 [PluginProxyCore](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 新增持久标志 `bindingSuperseded`，[MarkBindingSuperseded](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 永久标记代理失效、`gateErr = ErrClosed`、写入 `binding_superseded` 错误码并推进诊断中的 `BindingGeneration`；[PushOAuthUpdate](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 在请求前后与响应恢复路径严格检查 `bindingSuperseded` 与 `diag.BindingGeneration`（同时在 `MarkOffline`/`MarkAuthOffline` 保护失效状态不被覆盖），[syncReauthorizedLocked](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 在旧代理返回 `ErrClosed` 时不再误打 `oauth_sync_failed` 并衔接新绑定代理（回归：`TestR8_P1_LateOAuthPushDoesNotReenableSupersededBinding`，[p8_round8_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p8_round8_fixes_test.go)）。


<a id="sec-app-c-3-9"></a>
#### 3.9 第九轮实施复审修正记录

- 将 `Registry.Reload` 的候选准备与实际发布解耦为两阶段提交/回滚：在 [registry.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/registry.go) 新增 `PluginReloadLifecycle`（`Begin`/`Commit`/`Abort`）与 `reloadMu`；[PluginManager.OpenPluginDriver](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 在重载事务期间仅创建并暂存候选句柄（不提前改写 `published`、`boundByPlugin`、`bindingGen` 或激活 OAuth 租约），使切换前并发重授权与清除均准确作用于当前在线的旧代理；在提交边界由 [OAuthCoordinator.WithOAuthReloadCommitLocks](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/oauth_coordinator.go) 与 [PluginManager.commitCandidates](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 统一核对代次、切换 `Registry` 快照、更新发布映射并激活租约（若并发修改导致候选过期则丢弃并按最新状态对账/待授权）；重载失败时通过 `abortReload` 释放候选句柄与待发布租约并完整保留原有映射与活跃租约；同时调整 [PluginProxyCore.PushOAuthUpdate](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/plugin_proxy.go) 允许对已换下但未关闭的旧句柄发送 `"clear"` 清理插件内存凭据而不恢复其就绪态（回归：`TestR9_P1_ReloadStagesCandidatesUntilCommitAndGatesLiveOldProxy`，[p9_round9_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p9_round9_fixes_test.go)）。


<a id="sec-app-c-3-10"></a>
#### 3.10 第十轮实施复审修正记录

- 在 [PluginManager.commitCandidates](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 的提交边界增加候选运行时与策略复核：发布前通过 `evaluatePluginBinding` 重新校验策略许可、插件在线状态及 `RuntimeGeneration == expectedRunGen`，若候选准备后发生插件停止或策略吊销则替换为对应离线/策略阻断句柄并释放旧候选远端句柄；若插件已重启并推进至新运行代次则替换为启动中离线句柄并触发 `ReconcilePluginReady` 按新代次重建上线；同时在 `apply(finalDrivers)` 切换后补充发布后置检查以封闭切换瞬间与异步 `OnRuntimeChanged` 之间的时间窗（回归：`TestR10_P2_ReloadCommitRejectsStaleCandidateOnPluginStopRestartOrPolicyBlock`，[p10_round10_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p10_round10_fixes_test.go)）。


<a id="sec-app-c-3-11"></a>
#### 3.11 第十一轮实施复审修正记录

- 将 [PluginManager.commitCandidates](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 的绑定、授权、运行态与配置核验扩展至离线候选（包括 `PendingAuth`、`Starting`/`Offline` 与 `InitFailed`）：通过 [canPreserveExistingLiveProxy](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/plugin_manager.go) 检查若离线候选准备后并发重授权或运行态恢复已将最新有效的就绪代理发布到注册表，则在提交边界保留该就绪代理、其原绑定代次与活跃 OAuth 租约；若尚未上线但授权令牌已配置则转为 `Starting` 离线句柄并触发 `ReconcilePluginReady` 按最新配置重建；若插件被策略吊销或绑定变更则同步更新离线诊断与绑定代次（回归：`TestR11_P2_OfflineCandidateCommitRespectsConcurrentReauthRuntimeAndBindingChanges`，[p11_round11_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p11_round11_fixes_test.go)）。


<a id="sec-app-c-3-12"></a>
#### 3.12 第十二轮实施复审修正记录

- 修复 `Registry.Reload`、`SwapDriver` 与 `SwapDriverCAS` 将仍被新表引用的驱动加入退休列表的问题：在 [registry.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/registry.go) 新增 `isDriverReferencedIn` 与 `sameDriverInstance`（支持解包比较 `PluginProxyCore` 指针及安全反射比较跨名称复用的同一实例），切换时仅退休不再被新注册表任何槽位引用的旧驱动；并在 `sweepRetiredLocked` 清扫前复核仍在 `r.drivers` 中被引用的对象并移出退休列表而不关闭，防止宽限期到期清扫误关在线代理及其远端插件句柄（回归：`TestR12_P2_RetainedProxyDuringReloadNotRetiredOrClosedOnSweep`，[p12_round12_fixes_test.go](https://github.com/Lumichera/lumichera_service/blob/main/src/service/storage/p12_round12_fixes_test.go)）。


---

<a id="sec-app-c-4"></a>
### 4. 验证记录与结果

#### 4.1 历史实施验证记录

- 验证日期：2026-12-10
- Git 提交：`d0efaf88bb57542250f035024adc14a1b4bdba30`（实施时工作区含未提交实现改动，未单独冻结提交）
- 宿主版本：`src/version/version.go` 默认产品版本为 `1.4.0`；本次 Managed gRPC 实现的目标首个支持版本为 `1.5.0`（`ManagedFirstGRPCHostVersion`），发布前需按实际发行版本复核
- 平台：Windows AMD64
- Go 版本：Go 1.26（`src/go.mod` 声明 `go 1.26.0`）
- Shell 与命令执行目录：PowerShell；命令从仓库根目录 `lumichera_service` 发起，其中 Go 编译/测试命令在 `src/` 目录执行（或从仓库根目录使用 `./src/...` 路径）
- 追溯说明：以下结果为实施期历史记录，**未在 2026-12-16 的指南审阅中复现**，仅用于回溯，不代表当前版本验收结果。

| 验证项 | 命令 / 范围 | 结果 |
|---|---|---|
| 全工作区编译 | 在 `src/` 目录执行 `go build ./...`（含主程序与 4 个插件命令；PowerShell） | 通过（退出码 0） |
| 独立插件 `windows/amd64` 编译与自检 | 在 `src/` 目录执行 `$env:CGO_ENABLED = '0'; go build ...` + `--check`（`webdav` / `s3` / `onedrive` / `googledrive`；PowerShell） | 全部通过，均输出 `storage_protocol=1` |
| 独立插件 `linux/amd64` 交叉编译检查 | 在 `src/` 目录执行 `$env:CGO_ENABLED = '0'; $env:GOOS = 'linux'; $env:GOARCH = 'amd64'; go build ...`（4 个插件；PowerShell） | 全部通过 |
| 4 份发行清单校验 | 在 `src/` 目录执行 `TestShippedStoragePluginManifestsAreValid` | 全部通过 |
| 全量单元测试与跨进程集成测试 | 在 `src/` 目录执行 `go test -count=1 ./core/app/... ./core/storage/... ./config/... ./model/file/... ./service/app/expand/... ./service/storage/... ./service/userfile/... ./service/thumb/... ./service/drive/... ./controllers/storage/... ./api/storage/...`（含全部 5 项 P1 并发/回归测试；PowerShell） | 全部通过（0 failures） |

#### 4.2 当前版本验收记录（2026-12-16 审阅后）

2026-12-16 指南审阅未重新执行部署、模型加载或完整端到端测试。以下为当前版本待执行项，完成后在此记录实际环境、命令与结果：

| 验证项 | 状态 | 记录要求 |
|---|---|---|
| Managed WebDAV 完整联调 | 未执行 | 记录日期、Git 提交、宿主版本、平台、Go 版本、执行目录、预期与实际结果 |
| External 图文向量完整联调 | 未执行 | 记录登记包来源、插件 ID、启用状态、实际业务调用与结果 |
| 无静态实现驱动的回滚限制 | 未执行 | 验证显式 `PluginID=` 被拒且保留绑定，兼容插件版本可恢复读写 |
| 指南链接与 JSON 示例校验 | 已完成（2026-12-16 复审静态核验） | 本地 Markdown 链接与内部锚点均有效，11 处 JSON 代码块语法解析通过 |
| 参考客户端注销路由修复（独立代码项） | 未执行 | 将 `plugins/ai/service_register.py` 的 `unregister()` 从 `DELETE /appstore/expand/register` 适配为 `POST /appstore/expand/register/delete`，并同步 §4.5 / §8 的限制提示 |

---

<a id="sec-app-c-5"></a>
### 5. 过渡期保留项与后续发布步骤

1. **静态远端实现保留**：当前过渡版本在 `src/main.go` 保留 `webdav`、`s3`、`onedrive`、`googledrive` 的静态导入，供线上按实例灰度切换与随时回滚。
2. **正式移除静态远端导入前**：
   - 将四个独立插件二进制与对应 `plugins/storage/*/manifest.json` 按目标平台打包签名并发布至 GitHub Registry（在 `catalog.json` 版本级声明 `storage_type` 与 `storage_protocol_version: "1"`）；
   - 在升级入口接入 `service/storage.PreflightCheckStaticRemoteMigration()`，发现任何静态远端实例仍未绑定 `plugin_id` 时阻止进入无静态驱动的新版本；
   - 移除远端静态导入时，务必继续保留宿主内置 `local` 与 [src/core/storage/webdav_local.go](https://github.com/Lumichera/lumichera_service/blob/main/src/core/storage/webdav_local.go) 本地目录适配。
3. **认证平台范围**：当前官方托管认证范围保持 `windows/amd64`；如需扩展 Linux 等其他官方托管发布平台，需在对应环境完成端到端进程树回收（含宿主异常退出场景）验证后再单独更新认证声明。

---

<a id="sec-appendix-d"></a>
## 附录 D：外部图文向量登记包说明

<a id="sec-appendix-d-1"></a>
### D.1 登记包说明（README）

<a id="sec-app-d1-title"></a>
#### 图文转向量（`lumichera_plugin_imgtext_to_vector`）External 登记包

本包为 Lumichera / `lumichera_service` 的最小 `external` 登记包，仅声明扩展身份与部署说明，不包含 Python/Go 源码、运行环境、模型权重或任何运行凭据。

<a id="sec-app-d1-h1"></a>
##### 插件身份（唯一数据源：`manifest.json`）

| 字段 | 值 |
| --- | --- |
| `id` | `lumichera_plugin_imgtext_to_vector` |
| `kind` | `expand` |
| `type` | `ImageTextToVector` |
| `mode` | `external` |
| `protocol_version` | `"1"` |
| `health.path` | `/model/status` |

<a id="sec-app-d1-h2"></a>
##### 架构说明

- **登记包职责**：向宿主提供扩展元数据、图标及部署文档。正式登记包通过 `--include-license` 附带 [Apache-2.0 许可证](https://github.com/Lumichera/lumichera_service/tree/main/src/app/expand/lumichera_plugin_imgtext_to_vector/LICENSE)。
- **独立推理服务**：Python Chinese-CLIP 推理服务与 Go 管理面板由部署方从独立源码仓库安装、启动和维护，详见 [DEPLOYMENT.md](#sec-appendix-d-2)。
- **强制鉴权与可恢复语义**：外部服务强制要求 `Authorization: Bearer <token>`；模型加载失败时 HTTP 保持监听并返回 `status: "failed"`，修复后可通过 `POST /model/load` 恢复为 `ready`。

<a id="sec-app-d1-h3"></a>
##### 兼容范围声明

> 当前构建为 **候选制品（Candidate）**。在完成目标 Lumichera 宿主版本的真实安装、注册、掉线恢复、Token/URL 轮换、离线真实模型加载与回滚验收前，不声明未经实测的平台或宿主版本兼容范围。

---

<a id="sec-appendix-d-2"></a>
### D.2 独立部署指南

<a id="sec-app-d2-title"></a>
#### 图文转向量 External 服务独立部署指南

本指南说明如何独立部署、校验并注册 `lumichera_plugin_imgtext_to_vector`（`type=ImageTextToVector`、`mode=external`、`protocol_version="1"`）外部推理服务。

> **来源与执行目录**：本附录转录自仓库内独立登记包 [src/app/expand/lumichera_plugin_imgtext_to_vector/README.md](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/README.md) 与 [DEPLOYMENT.md](https://github.com/Lumichera/lumichera_service/blob/main/src/app/expand/lumichera_plugin_imgtext_to_vector/DEPLOYMENT.md)。`setup_env.py`、`bootstrap.py` 与 Go 管理面板属于独立推理服务/管理面板项目，当前仓库不包含其源码与具体版本号，下列命令应在对应独立项目根目录执行，仓库与适用版本以部署方取得的项目源码为准。当前仓库内的 Python 参考服务 [plugins/ai/imgtext-to-vector/ai.py](https://github.com/Lumichera/lumichera_service/blob/main/plugins/ai/imgtext-to-vector/ai.py) 使用 `--model-path` / `LUMICHERA_CLIP_MODEL` 等参数和不同启动方式，与本附录的 `models.json` + `bootstrap.py` 方式不可混用。
>
> **兼容性提示**：登记包当前为候选制品（Candidate）；仍需在目标宿主版本完成真实安装、注册、掉线恢复、Token/URL 轮换、离线真实模型加载与回滚验收后再声明兼容范围。

---

<a id="sec-app-d2-h1"></a>
##### 1. 部署边界

- Lumichera 宿主仅安装最小 `external` 登记 ZIP（仅含 `manifest.json`、`icon.png`、`README.md`、`DEPLOYMENT.md`，确认许可后可含 `LICENSE`）。
- Python 推理服务、虚拟环境（venv）、本地模型权重与 Go 管理面板由部署方独立维护，严禁打入登记 ZIP。
- 严禁将真实 Token、lumichera_service 地址、`panel-config.json` 或模型路径写入任何日志或制品。

---

<a id="sec-app-d2-h2"></a>
##### 2. 受控本地模型目录与 `models.json`

推理服务仅接受预配置的模型别名，不接受任意文件系统路径，也不在加载时通过远程模型名下载回退。

在部署目录准备受控模型根目录（例如 `./models/`）与映射文件 `models.json`：

```json
{
  "models_root": "./models",
  "models": [
    {
      "name": "chinese-clip-vit-base-patch16",
      "local_dir": "chinese-clip-vit-base-patch16",
      "weight_file": "model.safetensors",
      "model_weight_sha256": "<64 位小写十六进制 SHA-256>",
      "model_version": "1.0.0"
    }
  ]
}
```

<a id="sec-app-d2-h3"></a>
###### 在管理面板选择和切换模型

在管理面板填写并保存「模型映射配置」。模型下拉框会列出该文件中的别名。选择后点击「保存部署配置」，可将该模型设为下次启动时的自动加载目标。

推理服务运行后，选择模型并点击「加载所选模型」。已有模型时，按钮会显示「重启并加载所选模型」。切换期间推理会短暂中断，可在状态卡片查看新模型的加载结果。此操作只应用于本次运行。每个模型可使用映射文件中声明的摘要和版本，也可以在面板中填写该模型的覆盖值。

<a id="sec-app-d2-h4"></a>
###### 模型目录布局要求

1. `local_dir` 与 `weight_file` 必须为相对路径，禁止路径穿越（`..`）、绝对路径与符号链接逃逸。
2. 每个 `local_dir` 内必须仅包含**唯一且可辨识**的实际权重文件（如单一 `model.safetensors` 或单一 `pytorch_model.bin`）；拒绝双权重文件、格式冲突和分片索引（`*.index.json`）。
3. 当请求或 `models.json` 任一侧提供 `model_weight_sha256` 时，服务在加载前强制校验实际权重摘要，仅以 `local_files_only=True` 从同一受控目录与权重格式加载，并在加载完成后再次复核摘要以控制 TOCTOU。
4. 若请求传入 `sha256` 但无法证明其与唯一本地权重绑定，服务 fail-closed 返回 `model_sha256_unverifiable`。
5. 若请求与 `models.json` 均未提供 `model_weight_sha256`，服务允许以显式未校验模式加载：输出警告日志、将 `/model/status` 中的 `sha256_verified` 置为 `false`、`model_weight_sha256` 置为空字符串，绝不伪造摘要（仍执行唯一布局与加载期 TOCTOU 防篡改复核）。

---

<a id="sec-app-d2-h5"></a>
##### 3. 三类 SHA-256 严格区分

| 摘要字段 | 校验对象 | 用途 |
| --- | --- | --- |
| `dependency_lock_sha256` | `requirements.lock.txt` | Python venv 环境指纹 |
| `model_weight_sha256` | 受控本地目录中的实际模型权重文件 | 模型完整性校验与加载绑定 |
| `artifact_sha256` | 登记包 ZIP / Release 附件 | Registry 与发布制品身份校验 |

禁止将任意一类摘要替代另外两类使用。

---

<a id="sec-app-d2-h6"></a>
##### 4. 独立安装与启动 Python 服务

<a id="sec-app-d2-h7"></a>
###### 4.1 准备 Python 运行环境（Python 3.10–3.13）

```bash
python setup_env.py --device auto
python setup_env.py --check
```

<a id="sec-app-d2-h8"></a>
###### 4.2 启动外部推理服务

`--token` 为必填项（空 Token 启动立即失败；仅 `--check-env` 例外）：

```bash
python bootstrap.py \
  --host 0.0.0.0 \
  --port 18080 \
  --token "<64位随机十六进制Token>" \
  --models-config /path/to/models.json \
  --auto-load \
  --model-name chinese-clip-vit-base-patch16
```

- 监听端口已被占用时，启动会退出，并在服务日志中显示冲突的地址和端口。Windows 上每个监听地址和端口只允许一个实例占用。
- 模型加载失败时 HTTP 进程**保持监听**，`/model/status` 返回 `status="failed"`、稳定 `error_code` 和脱敏 `error`。
- 修复模型目录或 `models.json` 后，可直接调用 `POST /model/load` 恢复为 `ready`，无需重启进程。

---

<a id="sec-app-d2-h9"></a>
##### 5. 使用 Go 管理面板管理注册生命周期

```bash
go run . --listen 127.0.0.1:18090 --config panel-config.json --pkg-dir src
```

- 推理服务运行时，「启动服务」显示为「服务运行中」并禁用，可使用「重启」或「先注销并停止」。模型是否就绪可在状态卡片查看。
- 面板严格以 `src/manifest.json` 作为插件身份唯一数据源；若 Manifest 无效，面板显示错误并阻断注册。
- 面板启动时对 `panel-config.json` 执行严格 JSON 解码，遇到未知或已移除的旧配置字段（如 `nas_targets`、`nas_url`、`plugin_id`、`plugin_name`、`description`、`author`、`homepage`、`registered`、`legacy_registered`、`legacy_confirmation_required`）会直接拒绝加载并指出字段名。
- 若从含非空旧目标列表的历史配置升级，请先清理旧远端注册，或确认保留原始绑定信息并将可用快照手动转换为现行结构（`lumichera_service_targets`、`lumichera_service_url`、`desired_state`、`current_state`、`auto_restore`）；仅有旧布尔标记且无冻结快照的记录无法根据当前 URL、Token 或 Manifest 自动重建历史远端绑定。
- Token、对外上报地址或 Manifest 变更时，严格执行“先用冻结旧快照调用宿主注销路由 `POST /appstore/expand/register/delete`（表单 `info`；不要直接使用参考客户端当前的 `DELETE /appstore/expand/register`）注销 -> 成功后用新快照 `POST` 注册”。
- 停止服务或退出面板前，统一取消重试并在共享总超时内按旧快照注销所有已注册 `lumichera_service` 目标。
- 本地推理服务优雅关闭超时后，面板会尝试强制结束进程。Windows 面板通过 Job Object 一并清理启动器及其子进程。若超时仍无法确认退出，面板会释放停服限制并报告错误，重启请求也会停止在这一阶段。

---

<a id="sec-app-d2-h10"></a>
##### 6. 升级、迁移与回滚

从旧 `managed` 模式向同 ID `external` 模式迁移属于破坏性变更，必须严格满足前置门槛（宿主与 Registry 批准、未使用的新 SemVer、备份与回滚演练）。
