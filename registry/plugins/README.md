# 登记文件格式

每个插件一个文件：`registry/plugins/<plugin-id>.yaml`。字段依据最新插件开发指南（2026-12-18）、总修订计划 §2 / §2.1 与运维方案：登记插件 ID 与仓库的绑定，记录已批准的提交 SHA、Release ID、Asset ID 和实际 SHA-256。

顶层展示元数据：`description`（≤ 512 UTF-8 字节）与 `author`（≤ 128 UTF-8 字节）必须填写非空值，且须与包内 manifest 一致；任何登记缺少其中一项或将其留空都会导致 CI 失败，不设历史豁免。`homepage` 可省略或留空；非空时须为 ≤ 512 UTF-8 字节的 HTTP(S) 链接。目录构建会把非空元数据写入签名 `catalog.json`，供宿主商店与静态面板显示；修改这些字段会改变目录内容，同样需要递增 `catalog_revision` 并重新签名发布。

合法组合（新版本）：`Storage` + `managed`；`MediaProcessing` + `managed`；`FaceDetect` / `ImageTextToVector` / `GeoDetect` + `external`。`Backup` 已收回内置；非 Storage / MediaProcessing 的类型声明 `managed` 会被拒绝（`ErrManagedNonStorage`）。公开类型与模式见[插件开发与调试指南](../../docs/lumichera-plugin-development-debugging-guide.md)。

> **`MediaProcessing` 的上线状态**：宿主商店与工作流固定的控制仓库提交（`b6bdad1`）均已支持该类型；登记方式与 `Storage` 相同，版本级 `media_protocol_version` / `transport` 与宿主商店的读取方式一致（见下文示例）。

## 合法 external 示例（GeoDetect）

```yaml
plugin_id: example-geo-service
repo: Lumichera/example-geo-service
schema_version: 1
type: GeoDetect                   # Storage / MediaProcessing（仅 managed）| FaceDetect / ImageTextToVector / GeoDetect（external）
name: Example Geo Service         # 展示名，非空（与包内 Manifest 一致，<= 32 UTF-8 字节）

versions:
  - version: "1.0.0"               # 严格 SemVer；禁止 v 前缀/+build；tag 必须为 v<version>
    tag: v1.0.0
    mode: external                 # Storage / MediaProcessing 必须 managed；其余公开类型必须 external
    commit_sha: "…"
    release_id: 1                  # 正整数
    prerelease: false              # 必须与版本预发布后缀相符；草稿 Release 不登记、不发现
    approved: false                # 只能由签名发布流程在批准记录存在时置 true，勿手工改
    assets:
      - file: example-geo-service-1.0.0-any-any.zip   # 纯文件名、.zip、版本内唯一
        asset_id: 1
        download_url: "https://github.com/Lumichera/example-geo-service/releases/download/v1.0.0/example-geo-service-1.0.0-any-any.zip"
        sha256: "…"                # 64 位小写十六进制（CI 计算的实际值）
        size: 1024                 # 正整数且 <= 512 MiB（CI 计算的实际字节数）
        os: any                    # 小写 token（1–32 字符）；external 可用 any/any，any 必须搭配 any
        arch: any
        min_service_version: ""    # 严格字符串 SemVer 或空/省略 = 无界；与 release-assets.json 一致
        max_service_version:       # 空 = 无界；字段必须显式声明

revocations: []
```

## 合法 Storage（managed）版本示例

