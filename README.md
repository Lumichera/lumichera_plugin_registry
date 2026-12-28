# Lumichera Plugin Registry

**简体中文** | [English](README.en.md)

Lumichera 官方插件注册表，负责插件版本的登记、审批与 TUF 签名发布。

各插件仓库通过 GitHub Release 发布 ZIP 插件包：
- **`Storage`（仅 `managed` 模式）**：ZIP 包内包含由 Lumichera 托管运行的程序和资源。
- **`MediaProcessing`（仅 `managed` 模式）**：同样由 Lumichera 托管运行，提供视频探测、抽帧与转码能力。本仓库的登记与校验规则、宿主商店及工作流固定的控制仓库提交均已支持该类型（见下文）。
- **`FaceDetect` / `ImageTextToVector` / `GeoDetect`（仅 `external` 模式）**：ZIP 包仅用于登记插件身份和版本信息（平台可选 `any/any`），实际服务由使用方独立部署。

Lumichera 服务端会使用内置信任根校验本仓库发布的目录和撤销清单，按撤销规则、宿主版本和平台自动选择最新的兼容正式版，再从对应插件仓库下载 ZIP 包并核对文件大小和 SHA-256。已获批的预发布版（prerelease）仅在手动指定版本时才会安装。

浏览已收录插件、版本与撤销记录：[公开插件面板](https://lumichera.github.io/lumichera_plugin_registry/)

## 相关文档

- [Lumichera 插件开发与调试指南](docs/lumichera-plugin-development-debugging-guide.md) — 面向插件开发者，介绍 Manifest、运行模式、打包发布、安装与调试。
- [Registry 发布与日常运维手册](docs/operations.md) — 面向维护者，介绍候选审批、签名发布、撤销、续签与验收。

## 登记与发布插件

1. **登记插件**：每个插件对应一个 GitHub 仓库，登记文件位于 `registry/plugins/<plugin-id>.yaml`。首次接入时可先提交仅登记基本信息的 PR（`versions: []`），并在同一 PR 中递增 `catalog_revision`。合并后，自动发现流程会为新版本生成候选 PR 并递增目录修订号。[登记格式](registry/plugins/README.md) · [登记示例](registry/plugins/_example.yaml) · [修订配置](registry/revision.yaml)
2. **发布 GitHub Release**：Tag 格式为 `v<MAJOR.MINOR.PATCH[-prerelease]>`，去掉 `v` 后必须与包内 `manifest.version` 一致。不允许使用 `+build` 后缀，预发布版本号须与 Release 的 Pre-release 标记一致。将各平台 ZIP 包与 `release-assets.json` 一同上传（草稿 Release 会被忽略）。
3. **审核候选 PR**：自动发现会下载并初检 Release 文件，创建或更新候选 PR，记录提交 SHA、Release ID、Asset ID、文件大小和 SHA-256。CI 会检查登记格式、修订号和同版本换包，并对新增或变更的版本重新核查 ZIP 包、包内 Manifest、`release-assets.json` 及平台限制。只要文件内容或身份发生变化，就必须发布新版本。[候选 PR 校验](.github/workflows/validate.yml)
4. **签名并发布**：候选 PR 合并后，从 `main` 手动运行 **Sign and publish**，填写 `reason` 并通过 `signing` 环境审批。工作流会复核 Release 文件，生成签名目录和完整面板并部署到 GitHub Pages；部署完成后用全新客户端在线验签（已有线上数据的站点还会用发布前缓存复验）。
   - 空站点首次初始化：启用 `bootstrap=true`。信任根整体重做时同样启用 `bootstrap=true`（仓库内根须与线上根不同），顺序见[运维流程](docs/operations.md)的 rebootstrap 一节。
   - 旧站点首次升级到完整面板：保持 `bootstrap=false` 且 `persist_approved_only=false`。
   - 若部署失败：直接从 `main` 重新发起一次运行，重新拉取线上基线。[签名发布工作流](.github/workflows/sign-publish.yml)
5. **回写审批状态**：线上验签通过后，若有待更新状态的版本，工作流会自动创建回写 `approved` 状态的 PR，由维护者合并。若线上已发布、仅需补提回写 PR，可设置 `persist_approved_only=true`（与 `bootstrap` 互斥），工作流会直接以验签通过的线上目录为准。[运维流程](docs/operations.md)

### 发布包清单与约束

- **清单格式**：新版本 `release-assets.json` 必须使用 V1 对象格式，顶层包含 `schema_version: 1` 和 `artifacts` 数组。每条记录需填写 `file`、`os`、`arch`、`min_service_version` 和 `max_service_version`（严格 SemVer 字符串，留空或省略表示不限版本）。`fetch_candidate_assets.py` 已移除旧数组与 `min/max_nas_version` 翻译兼容层，候选发布须提供标准 V1 清单。
- **类型与平台**：`managed` 模式仅限 `Storage` 与 `MediaProcessing` 插件，且必须指定具体的 `os` 和 `arch`；`FaceDetect`、`ImageTextToVector`、`GeoDetect` 仅限 `external` 模式，可使用 `any/any`（`os=any` 必须搭配 `arch=any`）。
- **版本区间**：同一版本、同一平台下，兼容的宿主版本区间不能重叠（含边界版本）。
- **`Storage` 专属要求**：版本配置中须声明 `storage_type`、`storage_protocol_version: "1"` 以及对象格式的 `transport`（`grpc`/`1`/`mtls`）；每个插件包的 `min_service_version` 须 `>= 1.5.0`，且与包内 Manifest 一致；包内 Manifest 必须声明 `config_schema`（指向包内配置 JSON Schema 的相对路径）。
- **`MediaProcessing` 专属要求**：版本配置中须声明 `media_protocol_version: "1"` 以及对象格式的 `transport`（`grpc`/`1`/`mtls`），不得声明 `storage_type`、`storage_protocol_version`；包内 Manifest 须满足与 `Storage` 相同的托管 gRPC 约束（`runtime`、`--bootstrap-stdin`、`${PORT}`、`health.path` 为空、`min_service_version >= 1.5.0`），且暂不支持 `config_schema`。
- **`MediaProcessing` 发布前提**：宿主商店与工作流固定的控制仓库提交（`b6bdad1`）均已支持该类型。候选版本与 `Storage` 走相同的审批与签名发布流程；若尚未完成本地联调，请先按[指南附录 B](docs/lumichera-plugin-development-debugging-guide.md#sec-appendix-b)通过本地包目录接入。

### 审批注意与历史兼容

- **确认附件校验通过**：合并候选 PR 前，日志必须明确显示 GitHub 附件身份校验（核对 `asset_id` 和 `download_url` 与真实 Release 附件一致）已实际执行并通过。CI 取不到附件身份时直接失败；`verify_control.py --allow-missing-identities` 仅供本地调试，其结果不能作为批准依据。
- **历史版本豁免**：已获批的历史版本不追溯修改。`example-plugin` 1.0.0（`FaceDetect` + `managed`）按 `scripts/registry_rules.py` 中的文件指纹豁免保留，`lumichera_plugin_imgtext_to_vector` 1.0.0 保持不变。
- **控制仓库固定版本**：工作流（`validate.yml`、`panel-ci.yml`、`sign-publish.yml`、`renew.yml`）已统一锁定至 `lumichera_plugins_control` 提交 `b6bdad1`，完整支持 `Storage`、`MediaProcessing`、`protocol_version: "1"` 与 V1 制品字段及面板构建（详见[插件开发与调试指南](docs/lumichera-plugin-development-debugging-guide.md)与[Registry 发布与日常运维手册](docs/operations.md)）。

### 自动发现

**Discover releases** 每天 `02:00` 和 `14:00 UTC` 自动运行，也支持手动触发。

- **权限配置**：将 GitHub App 仅安装到本仓库，授予 `Contents`、`Pull requests`、`Issues` 读写权限，并在环境 `online-keys` 中配置 Secrets `REGISTRY_APP_ID` 和 `REGISTRY_APP_PRIVATE_KEY`（见[仓库安全配置](docs/operations.md#仓库安全配置)）。
- **发现与告警**：工作流使用 App 令牌推送分支并创建候选 PR（从而自动触发 CI 校验）；若检测到同版本换包，会拒绝覆盖并自动提 Issue 告警（本仓库的 App 已为同一插件版本开过未关闭告警时不重复创建）；重复检测到同一插件包时复用已有候选记录。关闭候选 PR 后如不希望再次创建，把该版本加入[忽略清单](registry/discover-ignore.yaml)。未配置 App 令牌时仅执行只读检查。[发现工作流](.github/workflows/discover.yml)
- **状态回写**：签名发布也复用这组 App 配置（申请 `Contents` 和 `Pull requests` 权限）创建 `approved` 状态回写 PR。未配置 App 时会退回使用默认 `GITHUB_TOKEN`（需仓库允许 Actions 创建 PR），该令牌创建的 PR 不会自动触发检查，维护者需在 PR 页面手动点击 **Approve workflows to run**。[签名发布工作流](.github/workflows/sign-publish.yml) · [GitHub 令牌触发规则](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## 发布文件与修订号

| Pages 路径 | 说明 |
| --- | --- |
| `metadata/` | TUF 签名元数据，保留历史根版本并启用一致性快照（consistent snapshots）。 |
| `targets/` | 受签名保护的核心文件，包括 `catalog.json`、`revocations.json`、`panel-manifest.json` 和 `icons/<sha256>.png`。TUF 会根据元数据定位带哈希前缀的实际文件。 |
| `/`（`index.html`）、`panel-config.json`、`assets/`、`data/`、`icons/<sha256>.png` | 公开只读面板与静态资源，文件大小和 SHA-256 均记录在 `panel-manifest.json` 中受签名校验。 |
| `panel.json` | 兼容旧客户端的面板摘要，同样受 `panel-manifest.json` 校验。 |
| `targets/icons/` 下的无哈希前缀文件 | 兼容旧客户端的图标别名，验收时会与对应的 TUF 签名图标逐字节比对。 |

- **修订号规则**：手动修改登记文件时，须在同一 PR 中更新对应修订号——改动目录内容递增 `catalog_revision`，改动撤销规则或解除列表递增 `revocations_revision`。两者独立递增，仅回写 `approved` 状态的 PR 不改修订号。[修订配置](registry/revision.yaml) · [PR 修订校验脚本](scripts/check_revision.py)
- **发布比对**：发布前 `check-publish` 会与线上已验签的文件比对。只要 `catalog.json` 或 `revocations.json` 内容有任意变化，对应修订号必须严格递增；内容完全不变、仅重新签名时可沿用原修订号。[TUF 发布与验签脚本](scripts/tuf_publish.py)
- **撤销与恢复**：撤销问题版本时，通过登记 PR 新增撤销规则并经签名发布生效。解除撤销时，在同一 PR 中移出原规则、在 `revocation_releases` 中填写原规则 ID，并递增 `revocations_revision`。已发布的规则不可修改，需要调整时新增新 ID 的规则并解除旧 ID。重新发布目录时会保留所有仍在生效的撤销规则。[撤销规则格式](registry/plugins/README.md#撤销规则格式)

## 续签与验收

| TUF 角色 | 有效期 | 维护方式 |
| --- | --- | --- |
| `root` | 初始 1 年 | 离线 2/3 多签；剩余 ≤ 90 天时告警并启动密钥轮换。 |
| `targets` | 90 天 | 经 `signing` 环境审批签发；剩余 ≤ 30 天时告警并安排人工续签。 |
| `snapshot` | 14 天 | 剩余不足 3 天时自动续签（同步重签 `timestamp`）。 |
| `timestamp` | 72 小时 | 剩余不足 2 天时自动续签。 |

**Renew online roles** 每天 `03:00 UTC` 检查有效期，也支持手动触发。它与发布流程互斥运行，仅在需要续签时才部署更新。续签时会原样保留未重签的角色文件和完整面板，只要有任意必需文件缺失或校验不通过就会中止部署，并在部署完成后重新在线验签。信任根、密钥轮换和故障恢复说明见：[续签工作流](.github/workflows/renew.yml) · [TUF 信任根与密钥管理](tuf/README.md) · [运维与验收](docs/operations.md)

## 本地校验

登记与修订检查需要 Python 3 和 PyYAML。运行前请先在仓库根目录执行 `git fetch origin main`，以最新 `origin/main` 作为比对基线。

**Bash（Linux、macOS 或 Git Bash）**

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

### 面板回归与线上验签

运行以下两项检查需要安装 Python 包 `tuf`，并按 `panel-ci.yml` 中锁定的提交将 `lumichera_plugins_control` 检出到本仓库外部，再用环境变量 `PLUGINS_CONTROL_DIR` 指向该目录：
- **离线回归测试**：还需在 `PATH` 中安装 go-tuf CLI `v0.7.0`，测试会自动使用临时密钥和本地 HTTP 服务运行。
- **线上验签**：使用初始公开信任根校验线上已发布的目录和完整面板。

[面板与 TUF CI](.github/workflows/panel-ci.yml) · [集成测试](tests/test_panel_tuf_integration.py) · [TUF 发布与验签脚本](scripts/tuf_publish.py) · [初始公开信任根](tuf/1.root.json)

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
