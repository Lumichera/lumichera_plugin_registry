# Lumichera 插件开发规范 V1

**简体中文** | [English](./lumichera-plugin-development-spec.en.md)

本文面向负责开发、测试和发布 Lumichera 插件的人员。插件 ZIP 和服务接口要求，应以目标 Lumichera 版本的插件清单文件 `manifest.json` 及实际运行要求为准。本仓库的 `verify-release` 命令已支持第 1 版附件清单 `release-assets.json`。官方目录的自动检查和发布流程能否正式使用，请以发布仓库的验收结果为准。

## 1. 选择插件类型与运行模式

| `type` | 能力 | 接入要点 |
| --- | --- | --- |
| `FaceDetect` | 人脸检测与特征提取 | `POST /detect_faces` 接收 `application/octet-stream` 格式的图片数据，返回 `FD01` 格式的二进制数据，并在响应头中写入 `X-Face-Stream-Format: FD01`。 |
| `ImageTextToVector` | 图文转向量 | `POST /image_to_vector` 接收 `application/octet-stream` 格式的图片数据。`POST /text_to_vector` 接收包含非空 `text` 字段的 JSON。成功时返回包含 `vector` 字段的 JSON；向量包含 512 个数值，按 L2 范数（通常的欧几里得长度）归一化，使向量长度为 1。 |
| `GeoDetect` | 经纬度逆地理编码 | 当前参考插件提供 `POST /reverse` 和 `POST /reverse/batch`。请求用 JSON 传入坐标，响应以 `Place` 对象返回地点信息，字段定义见参考插件的 `docs/api.md`。请求必须带 HTTP Bearer 令牌（访问令牌），且请求头 `Origin`（请求来源）必须与登记服务时记录的值相同。 |

目前公开的插件类型只有以上三种。新增类型前，必须先让 Lumichera 后端 `lumichera_service` 支持它。`FD01` 数据格式见 [Lumichera 插件集成指南][host-expand]。`GeoDetect` 的完整请求、响应和身份验证要求见对应参考插件仓库的 `docs/api.md`。发布前，须在目标版本的 Lumichera 上实际调用并检查业务接口。

| `mode` | 适用场景 | 生命周期 |
| --- | --- | --- |
| `external` | 由部署方单独管理，可能运行在其他电脑上，或需要 GPU、大型模型的服务 | 部署方负责启动和停止服务。服务启动后向 Lumichera 登记；Lumichera 检查服务状态并转发请求。 |
| `managed` | 运行在本机、体积较小、无需人工操作，并且可以交给 Lumichera 管理的可信程序 | Lumichera 分配端口和会话令牌，负责启动、停止程序，并在程序意外退出后重试。首批已验证可使用托管模式的平台为 `windows/amd64`。 |

首批官方目录只收录 Lumichera 自己开发并确认可信的插件。依赖大型模型或其他大型程序、需要额外系统权限，或需要人工完成安装的服务，优先采用 `external` 模式。

## 2. 仓库、插件标识和清单

每个插件都应有自己的代码仓库。仓库应提供项目说明（README）、许可证或授权说明、构建方法、所需环境、安装说明和版本变更记录。发布版本应能根据对应的 Git 标签重新构建。配置示例中使用占位值；真实令牌、模型凭据和 Lumichera 服务地址由部署环境提供。

