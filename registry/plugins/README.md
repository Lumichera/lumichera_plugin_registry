# 登记文件格式

每个插件一个文件：`registry/plugins/<plugin-id>.yaml`。字段依据总修订计划 §2 / §2.1 与运维方案：登记插件 ID 与仓库的绑定，记录已批准的提交 SHA、Release ID、Asset ID 和实际 SHA-256。

```yaml
plugin_id: example-plugin
repo: Lumichera/example-plugin   # TODO(试点)：换成试点插件仓库（一插件一仓库）
schema_version: 1
type: FaceDetect                 # 服务端支持的公开扩展类型（与包内 Manifest 一致）
name: Example Plugin             # 展示名，非空（与包内 Manifest 一致）

versions:
  - version: "1.0.0"             # SemVer；禁止 +build；去掉 v 的 tag 必须与此及包内 manifest.version 完全相同
    tag: v1.0.0
    mode: managed                # managed | external（包内 Manifest 的运行模式）
    commit_sha: "…"
    release_id: 0
    prerelease: false            # 必须与版本预发布后缀相符；草稿 Release 不登记、不发现
    approved: false              # 只能由签名发布流程在批准记录存在时置 true，勿手工改
    assets:
      - file: example-plugin-1.0.0-linux-amd64.zip   # 与 release-assets.json 的 file 一致，版本内唯一
        asset_id: 0
        download_url: "https://github.com/…/releases/download/v1.0.0/…"
        sha256: "…"              # CI 计算的实际 SHA-256
        size: 0                  # CI 计算的实际字节数
        os: linux                # managed 必须具体 os；external 可 any/any；os=any 不得搭配具体 arch
        arch: amd64
        min_service_version: "1.0.0" # 与 release-assets.json 一致；空 = 无界，但字段必须显式声明
        max_service_version:         # 空 = 无界

revocations: []
```

## 登记规则

- 登记文件只登记「插件 ID 与仓库的绑定」和「已审批版本」；发现新版本一律走候选 PR，不直接改 `main`。重复发现同一制品保持幂等。
- 同一插件的同一版本只批准一组固定制品。附件缺失或记录的 SHA/Release/Asset 身份变化时告警并拒绝覆盖，修正必须发新版本（`check_registration.py --no-repack` 强制）。
- 同一版本同一 (os, arch) 的宿主兼容闭区间不得交叠（含相接端点）。
- 获批预发布版只供 服务端 显式选版，不作为默认版本。

## 撤销规则格式

```yaml
revocations:
  - id: "rev-2026-001"           # 规则 ID，唯一；解除时由顶层 revocation_releases 显式引用
    scope: version               # plugin = 全部版本 | version = 版本范围 | sha256 = 指定制品
    version_range: ">=1.0.0,<1.0.3"   # scope=version 时填写
    sha256: "…"                  # scope=sha256 时填写（按插件 ID + SHA-256 匹配）
    reason: "…"                  # 公开原因

# 解除已生效撤销规则时，从 revocations 移出并显式列入顶层 revocation_releases
# （build_catalog.py 会将其写入 revocations.json 的 releases 数组）：
revocation_releases:
  - "rev-2026-001"
```

- 撤销只通过 Registry PR 新增、由签名发布流程交付；普通目录刷新或规则缺项不解除已生效撤销。
- 误判解除必须把对应规则 ID 写入登记文件顶层的 `revocation_releases` 列表（同时从 `revocations` 移出该规则），并在同一 PR 中递增 `registry/revision.yaml` 的 `revocations_revision` 后发布；不能直接删行了事（规则条目内部不再使用 `lifts` 字段）。
