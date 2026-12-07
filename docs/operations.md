# 日常发布、撤销、续签与验收

依据：运维方案 + 总修订计划 §2 / §2.1 / §2.2。

## 日常发布分工

| 阶段 | 人的操作 | GitHub Actions 的操作 |
| --- | --- | --- |
| 发新版 | 提交插件修改，更新 Manifest 版本，打对应 tag（`v1.0.0` ↔ 包内 `1.0.0`，拒绝 `+build`）。试用版用 SemVer 预发布后缀并标记 Pre-release。 | 构建各平台 ZIP 及 `release-assets.json`，生成 GitHub Release（插件仓库的工作流）。 |
| 批准上架 | 审阅候选 PR 和验包结果，通过后合并。 | 定时/手动发现 Release（跳过草稿）、下载校验、记录 commit SHA、Release ID、Asset ID 和实际 SHA-256，创建或更新候选 PR（`discover.yml`，限权 GitHub App 令牌）。 |
| 签名与交付 | 按配置批准受保护的签名发布（环境 `signing`）。 | 只读已合并记录，复核附件与批准身份/摘要一致，生成目录、撤销清单和面板产物，TUF 签名后部署到 Pages，最后从线上验签探测（`sign-publish.yml`）。 |

## 撤销

- 有问题的版本通过 Registry PR 新增撤销规则（格式见 `registry/plugins/README.md`），由签名发布流程交付给 服务端。
- 修复版本以新版本发布和审批（不要原地改包）。
- 误判解除通过新的签名修订显式引用原规则 ID；普通刷新或规则缺项不解除已生效撤销。
- 恢复重发上一份可用目录时，已生效撤销全部保留。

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
- 通过信任根本地读取并验证线上签名清单：
  ```bash
  python3 scripts/tuf_publish.py verify \
    --base-url https://lumichera.github.io/lumichera_plugin_registry \
    --root tuf/1.root.json \
    --panel-mode required \
    --control-dir plugins-control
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
  2. `GET /panel-config.json` 中的 `integrity.catalog` / `integrity.revocations` 摘要是否与已签名目标逐字节一致，及页面状态栏显示的目录／撤销修订号。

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

独立只读 CI（`.github/workflows/panel-ci.yml`）与本地离线回归命令：

```bash
PLUGINS_CONTROL_DIR=<pinned-lumichera_plugins_control-b2dd8fb> \
  python3 -m unittest discover -s tests -v