- `id` 必须在所有插件中唯一，发布后不得更改。长度最多 128 个字符，只能使用 ASCII 英文字母（`A-Z`、`a-z`）、数字、下划线 `_`、连字符 `-` 和点 `.`。不得使用 `.`、`..`，也不得在 ID 中包含连续的两个点 `..`。插件登记信息、ZIP、官方目录和 Lumichera 本地插件目录必须使用同一个 ID。
- `schema_version` 必须是整数 `1`，`kind` 必须是 `expand`。`type` 和 `mode` 必须与官方目录中相同 ID 的记录一致。若要更改插件类型或运行模式，须先和 Lumichera 主程序及官方目录维护人员商定迁移办法。
- `name` 必填，最多 32 个 UTF-8 字节。建议填写 `description`（说明）、`author`（作者）和 `homepage`（主页）。如 ZIP 中包含图标，使用 `icon` 填写图标在 ZIP 内的相对路径。官方目录接受的 PNG 图标不得超过 1 MiB，宽和高都不得超过 1024 像素。同一 GitHub 发布页面中的 PNG 图标必须是相同文件（SHA-256 文件校验值相同）。没有符合要求的 PNG 图标时，目录会显示默认图标。
- 每个插件 ZIP 的 `manifest.version` 都必填且不能为空。版本号使用 SemVer（语义化版本号），不得带 `v` 前缀或 `+build` 构建信息，例如 `1.2.0`、`1.3.0-beta.1`。Git 标签必须以小写 `v` 开头；去掉这个 `v` 后，标签版本必须与 ZIP 中的版本一致。GitHub 发布页面的“Pre-release（预发布版）”选项必须与版本号是否带 `-beta.1` 之类的预发布标记一致。处于草稿状态的发布不会进入审批。
- `compatibility.os` 和 `compatibility.arch` 都是字符串数组，用来填写支持的操作系统和 CPU 架构。省略字段、填写空数组或包含 `any`，表示这一项不限制平台。`compatibility.min_service_version` 和 `compatibility.max_service_version` 分别设置 Lumichera 的最低和最高版本；边界值也算在支持范围内。省略或留空表示不设该方向的限制。在 `manifest.json` 中，边界值可以带小写 `v` 前缀和 `+build`；`release-assets.json` 的写法见第 5.2 节。附件清单中填写的平台和 Lumichera 版本范围不得超出插件清单声明的范围。只填写已经实际验证过的平台。
- `protocol_version` 表示插件与 Lumichera Service（Lumichera 后端服务）之间使用的通信协议版本。每个 ZIP 的 `manifest.json` 顶层都必须写入字符串 `"1"`。检查时会忽略字符串开头和结尾的空格，然后要求值完全等于 `"1"`。缺少该字段、使用 `null`、空字符串、只有空格的字符串、非字符串，或填写 `"2"`、`"1.0"` 等其他值，都会导致检查失败。插件自身的发布版本、可运行的 Lumichera 版本范围和状态响应中的模型版本，是三项不同信息。插件开发工具包的版本由插件的依赖配置管理。同一个 GitHub 发布页面中的所有 ZIP，`id`、`type`、`version`、`mode`、`schema_version`、`protocol_version` 和 `name` 必须一致。

### 最小外部服务清单示例

```json
{
  "schema_version": 1,
  "id": "example-geo-service",
  "kind": "expand",
  "type": "GeoDetect",
  "name": "示例地理服务",
  "version": "1.0.0",
  "protocol_version": "1",
  "mode": "external"
}
```

插件清单的全部字段及限制见 [Lumichera 插件清单规范][host-manifest]。

## 3. 公共服务接口

所有插件都必须提供 `GET /model/status` 状态接口。状态接口、自定义 `health.path` 指定的健康检查接口、业务接口，以及插件实现的 `POST /shutdown` 接口，都必须检查请求中的 `Authorization: Bearer <key>` 令牌。没有令牌、令牌格式错误或令牌无效时，返回 HTTP `401`；令牌有效但没有权限时，返回 HTTP `403`。`external` 服务使用登记时提供的密钥，`managed` 程序使用 Lumichera 提供的会话令牌。若业务协议要求检查请求来源 `Origin`，也必须按该协议执行。状态接口应尽快返回；模型可以在后台初始化。

状态接口使用 HTTP `200` 返回 JSON，并将 `Content-Type` 设为 `application/json`。响应必须包含以下四个字段，且值都必须是字符串。缺少字段或填写 `null` 都会被视为接口格式错误。

```json
{
  "status": "ready",
  "error": "",
  "error_code": "",
  "model_version": ""
}
```

| `status` | 插件行为 |
| --- | --- |
| `idle` | 服务已开始监听请求，但还不能处理业务。 |
| `loading` | 正在加载模型或完成初始化。 |
| `ready` | 可以处理业务请求。Lumichera 只会向已启用且处于此状态的服务发送请求。 |
| `failed` | 初始化或运行失败。填写稳定不变、可供程序识别的 `error_code`，以及便于开发者排查问题的 `error`；不得包含凭据或用户数据。 |

