# 日常发布、撤销、续签与验收

**语言**: 中文 | [English](./operations.en.md)

本手册是 Lumichera Plugin Registry 的中文日常发布、撤销、续签与验收指南。插件开发、清单、打包、安装和宿主侧调试见[插件开发与调试指南](./lumichera-plugin-development-debugging-guide.md)。

## 日常发布分工

| 阶段 | 人的操作 | GitHub Actions 的操作 |
| --- | --- | --- |
| 发新版 | 提交插件修改，更新 Manifest 版本，打对应 tag（`v1.0.0` ↔ 包内 `1.0.0`，拒绝 `+build`）。试用版用 SemVer 预发布后缀并标记 Pre-release。 | 构建各平台 ZIP 及 `release-assets.json`，生成 GitHub Release（插件仓库的工作流）。 |
| 批准上架 | 审阅候选 PR、验包结果与日志；仅当日志显示 GitHub 附件身份核对已实际执行并通过（登记的 `asset_id`/`download_url` 与真实 Release 附件一致）时才可批准合并；出现降级/未执行警告时不得批准。 | 定时/手动发现 Release（跳过草稿）、下载校验、记录 commit SHA、Release ID、Asset ID 和实际 SHA-256，创建或更新候选 PR（`discover.yml`，限权 GitHub App 令牌）。 |
| 签名与交付 | 按配置批准受保护的签名发布（环境 `signing`）。 | 只读已合并记录，复核附件与批准身份/摘要一致，生成目录、撤销清单和面板产物，TUF 签名后部署到 Pages，最后从线上验签探测（`sign-publish.yml`）。 |

## 撤销