```

2026-12-07 实测通过结果（使用固定上游 `b2dd8fb680e5cc472a421af6370673395bc83a78`、本地 `go-tuf` CLI、`python-tuf 7.0.1` 与本机 HTTP 服务）：
- `python -m unittest discover -s tests -v`：`Ran 11 tests in 144.096s — OK`（覆盖首次播种、`1 -> 2` 发布、同字节续签、同版本不同字节 `root`/`targets`/`snapshot` 拦截、独立修订回退、同修订改字节、历史无摘要状态、严格 `--expected-state` 结构与模式矛盾拦截、完整面板模式缺 `--control-dir` 拦截、`Updater` 内部根链接与不同封装合法远端同版本根核对、显式 `--prev-state` 缺文件/空对象/预期模式错配（`--expected-prev-mode`）及不完整 `root_chain`（缺 `1..N` 或与 `metadata.root` 不符）拦截、签名图标目标与旧摘要 `targets/icons/` 别名上传前与发布后缺失/篡改拦截、已有站点升级缺 `--prev-metadata-dir` 缓存及面对已启动站点将候选/篡改缓存误作旧缓存拦截、URL/跨批/HTML/JS/CSS/清单/图标/旧摘要负例、有无清单的双入口 404、Pages 返回旧批次、合法根轮换 `1 -> 2`、同版本远端根内容不符拦截、过期 `timestamp` 与过期 `snapshot` 恢复路径、真实合规 PNG 图标与占位图回退、控制侧 `sync-preview` 与工作流契约；Linux/Ubuntu POSIX 符号链接实机行为待 PR 合入前在 `ubuntu-latest` 的 `panel-ci.yml` 复跑确认）。
- `python scripts/check_registration.py registry/plugins/example-plugin.yaml registry/plugins/lumichera_plugin_imgtext_to_vector.yaml`：通过。
- `python scripts/check_revision.py --base-ref origin/main`：通过（`catalog_revision 2 -> 2, revocations_revision 2 -> 2`）。

## 试点验收（按顺序确认）

验收状态（2026-12-07 核对）：第 1–3 项已实测通过；第 4 项的签名验证与
定时续签在跑，合法根轮换已离线回归验证、生产根轮换未演练；第 5 项须区分
旧版线上摘要、离线验证与完整面板上线——当前公开 Pages 仅旧摘要 `panel.json`
返回 200（对应线上 `1 / 1`），根路径/`index.html`/`panel-config.json` 仍为
404，完整静态面板待首次受保护环境部署上线，图标占位回退已在离线回归用例
验证；第 6 项未验；测试撤销演练未做（见下方清单）。

1. Release 真实可下载；候选 PR 检查自动运行（发现流程用 GitHub App 令牌开 PR，默认 `GITHUB_TOKEN` 开的 PR 不会自动触发必需检查）。【已验：Discover 经 App 令牌运行，候选 PR 的必需检查自动触发】
2. 未审批版本不出现在目录；草稿、标签不一致、平台冲突、宿主区间相接重叠、Unix 可执行位缺失、错包都不能通过发布。【已验：目录只收已批准版本，登记与验包负例均被拦截】
3. 重复发现同一制品保持幂等；同版本换包被拒绝并告警。【已验：Discover 重复运行无变化，换包被登记校验与附件身份核对拒绝】
4. 签名产物可从 Pages 验证；无新 Release 时可定时续签；部署中断可恢复；持旧信任根的 服务端 可跨多个根版本逐级轮换。【部分已验：线上验签与每日续签在跑；`1 -> 2` 根轮换已离线回归验证，生产根轮换未演练】
5. 图标摘要错误时面板显示占位图；面板与签名目录一致且无需登录。【分层状态：旧摘要 `panel.json` 线上公开可用且与当前 `1 / 1` 一致；完整静态面板（`/`、`index.html`、`panel-config.json`）与占位回退行为已离线验证，完整面板线上首次部署待合并后在 `signing` 环境审批执行（当前两款已登记插件均具合规 PNG 图标，首发页面预计均展示真实图标，占位回退以离线用例为证）】
6. 真实 服务端 可独立安装（插件中心停机时仍可浏览、安装、更新）。【未验】

之后用一条测试撤销规则演练：审批 → 签名 → 服务端 阻断 → 重启后的持久化。【未做】

### 完整面板首次受保护环境上线验收记录项（待执行）

合并至 `main` 后，维护者在受保护环境 `signing` 审批运行 `Sign and publish`（`bootstrap=false`、`persist_approved_only=false`），并逐项记录：

- [ ] 线上 `verify --expected-state ... --panel-mode required --control-dir plugins-control` 通过，且浏览器访问公开 Pages 根路径、`/index.html`、`/panel-config.json`、`/panel.json` 均返回 200。
- [ ] 页面状态栏与 `data/catalog.json` / `data/revocations.json` 明确显示实际修订 `2 / 2`，`rev-drill-001` 在撤销清单视图及 `data/revocations.json` 中可见，两款插件图标按签名目录正常展示，本地控制侧 `sync-preview` 核对一致。
- [ ] 等待后续满足续签阈值的真实自动续签运行（未达阈值的手动触发不作为证据），记录该次运行的 TUF 版本推进、未重签角色原始字节原样保留与完整面板在线验签通过结果。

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
- [ ] 试点 `example-plugin` 发布 1.0.1 合规版本：Manifest 补 `runtime.env_type`、`release-assets.json` 升 V1 对象格式（1.0.0 按现行控制规范不合规，现靠「已批准历史版本不追溯」的豁免规则兜底）
- [ ] 根轮换演练（持旧信任根跨版本逐级轮换）与插件中心停机时服务端独立安装验证