即使设置了 `health.path`，也必须保留 `/model/status`。Lumichera 会通过此接口检查服务是否正常，部署人员也可以手动调用它进行检查。

建议提供 `POST /model/load` 手动加载接口；插件也可以不提供该接口，或根据自身规则拒绝加载请求。提供此接口时，必须检查 Bearer 令牌。调用方应通过 `GET /model/status` 确认服务是否已准备好。内置 AI 插件的请求内容示例见 [Lumichera 插件集成指南][host-expand]。

## 4. 两种模式的开发要求

### 4.1 `external` 外部服务

1. 在部署环境中单独安装并启动服务，确保 Lumichera 可以通过 HTTP 访问它。登记服务时，填写 Lumichera 可访问的服务地址，并为该服务设置独立的 Bearer 令牌。
2. 调用 `POST /appstore/expand/register` 登记服务。加密前的 JSON 最外层必须包含 `"protocol_version": "1"`。对于已安装的插件，该值必须与 ZIP 中的 `protocol_version` 相同。协议检查通过后，Lumichera 会请求服务的 `/model/status`，返回 `idle`、`loading` 或 `ready` 都表示服务仍在运行。网络暂时不可用或请求冲突时，可以限频重试。登记和注销请求的加密格式、字段及凭据要求见 [Lumichera 插件集成指南][host-expand]。

   服务退出前，调用 `POST /appstore/expand/register/delete` 注销登记。注销请求可以省略 `protocol_version`。参考项目 v1.0.0 曾使用 `DELETE /appstore/expand/register`，已发布的 v1.0.1 改用上述 `POST` 路由。对每个声明支持的 Lumichera 宿主版本，应实测注销路由并确认登记已移除。
3. 对于已列入官方目录的插件 ID，必须先在 Lumichera 安装对应 ZIP，让 Lumichera 记录 ZIP 中的插件 ID 和版本。这个 ZIP 不会部署或启动 `external` 服务；部署人员必须另行启动服务，再调用登记接口向 Lumichera 提供服务地址。部署人员还须确保实际运行的服务与 ZIP 中记录的插件 ID 和版本相符。若官方目录撤销了该插件版本，或 Lumichera 拒绝其身份信息，按相应的处理流程解决。
4. 建议在 `external` 插件的 ZIP 中附上基本部署说明。大型模型、数据库和服务数据由部署人员管理。`external` 插件可以不填写 `runtime`；如需填写，不得设置 `runtime.env_type`。在 Lumichera 安装 ZIP 后，部署人员仍须自行部署并启动服务。

### 4.2 `managed` 托管进程

- `runtime.env_type` 和 `runtime.command` 都必填。建议使用 `binary`，即把可运行程序放在 ZIP 中，减少对目标机器已有软件的依赖。`binary` 和 `venv` 的 `runtime.command` 必须填写 ZIP 内的相对路径。`venv` 指 Python 虚拟环境；使用它时，须确认环境在目标平台上可以正常运行。`system` 指使用目标机器已经安装的程序；`runtime.command` 只填写程序名，由 Lumichera 在系统的 `PATH`（命令搜索路径）中查找。部署说明须列出依赖，并在目标机器上确认这些依赖可用。
- 程序须使用 Lumichera 提供的 `${PORT}` 端口和 `${TOKEN}` 会话令牌，在本机地址 `127.0.0.1` 的指定端口监听请求，并检查会话令牌。托管程序不得传入 `--service-url`；该参数用于让插件主动向 Lumichera 登记服务，只适用于 `external` 模式。
- 建议实现需要令牌验证的 `POST /shutdown` 接口。收到请求后，停止接收新请求、释放资源并退出。日志写到标准输出或标准错误，不得记录令牌或用户数据。
- 建议通过 `runtime.check_args` 提供快速自检。该字段中的参数会替代正常的 `runtime.args`，不会自动替换端口或令牌占位符。安装程序会先在临时目录中运行自检，再启动服务；默认最多等待 5 秒。自检应检查依赖、所需文件和模型是否可用，成功时以退出码 `0` 结束，失败时输出简短错误。自检不得启动常驻服务、要求联网或写入需要长期保留的数据。
- 托管程序运行时，从环境变量 `LUMICHERA_PLUGIN_DATA_DIR` 获取长期保存数据的目录。ZIP 安装目录只用于存放程序和只读文件，更新、回退或卸载时可能被替换或删除。升级业务数据格式时，应支持备份，并能在回退后确认数据仍可用。旧插件若把数据写进 ZIP 安装目录，切换前须将数据迁出。

