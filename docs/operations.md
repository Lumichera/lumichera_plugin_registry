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

## 最新插件规范同步（2026-12-22）

- 本仓库脚本已按最新插件开发指南强制：类型/模式配对（`Storage` 仅 `managed`；`FaceDetect`/`ImageTextToVector`/`GeoDetect` 仅 `external`；`Backup` 禁止；非 Storage 声明 managed 返回 `ErrManagedNonStorage`）、`kind: expand`、`protocol_version: "1"`、Storage 版本级 `storage_type`/`storage_protocol_version`/`transport`（`{"protocol":"grpc","version":"1","security":"mtls"}`）、`runtime`/`health`/`config_schema` 约束、制品字段严格类型与区间不交叠、V1 `release-assets.json` 新版 `min/max_service_version` 优先读取（缺失回退旧 `min/max_nas_version`）。
- `Storage` 无 HTTP 接口（无 `/model/status`/`/model/load`/`/shutdown`），健康通过 gRPC `Health.Check`；external 的 `/model/status`、向量 512 维、L2 ±0.001、60 秒超时、模型未加载 503 见开发规范。
- 归档验收时区分：external 检查 `/model/status` 与业务接口；Storage 检查 `--bootstrap-stdin`/`${PORT}`、`config_schema`、宿主安装握手与 gRPC `Health.Check`，并执行 mTLS 正反向验收——有效客户端证书可连接并通过 `Health.Check` 返回 `ready`；缺少客户端证书或使用无效/不受信证书时连接与健康检查必须被拒绝。验收记录须注明测试的目标宿主版本与平台。
- 候选 PR 审批规则：工作流在 `gh` 不可用、GitHub 查询失败或结果无法解析时会降级为警告并继续本地复核。审核者必须查看日志，只有明确显示 GitHub 附件身份核对已实际执行并通过（登记的 `asset_id` 与 `download_url` 和真实 Release 附件一致）时才可批准合并；出现降级/未执行警告时视为身份核验未完成，不得批准或合并。
- 历史豁免与不变更：`example-plugin` 1.0.0（`FaceDetect` + `managed`）按 `scripts/registry_rules.py` 精确指纹豁免保留（修改任一字段即失效）；`lumichera_plugin_imgtext_to_vector` 1.0.0 保持不变，候选制品/兼容范围注意事项仅在文档记录。
- **跨仓库阻塞项（升级顺序与放行条件）**：以下控制侧固定提交升级可以并行，但必须在首个 `Storage` 插件上线前全部完成并通过回归检查：① `panel-ci.yml`/`sign-publish.yml`/`renew.yml` 的 `6e284a97` 升级到 `PUBLISHABLE_EXPAND_TYPES` 包含 `Storage` 且支持新字段的提交，并同步面板测试夹具/验证；② `validate.yml` 的 `f184c71` 升级到支持 `protocol_version`、`Storage` 与 V1 字段的提交。只有相关固定提交全部升级且回归检查通过后，才能批准/发布首个 `Storage` 插件；随后再移除 `fetch_candidate_assets.py` 的旧字段翻译兼容层。

## 续签（总修订计划 §2.2）

| 角色 | 有效期 | 续签方式 |
| --- | --- | --- |
| `root` | 1 年 | 离线 2/3 阈值轮换，提前 90 天开始；静态站保留所有历史 `N.root.json` |
| `targets` | 90 天 | 目录/撤销变化即发新版；距到期 30 天由维护者人工续签（`renew.yml` 负责提醒） |
| `snapshot` | 14 天 | `renew.yml` 每日检查并自动续签（独立在线密钥） |
| `timestamp` | 72 小时 | `renew.yml` 每日检查并自动续签（独立在线密钥） |

- 即使长期没有新 Release，续签也必须运行；发布与续签串行，元数据变更递增版本，`timestamp.json` 最后发布。
- 维护者处理签名、续签和部署失败告警。

## 完整面板、原始字节修订约束与批次核对

