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
| snapshot / timestamp 私钥 | `online-keys` 环境 secret（每日自动续签用），`signing` 环境另存一份（发布用） |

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

## 6. 生产根轮换演练（运维窗口，不发布候选根）

目标：在不改变线上信任根的前提下，用真实离线介质完成 `1.root.json → 候选 2.root.json` 的 2/3 阈值签名与连续链验签，并留存证据。**演练产出的候选根只用于验证，不得提交仓库或发布到 Pages；演练结束后按 6.4 节销毁。**

### 6.1 演练前核对

- 确认仓库与线上信任根仍为 `tuf/1.root.json`，记录其 SHA-256（当前基线：`736c2698753a5acf417ca3ff1a0d6582c671e4b48f693853b3bc8782c51519a2`）。
- 记录演练日期、操作人、离线机标识、3 份根介质编号与校验值；确认 3 个口令可从密码管理器取得。
- 离线机全程不联网；工具为联网机提前下载并拷入的 `github.com/theupdateframework/go-tuf/cmd/tuf@v0.7.0`。
- 演练目录与生产介质分离：只把需要的 2 份根密钥复制到演练机临时目录，演练结束彻底清空。

### 6.2 产出候选根

在离线机新建隔离演练目录，将 `tuf/1.root.json` 原样复制为 `repository/root.json`，并将 2 份介质中的根密钥导入演练目录 `keys/`（介质原文件保持不动；若两把密钥同名，先改名或按 go-tuf 同角色密钥格式合并，确保两把都被加载）：

```bash
mkdir root-rotation-drill && cd root-rotation-drill
mkdir -p repository keys staged
# 复制仓库中的 1.root.json 作为当前根（保持原始字节）
# 从 2 份离线介质导入生产根密钥到 keys/（确保两把密钥均被加载）
tuf gen-key --expires=365 root     # 触发 root 1 -> 2，旧根与新根共同签名
tuf sign root.json
cp staged/root.json candidate-2.root.json
sha256sum repository/root.json candidate-2.root.json
```

说明：本演练只验证根角色，不需要生产 `targets`/`snapshot`/`timestamp` 私钥，也不需要执行 `tuf commit`；候选根以 `staged/root.json` 为准。

验签（`python-tuf`，可在联网机对拷出的候选根执行）：

```python
from tuf.api.metadata import Metadata

r1 = Metadata.from_bytes(open("repository/root.json", "rb").read())
r2 = Metadata.from_bytes(open("candidate-2.root.json", "rb").read())
assert r1.signed.version == 1
assert r2.signed.type == "root" and r2.signed.version == 2
r1.verify_delegate("root", r2)
r2.verify_delegate("root", r2)
assert r2.signed.roles["root"].threshold == 2
print("root 1->2 OK, expires:", r2.signed.expires)
```

验收标准：

- 候选根版本号为 2、`root` 阈值 2、有效期与演练日期相差约 1 年；
- 旧根与新根阈值验签均通过，`1.root.json` 原始字节未变；
- 线上 Pages 未上传任何候选根，仓库 `tuf/` 未新增文件。

### 6.3 记录

| 项目 | 记录值 |
| --- | --- |
| 演练日期 / 操作人 | |
| 离线机标识 | |
| 使用的 2 份介质编号 | |
| `1.root.json` SHA-256 | |
| 候选 `2.root.json` SHA-256 | |
| 候选根 expires | |
| 验签命令与结果 | |
| 确认未发布/未入库 | |

### 6.4 销毁候选根

演练记录完成后，删除整个演练目录（含候选 `2.root.json`、`staged/` 与导入的根密钥副本），并复核仓库 `git status` 与线上 `metadata/1.root.json` 无变化。

> 正式轮换（发布 `N.root.json`）不在本次演练范围内。正式轮换前须先补齐 `N.root.json` 发布链路并解除工作流对 `tuf/1.root.json` 的硬编码，且只能在提前 90 天窗口内执行。
