# 日常发布、撤销、续签与验收

**语言**: 中文 | [English](./operations.en.md)

本手册是 Lumichera Plugin Registry 的中文日常发布、撤销、续签与验收指南。插件开发、清单、打包、安装和宿主侧调试见[插件开发与调试指南](./lumichera-plugin-development-debugging-guide.md)。

## 日常发布分工

| 阶段 | 人的操作 | GitHub Actions 的操作 |
| --- | --- | --- |
| 发新版 | 提交插件修改，更新 Manifest 版本，打对应 tag（`v1.0.0` ↔ 包内 `1.0.0`，拒绝 `+build`）。试用版用 SemVer 预发布后缀并标记 Pre-release。 | 构建各平台 ZIP 及 `release-assets.json`，生成 GitHub Release（插件仓库的工作流）。 |
| 批准上架 | 审阅候选 PR、验包结果与日志；仅当日志显示 GitHub 附件身份核对已实际执行并通过（登记的 `asset_id`/`download_url` 与真实 Release 附件一致）时才可批准合并；出现降级/未执行警告时不得批准。 | 定时/手动发现 Release（跳过草稿）、下载校验、记录 commit SHA、Release ID、Asset ID 和实际 SHA-256，创建或更新候选 PR（`discover.yml`，限权 GitHub App 令牌）。 |
| 签名与交付 | 按配置批准受保护的签名发布（环境 `signing`）。 | 只读已合并记录，复核附件与批准身份/摘要一致，生成目录、撤销清单和面板产物，TUF 签名后部署到 Pages，最后从线上验签探测（`sign-publish.yml`）。 |

## 仓库安全配置

以下设置在 GitHub 上完成，仓库文件无法代替；需要仓库管理员操作。

| 项目 | 要求 |
| --- | --- |
| `main` 规则集 | 将 `validate`（`validate.yml`）设为必需检查；评估是否保留管理员随时绕过权限。 |
| 环境 `signing` | 必需审批人，部署分支仅限 `main`。Secrets：targets、snapshot、timestamp 的密钥与口令。 |
| 环境 `online-keys` | 不设审批，部署分支仅限 `main`。Secrets：snapshot、timestamp 的密钥与口令，`REGISTRY_APP_ID`、`REGISTRY_APP_PRIVATE_KEY`。 |

一个作业只能绑定一个环境，因此 snapshot/timestamp 密钥需在两个环境各存一份。

两点容易造成“看似迁移完成”：

- 工作流引用不存在的环境时，GitHub 会自动创建一个没有任何保护的同名环境，所以应先建好环境并限定分支。
- 环境中缺少某个 Secret 时，作业会改用仓库级的同名 Secret；删除仓库级 Secrets 前的成功运行不能证明环境配置完整。

迁移顺序：

1. 创建 `online-keys`，将它和 `signing` 的部署分支限定为 `main`。
2. 确认手头有全部 Secret 的原值（GitHub 不能读回），写入两个环境：
   - `signing`：`TUF_TARGETS_KEY`、`TUF_TARGETS_PASSPHRASE`、`TUF_SNAPSHOT_KEY`、`TUF_SNAPSHOT_PASSPHRASE`、`TUF_TIMESTAMP_KEY`、`TUF_TIMESTAMP_PASSPHRASE`
   - `online-keys`：`TUF_SNAPSHOT_KEY`、`TUF_SNAPSHOT_PASSPHRASE`、`TUF_TIMESTAMP_KEY`、`TUF_TIMESTAMP_PASSPHRASE`、`REGISTRY_APP_ID`、`REGISTRY_APP_PRIVATE_KEY`
3. 用 `gh secret list --env signing` 和 `gh secret list --env online-keys` 逐项核对名称。
4. 删除仓库级 Secrets 后，立即从 `main` 运行 `Discover releases` 和一次完整的 `Sign and publish`（会发布并批准 `main` 上全部已合并版本，运行前先核对），并确认下一次实际续签成功。
5. 若有失败，用 `gh secret set <名称> < <原值文件>` 恢复仓库级 Secret。`timestamp` 有效期只有 72 小时，需尽快处理。

### 信任根整体重做（rebootstrap）

当旧信任链无法继续轮换、需要以全新仪式生成的密钥与信任根整体替换时，按以下顺序在同一个窗口内完成；与上一节保持一致，先备份原值并在核对完两个环境的 Secret 名称后删除仓库级 Secrets，再执行后续发布与验证工作流，避免验证静默回退到仓库级旧值：

