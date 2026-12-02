# TUF 根密钥生成仪式（离线操作清单）

适用仓库：`Lumichera/lumichera_plugin_registry`（服务端：go-tuf/v2 客户端）
参数（按总修订计划 §2.2 定死）：根角色 2/3 阈值、有效期 1 年、轮换提前 90 天开始、
历史 `N.root.json` 全部保留；targets 90 天（剩 30 天人工续签，受保护 `signing` 环境）；
snapshot 14 天、timestamp 72 小时（每日自动续签）；一致性快照开启。

## 0. 准备

- 一台**离线机器**（仪式全程不联网；CLI 提前在联网机上下载好再拷过去，或离线机已装 Go）。
- 3 个空白离线介质（U 盘等），分别存放 3 把根私钥；口令存密码管理器，**不与对应密钥放同一处**。
- 工具：go-tuf 官方 `tuf` CLI。注意它只存在于 go-tuf 旧模块（`github.com/theupdateframework/go-tuf`），
  v2 只有库、没有 CLI；产出是标准 TUF 元数据，服务端 go-tuf/v2 客户端验签兼容。
  这份仪式同时定下方案里悬着的「服务端签名工具选型」：仪式与仓库操作用这个 CLI。

```bash
# 联网机上装好后拷过去，或离线机有 Go 时直接装
go install github.com/theupdateframework/go-tuf/cmd/tuf@latest
```

## 1. 生成密钥（离线机）

```bash
mkdir tuf-ceremony && cd tuf-ceremony
# 一致性快照是默认开启的，不需要单独 tuf init；第一次 gen-key 会隐式初始化

# 先生成三把在线角色密钥（之后进 GitHub secrets，不是离线保管）
tuf gen-key targets
tuf gen-key snapshot
tuf gen-key timestamp

# 再生成 3 把根密钥。顺序不能反：每一次 gen-key 都会把 staged/root.json 的
# expires 重写成该角色的默认有效期（targets 90 天、snapshot 7 天、timestamp 仅 1 天），
# 根密钥最后生成才能保住 --expires=365。旧顺序生成的 root.json 实际只有 1 天有效期。
# 同一角色的多把密钥存在同一个文件（如 keys/root.json）里，共用一个口令。
tuf gen-key --expires=365 root
tuf gen-key --expires=365 root
tuf gen-key --expires=365 root

tuf set-threshold root 2      # 2/3 阈值
tuf sign root.json            # 注意带 .json；写成 tuf sign root 会报 missing metadata file root
# commit 要求整条链齐全，先补 targets/snapshot/timestamp 再落盘：
tuf add                       # 生成并签 targets.json（暂无目标文件可先放占位再删）
tuf snapshot --expires=14     # --expires 不能省：不带参数默认只有 7 天
tuf timestamp --expires=3     # --expires 不能省：不带参数默认只有 1 天（2026-12-02 实测）
tuf commit                    # 校验签名达到阈值后落盘到 repository/
```

注意：`gen-key --expires` 只影响它重写 `staged/root.json` 时的有效期，不决定 snapshot/timestamp
元数据自身的有效期；每条生成命令都要单独带 `--expires`，跑完先看输出里的 expiration date
与参数一致（snapshot 14 天、timestamp 3 天）再 commit。

验收：`grep '"expires"' repository/*.json` 核对 root 为 1 年后、targets 90 天、
snapshot 14 天、timestamp 3 天；`tuf get-threshold root` 应为 2。

## 2. 分发信任根

- `commit` 成功后，`repository/root.json` 就是第一代信任根；按一致性快照规矩改名 **`1.root.json`**。
- 一份随服务端发布交付（初始信任锚），一份放 Registry 的 Pages 供逐级轮换。
- `1.root.json` 和三把公钥都是**公开信息**，不怕泄露；记下 `1.root.json` 的 SHA-256，留作对账：
  `sha256sum repository/root.json`

## 3. 保管

| 密钥 | 保管方式 |
| --- | --- |
| 根私钥 ×3 | `keys/` 里的文件按把拆开，存到 3 个不同的离线介质；3 个口令分别存密码管理器 |
| targets 私钥 | 受保护的 `signing` 环境 secret（人工续签用） |
| snapshot / timestamp 私钥 | 普通工作流 secrets（每日自动续签用） |

- 离线机上的原始副本仪式结束后清掉。
- **根私钥永不进 GitHub、永不上任何服务器。** 轮换时拿任意 2 把出来签新一代根即可（提前 90 天开始）。
- 根密钥丢 1 把不锁死（还剩 2 把能签），漏 1 把不失守（单把 + 不知道口令签不出）。

## 4. 验收（发布信任根之前做）

拿 `1.root.json` 在本地用 go-tuf/v2 客户端对着 `repository/` 目录跑一次 `Init` + `Update`，
能通过再把信任根交付出去；不通过就回到第 1 步重做，不要先发布再修。

## 5. 轮换（每年一次，提前 90 天开始）

1. 拿任意 2 把根私钥，在离线机上按第 1 步的流程生成新一代 `root.json`（版本号 +1、有效期 1 年）。
2. 新根由旧根的阈值签名背书后发布，客户端逐级从 `1.root.json` 升级到新版。
3. 历史 `N.root.json` 全部保留在静态站上，离线一段时间的服务端能逐级跟上。