### 1. 修订按目标原始字节递增

- `catalog.json` 与 `revocations.json` 的 `revision` 各自独立单调递增，不允许回退。
- `scripts/tuf_publish.py fetch` 持久化记录线上两份目标的原始字节 `size`、`sha256`、`sha512`；`check-publish` 只要在基线状态中读到摘要，即按原始字节严格比对。任何字节变化（包括图标引用、格式或非结构字段变更）都要求对应 `revision` 严格递增；仅在历史无摘要状态时回退到旧结构字段比对。
- 仅续签在线角色（`renew.yml`）或因 `targets` 临近到期进行同字节重签时，两份目标原始字节保持完全不变，不要求递增 `revision`。

### 2. 读取 TUF 签名清单（`panel-manifest.json`）

- 正式发布由 `sign-publish.yml` 复用同一次 `verify-assets --cache-dir` 已复核的 ZIP 提取合规 PNG 图标（写入签名目录 `plugin.icon`：`icons/<sha256>.png` + `sha256`，同时保留旧 `panel.json` 的 `targets/icons/<sha256>.png` 及 `targets/icons/` 无前缀别名），构建完整静态面板，并在签名前生成 `panel-manifest.json`（`format: "lumichera-registry-panel-manifest/1"`、`schema_version: 1`）随 `catalog.json`、`revocations.json` 与图标同次由 `targets` 角色签名。
- 清单按路径字典序记录全部公开面板文件（`index.html`、`panel-config.json`、`assets/panel.css`、`assets/panel.js`、`assets/placeholder-icon.svg`、`data/*.json`、合规图标和旧 `panel.json`）的精确字节长度与 SHA-256；`.nojekyll` 由组装阶段确保存在并在本地核对，线上验收不依赖访问隐藏文件。
- 从仓库根目录使用信任根验证线上签名清单。`--control-dir` 指向按面板 CI 固定提交检出的仓库外目录。[本地校验](../README.md#本地校验)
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

- 每次 `check-publish --expected-out /tmp/tuf-expected.json` 会导出本次候选批次的精确角色版本（`root` / `targets` / `snapshot` / `timestamp`）及 `catalog.json`、`revocations.json`、`panel-manifest.json` 的 `size` / `sha256` / `sha512`。
- 签名发布和在线续签都在上传作业成功后才启动独立的 `deploy` 作业，避免 Pages 在同一作业内过早查询产物。部署仅使用当前运行尝试上传的产物。部署失败时，请从 `main` 发起新运行，重新获取线上基线并生成签名批次。
- 部署后线上验收（`verify --expected-state /tmp/tuf-expected.json`）使用上传作业保存的预期状态与旧客户端缓存，同时用全新客户端与旧缓存客户端核对线上实际返回的角色版本与目标摘要；若 Pages CDN 仍返回上一批次，验收失败并等待重试。
- 人工核对线上当前实际部署批次时，可依次查看：
  1. `GET /metadata/timestamp.json` → `snapshot.json` 版本 → `GET /metadata/<N>.snapshot.json` → `targets.json` 版本 → `GET /metadata/<M>.targets.json` 中各目标的 `hashes`；
  2. `GET /panel-config.json` 中的 `integrity.catalog` / `integrity.revocations` 是否与 TUF 目标摘要一致；`integrity.verifications` / `integrity.panel_meta` 是否分别与已签 `panel-manifest.json` 中 `data/verifications.json` / `data/panel-meta.json` 的 `size` 和 `sha256` 一致；并核对页面状态栏显示的目录／撤销修订号。

### 4. 续签保留失败与完整面板损坏恢复流程

- `renew.yml` 使用受信根核实当前 `targets.json` 是否签有 `panel-manifest.json`，并在上传前与部署后均核对未重签角色（`root`、`targets`，以及仅续签 `timestamp` 时的 `snapshot`）的原始字节与已验签基线完全一致：
  - **已签有清单**：按清单完整下载并校验所有公开面板文件（含 `panel.json`）与固定上游 `verify-panel`（完整面板模式必须提供有效 `--control-dir`，缺省即失败）。哪怕 `index.html` 与 `panel-config.json` 同时返回 404，或者任意静态 HTML/JS/CSS/图标字节不符，都会在隔离暂存阶段失败并中止部署，不会上传残缺产物。
  - **未签有清单（仅首次完整面板上线前的旧站兼容）**：仅当 `index.html` 与 `panel-config.json` 同时明确返回 HTTP 404 时才进入旧站模式（保留可访问的 `panel.json`，仅在明确返回 404 时告警并继续）；半套站点或非预期 HTTP/网络错误一律中止。
  - 若线上 `timestamp` / `snapshot` 已过期，续签可通过 `--allow-expired-recovery` 进入过期恢复路径：始终以本地 `tuf/1.root.json` 作为根锚点（同版本远端根必须与本地已签名内容一致，跨版本逐级验证旧根与新根阈值签名），核验角色阈值签名与元数据哈希引用链，并在重签后用本地完整 `Updater` 核验候选新鲜元数据通过才允许上传。
  - 线上验收传入 `--expected-state` 时，会在访问 Pages 前先校验 4 个正整数角色版本、布尔型 `has_panel_manifest`、完整 `size`/`sha256`/`sha512` 摘要及与 `--panel-mode` 的一致性；空对象、缺字段或模式矛盾立即失败。
- **完整面板损坏时的恢复流程**：
  1. 不要绕过 `preserve-panel` 或强行切到旧站模式部署；
  2. 先核对线上当前 TUF 修订与 `main` 分支 `registry/revision.yaml`（若未改动目录/撤销内容，保持与当前线上签名字节一致即可；若内容已变化则确保对应修订号已递增）；
  3. 由维护者在受保护环境 `signing` 审批运行 `Sign and publish`（`bootstrap=false`、`persist_approved_only=false`），由固定版本 `lumichera_plugins_control` 重新生成完整面板与新签名的 `panel-manifest.json` 并部署，通过线上批次验签即恢复完整站点。
- **验收范围划分**：
  - Registry 侧负责：完整 Pages 站点、兼容 `panel.json` 与 `targets/icons/` 别名、自动续签保留、离线回归测试及控制侧 `sync-preview` 核对。
  - 演练中的服务端安装阻断与重启持久化由 `lumichera_service` 服务端另行验收。
  - **注意**：仅手动触发 `Renew online roles` 但未达到续签阈值（`timestamp < 2d` 或 `snapshot < 3d`）的运行不会执行重签与部署，**不能**作为续签保留证据；须等待满足阈值的真实自动续签运行验证清单与全部资源保持原样。

## 离线回归测试记录

本地运行离线回归时，从仓库根目录执行以下命令。`PLUGINS_CONTROL_DIR` 指向按独立只读 CI 固定提交检出的仓库外目录。[面板与 TUF CI](../.github/workflows/panel-ci.yml)

```bash
PLUGINS_CONTROL_DIR=../lumichera_plugins_control python3 -m unittest discover -s tests -v
```

最新规则单测（不依赖控制仓库/go-tuf，含 `tests/test_registry_rules.py`）：

```powershell
$regs = @(Get-ChildItem registry\plugins -Filter *.yaml -File | Select-Object -ExpandProperty FullName)
python scripts\check_registration.py @regs
python scripts\check_registration.py --no-repack --base-ref origin/main @regs
python scripts\check_revision.py --base-ref origin/main
python -m unittest discover -s tests -p "test_registry_rules.py" -v
```

2026-12-07 历史实测记录（使用固定上游 `b2dd8fb680e5cc472a421af6370673395bc83a78`、本地 `go-tuf` CLI、`python-tuf 7.0.1` 与本机 HTTP 服务）：
- `python -m unittest discover -s tests -v`：`Ran 11 tests in 144.096s — OK`（覆盖首次播种、`1 -> 2` 发布、同字节续签、同版本不同字节 `root`/`targets`/`snapshot` 拦截、独立修订回退、同修订改字节、历史无摘要状态、严格 `--expected-state` 结构与模式矛盾拦截、完整面板模式缺 `--control-dir` 拦截、`Updater` 内部根链接与不同封装合法远端同版本根核对、显式 `--prev-state` 缺文件/空对象/预期模式错配（`--expected-prev-mode`）及不完整 `root_chain`（缺 `1..N` 或与 `metadata.root` 不符）拦截、签名图标目标与旧摘要 `targets/icons/` 别名上传前与发布后缺失/篡改拦截、已有站点升级缺 `--prev-metadata-dir` 缓存及面对已启动站点将候选/篡改缓存误作旧缓存拦截、URL/跨批/HTML/JS/CSS/清单/图标/旧摘要负例、有无清单的双入口 404、Pages 返回旧批次、合法根轮换 `1 -> 2`、同版本远端根内容不符拦截、过期 `timestamp` 与过期 `snapshot` 恢复路径、真实合规 PNG 图标与占位图回退、控制侧 `sync-preview` 与工作流契约）。
- `python scripts/check_registration.py registry/plugins/example-plugin.yaml registry/plugins/lumichera_plugin_imgtext_to_vector.yaml`：通过。
- `python scripts/check_revision.py --base-ref origin/main`：通过（`catalog_revision 2 -> 2, revocations_revision 2 -> 2`）。
- 当前 CI 证据：2026-12-19 的 [panel-ci run #10](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50499391619) 在 `ubuntu-latest` 上通过，执行 `python3 -m unittest discover -s tests -v`，包含 POSIX 符号链接回归。

## 试点验收（按顺序确认）

第 1–3 项已实测通过。第 4 项的线上验签和定时续签已有最新工作流运行记录（详见下方）；合法根轮换已通过离线回归，生产根轮换待演练。2026-12-08 对第 5 项的复核是历史记录：当时公开 Pages 已提供完整静态面板，线上 TUF 验签通过。第 6 项及测试撤销的服务端演练待验证。

1. Release 真实可下载，候选 PR 检查自动运行。发现流程使用 GitHub App 令牌创建 PR。以默认 `GITHUB_TOKEN` 创建的 PR 须经审批才会运行必需检查。【已验：Discover 经 App 令牌创建 PR，必需检查自动运行】
2. 未审批版本不出现在目录；草稿、标签不一致、平台冲突、宿主区间相接重叠、Unix 可执行位缺失、错包都不能通过发布。【已验：目录只收已批准版本，登记与验包负例均被拦截】
3. 重复发现同一制品保持幂等；同版本换包被拒绝并告警。【已验：Discover 重复运行无变化，换包被登记校验与附件身份核对拒绝】
4. 签名产物可从 Pages 验证；无新 Release 时可定时续签；部署中断可恢复；持旧信任根的 服务端 可跨多个根版本逐级轮换。【部分已验：2026-12-21 的[续签 run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365)与 2026-12-22 的[签名发布 run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891)均通过部署后线上验签；`1 -> 2` 根轮换已离线回归验证，生产根轮换待演练，部署中断恢复未由这些运行验证】
5. 图标摘要错误时面板显示占位图；面板与签名目录一致且无需登录。【已验：公开入口可访问，完整面板、旧摘要 `panel.json` 与两款插件的图标均通过线上验签；占位回退已通过离线回归】
6. 真实 服务端 可独立安装（插件中心停机时仍可浏览、安装、更新）。【未验】

之后用一条测试撤销规则演练：审批 → 签名 → 服务端 阻断 → 重启后的持久化。【未做】

### 完整面板上线验收记录

- [x] 2026-12-08 复核时，公开 Pages 的根路径、`/index.html`、`/panel-config.json` 和 `/panel.json` 均返回 HTTP 200。使用 `tuf/1.root.json`、`--panel-mode required` 和面板 CI 固定版本的控制仓库验签，12 个面板文件与 2 个兼容图标别名全部通过。公开数据中的目录与撤销修订均为 `2`，撤销清单包含 `rev-drill-001`。
- [x] 2026-12-22 的[签名发布 run #7](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50929938891)通过 `--expected-state` 批次线上验签。
- [ ] 完成浏览器页面状态栏、撤销清单视图、插件图标及本地控制侧 `sync-preview` 核对。
- [x] 2026-12-21 的[续签 run #20](https://github.com/Lumichera/lumichera_plugin_registry/actions/runs/50722797365)达到续签阈值，并通过重签、未重签角色与面板保留检查、部署和线上验签。

## 上线前检查清单

状态：2026-12-07 核对。前八项已全部完成（证据见每项后注），清单保留
作上线记录；其后是仍未完成的事项。

- [x] 试点插件定下来：仓库、插件 ID、目标平台（试点 `Lumichera/example-plugin`，linux/amd64；首个真实插件 `lumichera_plugin_imgtext_to_vector`，any/any）
- [x] 限权 GitHub App 建好并只安装到本仓库（发现/开 PR 最小权限），App 私钥存为仓库 secrets；校验与签名工作流各自独立权限（App `lumichera-registry-discover`，仅装本仓库；`validate.yml` 只有 `contents: read`）
- [x] TUF 根密钥离线生成（2/3 阈值）并离线保管；初始公开信任根交付 服务端 随其发布；`snapshot`/`timestamp` 在线密钥存入受保护工作流 secrets（`1.root.json` 已交付，有效期至 2027-12-02）
- [x] TUF 服务端工具选型定下来（服务端 侧 go-tuf/v2 客户端；签名侧 go-tuf CLI v0.7.0 + `scripts/tuf_publish.py`），consistent snapshots 开启
- [x] 验包工具由 `lumichera_plugins_control` 交付纯校验 CI 入口（`verify-release`，复用其 ZIP/Manifest/图标/平台/区间/SemVer 校验），接入 `validate.yml` 的包内检查步骤（PR #17 合并，PR #18 增强）
- [x] 受保护环境 `signing` 建好：必需审批人 + `targets` 签名审批
- [x] Pages 来源设为 GitHub Actions；默认分支保护：PR 审批 + `validate.yml` 为必需检查；仓库已允许 Actions 创建并批准 PR（签名发布的持久化 PR 不再被拒）
- [x] 首个插件登记 PR 合并，首个版本通过检查、审批、签名后，在 服务端 验证真实安装（图文转向量 1.0.0 已发布入目录，宿主验收通过）

仍未完成：

- [ ] 测试撤销演练：审批 → 签名 → 服务端 阻断 → 重启后的持久化（试点验收的收尾项，从未执行）
- [ ] 后端触发 `POST /appstore/v2/registry/refresh` 后的状态确认（总修订计划验收项 9，等后端回复）
- [ ] 试点 `example-plugin` 发布 1.0.1 合规版本：改为合法类型/模式（推荐 `Storage` + `managed` 或 external 类型 + `external`）、`manifest.json` 补 `kind`/`protocol_version`/Storage 字段与 `runtime` 约束、`release-assets.json` 升 V1 对象格式（1.0.0 按最新宿主规范不合规，现靠「已批准历史版本精确指纹豁免」兜底）
- [ ] 首个 `Storage` 插件上线前完成控制侧固定提交升级与回归（升级可并行，但须全部完成且回归通过后才可批准/发布首个 Storage 插件）：`panel-ci.yml`/`sign-publish.yml`/`renew.yml`（`6e284a97` -> `PUBLISHABLE_EXPAND_TYPES` 含 `Storage` 且支持新字段的提交）与 `validate.yml`（`f184c71` -> 支持 `protocol_version`/`Storage`/V1 字段的提交）；随后移除 `fetch_candidate_assets.py` 的旧字段翻译兼容层
- [ ] 根轮换演练（持旧信任根跨版本逐级轮换）与插件中心停机时服务端独立安装验证