Storage 版本条目必须额外声明版本级 `storage_type`、`storage_protocol_version` 和对象形态 `transport`；包内 Manifest 必须声明 `config_schema`（指向包内配置 JSON Schema 的相对路径，不写入登记文件，规范见[插件开发与调试指南](../../docs/lumichera-plugin-development-debugging-guide.md#sec-app-a-2-3)）：

```yaml
plugin_id: example-s3-storage
repo: Lumichera/example-s3-storage
schema_version: 1
type: Storage
name: Example S3 Storage

versions:
  - version: "1.0.0"
    tag: v1.0.0
    mode: managed
    commit_sha: "…"
    release_id: 1
    prerelease: false
    approved: false
    storage_type: s3               # 去空白转小写后匹配 ^[a-z][a-z0-9_-]{0,63}$，禁止 local
    storage_protocol_version: "1"  # 仅支持字符串 "1"
    transport:                     # 简化写法 grpc/1/mtls；必须为三字段对象
      protocol: grpc
      version: "1"
      security: mtls
    assets:
      - file: example-s3-storage-1.0.0-linux-amd64.zip
        asset_id: 1
        download_url: "https://github.com/Lumichera/example-s3-storage/releases/download/v1.0.0/example-s3-storage-1.0.0-linux-amd64.zip"
        sha256: "…"
        size: 1024
        os: linux                  # managed 必须具体 os/arch，不得 any
        arch: amd64
        min_service_version: "1.5.0"   # 声明 transport 时必须非空且 >= 1.5.0，并与包内 compatibility 下界语义一致
        max_service_version:           # 不得超过包内 compatibility 声明的范围；空 = 无界

revocations: []
```

## 合法 MediaProcessing（managed）版本示例

MediaProcessing 版本条目必须声明版本级 `media_protocol_version` 和对象形态 `transport`，且不得声明 `storage_type` / `storage_protocol_version`：

```yaml
plugin_id: lumichera_media_ffmpeg
repo: Lumichera/lumichera_media_ffmpeg
schema_version: 1
type: MediaProcessing
name: FFmpeg Media Processing

versions:
  - version: "1.0.0"
    tag: v1.0.0
    mode: managed
    commit_sha: "…"
    release_id: 1
    prerelease: false
    approved: false
    media_protocol_version: "1"    # 仅支持字符串 "1"
    transport:                     # 必须为 grpc/1/mtls 三字段对象
      protocol: grpc
      version: "1"
      security: mtls
    assets:
      - file: lumichera_media_ffmpeg-1.0.0-windows-amd64.zip
        asset_id: 1
        download_url: "https://github.com/Lumichera/lumichera_media_ffmpeg/releases/download/v1.0.0/lumichera_media_ffmpeg-1.0.0-windows-amd64.zip"
        sha256: "…"
        size: 1024
        os: windows                # managed 必须具体 os/arch，不得 any
        arch: amd64
        min_service_version: "1.5.0"   # 必须非空且 >= 1.5.0，并与包内 compatibility 下界一致
        max_service_version:           # 空 = 无界

revocations: []
```

## 登记规则

- 登记文件只登记「插件 ID 与仓库的绑定」和「已审批版本」；发现新版本一律走候选 PR，不直接改 `main`。重复发现同一制品保持幂等。
- 同一插件的同一版本只批准一组固定制品。附件缺失或记录的 SHA/Release/Asset 身份变化时告警并拒绝覆盖，修正必须发新版本（`check_registration.py --no-repack` 强制）。
- 同一版本同一 (os, arch) 的宿主兼容闭区间不得交叠（含相接端点）。非空边界必须是严格字符串 SemVer（禁止 `v` 前缀、`+build`、首尾空白），且 `min <= max`。
- `file`、`download_url`、`size`、`asset_id`、`os`、`arch` 等字段严格校验类型与格式；`any/any` 仅允许 external；`os=any` 必须搭配 `arch=any`。
- external 版本不得声明 `storage_type`、`storage_protocol_version`、`media_protocol_version`、`transport`；Storage 版本不得声明 `media_protocol_version`；MediaProcessing 版本不得声明 `storage_type`、`storage_protocol_version`；旧字段 `storage_drivers` 一律拒绝。
- MediaProcessing 包内 Manifest 必须声明 `media_protocol_version: "1"` 与 `transport`（`grpc/1/mtls`），并满足与 Storage 相同的托管 `runtime` / `health` 约束（`--bootstrap-stdin`、`${PORT}`、`health.path` 为空、`auto_start` 不得为 `false`、`min_service_version >= 1.5.0`）；暂不支持 `config_schema`，也不得声明 `storage_type` / `storage_protocol_version`。
- 历史已批准版本 `example-plugin` 1.0.0 为 `managed` + `FaceDetect`，由 `scripts/registry_rules.py` 的精确指纹豁免仅作历史归档保留、不追溯；不可修改其字段（修改指纹即失效）。因服务端要求同一 `plugin_id` 下全部版本的 `mode` 一致，不再沿用 `example-plugin` 发布新版本；新示例插件请使用新的 `plugin_id` 并遵循合法组合（`Storage` / `MediaProcessing` + `managed` 或其余公开类型 + `external`）。
- `lumichera_plugin_imgtext_to_vector` 1.0.0 为已批准 external 版本；其候选制品/兼容范围记录保持不变，变更须发新版本。
- `release-assets.json`（V1）：顶层 `{schema_version: 1, artifacts: [...]}`；每条 `file`/`os`/`arch` 与区间字段使用新版 `min_service_version`/`max_service_version`；空字符串/省略 = 无界，非空必须为严格 SemVer 字符串（禁止 `null`）。`fetch_candidate_assets.py` 已移除旧顶层数组与 `min/max_nas_version` 翻译兼容层，候选发布须直接提供标准 V1 对象清单。
- 获批预发布版只供 服务端 显式选版，不作为默认版本。

## 撤销规则格式

按 `scope` 选用对应写法，不适用的字段**整行省略**（留空也会被拒绝）。

撤销某插件的全部版本：

```yaml
revocations:
  - id: "rev-2026-001"
    scope: plugin
    reason: "公开撤销原因"
```

撤销版本范围：

```yaml
revocations:
  - id: "rev-2026-002"
    scope: version
    version_range: ">=1.0.0,<1.0.3"   # 不得含任何空白
    reason: "公开撤销原因"
```

撤销指定制品（按插件 ID + SHA-256 匹配；`version_range` 可选，填写时须非空）：

```yaml
revocations:
  - id: "rev-2026-003"
    scope: sha256
    sha256: "<64 位小写十六进制>"
    reason: "公开撤销原因"
```

解除或修改已生效规则时，从 `revocations` 移出原规则，并把原 ID 加入顶层 `revocation_releases`（`build_catalog.py` 会将其写入 `revocations.json` 的 `releases` 数组）：

```yaml
revocation_releases:
  - "rev-2026-002"
```

字段要求与宿主的解析一致。任何一条规则不合法，宿主都会拒绝整份 `revocations.json` 并中止刷新：

- 仅允许 `id`、`scope`、`version_range`、`sha256`、`reason`；`plugin_id` 取自登记文件，不在规则内填写。带撤销规则的登记，其 `plugin_id` 仅限 1–128 位字母、数字、`_`、`-`、`.`，且不含 `..`。
- `id` 非空、无首尾空白，在全部登记文件中唯一；`reason` 非空。
- `version_range` 为逗号分隔的严格 SemVer 比较子句（运算符 `>=`、`<=`、`>`、`<`、`==`、`=`，省略表示精确匹配），不得含空白，版本号数字段不得超过 $2^{63}-1$。

已发布的规则只增不改（`check_revision.py` 强制）：

- 撤销只通过 Registry PR 新增、由签名发布流程交付；普通目录刷新或规则缺项不解除已生效撤销。
- 同一 ID 的规则内容（含所属插件）不得修改。扩大范围或更正原因时，新增一条使用新 ID 的规则，并在同一 PR 中解除旧 ID。
- `revocation_releases` 中的历史 ID 必须保留，且不得用于新规则。
- 解除撤销不能直接删行，须按上文列入 `revocation_releases`。
- 上述改动都须在同一 PR 中递增 `registry/revision.yaml` 的 `revocations_revision`。