- 有问题的版本通过 Registry PR 新增撤销规则（格式见 [registry/plugins/README.md](../registry/plugins/README.md#撤销规则格式)），由签名发布流程交付给服务端。
- 修复版本以新版本发布和审批（不要原地改包）。
- 误判解除不能只删行了事，必须在**同一个 PR** 中完成以下三步：
  1. 从登记文件的 `revocations` 中移除原规则；
  2. 将该规则 ID 加入登记文件顶层的 `revocation_releases` 列表；
  3. 递增 `registry/revision.yaml` 中的 `revocations_revision`。
  发布后确认生成的 `revocations.json` 中 `releases` 数组已包含该规则 ID。
- 普通刷新或规则缺项不解除已生效撤销；恢复重发上一份可用目录时，已生效撤销全部保留。

### 目录与撤销文件格式

`catalog.json`（`format: "lumichera-registry-catalog/1"`）与 `revocations.json`（`format: "lumichera-registry-revocations/1"`）顶层都必须包含 `schema_version: 1` 和各自独立递增的正整数 `revision`。

#### `catalog.json` 完整示例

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

关键要求：

- `Storage` 版本使用 `mode: "managed"` 并包含版本级 `storage_type`、`storage_protocol_version: "1"` 与对象形态 `transport`（`grpc`/`1`/`mtls`）；`external` 版本不得声明这三个字段。
- 每条制品必须显式包含 `asset_id`、`file`、`download_url`（严格 `https://github.com/{repo}/releases/download/v{version}/{file}` 且无查询串）、`os`、`arch`、`size`（`> 0` 且 `<= 512 MiB`）、`sha256`（64 位小写十六进制）、`min_service_version` 与 `max_service_version`（无界时显式使用 `null`）。

#### `revocations.json` 完整示例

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
      "reason": "公开撤销原因说明"
    }
  ],
  "releases": []
}
```

#### 三种撤销范围与字段要求

`rules[].id` 与 `releases[]` 中的 ID 均须为非空、无首尾空白的字符串，各自不得重复，同一个 ID 不能同时出现在两处。每条规则必须包含 `id`、`plugin_id`、`scope` 和面向用户的非空 `reason`。

| `scope` | `version_range` | `sha256` |
| --- | --- | --- |
| `plugin` | 省略（不得填写） | 省略（不得填写） |
| `version` | 必填，严格 SemVer 范围（如 `1.0.0` 或 `>=1.0.0,<1.0.3`；禁止 `v` 前缀与 `+build`） | 省略（不得填写） |
| `sha256` | 可选（填写时语法同上） | 必填，64 位小写十六进制 |

## 续签

| 角色 | 有效期 | 续签方式 |
| --- | --- | --- |
| `root` | 1 年 | 离线 2/3 阈值轮换，提前 90 天开始；静态站保留所有历史 `N.root.json` |
| `targets` | 90 天 | 目录/撤销变化即发新版；距到期 30 天由维护者人工续签（`renew.yml` 负责提醒） |
| `snapshot` | 14 天 | `renew.yml` 每日检查，剩余 `< 3` 天自动续签（独立在线密钥） |
| `timestamp` | 72 小时 | `renew.yml` 每日检查，剩余 `< 2` 天自动续签（独立在线密钥） |

- 即使长期没有新 Release，续签也必须运行；发布与续签串行，元数据变更递增版本，`timestamp.json` 最后发布。密钥与信任根管理见 [tuf/README.md](../tuf/README.md)。
- 未达到续签阈值（`timestamp < 2d` 或 `snapshot < 3d`）时，手动触发 `Renew online roles` 不会执行重签与部署。

## 完整面板、原始字节修订约束与批次核对

### 1. 修订按目标原始字节递增

- `catalog.json` 与 `revocations.json` 的 `revision` 各自独立单调递增、不允许回退；`check-publish` 按线上基线原始字节（`size`/`sha256`/`sha512`）严格比对，任何字节变化（包括图标引用或格式改动）都要求对应 `revision` 严格递增。
- 仅续签在线角色（`renew.yml`）或 `targets` 临近到期同字节重签时，两份目标字节完全不变，不要求递增 `revision`。

### 2. 读取 TUF 签名清单（`panel-manifest.json`）

- 正式发布时，`panel-manifest.json`（`format: "lumichera-registry-panel-manifest/1"`、`schema_version: 1`）按路径字典序记录全部公开面板文件与旧 `panel.json` 的字节长度和 SHA-256，并与 `catalog.json`、`revocations.json` 和合规图标同次由 `targets` 角色签名（文件清单见 [README.md](../README.md#发布文件与修订号)）。
- 从仓库根目录使用信任根验证线上签名清单（`--control-dir` 指向按面板 CI 固定提交检出的仓库外目录，见[本地校验](../README.md#本地校验)）：
  ```bash
  python3 scripts/tuf_publish.py verify \
    --base-url https://lumichera.github.io/lumichera_plugin_registry \
    --root tuf/1.root.json \
    --panel-mode required \
    --control-dir ../lumichera_plugins_control
  ```
  或先拉回本地仓后读取已提交目标：
  ```bash
  python3 -c 'import scripts.tuf_publish as tp; print(tp._load_committed_target_bytes("tufrepo", "panel-manifest.json").decode("utf-8"))'
  ```

### 3. 识别实际部署批次

- 签名发布和在线续签都在上传产物后启动独立 `deploy` 作业，且仅部署当前 run attempt 上传的产物。部署失败时，从 `main` 重新发起新运行以重新拉取线上基线并签名；若仅部署后的 `approved` 回写 PR 失败，可用 `persist_approved_only=true` 重跑补提 PR。
- 部署后线上验收（`verify --expected-state`）同时用全新客户端和旧缓存客户端核对预期角色版本与目标摘要；若 Pages CDN 仍返回上一批次则失败并自动重试。
- 人工核对线上当前实际部署批次：
  1. 依次查看 `GET /metadata/timestamp.json` → `GET /metadata/<N>.snapshot.json` → `GET /metadata/<M>.targets.json` 中各目标的 `hashes`；
  2. 核对 `GET /panel-config.json` 中 `integrity.catalog` / `integrity.revocations` 与 TUF 目标摘要一致，`integrity.verifications` / `integrity.panel_meta` 与已签 `panel-manifest.json` 中对应文件的 `size` 和 `sha256` 一致，并确认页面状态栏的目录/撤销修订号。

### 4. 续签保留失败与完整面板损坏恢复流程

- `renew.yml` 使用受信根核对已签 `panel-manifest.json` 与未重签角色（`root`、`targets`，以及仅续签 `timestamp` 时的 `snapshot`）的原始字节；任意公开面板文件缺失或字节不符都会在上传前中止部署。若线上 `timestamp`/`snapshot` 已过期，可通过 `--allow-expired-recovery` 以本地 `tuf/1.root.json` 为锚点核验签名链并重签恢复。
- **完整面板损坏时的恢复步骤**：
  1. 不要绕过 `preserve-panel` 或降级部署；
  2. 核对线上当前 TUF 修订与 `main` 分支 `registry/revision.yaml`（目录/撤销无变化时保持原修订，有变化时递增对应修订）；
  3. 在受保护环境 `signing` 审批运行 `Sign and publish`（`bootstrap=false`、`persist_approved_only=false`），由固定版本 `lumichera_plugins_control` 重新生成完整面板与签名清单并完成线上批次验签。

## 本地校验与回归测试

从仓库根目录运行全量离线回归（`PLUGINS_CONTROL_DIR` 指向按 [panel-ci.yml](../.github/workflows/panel-ci.yml) 固定提交检出的控制仓库，环境依赖见[本地校验](../README.md#本地校验)）：

```bash
PLUGINS_CONTROL_DIR=../lumichera_plugins_control python3 -m unittest discover -s tests -v
```

轻量规则单测与登记校验（不依赖控制仓库和 `go-tuf`）：

```powershell
$regs = @(Get-ChildItem registry\plugins -Filter *.yaml -File | Select-Object -ExpandProperty FullName)
python scripts\check_registration.py --no-repack --base-ref origin/main @regs
python scripts\check_revision.py --base-ref origin/main
python -m unittest discover -s tests -p "test_registry_rules.py" -v
```

最新验证基线：
- CI（2026-12-19）：[panel-ci run #10](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50499391619) 在 `ubuntu-latest` 通过全量回归（含 POSIX 符号链接检查）。
- 线上与本地复核（2026-12-21 / 2026-12-22）：[续签 run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365) 与 [签名发布 run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891) 通过部署后线上验签；新增部署中断恢复回归 `test_12_interrupted_deployment_and_persist_approved_recovery`、规则单测（23/23）、本地控制侧 `sync-preview`、`tuf_publish.py verify --panel-mode required` 与浏览器面板核对均通过。
- 服务端联调与单测复核（2026-12-22，`lumichera_service`）：`core/app`、`controllers/appstore/expand`、`service/app/expand` 全部 Registry/撤销/1→2→3 根轮换/本地离线安装回归通过；本机服务端缓存 `metadata/root.json` 与 `tuf/1.root.json` SHA-256 一致（`736c2698...`），`browse/snapshot.json` 与 `policy.json` 验证通过，撤销演练与 `rev-drill-001` 显式解除（PR #25）及 `POST /appstore/registry/refresh` 联调闭环完成。
- 控制侧 Storage 升级回归（2026-12-22）：全部 4 条工作流统一升级至 `lumichera_plugins_control` 提交 `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`，同步对齐 `scripts/registry_rules.py` 并移除 `scripts/fetch_candidate_assets.py` 旧格式兼容层；全量离线回归 36/36 通过（12 项既有面板/TUF 回归 + 新增 `test_13_storage_plugin_verify_release_publish_panel_and_sync_preview` + 23 项规则单测），`check_registration.py`、`check_revision.py` 与工作流 YAML 校验全部通过。

## 待办演练与发布阻塞项

- [x] 测试撤销演练：审批 → 签名 → 服务端阻断 → 重启持久化及 `rev-drill-001` 显式解除闭环（PR #25 合入并验收完成，2026-12-22）
- [x] 后端触发 `POST /appstore/registry/refresh` 并轮询 `GET /appstore/registry/status` 后的状态确认（验收完成，2026-12-22）
- [x] `example-plugin` 合规化收口（方案 A，2026-12-22 定案）：保留 `1.0.0` 按精确指纹豁免仅作历史归档，因 `lumichera_service` 的 `registry_catalog.go` 要求同一 `plugin_id` 下全部版本 `mode` 一致，不再沿用 `example-plugin` 发布 `1.0.1`；新示例插件改用新 `plugin_id`
- [x] 首个 `Storage` 插件上线前完成控制侧固定提交升级与回归（2026-12-22 完成）：`panel-ci.yml`/`sign-publish.yml`/`renew.yml`/`validate.yml` 已统一锁定至 `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`（支持 `Storage`/`protocol_version`/V1 字段及面板），对齐 `registry_rules.py`、移除 `fetch_candidate_assets.py` 旧格式兼容层，并完成含 `Storage` 端到端及新旧 `lumichera-verification-public/1` 摘要兼容在内的全量回归（36/36）
- [ ] 生产根轮换演练与停机独立安装实测（`go-tuf/v2` 1→2→3 根轮换与本地离线安装单测已通过；剩余真实生产离线根介质演练及插件中心断网真机独立安装验证）