1. 按 [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md) 完成新仪式，口令存入密码管理器并逐个验证可取回。
2. 把新密钥与口令写入 `online-keys` 与 `signing` 两个环境（覆盖同名旧值），用 `gh secret list --env signing` 和 `gh secret list --env online-keys` 逐项核对名称后，删除残留的仓库级 Secrets（新根已更换全部 TUF 密钥，旧仓库级 TUF 值无法为新链签名；若环境配置遗漏，从备份补写入对应环境）。注意：`signing` 中的 targets 一对一旦覆盖，旧链即不能再签名发布，后续步骤必须连续完成。
3. 通过 PR 把仓库内 `tuf/1.root.json` 替换为新根（version 必须为 1），同步更新 `tuf/README.md`、`tuf/KEY-CEREMONY.md` 与运维手册中的 SHA-256、有效期和轮换窗口日期，合并到 `main`。
4. 从 `main` 手动运行 `Sign and publish`，设置 `bootstrap=true` 并在 `signing` 环境审批。线上已有发布时，发布脚本仅在仓库内根与线上 `1.root.json` 不同时才允许重播种（同根误勾会被拒绝），基线状态会记录被替换旧根的 SHA-256；新链的 TUF 元数据版本从 1 重新开始，目录内容 revision 不受影响。
5. 更新服务端的信任锚为新 `1.root.json` 并按需清理客户端元数据缓存，触发刷新验证目录与插件安装路径。
6. 手动运行 `Discover releases` 并确认下一次 `Renew online roles` 实际续签成功；全部通过后，在 GitHub App 设置中吊销已停用的旧私钥。

## 升级控制仓库固定提交

续签会用固定提交的控制仓库重新校验线上面板。新提交如果收紧了面板格式，而线上面板仍由旧提交生成，下一次实际续签就会在 `preserve-panel` 步骤失败；`timestamp` 有效期只有 72 小时。离线回归测试不覆盖这种跨版本情况，因此按以下顺序操作：

1. 合并前，用新提交对线上站点运行 `tuf_publish.py verify --panel-mode required --control-dir <新提交检出目录>`。报错说明合并后必须立即重新发布；通过则可按日常节奏发布。
2. 通过 PR 同步更新 4 条工作流、`tests/test_panel_tuf_integration.py` 与文档中的提交号。合并时避开 `Renew online roles` 的运行时段（每天 `03:00 UTC` 起，GitHub 可能延迟一两个小时），并确保 `signing` 审批人在场。
3. 合并后立即从 `main` 运行 `Sign and publish`（`bootstrap=false`、`persist_approved_only=false`），用新提交重建面板。目录和撤销内容不变时不需要递增修订号。
4. 用新提交再次执行第 1 步的验签，并确认下一次实际续签成功。

若重新发布失败，且短时间内无法修复，用 PR 将固定提交改回旧值，使续签恢复正常。如果新面板已经上线，回退前先用旧提交执行第 1 步的验签，确认旧提交也能通过。

## 撤销