下面是适用于 `windows/amd64` 的托管插件清单示例。ZIP 中必须包含 `bin/worker.exe`，且该程序须支持示例中的命令行参数和 `FaceDetect` 接口。

```json
{
  "schema_version": 1,
  "id": "example-face-worker",
  "kind": "expand",
  "type": "FaceDetect",
  "name": "示例识别服务",
  "version": "1.0.0",
  "protocol_version": "1",
  "mode": "managed",
  "compatibility": { "os": ["windows"], "arch": ["amd64"] },
  "runtime": {
    "env_type": "binary",
    "command": "bin/worker.exe",
    "args": ["--host", "127.0.0.1", "--port", "${PORT}", "--token", "${TOKEN}"],
    "check_args": ["--self-check"],
    "auto_start": true
  }
}
```

## 5. 打包与发布

### 5.1 发布到官方目录的 ZIP 包

发布到官方插件目录的 ZIP，必须在压缩包顶层直接包含 `manifest.json`。本地 `inspect` 和 `verify-release` 命令也能检查只有一个顶层文件夹、且文件夹外没有其他文件的 ZIP；但官方目录的自动发现程序不接受这种结构。`managed` ZIP 包含 Lumichera 负责运行的程序和所需文件。`external` ZIP 用来让 Lumichera 记录插件 ID 和版本，至少要包含 `manifest.json`，也可以附上图标和部署说明；Lumichera 不会用这个 ZIP 部署或启动外部服务。

```text
example-face-worker-1.0.0-windows-amd64.zip
├── manifest.json
├── bin/
│   └── worker.exe
├── README.md
└── LICENSE
```

- ZIP 文件的压缩后大小和解压后总大小都不得超过 **512 MiB**，ZIP 内文件和目录总数不得超过 **10,000**。不得包含符号链接、绝对路径或带 `..` 的路径，以免文件被解压到 ZIP 目录之外。`manifest.json` 必须使用 UTF-8 编码，且不得超过 256 KiB。图标、随 ZIP 提供的模型和运行所需文件（`runtime.required_files`）都须使用 ZIP 内的相对路径。面向 Unix 系统的托管程序须保留可执行权限。
- `bundled` 表示模型随 ZIP 一起发布，必须填写模型在 ZIP 内的路径。必需模型必须包含在 ZIP 中，并填写真实的 SHA-256。模型随包提供时，建议填写实际文件大小；本仓库的发布检查命令会核对已填写的 SHA-256 和大于零的文件大小。大型模型可以设置 `source: external`，表示由部署人员另行获取；部署说明须写明如何获取、验证和加载模型。`managed` 插件不得把 `source` 设为 `download`，同时把 `required` 设为 `true`。省略 `required` 时，默认表示必需。
- 插件 ZIP 必须作为 GitHub Release（GitHub 发布页面）的附件发布。GitHub 自动生成的源码压缩包不能代替插件 ZIP。附件文件名应保持稳定，建议使用 `<id>-<version>-<os>-<arch>.zip`。

### 5.2 发布附件清单 `release-assets.json`（第 1 版）

`release-assets.json` 列出要发布的 ZIP 文件、适用平台和支持的 Lumichera 版本范围。它必须使用 UTF-8 编码，并与 ZIP 一起上传到同一个 GitHub 发布页面。`schema_version` 必须是整数 `1`。`artifacts` 至少要有一条记录；每条记录都必须用字符串填写附件名 `file`、操作系统 `os` 和 CPU 架构 `arch`。`min_service_version` 和 `max_service_version` 用来限制插件可运行的 Lumichera 版本，可以省略。填写时**必须使用字符串，不能使用 `null`**；非空版本号不能带 `v` 前缀或 `+build`。版本范围包括上下限，且最低版本不得高于最高版本。省略字段或填写空字符串 `""` 表示不限制该方向。而最终发布的 `catalog.json` 必须包含这两个字段；不限制版本时，其值为 `null`。

