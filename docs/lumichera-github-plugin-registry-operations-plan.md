# GitHub 插件发布与官方目录运维方案

**简体中文** | [English](./lumichera-github-plugin-registry-operations-plan.en.md)

GitHub 上有两类仓库。插件仓库保存源码，并发布插件 ZIP 包和 `release-assets.json`（附件清单）；官方目录仓库负责登记插件、审核版本、签名并发布目录。Lumichera 后端 `lumichera_service` 从官方目录查找版本，再从对应的 GitHub Release（版本发布页）下载插件 ZIP 包。

## 1. 首次设置

| 你要做的事 | 完成标准 |
| --- | --- |
| 创建官方目录仓库 | 仓库可命名为 `lumichera_plugin_registry`。启用 GitHub Actions 和 Pages。使用 GitHub PR（Pull Request，合并请求）审查变更，并要求必要检查通过后才能更新默认分支。 |
| 选定试点插件仓库 | 首轮使用一个自有插件和一个平台。发布到官方目录的 ZIP 必须在最外层包含 `manifest.json`，并在其中明确写入 `"schema_version": 1` 和 `"protocol_version": "1"`。 |
| 配置插件发布工作流 | 让 Git 标签触发构建，并上传插件 ZIP 和 `release-assets.json`。例如，标签 `v1.0.0` 对应 ZIP 中的版本 `1.0.0`。附件清单填写文件名、`os`、`arch` 和 Lumichera 版本范围。 |
| 配置官方目录工作流 | 设置定时和手动运行的版本发现、Release 附件检查、待审核 PR 检查、签名发布和定期更新签名信息。发现流程使用权限受限的 GitHub App 创建或更新待审核 PR；签名发布必须在受保护的环境中进行。 |
| 建立信任和运维责任 | 离线保管 TUF 根签名私钥。TUF（The Update Framework，用于验证更新文件来源和完整性的框架）的初始信任根文件随 `lumichera_service` 发布，供服务端验证后续签名。对 `targets`（列出发布文件及其摘要的签名清单）设置审批；为 `snapshot`（记录其他签名文件的版本）和 `timestamp`（指向最新的 `snapshot`）分别设置更新权限和到期提醒。 |
| 合并首个插件登记 PR | 登记插件 ID 与代码仓库的对应关系。首个版本通过检查、审批和签名发布后，在 `lumichera_service` 上验证 ZIP 能否安装，以及插件能否按所选模式运行。 |

