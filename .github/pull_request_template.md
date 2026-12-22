## 候选 PR：插件版本上架

<!-- 由 discover.yml 自动创建/更新；人工审批前请逐项核对 -->

### 插件

- 插件 ID：
- 仓库：
- 版本 / tag：（tag 必须为 `v<版本>`，且与包内 manifest.version 一致）
- 模式：managed / external
- 渠道：正式版 / 预发布（预发布后缀必须与 Release 的 Pre-release 标记相符）

### 制品（发现流程记录的实际值）

- commit SHA：
- Release ID：
- Asset ID：
- 文件名（与 `release-assets.json` 一致）：
- 下载地址：
- 实际大小 / SHA-256：
- os / arch：
- 服务端 兼容范围（min / max，空 = 无界）：

### 验包结果

<!-- 验包输出机器可读结果贴这里；受限审核日志留在工作流里，不要贴到公开页面 -->

- [ ] 登记校验通过（SemVer、无 `+build`、类型/模式合法、平台组合、宿主闭区间不交叠）
- [ ] 制品复核通过（实际大小与 SHA-256 与记录一致，ZIP 结构/容量正常）
- [ ] 包内验包通过（Manifest ID/版本/模式/`kind: expand`/`protocol_version: "1"`、图标、Unix 可执行位）
- [ ] Storage（仅 `managed`）版本已声明版本级 `storage_type`、`storage_protocol_version: "1"` 与对象形态 `transport`（`grpc`/`1`/`mtls`）
- [ ] 包内 Manifest 与登记一致：类型/模式、Storage 元数据、兼容范围；制品 `min_service_version` 与包内 `compatibility.min_service_version` 语义一致且 >= 1.5.0
- [ ] external 制品未声明 `storage_type`/`storage_protocol_version`/`transport`/`config_schema`/`runtime.env_type`
- [ ] 同版本未换包（与已登记版本比对无变化）

### 审批

- [ ] 审批人已审阅验包结果
- [ ] 验包日志显示 GitHub 附件身份核对已实际执行并通过（登记的 `asset_id`/`download_url` 与真实 Release 附件一致；出现降级/未执行警告时不得批准）
- [ ] 合并后由签名发布流程生成目录（未审批版本不进目录）
