# GitHub 插件发布与 Registry 运维方案

**简体中文** | [English](./lumichera-github-plugin-registry-operations-plan.en.md)

GitHub 承担两项工作。插件仓库发布源码、插件 ZIP 制品和 `release-assets.json`，官方 Registry 仓库登记插件、审批版本、签名并分发目录。Lumichera 后端 `lumichera_service` 通过官方目录发现版本，从对应 Release 下载插件 ZIP 制品。

## 1. 首次设置

| 你要做的事 | 完成标准 |
| --- | --- |
| 创建官方 Registry 仓库 | 仓库可命名为 `lumichera_plugin_registry`。启用 GitHub Actions 和 Pages，用 PR 审批和必需检查保护默认分支。 |
| 选定试点插件仓库 | 首轮使用一个自有插件、一个平台。面向官方 Registry 发布的 ZIP 必须将 `manifest.json` 放在 ZIP 根目录，并在包内显式声明 `"schema_version": 1` 和 `"protocol_version": "1"`。 |
| 配置插件发布工作流 | 以 Git 标签触发构建，上传插件 ZIP 和 `release-assets.json`。例如 tag `v1.0.0` 对应包内版本 `1.0.0`。附件清单标注文件名、`os`、`arch` 和服务端兼容范围。 |
| 配置 Registry 工作流 | 配置定时和手动发现、Release 验包、候选 PR 检查、签名发布、定时续签。发现流程通过限权 GitHub App 创建或更新候选 PR，签名发布在受保护环境执行。 |
| 建立信任和运维责任 | 离线保管 TUF 根私钥，将初始公开信任根随 `lumichera_service` 发布。在 GitHub 保护 `targets` 签名审批，并为 `snapshot` 和 `timestamp` 配置独立的续签权限和到期提醒。 |
| 合并首个插件登记 PR | 登记插件 ID 与仓库的绑定。首个版本通过检查、审批和签名后，在 `lumichera_service` 验证插件 ZIP 安装及对应运行模式的行为。 |