```json
{
  "schema_version": 1,
  "artifacts": [
    {
      "file": "example-face-worker-1.0.0-windows-amd64.zip",
      "os": "windows",
      "arch": "amd64",
      "min_service_version": "",
      "max_service_version": ""
    }
  ]
}
```

插件仓库提交的 `release-assets.json` 供官方目录审核使用；它不是 Lumichera 客户端最终读取的 `catalog.json`。审核通过后，官方发布流程会生成 `catalog.json`，并补齐顶层的 `format`、`schema_version` 和 `revision`，以及插件的 `plugin_id`、`repo`、`type` 和 `name`。图标符合要求时，还会填写 `icon` 对象中的 `path` 和 `sha256`。版本记录还会包含 `mode`、对应的代码提交和 GitHub 发布页面信息。

发布后的每个 ZIP 记录都必须包含 `min_service_version` 和 `max_service_version`；不限制版本时，`catalog.json` 中的值为 `null`。下载地址使用字段 `download_url`。官方流程还会生成撤销清单 `revocations.json`，其中包含 `rules` 和 `releases`。字段要求和完整示例见[官方目录文件格式与签名要求](./lumichera-github-plugin-registry-operations-plan.md#21-目录文件格式与签名要求)。

- `os` 和 `arch` 的值长度为 1 至 32 个字符，只能包含小写英文字母、数字、下划线或连字符，例如 `windows` 和 `amd64`。`managed` 插件必须填写具体的 `os`。`external` 插件经过兼容性验证后，可以使用 `any/any`。如果 `os` 填写 `any`，`arch` 也必须填写 `any`。
- 同一个插件版本中，适用于相同操作系统和 CPU 架构的 ZIP，其 Lumichera 版本范围不能重叠；一个范围的上限恰好等于另一个范围的下限，也算重叠。不同优先级的平台组合可以同时发布。Lumichera 先按平台和版本范围筛选 ZIP，再依次优先选择完全匹配的 `os/arch`、只匹配操作系统的 `os/any`、以及不限制平台的 `any/any`。如果优先级最高的组合仍有多个 ZIP 可选，Lumichera 会拒绝选择。
- `file` 必须唯一，以 `.zip` 结尾（大小写不限），并与 GitHub 发布页面上的附件名完全相同。文件名不得有首尾空格、目录分隔符、冒号、空字节（`\0`）或 `..`。当前 `verify-release` 命令会对清单中未列出的 ZIP 发出警告；只有清单中列出的 ZIP 才会被检查。工具会忽略未识别的字段，发布时请使用本节列出的字段名。
- 官方目录流程会从 GitHub 获取代码提交、发布页面 ID 和附件 ID（GitHub 为每个附件分配的 Asset ID），本仓库的发布检查命令会检查下载到的 ZIP，并计算文件大小和 SHA-256。插件开发者提交 GitHub 发布页面和附件清单；官方目录审核通过后，才会签名并发布信息。已批准版本的 ZIP 文件和内容不得更改；要修正时，必须发布新版本。

## 6. 本地检查与发布验收

在本项目根目录运行以下命令。示例假定附件清单和 ZIP 都在 `dist` 目录。

```powershell
python -m app.cli inspect .\dist\example-face-worker-1.0.0-windows-amd64.zip --os windows
python -m app.cli verify-release --plugin-id example-face-worker --release-assets .\dist\release-assets.json --tag v1.0.0 --no-prerelease
```

`inspect` 检查单个 ZIP 的文件结构和 `manifest.json`。`verify-release` 还会检查 Git 标签、ZIP 中的插件版本、GitHub 发布页面的预发布选项、附件清单，以及同一发布页面上多个 ZIP 的信息是否一致。两条命令都要求 ZIP 中的 `manifest.json` 明确写入 `"protocol_version": "1"`。旧 ZIP 若缺少此字段，须补上字段并以新版本重新发布。预发布版本运行第二条命令时须添加 `--prerelease`。

这两条命令只检查文件和发布信息，不会启动插件。`runtime.check_args` 的实际运行结果和插件接口行为，须在目标 Lumichera 环境中验证。官方目录审核流程还会尝试从 GitHub 获取附件信息，并核对 GitHub 分配的附件 ID（Asset ID）和下载地址；成功获取时，会要求 `verify-release` 执行这项检查（`--require-asset-identities`）。如果 `gh` 命令不可用、GitHub 查询失败或返回内容无法解析，当前脚本只会显示警告，并改为检查本地文件，因此审核仍可能通过。若要求查询失败时停止发布，须修改官方目录工作流。

> **官方目录检查流程的版本差异（截至 2026-12-08）**：本规范要求每个 ZIP 都写入 `"protocol_version": "1"`，V1 附件清单使用 `min_service_version` 和 `max_service_version`。但官方目录审核 GitHub 变更申请（Pull Request，简称 PR）时，仍使用旧版检查流程 `validate.yml`（提交 `f184c71`）。旧版本允许缺少 `protocol_version`，并且只读取旧的版本边界字段 `min_nas_version` 和 `max_nas_version`。因此，如果 V1 附件清单只填写新版字段，旧检查流程会把 Lumichera 版本范围当作“不限版本”。
>
> 自动发现脚本 `discover.py` 和附件复核脚本会在旧字段缺失或为 `null` 时读取新版字段；但如果旧字段填写空字符串 `""`，它们仍会按“不限版本”处理。由此可能造成 GitHub 审核检查与本地检查结果不同。例如，同一版本的两个 `windows/amd64` ZIP 分别支持 Lumichera `1.0.0` 至 `1.9.0` 和 `2.0.0` 至 `2.9.0`：当前本地检查允许这两个不重叠的范围同时存在，旧版审核检查却会把二者都视为“不限版本”，并因范围重叠而报错 `ARTIFACT_RANGE_OVERLAP`。将 `validate.yml` 更新为支持当前规则的版本，并统一各脚本读取版本边界的方式后，这一差异才会消失。

- [ ] 本地检查命令通过。确认 `manifest.json` 位于 ZIP 顶层，并明确写入 `"protocol_version": "1"`。测试缺少、格式错误或无效的令牌，并检查服务在初始化、就绪和失败时返回的状态。
- [ ] 对于 `external`，检查首次登记和断线后重新登记，在目标宿主上验证退出时的注销请求确实移除了登记，并确认运行中的服务版本与 ZIP 中记录的版本一致。对于 `managed`，检查自检、Lumichera 分配的端口和令牌，以及程序能否正常启动和停止。
- [ ] 在声明支持的 Lumichera 版本和平台上调用业务接口。升级和回退后，确认原有数据仍可读取。
- [ ] 发布 GitHub Release 后，查看官方目录检查日志，确认 GitHub 分配的附件编号（Asset ID）和下载地址检查已执行并通过，并确认文件大小和 SHA-256 与登记信息一致。
- [ ] 首次发布时，提交申请，将插件 ID 与代码仓库绑定。版本获批并出现在官方目录后，在 Lumichera 中检查能否找到并下载 ZIP，再按 `external` 或 `managed` 模式检查安装和运行。

插件开发者负责插件代码、发布 ZIP 和测试结果。官方目录维护人员负责审核、签名和撤销版本。Lumichera 负责检查官方目录并按安装规则处理插件。

## 关联文档

- [插件中心命令行用法和自动检查](../README.md#命令行使用)
- [GitHub 发布和官方目录运维说明](./lumichera-github-plugin-registry-operations-plan.md)
- [Lumichera 插件清单规范][host-manifest]
- [Lumichera 插件集成指南][host-expand]
- [Lumichera 接入官方插件目录的说明](https://github.com/Lumichera/lumichera_service/blob/main/docs/github-registry-integration.md)

[host-manifest]: https://github.com/Lumichera/lumichera_service/blob/main/docs/expand-manifest-spec.md
[host-expand]: https://github.com/Lumichera/lumichera_service/blob/main/docs/lumichera-plugin-integration-guide.md