- 有问题的版本通过 Registry PR 新增撤销规则（格式见 [registry/plugins/README.md](../registry/plugins/README.md#撤销规则格式)），由签名发布流程交付给服务端。
- 修复版本以新版本发布和审批（不要原地改包）。
- 误判解除不能只删行了事，必须在**同一个 PR** 中完成以下三步：
  1. 从登记文件的 `revocations` 中移除原规则；
  2. 将该规则 ID 加入登记文件顶层的 `revocation_releases` 列表；
  3. 递增 `registry/revision.yaml` 中的 `revocations_revision`。
  发布后确认生成的 `revocations.json` 中 `releases` 数组已包含该规则 ID。
- 已发布的规则不得修改，解除记录不得删除或复用：需要调整范围或原因时，新增一条使用新 ID 的规则，并在同一 PR 中按上述步骤解除旧 ID。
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

规则只允许下述字段；“省略”指字段不得出现，空值也不行；`version_range` 不得含任何空白。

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

登记 CI 对所有插件文件强制要求非空 `description` 和 `author`，缺失或留空都会失败，不设历史豁免；两项内容应与包内 manifest 一致。`homepage` 可省略或留空；非空时须为 HTTP(S) 链接。字段格式见[登记文件格式](../registry/plugins/README.md)。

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
- 服务端联调与单测复核（2026-12-22，`lumichera_service`）：`core/app`、`controllers/appstore/expand`、`service/app/expand` 全部 Registry/撤销/1→2→3 根轮换/本地离线安装回归通过；本机服务端缓存 `metadata/root.json` 与 `tuf/1.root.json` SHA-256 一致（`736c2698...`，上一代信任根），`browse/snapshot.json` 与 `policy.json` 验证通过，撤销演练与 `rev-drill-001` 显式解除（PR #25）及 `POST /appstore/registry/refresh` 联调闭环完成。
- 控制侧撤销规则与面板校验收紧（2026-12-30）：全部 4 条工作流固定提交由 `b6bdad1` 升级至 `lumichera_plugins_control` 提交 `623392fe5b50d52fdf5ee86721c314b90a8b8294`（撤销规则与宿主解析对齐，面板静态资源纳入 `integrity.assets`）。控制仓库离线回归 78/78、本仓库全量离线回归 57/57 通过；合并后须按[升级控制仓库固定提交](#升级控制仓库固定提交)立即重新发布。
- 控制侧 MediaProcessing 适配（2026-12-28）：全部 4 条工作流固定提交由 `34221bda` 升级至 `lumichera_plugins_control` 提交 `b6bdad1d4b1a8bf831c2545ff65df60e994ebbf6`（远端 `main`，支持 `MediaProcessing` 的 inspect / verify-release）。控制仓库离线回归 42/42 通过；本仓库 `tests/test_panel_tuf_integration.py` 的工作流固定提交契约用例已同步新提交。
- 控制侧 Storage 升级回归（2026-12-22）：全部 4 条工作流统一升级至 `lumichera_plugins_control` 提交 `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`，同步对齐 `scripts/registry_rules.py` 并移除 `scripts/fetch_candidate_assets.py` 旧格式兼容层；全量离线回归 36/36 通过（12 项既有面板/TUF 回归 + 新增 `test_13_storage_plugin_verify_release_publish_panel_and_sync_preview` + 23 项规则单测），`check_registration.py`、`check_revision.py` 与工作流 YAML 校验全部通过。

## 离线根介质演练与断网真机独立安装验证

以下两项在运维窗口执行，执行完成并回填证据前，待办清单第 5 项保持未勾选。证据记录只包含公开摘要与日志位置，不得记录私钥、口令或介质内密钥文件内容。

### 执行顺序与窗口前准备

按「A 离线根介质演练 → B 断网真机安装 → 回填证据」顺序执行。

窗口前（T-1 天）准备：

- 确定窗口时间、操作人、复核人、离线机、真实宿主机、目标插件与目标服务版本。
- 准备 3 份根介质与 3 个口令；确认离线机不联网，并提前拷入 `tuf` CLI `v0.7.0`（`go install github.com/theupdateframework/go-tuf/cmd/tuf@v0.7.0`）、仓库 `tuf/1.root.json` 与 `python-tuf` 验签脚本。
- 确认真实宿主机可正常启动 `lumichera_service`，已上架目标插件并记录 `plugin_id`、版本、ZIP 文件名、大小、SHA-256；准备断网方式（禁用网卡或防火墙）与服务重启方式。

### 1. 生产离线根介质演练（不发布候选根）

- 操作清单、命令、验签脚本与记录表见 [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根)。
- 离线机执行要点（不联网，不执行 `tuf commit`，不发布）：

  ```bash
  sha256sum 1.root.json
  # 期望 b5d32de5b2e798c21b2097a63de92d7806120d6d52393b707f58cbb4e5093c7f
  mkdir root-rotation-drill && cd root-rotation-drill
  mkdir -p repository keys staged
  cp ../1.root.json repository/root.json
  # 插入其中 2 份介质，将两把根密钥导入 keys/（介质原文件不动；同名时改名或合并）
  tuf gen-key --expires=365 root
  tuf sign root.json
  cp staged/root.json candidate-2.root.json
  sha256sum repository/root.json candidate-2.root.json
  ```

- 验签：使用 [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根) 中的 `python-tuf` 脚本验证 `1→2`，确认输出 `root 1->2 OK`；记录表格后删除整个 `root-rotation-drill/` 目录。
- 验收标准：使用 2 份真实离线根介质完成 `1.root.json → 候选 2.root.json` 的 2/3 阈值签名；`python-tuf` 验签 `1→2` 通过；候选根版本号为 2、阈值 2、有效期约 1 年；线上 Pages 与仓库 `tuf/` 均无变化；演练后候选根与临时密钥副本已销毁。
- **正式轮换前阻塞项**：当前工作流仍硬编码 `tuf/1.root.json`，且尚无将新 `N.root.json` 发布到 Pages 的链路；须在 2027-09-29 提前 90 天窗口开始前补齐并回归。

### 2. 插件中心断网真机独立安装验证

前置条件：真实宿主机已部署目标版本 `lumichera_service`；准备一个已上架插件，记录 `plugin_id`、版本、ZIP 文件名、大小与 SHA-256。

操作步骤：

1. 联网准备：触发 `POST /appstore/registry/refresh` 并轮询 `GET /appstore/registry/status`，确认本地缓存 `catalog.json`、`revocations.json` 与 TUF 元数据刷新成功；记录目录/撤销修订号与 `timestamp` 到期时间。
2. 下载目标插件 ZIP 到宿主机本地目录，核对大小与 SHA-256 与目录登记一致。
3. 断网：关闭宿主机网络（Linux 可用 `nmcli networking off` 或 `ip link set <iface> down`；Windows 可用 `Disable-NetAdapter -Name "<网卡名>" -Confirm:$false`），确认无法访问 GitHub 与 Pages，但本地服务接口仍可用。
4. 断网独立安装：在插件中心通过本地/独立安装入口指定本地 ZIP 完成安装；确认安装校验使用本地缓存目录与包内 `manifest.json`，不发起外网请求。
5. 功能验收：确认插件状态就绪，`GET /model/status` 返回 `ready`（如插件提供 `POST /model/load`，按需验证）；检查日志无外网下载失败或降级告警。
6. 重启持久化：重启服务后再次确认插件仍已安装且状态就绪，本地缓存目录与撤销清单未丢失。

常用核对命令：

```bash
curl -X POST http://127.0.0.1:<port>/appstore/registry/refresh
curl http://127.0.0.1:<port>/appstore/registry/status
sha256sum <plugin>-<version>-<os>-<arch>.zip
curl -m 5 https://github.com          # 断网后应失败
curl http://127.0.0.1:<port>/model/status
```

证据记录表：

| 项目 | 记录值 |
| --- | --- |
| 执行日期 / 操作人 | |
| 宿主机标识 / OS / 架构 | |
| 服务版本 | |
| 插件 ID / 版本 | |
| ZIP 文件名 / 大小 / SHA-256 | |
| 目录修订号 / 撤销修订号 / `timestamp` 到期 | |
| 断网方式与断网确认结果 | |
| 安装结果与 `/model/status` | |
| 重启后状态 | |
| 日志/截图归档位置 | |

### 异常中止条件

出现以下任一情况立即中止并恢复网络，保持第 5 项未勾选：

- 根介质缺失、口令不可用、`1.root.json` 摘要不符；
- 候选根验签失败或版本/阈值/有效期不符；
- 插件 ZIP 摘要与目录不符；
- 断网后无法安装、`/model/status` 未就绪或重启后丢失；
- 发现任何外网请求或私钥/口令写入日志。

### 窗口结束收口

1. 将两份记录表结果整理到验收记录（仅公开摘要与日志位置）。
2. 更新本文件与 [operations.en.md](./operations.en.md)：勾选第 5 项，并在「最新验证基线」补充演练日期、操作人、结果与证据位置。
3. 提交 PR 并复核。
4. 正式轮换前另开任务补齐 `N.root.json` 发布链路并解除工作流对 `tuf/1.root.json` 的硬编码。

## 待办演练与发布阻塞项

- [x] 测试撤销演练：审批 → 签名 → 服务端阻断 → 重启持久化及 `rev-drill-001` 显式解除闭环（PR #25 合入并验收完成，2026-12-22）
- [x] 后端触发 `POST /appstore/registry/refresh` 并轮询 `GET /appstore/registry/status` 后的状态确认（验收完成，2026-12-22）
- [x] `example-plugin` 合规化收口（方案 A，2026-12-22 定案）：保留 `1.0.0` 按精确指纹豁免仅作历史归档，因 `lumichera_service` 的 `registry_catalog.go` 要求同一 `plugin_id` 下全部版本 `mode` 一致，不再沿用 `example-plugin` 发布 `1.0.1`；新示例插件改用新 `plugin_id`
- [x] 首个 `Storage` 插件上线前完成控制侧固定提交升级与回归（2026-12-22 完成）：`panel-ci.yml`/`sign-publish.yml`/`renew.yml`/`validate.yml` 已统一锁定至 `34221bda67cca3add57b5dafe0b6e2ca7d696b0d`（支持 `Storage`/`protocol_version`/V1 字段及面板），对齐 `registry_rules.py`、移除 `fetch_candidate_assets.py` 旧格式兼容层，并完成含 `Storage` 端到端及新旧 `lumichera-verification-public/1` 摘要兼容在内的全量回归（36/36）
- [ ] 生产根轮换演练与停机独立安装实测（`go-tuf/v2` 1→2→3 根轮换与本地离线安装单测已通过；剩余真实生产离线根介质演练及插件中心断网真机独立安装验证，按运维窗口执行：离线根演练见 [tuf/KEY-CEREMONY.md](../tuf/KEY-CEREMONY.md#6-生产根轮换演练运维窗口不发布候选根)，断网真机安装见[本文档](#离线根介质演练与断网真机独立安装验证)；正式轮换前须先补齐 `N.root.json` 发布链路并解除工作流对 `tuf/1.root.json` 的硬编码）