CI 验包命令与参数见[插件中心命令行用法](../README.md#命令行使用)。服务端信任根配置、同步有效期和恢复行为见 [Lumichera Registry 接入指南](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-integration.md)。

## 2. 日常发布分工

| 阶段 | 你的操作 | GitHub Actions 的操作 |
| --- | --- | --- |
| 发新版 | 提交插件修改，更新 Manifest 版本，打对应 tag。需要试用时发布带 SemVer 预发布后缀的版本，并标记为 Pre-release。 | 构建 ZIP（将 `manifest.json` 放在根目录）及 `release-assets.json`，生成 GitHub Release。 |
| Release 发现 | 无须手动登记已有插件的新版本；按需触发或等待定时发现。 | 官方 `discover` 工作流定期或手动发现 Release、执行初验，记录 commit SHA、Release ID、Asset ID 和实际 SHA-256，创建或更新候选 PR。 |
| 候选 PR 检查与审批 | 审阅候选 PR 和验包结果，通过后合并。 | 官方 `validate` 工作流执行候选 PR 门禁检查（目标门禁：按现行契约校验 `release-assets.json`、`min_service_version`/`max_service_version` 及各 ZIP 包内显式 `"protocol_version": "1"`）。 |
| 签名与交付 | 按配置批准受保护的签名发布环境。 | 官方 `sign-publish` 工作流基于批准记录生成同批次 `catalog.json`、`revocations.json` 及合规 PNG 图标，运行 `build-panel` 与 `verify-panel`，将 `catalog.json`、`revocations.json`、`panel-manifest.json` 与图标一起纳入 TUF `targets` 签名（并重签 `snapshot` 与 `timestamp`），部署到 Pages，再核对线上角色版本与目标摘要。 |

> **当前工作流版本差异提示（截至 2026-12-08）**：官方 Registry 的候选 PR 工作流（`validate.yml`）当前仍固定到控制仓库旧提交 `f184c71`：该版本允许缺省 `protocol_version`，且控制侧 `verify-release` 只读取旧字段 `min_nas_version` 和 `max_nas_version`，会将仅提供现行 `min_service_version`/`max_service_version` 的 V1 制品当作无界；Registry 的 `discover.py` 和附件复核脚本仅在旧键缺失或值为 `null` 时读取现行键（旧键为空字符串 `""` 时仍按无界处理）。例如同版本下有两个 `windows/amd64` ZIP（宿主区间分别为 `1.0.0`–`1.9.0` 与 `2.0.0`–`2.9.0`），现行检查与发现/复核脚本均允许共存，旧版控制侧却会在候选 PR 验包步骤以 `ARTIFACT_RANGE_OVERLAP` 拒绝。此外，当前候选脚本在成功获取 GitHub API 清单时核对 Asset ID/下载地址并启用 `--require-asset-identities`，但若 `gh` 不可用、查询失败或返回不可解析，仅会告警并降级为复核本地文件，候选检查仍可能通过；评审候选 PR 时应检查运行日志确认身份核对实际执行（若要求查询失败即阻断，须另行修改 Registry 工作流）。待 `validate.yml` 升级至包含现行契约的固定提交并统一脚本字段处理后，版本差异将消除。

已批准的同一插件版本固定对应同一组制品。需修正附件时发布新版本。同版本发现换包时，工作流应拒绝覆盖并产生告警。

## 2.1 签名目标契约

`release-assets.json` 是插件仓库交付给 Registry 的审批输入，不等同于 Pages 上最终分发的 `catalog.json`。签名发布必须生成并验证 `catalog.json` 与 `revocations.json` 两份核心业务目标，并在同批次中连同 `panel-manifest.json` 与合规静态图标（`icons/<sha256>.png`）一起纳入 TUF `targets` 签名；TUF 负责为全部已签名目标生成一致性快照与摘要。

`catalog.json` 必须采用 `format: "lumichera-registry-catalog/1"`：

```json
{
  "format": "lumichera-registry-catalog/1",
  "schema_version": 1,
  "revision": 1,
  "plugins": [
    {
      "plugin_id": "example-plugin",
      "repo": "Lumichera/example-plugin",
      "type": "FaceDetect",
      "name": "Example Plugin",
      "icon": {
        "path": "icons/<64-lowercase-hex>.png",
        "sha256": "<64-lowercase-hex>"
      },
      "versions": [
        {
          "version": "1.0.0",
          "channel": "stable",
          "mode": "managed",
          "commit_sha": "<40-char-sha1>",
          "release_id": 1,
          "artifacts": [
            {
              "asset_id": 1,
              "file": "example-plugin-1.0.0-linux-amd64.zip",
              "download_url": "https://github.com/Lumichera/example-plugin/releases/download/v1.0.0/example-plugin-1.0.0-linux-amd64.zip",
              "os": "linux",
              "arch": "amd64",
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

`revocations.json` 必须采用 `format: "lumichera-registry-revocations/1"`：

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

强制约束：

- **修订号与原始字节**：`schema_version`（固定 `1`）和正整数 `revision` 位于 `catalog.json` 与 `revocations.json` 顶层，各自独立维护。任一目标的**原始字节**发生变化时（包括图标引用变更或 JSON 格式变动），必须递增该目标的 `revision`；目标字节原样保留时，续签可以沿用现有 `revision`。批次归属由同一次发布的 TUF `targets` 确定。
- **插件必填字段与图标**：每个插件必填 `plugin_id`、`repo`、`type`、`name`；公开 `type` 必须受 `lumichera_service` 支持。插件若具备合规 PNG 图标，可选附带 `icon` 对象，其中 `icon.path` 固定为 `icons/<sha256>.png`，`icon.sha256` 记录图标文件内容的 64 位小写十六进制 SHA-256；TUF 目标元数据另外记录分发时核验的摘要（目前线上图标目标使用 `sha512`）。
- **版本与宿主兼容边界**：每个版本的 `mode`（`managed` / `external`）和 `channel`（`stable` / `prerelease`）位于版本记录。`catalog.json` 的每个制品**必须显式包含** `min_service_version` 和 `max_service_version`；区间包含端点，`null` 和空字符串 `""` 均表示该方向无界（线上目录统一输出 `null`），缺少任一字段会导致面板校验失败；非空边界须使用无 `v` 前缀且无 `+build` 的严格 SemVer，且下界不得高于上界。对比：插件仓库提交的 `release-assets.json` 可省略这两个键，填写时必须使用字符串（不得传 `null`）。在发布产物中，`protocol_version` 由 ZIP 内的 `manifest.json` 声明，签名目录和 `release-assets.json` 均无需填写该字段（外部服务反向注册请求中的同名字段见[开发规范第 4.1 节](./lumichera-plugin-development-spec.md#41-external-外部服务)）；宿主按平台与宿主版本筛选制品，并在下载解压后的安装暂存阶段校验包内协议版本。
- **下载地址**：`download_url` 必须匹配 `repo`、`v<version>` 和 `file` 对应的 GitHub Release 附件地址。
- **撤销规则与显式解除**：`rules[].id` 和 `releases[]` 都必须是无首尾空白的非空字符串；两处各自不得重复，同一 ID 不得同时出现。`rules` 中的每条规则另必填 `plugin_id`、`scope`（`plugin` / `version` / `sha256`）和非空的公开 `reason`。各 `scope` 的字段约束如下表：

  | `scope` | `version_range` | `sha256` |
  | --- | --- | --- |
  | `plugin` | 省略（不得填写） | 省略（不得填写） |
  | `version` | 必填，严格 SemVer 范围表达式，例如 `1.0.0` 或 `>=1.0.0,<1.0.3`（逗号分隔 AND 子句，支持 `>=`、`<=`、`>`、`<`、`==`、`=` 或省略运算符作精确匹配，操作数禁止 `v` 前缀与 `+build`） | 省略（不得填写） |
  | `sha256` | 可选（填写时语法同上） | 必填，64 位小写十六进制 |

  已生效的规则会持续保留，直到更高修订显式解除。解除时必须在同一 Registry PR 中把原规则移出登记文件的 `revocations`，将其 ID 加入 `revocation_releases`，并递增 `revocations_revision`；生成的 `revocations.json` 会将该 ID 写入 `releases`。单纯从登记文件中省略原规则无法解除已生效的撤销。
- **TUF 签名、面板与摘要**：发布时用同批次目标运行 `build-panel` 和 `verify-panel`，将 `panel-manifest.json` 与 `catalog.json`、`revocations.json` 及图标一起纳入 TUF `targets` 签名，同时重签 `snapshot`、`timestamp`；部署后从 Pages 核验线上角色版本及各目标的字节长度与摘要与预期批次一致。服务端要求 `catalog.json` 与 `revocations.json` 在 TUF 目标元数据中各声明一个 `sha256` 或 `sha512` 摘要，目前线上 TUF 目标元数据统一使用 `sha512`。

当前两类目标的必填结构已按上述契约发布；历史阻塞与验收记录见 [Lumichera Service 发布阻塞清单](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-publish-blockers.md)。

## 3. 撤销、续签与验收

- 有问题的版本通过 Registry PR 新增撤销规则，由签名发布流程交付给 `lumichera_service`。修复版本以新版本发布和审批。误判解除时在同一 Registry PR 中把原规则移出登记文件的 `revocations`，将其 ID 加入 `revocation_releases` 并递增 `revocations_revision`，由生成的 `revocations.json` 写入 `releases`；单纯省略原规则无法解除已生效撤销。
- 即使长期没有新 Release，定时工作流也应检查有效期并完成在线角色续签。续签时按已验签的 `panel-manifest.json` 核对并保留完整站点文件；在目标原始字节原样保留的前提下，续签可以沿用现有 `revision`。维护者处理签名和部署失败告警，并按计划续签 `targets` 和轮换信任根。
- 试点验收依次确认 Release 真实可下载、候选 PR 检查自动运行、未审批版本不出现在目录、签名产物可从 Pages 验证、真实 `lumichera_service` 可独立安装。运行验收通过 `GET /model/status` 确认就绪，`POST /model/load` 由插件选择是否提供或受理。之后用一条测试撤销规则演练审批、签名、服务端阻断和重启后的持久化。

### 当前线上状态与待验收项（截至 2026-12-08）

- **已完成线上核验**：
  - GitHub Pages 的 `index.html`（HTTP 200）和 `panel-config.json` 已可访问，线上 `catalog.json` 与 `revocations.json` 修订号均为 `2`；
  - 沿线上 `timestamp`、`snapshot` 到 `targets` 所引用的版本定位目标后，已核对 `catalog.json`、`revocations.json` 和 `panel-manifest.json` 的实际字节长度及 SHA-512，均与元数据一致，`panel-config.json` 中两份核心目标摘要也一致；测试撤销规则 `rev-drill-001` 已在线发布（TUF 签名验证以官方发布运行的线上验签记录为依据）；
  - 2026-12-07 03:51 UTC 触发的定时续签已验证上传、部署与线上核验（保留当时的 `panel.json`）；同日 18:26 UTC 的签名发布已部署完整静态面板与 `panel-manifest.json`，并通过线上验签。
- **已有记录但未独立复核**：
  - 官方 Registry 运维记录称图文转向量 `1.0.0` 已通过一次宿主安装验收；本次控制仓库文档核对未访问 `lumichera_service` 仓库，未独立复核该宿主安装记录，也未独立复核注册、健康检查和托管接口实现。
- **待验收与跨仓库跟进**：
  1. **宿主待验项（`lumichera_service`）**：插件中心停机时的宿主独立安装、命中撤销规则后的安装阻断、重启后的撤销状态持久化，以及根据实际宿主实现复核注册、健康检查和托管运行条款；
  2. **完整面板自动续签验收**：完整静态面板上线后，首个达到续签阈值的自动续签须证明已签名的 `panel-manifest.json` 和完整站点文件被原样保留，并通过线上验签；
  3. **Registry 候选门禁同步与回归（`lumichera_plugin_registry`）**：将 `validate.yml` 更新到包含现行契约的固定提交并统一发现/复核脚本字段读取；回归须同时覆盖：① 带非空宿主版本上下界的制品及**同平台、非交叠双制品**（确认不再触发旧版 `ARTIFACT_RANGE_OVERLAP`，且本地验包、自动发现、候选检查与签名目录边界一致）；② 缺少 `protocol_version` 的新制品（确认候选门禁会拒绝）。另若要求 GitHub 附件身份查询失败时阻断候选发布（而非当前告警降级），须一并调整 Registry 候选工作流。

## 关联文档

- [Lumichera 插件开发规范](./lumichera-plugin-development-spec.md)
- [Lumichera 插件集成指南](https://github.com/Lumichera/lumichera_service/blob/main/docs/lumichera-plugin-integration-guide.md)
