# Lumichera Plugin Registry

**简体中文** | [English](README.en.md)

Lumichera 官方插件注册表。插件仓库通过 GitHub Release 发布插件 ZIP 制品：`Storage`（仅 `managed`）ZIP 包含由 Lumichera 管理的程序和资源；`FaceDetect` / `ImageTextToVector` / `GeoDetect` 为 `external` 类型（可选 `any/any`），ZIP 用于登记插件身份与版本，实际服务由部署方独立部署。本仓库负责版本登记、审批和 TUF 签名发布。服务端以随服务交付的信任根验证目录和撤销清单，按撤销规则、宿主版本和平台选择最高兼容正式版，再从插件仓库下载对应 ZIP 并核对实际字节数和 SHA-256。获批的预发布版仅供显式选版。

在 GitHub Pages 上浏览插件、版本与撤销记录。[公开插件面板](https://lumichera.github.io/lumichera_plugin_registry/)

## 相关文档

- [Lumichera 插件开发规范 V1](docs/lumichera-plugin-development-spec.md) — 面向插件开发者，涵盖 Manifest、运行模式、打包和发布要求。
- [GitHub 插件发布与 Registry 运维方案](docs/lumichera-github-plugin-registry-operations-plan.md) — 涵盖 Registry 初始化、GitHub Release 发布、候选审批、签名和日常运维。

## 登记与发布插件

1. **登记插件。** 每个插件对应一个 GitHub 仓库，登记文件位于 `registry/plugins/<plugin-id>.yaml`。首次接入可提交仅登记插件身份的 PR，填写 `versions: []` 并在同一 PR 中递增 `catalog_revision`。合并后，发现流程会为新版本创建候选 PR 并递增目录修订。[登记格式](registry/plugins/README.md) · [登记示例](registry/plugins/_example.yaml) · [修订配置](registry/revision.yaml)
2. **发布 Release。** Tag 使用 `v<MAJOR.MINOR.PATCH[-prerelease]>`，去掉 `v` 后须与包内 `manifest.version` 一致。版本禁用 `+build`，预发布后缀须与 GitHub Release 的预发布标志一致。将各平台 ZIP 和 `release-assets.json` 一同上传，草稿 Release 会被跳过。
3. **审查候选 PR。** 自动发现下载并初验附件，创建或更新候选 PR，记录提交 SHA、Release ID、Asset ID、实际字节数和 SHA-256。只读 CI 检查登记格式、修订号和同版本换包，并对新增或变化的版本复核 ZIP、包内 Manifest、制品清单及平台约束。附件内容或身份发生变化时须发布新版本。[候选 PR 校验](.github/workflows/validate.yml)
4. **签名发布。** 候选 PR 合并后，从 `main` 手动运行 **Sign and publish**，填写 `reason` 并通过 `signing` 环境审批。空站点首次播种时启用 `bootstrap=true`。已有旧版站点首次发布完整面板时，保留 `bootstrap=false` 和 `persist_approved_only=false`。工作流复核 Release 附件，在工作区标记获批版本并生成签名目录与完整面板。独立部署作业在上传成功后使用本次运行尝试的产物。部署完成后，工作流用全新客户端核对本批次的角色版本、目标摘要和完整面板，已有发布的站点还会使用发布前的客户端缓存复验。部署作业失败时从 `main` 发起新运行，重新获取线上基线。[签名发布工作流](.github/workflows/sign-publish.yml)
5. **回写审批状态。** 线上验签通过后，工作流在有待回写版本时创建 `approved` 持久化 PR，由维护者审核合并。已发布且只需补开回写 PR 时启用 `persist_approved_only=true`，工作流会以已验签的线上目录为准。`bootstrap` 和 `persist_approved_only` 互斥。[运维流程](docs/operations.md)

新版本的 `release-assets.json` 使用 V1 对象格式，顶层包含 `schema_version: 1` 和 `artifacts` 数组。每个制品声明 `file`、`os`、`arch`、`min_service_version` 和 `max_service_version`（严格字符串 SemVer，空字符串/省略表示无界；为兼容历史版本，读取时优先采用新版字段，缺失则回退旧 `min_nas_version`/`max_nas_version`；`fetch_candidate_assets.py` 目前仅把旧顶层数组格式翻译为 V1 对象）。`managed` 仅允许 `Storage` 类型，且必须使用具体 `os`/`arch`；`FaceDetect`/`ImageTextToVector`/`GeoDetect` 仅允许 `external`，可使用 `any/any`（`os=any` 须搭配 `arch=any`）。同版本、同平台的宿主兼容闭区间不得重叠（含端点）。`Storage` 版本还须声明版本级 `storage_type`、`storage_protocol_version: "1"` 与对象形态 `transport`（`grpc`/`1`/`mtls`），制品 `min_service_version` 须 >= 1.5.0 且与包内清单一致。

已批准历史版本不追溯：`example-plugin` 1.0.0（`FaceDetect` + `managed`）按 `scripts/registry_rules.py` 的精确指纹豁免保留；`lumichera_plugin_imgtext_to_vector` 1.0.0 保持不变。候选 PR 审批时，只有日志明确显示 GitHub 附件身份核对（`asset_id`/`download_url` 与真实 Release 附件）已实际执行并通过才可批准合并；出现降级/未执行警告时不得批准。当前控制侧 pin（`validate.yml` 的 `f184c71`、面板/签名/续签的 `6e284a97`）尚不支持 `Storage`/新字段：相关固定提交升级可并行，但首个 `Storage` 插件上线前必须全部完成且回归检查通过（详见[开发规范](./docs/lumichera-plugin-development-spec.md)与[运维方案](./docs/lumichera-github-plugin-registry-operations-plan.md)）。

### 自动发现

**Discover releases** 每天在 `02:00` 和 `14:00 UTC` 定时运行，也可手动触发。将 GitHub App 仅安装到本仓库，授予 `Contents`、`Pull requests`、`Issues` 读写权限，并配置仓库 secrets `REGISTRY_APP_ID` 和 `REGISTRY_APP_PRIVATE_KEY`。发现工作流使用 App 安装令牌推送候选分支并创建 PR，以触发候选校验。检测到同版本换包时，工作流拒绝覆盖并使用 `Issues` 权限创建告警。无 App 令牌时仅进行只读发现。重复发现同一制品会复用现有候选记录。[发现工作流](.github/workflows/discover.yml)

签名发布也使用这组 App 配置创建 `approved` 持久化 PR，申请 `Contents` 和 `Pull requests` 权限。未配置 App 时回退到默认 `GITHUB_TOKEN`，仓库须允许 GitHub Actions 创建 PR。该令牌创建的 PR 会触发待审批的登记校验工作流，有仓库写权限的维护者须在 PR 中点击 **Approve workflows to run** 才能启动必需检查。[签名发布工作流](.github/workflows/sign-publish.yml) · [GitHub 的令牌触发规则](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)

## 签名产物与修订

| Pages 路径 | 内容 |
| --- | --- |
| `metadata/` | TUF 角色元数据，保留历史根版本并启用 consistent snapshots。 |
| `targets/` | `catalog.json`、`revocations.json`、`panel-manifest.json` 和 `icons/<sha256>.png` 等逻辑目标。TUF 根据元数据引用解析带摘要的目标文件名。 |
| `/`（`index.html`）、`panel-config.json`、`assets/`、`data/`、`icons/<sha256>.png` | 公开只读面板和静态资源。签名目标 `panel-manifest.json` 记录这些文件的精确字节数和 SHA-256。 |
| `panel.json` | 兼容旧客户端的面板摘要，同样由 `panel-manifest.json` 校验。 |
| `targets/icons/` 下的无摘要前缀别名 | 兼容旧客户端的图标路径，验收时与对应的 TUF 签名图标逐字节比对。 |

手工变更登记时，在同一 PR 中更新对应修订。目录内容变更递增 `catalog_revision`，撤销规则或解除列表变更递增 `revocations_revision`。两者独立递增，仅回写 `approved` 状态的 PR 沿用原修订号。[修订配置](registry/revision.yaml) · [PR 修订校验脚本](scripts/check_revision.py)

发布时，`check-publish` 与已验签的线上基线比较。`catalog.json` 或 `revocations.json` 的原始字节发生任何变化时，对应修订都须严格递增。同字节重签可沿用修订号。[TUF 发布与验签脚本](scripts/tuf_publish.py)

撤销通过登记 PR 新增规则，经签名发布交付。解除时在同一 PR 中移出原规则、在 `revocation_releases` 显式引用原规则 ID，并递增撤销修订。恢复重发目录时保留所有仍生效的撤销。[撤销规则格式](registry/plugins/README.md#撤销规则格式)

## 续签与验收

| TUF 角色 | 有效期 | 维护方式 |
| --- | --- | --- |
| `root` | 初始 1 年 | 离线 2/3 阈值签名，剩余不超过 90 天时告警并启动轮换。 |
| `targets` | 90 天 | 由 `signing` 环境审批签发，剩余不超过 30 天时告警并安排人工续签。 |
| `snapshot` | 14 天 | 剩余不足 3 天时自动续签，同时重签 `timestamp`。 |
| `timestamp` | 72 小时 | 剩余不足 2 天时自动续签。 |

**Renew online roles** 每天在 `03:00 UTC` 检查到期时间，也可手动触发。续签和发布共享并发组，需要续签时才上传和部署。续签保留未重签角色的原始字节，并按已签名清单逐文件保留完整面板，任一必需文件缺失或摘要不符即中止部署。部署后按预期批次重新验签。初始信任根、密钥轮换和故障恢复分别见下列文档。[续签工作流](.github/workflows/renew.yml) · [TUF 信任根与密钥管理](tuf/README.md) · [运维与验收](docs/operations.md)

## 本地校验

登记与修订检查需要 Python 3 和 PyYAML。先在仓库根目录运行 `git fetch origin main` 更新 `origin/main`，两项检查均以此为基线。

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

两项校验均需要 `tuf` Python 包和按 `panel-ci.yml` 中的固定提交检出的 `lumichera_plugins_control`。在仓库外检出控制仓库，用 `PLUGINS_CONTROL_DIR` 指向该目录。离线回归还需要 PATH 上的 go-tuf CLI `v0.7.0`，测试使用临时密钥和本机 HTTP 服务。线上验签以初始公开信任根验证已发布的目录和完整面板。[面板与 TUF CI](.github/workflows/panel-ci.yml) · [集成测试](tests/test_panel_tuf_integration.py) · [TUF 发布与验签脚本](scripts/tuf_publish.py) · [初始公开信任根](tuf/1.root.json)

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