本地和自动检查使用的命令及参数见[插件中心命令行用法](../README.md#命令行使用)。服务端如何配置官方目录信任根、检查同步有效期和处理恢复，见 [Lumichera 官方目录接入指南](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-integration.md)。

## 2. 日常发布分工

| 阶段 | 你的操作 | GitHub Actions 的操作 |
| --- | --- | --- |
| 发布新版 | 提交插件修改，更新 `manifest.json` 中的版本号，并创建对应的 Git 标签。需要试用时，使用符合 SemVer（语义化版本号）格式的预发布版本（例如 `1.0.0-beta.1`），并在 GitHub Release 上选择 `Pre-release`。 | 构建 ZIP（将 `manifest.json` 放在最外层）和 `release-assets.json`，然后创建 GitHub Release。 |
| 发现新版本 | 已登记的插件发布新版本后，无须手动登记；可手动运行发现流程，或等待定时运行。 | `discover` 工作流发现 GitHub Release 并做初步检查，记录代码提交编号（commit SHA）、发布页编号（Release ID）、附件编号（Asset ID）和实际 SHA-256，然后创建或更新待审核 PR。 |
| 检查并审批版本 | 审阅自动创建的 PR（合并请求）和 ZIP 检查结果；通过后合并。 | `validate` 工作流检查 `release-assets.json` 中的 `min_service_version`、`max_service_version`，并确认每个 ZIP 的 `manifest.json` 都明确写有 `"protocol_version": "1"`。 |
| 签名并发布 | 按要求批准受保护的签名发布环境。 | `sign-publish` 工作流根据审批记录生成 `catalog.json`、`revocations.json` 和符合要求的 PNG 图标，运行 `build-panel` 和 `verify-panel` 构建并检查插件页面，将目录文件、撤销文件、`panel-manifest.json` 和图标纳入 TUF `targets` 签名，同时更新 `snapshot` 和 `timestamp` 的签名。最后部署到 Pages，并核对线上签名信息的版本和文件摘要。 |

> **当前自动检查的版本差异（截至 2026-12-08）**：官方目录检查流程仍有新旧版本不一致的情况。
>
> - `validate.yml` 仍使用旧提交 `f184c71` 中的检查代码。该版本允许 ZIP 缺少 `protocol_version`，并且只读取旧版本范围字段 `min_nas_version` 和 `max_nas_version`。因此，如果 `release-assets.json` 只填写当前的 `min_service_version` 和 `max_service_version`，旧检查会把版本范围当作“不限版本”。
> - `discover.py` 和附件复核脚本会在旧字段缺失或为 `null` 时读取当前字段；但旧字段若填写空字符串 `""`，仍会被当作“不限版本”。
> - 例如，同一插件版本有两个 `windows/amd64` ZIP，分别支持 Lumichera `1.0.0`–`1.9.0` 和 `2.0.0`–`2.9.0`。当前本地检查、自动发现和附件复核允许这两个版本范围并存；旧版 `validate.yml` 却会把它们都当作“不限版本”，并报 `ARTIFACT_RANGE_OVERLAP`（版本范围重叠）错误。
> - 待审核 PR 的检查会尝试向 GitHub 查询附件编号和下载地址。查询成功时会核对这些信息，并启用 `--require-asset-identities`（要求确认附件编号和下载地址）。如果 `gh` 命令不可用、查询失败或结果无法解析，脚本只会发出警告并改为检查本地文件，因此 PR 仍可能通过。审核 PR 时应查看运行日志，确认附件信息核对确实执行。若要求查询失败就阻止发布，需要修改官方目录工作流。
>
> 将 `validate.yml` 更新到包含当前发布规则的代码版本，并统一各脚本读取版本范围字段的方式后，上述版本差异才能消除。

同一插件版本审批通过后，ZIP 文件和内容不得更换。需要修正时，必须发布新版本。若自动发现到同一版本对应了不同内容，工作流应拒绝覆盖并发出警告。

## 2.1 目录文件格式与签名要求

`release-assets.json` 是插件仓库交给官方目录审核的附件清单，不是 Pages 最终发布给 Lumichera 的 `catalog.json`。正式发布时，必须生成并检查 `catalog.json`（插件版本目录）和 `revocations.json`（撤销清单）。还要把 `panel-manifest.json`（静态插件页面的文件清单）和符合要求的 PNG 图标（`icons/<sha256>.png`）与它们一起签名发布。

这里使用 TUF（The Update Framework，用于验证更新文件来源和完整性的框架）。TUF 使用 `targets`、`snapshot` 和 `timestamp` 等签名信息记录本次发布的文件、版本和更新时间，供服务端核对文件是否被替换。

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

- **文件版本号与内容**：`catalog.json` 和 `revocations.json` 的顶层都必须包含 `schema_version: 1` 和正整数 `revision`，两份文件的 `revision` 分别维护。任一文件的内容发生变化（包括更改图标引用或 JSON 排版）时，都必须增加该文件的 `revision`；文件内容完全相同时，更新签名信息可以沿用原来的 `revision`。同一次 TUF `targets` 签名发布中的文件属于同一批次。
- **插件信息与图标**：每个插件都必须填写 `plugin_id`、`repo`、`type` 和 `name`。`type` 必须是 `lumichera_service` 支持的类型。插件可以附带符合格式和大小限制的 PNG 图标，并填写 `icon` 对象：`icon.path` 固定为 `icons/<sha256>.png`；`icon.sha256` 是图标文件的 SHA-256 校验值，用 64 位小写十六进制字符表示。TUF 签名信息还会记录发布时核对的摘要；目前线上图标使用 SHA-512。
- **版本与 Lumichera 兼容范围**：
  - 每个版本记录都包含运行模式 `mode`（`managed`：托管；`external`：外部）和版本类型 `channel`（`stable`：正式版；`prerelease`：预发布版）。
  - `catalog.json` 中的每条 ZIP 记录都必须包含 `min_service_version` 和 `max_service_version`。这两个字段表示可用的 Lumichera 最低和最高版本，边界版本也包含在范围内。值为 `null` 或空字符串 `""` 表示对应方向不设限制；最终发布的目录统一使用 `null`。缺少任一字段会导致插件面板检查失败。
  - 非空版本边界必须符合 SemVer（语义化版本号）格式，不能带 `v` 前缀或 `+build`，且最低版本不能高于最高版本。
  - 插件仓库提交的 `release-assets.json` 可以省略这两个字段；如填写，值必须是字符串，不能写 `null`。
  - `protocol_version` 写在 ZIP 内的 `manifest.json` 中；`catalog.json` 和 `release-assets.json` 不需要这个字段。外部服务向 Lumichera 登记时也要在请求中填写该字段，且对于已安装的插件，值必须与 ZIP 中一致，详见[开发规范第 4.1 节](./lumichera-plugin-development-spec.md#41-external-外部服务)。Lumichera 按平台和自身版本选择 ZIP，并在下载解压后、正式安装前检查 ZIP 内的协议版本。
- **下载地址**：`download_url` 必须是对应 GitHub Release 的附件地址，并与 `repo`、`v<version>` 和 `file` 字段一致。
- **撤销规则及如何解除**：`rules[].id` 和 `releases[]` 中的值都必须是非空字符串，且首尾不能有空格；各自不得重复，同一个 ID 不能同时出现在两处。`rules` 中每条规则还必须填写 `plugin_id`、`scope`（撤销范围：`plugin`、`version` 或 `sha256`）和面向用户的非空 `reason`。不同撤销范围需要填写的字段如下：

  | `scope` | `version_range` | `sha256` |
  | --- | --- | --- |
  | `plugin` | 省略（不得填写） | 省略（不得填写） |
  | `version` | 必填，填写符合 SemVer 规则的版本范围。例如 `1.0.0` 表示只匹配该版本，`>=1.0.0,<1.0.3` 表示匹配从 `1.0.0` 到 `1.0.3` 之前的版本；逗号分隔的条件必须同时满足。可使用 `>=`、`<=`、`>`、`<`、`==`、`=`，也可省略运算符表示精确匹配。版本号不能带 `v` 前缀或 `+build`。 | 省略（不得填写） |
  | `sha256` | 可选（填写时语法同上） | 必填，64 位小写十六进制 |

  已发布的撤销规则会持续生效，不能只从登记文件中删除来取消。要解除规则，必须在同一个 PR 中完成以下操作：从登记文件的 `revocations` 中移除原规则；把规则 ID 加入 `revocation_releases`；增加 `revocations_revision`。生成的 `revocations.json` 会在 `releases` 中记录被解除的规则 ID。
- **TUF 签名、插件页面与摘要**：使用同一批次的文件运行 `build-panel` 和 `verify-panel`。将 `panel-manifest.json`、`catalog.json`、`revocations.json` 和图标纳入 TUF `targets` 签名，并重新签署 `snapshot` 和 `timestamp`。部署到 Pages 后，核对线上签名信息的版本，以及每个文件的字节数和摘要，确认它们与本次发布一致。服务端要求 `catalog.json` 和 `revocations.json` 的 TUF 文件记录各包含一个 `sha256` 或 `sha512` 摘要；目前线上统一使用 `sha512`。

当前两类目标的必填结构已按上述契约发布；历史阻塞与验收记录见 [Lumichera Service 发布阻塞清单](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-publish-blockers.md)。

## 3. 撤销、更新签名信息与验收

- 发现有问题的版本时，通过 PR 登记撤销规则；签名发布流程会把规则发布给 `lumichera_service`。修复后应发布并审批新版本。若撤销是误判，按第 2.1 节的步骤解除规则；只从登记文件中删除规则不会取消已经发布的撤销。
- 即使没有新 Release，定时工作流也要在签名信息到期前更新它们。更新时，依据已验证的 `panel-manifest.json` 检查并保留完整的插件页面文件。只要文件内容没有变化，更新签名时就可以沿用原来的 `revision`。维护者要处理签名或部署失败的告警，按计划更新 `targets` 签名并更换信任根。
- 试点验收时，逐项确认：Release 附件可以下载；待审核 PR 检查会自动运行；未审批的版本不会出现在目录；Pages 上的签名文件可以验证；插件可以在真实的 `lumichera_service` 环境中安装。运行插件后，通过 `GET /model/status` 确认服务已就绪。`POST /model/load` 是可选接口，由插件决定是否提供及如何处理请求。最后，用一条测试撤销规则检查审批、签名、服务端阻止安装，以及重启后是否仍记得该撤销规则。

### 当前线上进展与待验收项（截至 2026-12-08）

- **已完成线上核验**：
  - GitHub Pages 上的 `index.html`（HTTP 200）和 `panel-config.json` 可以访问；线上 `catalog.json` 和 `revocations.json` 的修订号均为 `2`。
  - 已按线上 TUF 签名信息的 `timestamp`、`snapshot` 和 `targets` 找到文件，并核对 `catalog.json`、`revocations.json` 和 `panel-manifest.json` 的文件大小及 SHA-512 摘要，均与签名信息一致。`panel-config.json` 中两份核心文件的摘要也一致。
  - 测试撤销规则 `rev-drill-001` 已在线发布。TUF 签名验证结果依据官方发布运行记录中的线上检查结果。
  - 2026-12-07 03:51 UTC 触发的定时更新已完成上传、部署和线上核验，当时保留了 `panel.json`。同日 18:26 UTC 的签名发布已部署完整插件页面和 `panel-manifest.json`，并通过线上签名验证。
- **已有记录，但尚未独立核实**：
  - 官方目录运维记录称，图文转向量 `1.0.0` 已在 Lumichera 后端通过一次安装验收。本次文档检查没有访问 `lumichera_service` 仓库，因此无法独立核实这次安装，也无法核实服务登记、健康检查和托管接口的实现。
- **待验收和跨仓库跟进**：
  1. **Lumichera 后端待验项（`lumichera_service`）**：确认插件中心停止运行时，仍可从 ZIP 安装插件；安装已撤销的版本时会被阻止；重启后仍能记住撤销状态；并根据后端实际实现复核服务登记、健康检查和托管运行要求。
  2. **插件页面自动更新验收**：完整静态页面上线后，第一次需要自动更新签名信息时，应确认 `panel-manifest.json` 和所有页面文件都被原样保留，并通过线上签名验证。
  3. **更新官方目录仓库的发布检查（`lumichera_plugin_registry`）**：将 `validate.yml` 更新到包含当前规则的代码版本，并统一自动发现和附件复核脚本读取版本范围字段的方式。回归检查应覆盖：① 同一平台发布两个 Lumichera 版本范围不重叠的 ZIP，确认不再出现 `ARTIFACT_RANGE_OVERLAP`，并确认本地检查、自动发现、PR 检查和最终目录对版本范围的判断一致；② 发布缺少 `protocol_version` 的 ZIP，确认 PR 检查会拒绝。若还要求 GitHub 附件信息查询失败时阻止发布，而不是发出警告后继续检查本地文件，也要相应修改官方目录工作流。

## 关联文档

- [Lumichera 插件开发规范](./lumichera-plugin-development-spec.md)
- [Lumichera 插件集成指南](https://github.com/Lumichera/lumichera_service/blob/main/docs/lumichera-plugin-integration-guide.md)
