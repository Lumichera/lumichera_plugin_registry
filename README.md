# Lumichera Plugin Registry

官方插件目录仓库。插件仓库发布源码和 Release 安装包；本仓库登记插件、审批版本、签名并分发目录。服务端 通过本仓库 GitHub Pages 上的签名目录发现版本，从对应插件仓库的 Release 下载附件，并用目录中的大小与 SHA-256 校验。

> 状态：骨架已按四份方案对齐（运维方案、总修订计划、插件中心改造方案、服务端后端方案，2026-12-01）。总修订计划本身标注「方案待确认，尚未实施」；下列 TODO 标记是上线前必须逐项落实的真实缺口，不是格式占位。

## 分工

| 角色 | 负责 |
| --- | --- |
| 插件仓库（一插件一仓库） | 提交插件修改、更新 Manifest 版本、打 SemVer tag；Actions 构建各平台 Maizer ZIP 与 `release-assets.json` 并发布 Release。 |
| 本仓库 | 定时/手动发现 Release → 下载验包 → 创建或更新候选 PR → 人工审批合并 → 受保护环境签名发布到 Pages → 线上验签探测。 |
| 服务端 | 只读签名目录（TUF 验证），按撤销/宿主版本/os/arch 过滤后选最高兼容正式版，按摘要下载安装。 |

## 目录结构

```
registry/
  plugins/                 # 每个插件一个登记文件：<plugin-id>.yaml（格式见其中 README）
    _example.yaml          # 登记文件格式示例（不是真实登记）
docs/
  operations.md            # 日常发布、撤销、续签、验收流程
tuf/
  README.md                # TUF 角色、有效期、轮换与恢复（私钥永不进仓库）
scripts/
  check_registration.py    # 登记校验：SemVer/防换包/区间交叠/平台组合（候选 PR 必需检查）
  verify_release.py        # 制品复核：实际大小、SHA-256、ZIP 结构、release-assets.json 一致性
  build_catalog.py         # 从已批准登记生成 targets/catalog.json、revocations.json 与面板数据
.github/workflows/
  discover.yml             # 定时 + 手动发现 Release（限权 GitHub App 开/更新候选 PR）
  validate.yml             # 候选 PR 检查（登记校验 + 验包）
  sign-publish.yml         # 签名发布（受保护环境 signing，需人工批准）
  renew.yml                # 每日检查并续签 snapshot / timestamp，监控 targets 到期
# Pages 站点布局（签名发布产物）：metadata/（TUF 角色文件）+ targets/（catalog.json、revocations.json、icons/）
```

## 规则（来自方案，不可绕过）

- Tag 为 `v<MAJOR.MINOR.PATCH[-prerelease]>`，去掉 `v` 必须与包内 `manifest.version` 和目录版本完全相同；拒绝 `+build`；预发布后缀必须与 Release 的预发布标记相符。草稿 Release 跳过；获批预发布仅供显式选版。
- `release-assets.json` 每条显式声明 `file`、`os`、`arch`、`min_service_version`、`max_service_version`（空边界 = 无界）；`managed` 制品必须指定具体 `os`，拒绝 `os=any` 搭配具体架构，拒绝同版本同平台宿主闭区间交叠（含端点）。
- 已批准的同一插件版本固定对应同一组制品（commit SHA、Release ID、Asset ID、SHA-256 一并锁定）。同版本换包时拒绝覆盖并告警，修正必须发新版本。重复发现同一制品保持幂等。
- 未审批版本不出现在目录里；签名前只读受保护分支已合并记录，并复核实际附件与批准身份、摘要一致。校验工作流与签名工作流权限分离。
- 撤销走 Registry PR 新增规则、由签名发布交付；误判解除须以更高修订显式引用原规则 ID。已生效撤销在恢复重发时全部保留。
- TUF：`root` 离线 2/3 阈值、有效期 1 年；`targets` 90 天；`snapshot` 14 天；`timestamp` 72 小时。细则见 [`tuf/README.md`](tuf/README.md)。

## 上线前待办

见 [`docs/operations.md`](docs/operations.md) 末尾的「上线前检查清单」，以及仓库里所有 `TODO(试点)` / `TODO(密钥)` / `TODO(工具选型)` 标记。
