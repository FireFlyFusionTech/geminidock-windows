<div align="center">

# GeminiDock Silent

**将 Windows 上的 Gemini App 任务模式接入你的编程助手。**

通过 MCP 派发任务、追问同一会话、取回文件。也可以用 CLI 在本地筛选和分包 Git 仓库。

[一键安装](#一键安装) · [选择宿主](#选择宿主) · [接入真实 Gemini](#接入真实-gemini) · [第一次任务](#第一次任务) · [多文件与大仓库](#多文件与大仓库) · [离线试跑](#离线试跑) · [常见问题](#常见问题)

</div>

> [!IMPORTANT]
> **0.7.0 开发版**。安装自检和只读探针不操作 Gemini。真实任务使用 Windows UI Automation，会创建对话并消耗额度。脚本只配置独立工作区，文件夹授权、桌面交接和逐次写入批准由本机操作者完成。

## 一键安装

需要 Windows、PowerShell 7 和**已有的 Python 3.11+**（含 pip）。可以直接用系统 Python 或现有 Conda 环境。脚本不创建虚拟环境，不修改系统 PATH 或宿主全局配置。首次安装需要能访问 Python 依赖源。

**双击安装**　打开仓库根目录的 [install.cmd](install.cmd)，核对显示的 Python 路径。需要更换时输入 `P`，粘贴已有 `python.exe` 的完整路径。按提示选择「仅安装并自检」「接入只读探针」或「接入已授权的 Gemini 文件夹」，再按需选择宿主。首次使用建议选 `2`，先确认宿主能连接。

**命令行安装**　在仓库根目录打开 PowerShell，使用 [install.ps1](install.ps1)。

下列命令安装程序并为 Antigravity 注册只读探针，不需要登录 Gemini。

```powershell
.\install.ps1 -Agent Antigravity -Probe
```

脚本会在选中的 Python 中以可编辑模式安装当前项目及 Windows 依赖，通过 stdio 调用 `status` 自检，再输出要打开的 `workspace` 路径。后续接入、观察器、MCP 服务和后台任务都使用该解释器，无需手写配置或设置 `PYTHONPATH`。

1. 在宿主中打开输出的 `workspace` 目录，检查并按需确认工作区信任和 MCP 加载提示。
2. 告诉 Agent「请只调用 geminidock-silent 的 status，参数为 {}，原样返回结果。」
3. 确认 `mode=probe`、`probe=M0_STATUS_OK`、`desktop_actions=0`。安装器自检通过后，仍需在宿主中完成这一步。探针拒绝派发和追问。

**已有授权目录**的用户可跳过探针，按[桌面交接要求](#接入真实-gemini)准备后直接执行 `.\install.ps1 -Agent Antigravity -Mount 'D:\GeminiExchange'`。

### 选择已有 Python

首次运行优先使用当前终端 PATH 中符合版本要求的 `python.exe`，找不到时再查询 Windows `py` 启动器已登记的解释器。安装成功后，脚本在 `%LOCALAPPDATA%\GeminiDockSilent\interpreters` 下按仓库路径分别记录所选解释器。新终端会复用该设置，`-Python` 可指定其他解释器。

旧版若有 `.lab\python.txt`，脚本会在没有新设置时读取它。先运行一次 `.\install.ps1`，确认 `.\scripts\python.ps1` 输出正确，再清理旧目录中不需要的试跑数据。新安装无需创建 `.lab`。

> [!NOTE]
> 安装会按 [pyproject.toml](pyproject.toml) 调整所选环境的依赖。当前要求 `mcp>=2.3.0`。共用 Python 时，先运行 `.\install.ps1 -DryRun` 查看解释器和不满足要求的直接依赖。预览不写入设置，也不解析全部间接依赖。启动器使用 `-I`，请选用能直接写入依赖的 Python，单独装在用户目录（`pip --user`）下的包不会加载。

| 需求 | 命令 |
| --- | --- |
| 只安装并自检 | `.\install.ps1` |
| 指定已安装的解释器 | `.\install.ps1 -Python 'C:\Python311\python.exe'` |
| 查看当前选用的解释器 | `.\scripts\python.ps1` |
| 查看本仓库的设置文件路径 | `.\scripts\python.ps1 -SettingsPath` |
| 查看计划，不安装或写入配置 | `.\install.ps1 -Agent Codex -Probe -DryRun` |
| 更新源码后重新安装依赖 | `.\install.ps1 -Upgrade` |
| 已安装，只接入新宿主 | `.\scripts\setup-agent.ps1 -Agent Cursor -Probe -Name cursor-demo` |

**从旧版迁移或切换 Python**　宿主配置记录了启动器和解释器的绝对路径。已有工作区应先按[停用与回滚](#停用与回滚)移除原注册，再用 `-Python` 指定新解释器并按原宿主、`-Name` 和 `-Probe` 或 `-Mount` 重新接入。旧版管理命令可追加 `-Python "$PWD\.venv\Scripts\python.exe"` 临时指定旧解释器。脚本不会删除旧目录。没有注册过宿主时直接安装即可。

## 选择宿主

参考 [GeminiDock](https://github.com/hejingzhouai/geminidock) 的安装和接入流程，Windows 版按工作区选择宿主。将命令中的 `-Agent` 换成对应名称即可。

| 宿主 | `-Agent` | 相对 `workspace` 的配置文件 |
| --- | --- | --- |
| [Antigravity 桌面端 / CLI](https://antigravity.google/docs/mcp/) | `Antigravity`（默认） | `.agents/mcp_config.json` |
| [Codex](https://developers.openai.com/codex/mcp/) | `Codex` | `.codex/config.toml`，需信任项目 |
| [Claude Code](https://code.claude.com/docs/en/mcp) | `Claude` | `.mcp.json` |
| [Cursor](https://cursor.com/guides/coding-agent-mcp) | `Cursor` | `.cursor/mcp.json` |

Antigravity 有[真机文件任务记录](docs/LARGE-REPOSITORIES.md#a02b02-单文件任务)。其他三种宿主已验证配置生成、启动命令、MCP 读回和回滚，实际客户端加载及真机派发仍待验证。

- 默认 `-Name main`。探针与真实工作区分开存放，可以同名。每个工作区只接入一个宿主，重复执行相同命令会复用注册。
- 切换宿主时，先[回滚](#停用与回滚)原注册再接入，或为新工作区指定另一个 `-Name`。后续命令都要带上相同的 `-Name`。同一时刻只允许一个写入者操作 Gemini。
- [setup-agent.ps1](scripts/setup-agent.ps1) 支持 `-DryRun` 预览目标和冲突。注册前保存备份。遇到配置冲突、已登记条目被改动或回滚备份损坏时会停止，请保留现场。

## 接入真实 Gemini

### 1. 准备文件夹和桌面

1. 打开 Windows 版 Gemini App，登录并确认可使用任务模式。已验证版本为 [1.29.3](docs/LARGE-REPOSITORIES.md#实测依据)。
2. 新建一个专用空目录，例如 `D:\GeminiExchange`，在 Gemini 的本地文件夹设置中授权读写。只放允许交给 Gemini 的材料。新增小目录不会缩小已有的父目录权限。
3. 确认侧栏有可核对当前账号的历史会话。手动打开空白新对话，**保留设置中的授权，当前对话不选目录**，无草稿、生成、菜单或弹窗。
4. 保持唯一的 Gemini 主窗口未最小化，切到 PowerShell 并让它覆盖 Gemini。鼠标移出 Gemini，桌面保持解锁，使用远程桌面时保持连接。

### 2. 注册并检查

请将示例路径替换成实际授权目录。已经通过双击向导接入的用户也可以执行相同命令取回 `$dock`，已有的注册会复用。只需要接入时，可以将 `install.ps1` 换成 `scripts\setup-agent.ps1`。

```powershell
$dock = .\install.ps1 -Agent Antigravity -Mount 'D:\GeminiExchange'
$dock | Select-Object workspace,project,trial,config
.\scripts\setup-agent.ps1 -Action Doctor
```

| 输出 | 用途 |
| --- | --- |
| `workspace` | 在宿主中打开这个 `host` 子目录，切离只读探针工作区 |
| `project` | 自动创建在授权目录下的小项目，作为请求的 `dir` |
| `trial` | 私有控制目录，保存数据库、批准、日志与备份。必须处于所有 Gemini 授权范围之外 |
| `config` | 脚本写入的宿主配置文件 |

新工作区应显示 `installed=True`、`projects=1`、`layout=separate`，无暂停。尚未启动观察器时 `WITNESS_OFFLINE` 正常。打开 `workspace` 后，请 Agent **只调用 `status({})`**。新库应返回 `mode=sessions`、`tasks=[]`、`paused=false`。出现 `probe` 或 `simulation` 时先核对工作区。

脚本创建的工作区位于 `%LOCALAPPDATA%\GeminiDockSilent\workspaces`。日常使用保留该工作区与原挂载。需要验证跨项目和中断恢复时，另行[新建独立试验](docs/M6-OPERATIONS.md#初次部署)。

## 第一次任务

下面用两个数字验证文件读写，再在同一会话追问。请在刚才的 PowerShell 窗口保留 `$dock`。操作者审核并批准请求，Agent 只负责调用 MCP。

### 1. 准备请求

在原 PowerShell 窗口执行。每个业务请求只生成一次 `request_id`，保留文件供断连后查询。

```powershell
$a = $dock.project
$trial = $dock.trial
'{"a":17,"b":25}' | Out-File -LiteralPath "$a\seed.json" -Encoding utf8 -NoClobber
$request = Join-Path $trial 'admin\first.json'
@{
    request_id = 'sum-' + [guid]::NewGuid().ToString('N')
    dir = $a
    brief_text = '读取 in/seed.json，把 a 和 b 的和写到 out/answer.json 的 sum 字段，聊天第一行也写出这个和。'
    inputs = @('seed.json')
    outputs = @(@{path='answer.json'; kind='json'; required_keys=@('sum')})
    background = $true
} | ConvertTo-Json -Depth 6 | Out-File -LiteralPath $request -Encoding utf8 -NoClobber
Get-Content -Raw -LiteralPath $request
```

### 2. 启动独立观察器

在**第二个 PowerShell 窗口**进入源码根目录，运行下面的命令并记下 `start` 输出的 `token`。默认观察 820 秒，可用 `-Seconds` 指定 1–860 秒。观察期间保持这个窗口运行。若注册时指定了 `-Name`，也要在这里传入。

```powershell
.\scripts\setup-agent.ps1 -Action Watch
```

回到原窗口运行 `.\scripts\setup-agent.ps1 -Action Doctor`。只有 `installed=true`、`watch=active`、无暂停且无在途任务时才批准。观察期间不要操作 Gemini。观察器退出后，旧批准失效。

### 3. 批准并让 Agent 派发

确认输入、输出和项目路径无误，再执行下面的命令。批准有效期为 **330 秒**，只允许一个请求，批准后不要修改输入文件。

```powershell
.\scripts\setup-agent.ps1 -Action Approve -Tool dispatch -Request $request
Get-Content -Raw -LiteralPath $request
```

将最后输出的请求 JSON 附在下面这段话后发给 Antigravity。不要粘贴 `approve` 的返回值。

> 用 geminidock-silent 的 dispatch 原样提交下面的 JSON 一次。记录 task_id 和 conv_id，按原 request_id 调用 status 查询。若为 running，按 poll_after_ms 等待。若为 done，返回 result、result_path、artifacts 和 can_followup。若断连、暂停或送达不明，只查原任务，停止写入并报告原因。

完成后用实际的 `task_id` 在本机检查交付。期望 `sum` 为 **42**。工具会检查 JSON 格式和必填键，数值是否正确仍需核对。

```powershell
$taskId = Read-Host '粘贴首轮已完成的 task_id'
$published = Join-Path $a ".gemini-task\$taskId"
Get-Content -LiteralPath "$published\result.md"
Get-Content -Raw -LiteralPath "$published\files\answer.json" | ConvertFrom-Json
```

### 4. 在同一会话追问

先用 `status` 单查首轮，确认 `status=done`、`can_followup=true`，且观察器仍有效。沿用原项目和 `conv_id`，把最近成功轮的 `task_id` 作为父轮。本例让 Gemini 从对话中取回上次的和，预期答案为 **84**。

```powershell
$next = Join-Path $trial 'admin\followup.json'
@{
    request_id = 'double-' + [guid]::NewGuid().ToString('N')
    dir = $a
    conv_id = Read-Host '粘贴首轮的 conv_id'
    parent_task_id = $taskId
    text = '把上一轮报告的和乘以 2，第一行只写计算结果。'
} | ConvertTo-Json | Out-File -LiteralPath $next -Encoding utf8 -NoClobber
Get-Content -Raw -LiteralPath $next
```

核对参数后执行 `.\scripts\setup-agent.ps1 -Action Approve -Tool followup -Request $next`。批准成功后把上述 JSON 交给 Agent，将第 3 步的工具名换为 `followup`，沿用相同的查询规则。结束后按[停用与回滚](#停用与回滚)收尾。

## 日常使用

| MCP 工具 | 必填参数 | 使用时机 |
| --- | --- | --- |
| `dispatch` | `request_id`、`dir`、`brief_text` | 新任务，创建新会话。`dir` 必须是登记项目的绝对路径 |
| `followup` | `request_id`、`dir`、`conv_id`、`parent_task_id`、`text` | 原会话继续，新的业务请求使用新键，并单独批准 |
| `status` | 列表用 `{}`，单查用 `request_id` 或 `task_id` 之一 | 等待、断连恢复、获取结果。`{"all":true,"limit":20}` 可列历史，列表不含正文 |

- **等待**　默认 `background=true`，先返回受理状态。设为 `false` 时，`wait_seconds` 默认 30 秒，可选 1–120 秒。等待结束后任务仍可继续。任务时限 `timeout_min` 默认 15 分钟，可选 1–120 分钟。当前不支持 `model` 参数。
- **防重**　`request_id` 限 8–128 位英文字母、数字、点、短横线和下划线。超时或切换客户端时，先按原键查 `status`。相同键和相同业务参数指向同一任务。`delivery=UNKNOWN` 时禁止重发、改键或另开会话。
- **传文件**　`inputs` 和 `outputs[].path` 都填项目相对路径。输入、输出各最多 20 个文件，每个最多 10 MiB，每侧合计最多 50 MiB。输出支持 `json`、`text`、`markdown`。真机完整提示含系统附加说明，限单行 1,600 字符。
- **取结果**　只使用单查 `done` 后的 `result_path` 和 `artifacts`。真机在 `<项目>/.gemini-task/<task_id>/` 发布 `result.md`、`manifest.json` 和 `files/`。追问要读取旧文件时，把 `.gemini-task/<祖先任务 ID>/files/<文件名>` 加入 `inputs`。`gemini-work/` 仅供本轮交换。

更多参数和可直接交给 Agent 的操作规则见[宿主使用手册](docs/ANTIGRAVITY.md)。

### 重新打开工作区

在仓库根目录运行 `.\scripts\setup-agent.ps1 -Action Doctor`，先核对 `pause`、`worker` 和 `stages`。新启动的 MCP 进程可能唤醒未暂停的在途任务。重新运行原来的 `-Mount` 接入命令，可以取回相同的 `$dock` 和工作区路径。已经回滚的工作区会重新注册。

如果首轮响应丢失，用保存的请求生成查询参数，交给 Agent 只调用 `status`。

```powershell
$saved = Get-Content -Raw -LiteralPath "$($dock.trial)\admin\first.json" | ConvertFrom-Json
@{request_id=$saved.request_id} | ConvertTo-Json
```

继续追问时保留原会话和挂载，确认最新父轮可追问、观察器有效，另存新请求并单独批准。

## 多文件与大仓库

先在本机按文件、符号或改动选取上下文，核对选取结果，再决定是否发送。源仓库和私有作业目录均应放在 Gemini 授权范围之外。下例只生成本地计划，需要已有提交的 Git 仓库。

```powershell
$py = .\scripts\python.ps1
$repoCli = @('-B','-I','-X','utf8','-m','geminidock_silent.repo')
$source = (Resolve-Path -LiteralPath (Read-Host '输入 Git 仓库根目录')).Path
$jobs = Join-Path $env:LOCALAPPDATA 'GeminiDockSilent\jobs'
New-Item -ItemType Directory -Force -Path $jobs | Out-Null
$job = Join-Path $jobs ([guid]::NewGuid().ToString('N'))
& $py @repoCli plan --repo $source --job $job --task '审查本次改动，列出风险和缺少的测试' --changed --limit 8 --part-kib 32 --batch-size 2
if ($LASTEXITCODE -ne 0) { throw '请检查 Git 改动和选取范围' }
$plan = Get-Content -Raw -LiteralPath "$job\plan.json" | ConvertFrom-Json -AsHashtable
$plan.source.coverage
$plan.source.files.Keys
```

`--changed` 只选择已跟踪的改动。工作树干净时可换成 `--focus src/文件名.py` 或 `--symbol 函数名`。未跟踪或被忽略的文件需逐个用 `--extra` 指定。`--batch-size 2` 表示每批最多两包。

- **交给 Gemini**　按[受限桌面流程](docs/REPO-OPERATIONS.md#a-受限-m6-桌面)执行 `prepare`，审核并批准生成的请求，让 Agent 提交。作业进入 `COLLECT` 后执行 `collect`，全部批次完成再查看 `report`。
- **独立文件交付**　按[导出与导入流程](docs/REPO-OPERATIONS.md#b-独立文件交付)执行 `export`，取得审阅结果后用 `import-result` 核验。候选补丁由人审核，工具不会自动写回源仓库。

[真机对照](docs/LARGE-REPOSITORIES.md#g7-多文件真机对照)中，逐文件、2 包、4 包各 9 轮读写均通过，2 包的首轮和追问中位耗时最低。原组 27 轮中有 3 轮需要人工恢复。样本为每轮 8 个合成文件、共 60,000 字节，未观察到本地连接器自然断连。

## 离线试跑

这一步可选。用一个新建的模拟项目试跑两轮，不需要 Gemini 账号、文件夹授权或 Antigravity。

```powershell
$py = .\scripts\python.ps1
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = '1'
$demo = Join-Path $PWD ('tests\.runs\demo-' + [guid]::NewGuid().ToString('N'))
$project = (New-Item -ItemType Directory -Path "$demo\project").FullName
$state = Join-Path $demo 'state'
$cli = @('-B','-I','-X','utf8','-m','geminidock_silent.admin','--home',$state)
& $py @cli init --profile demo --project $project

$first = @{
    request_id = 'demo-first-001'
    dir = $project
    brief_text = '生成一份模拟结果'
    outputs = @(@{path='answer.json'; kind='json'; required_keys=@('id')})
    background = $false
}
$first | ConvertTo-Json -Depth 6 | & $py @cli call --profile demo dispatch -
$query = @{request_id=$first.request_id} | ConvertTo-Json
$result = $query | & $py @cli call --profile demo status - | ConvertFrom-Json
$result | Select-Object mode,status,task_id,conv_id,can_followup,result_path
```

看到 `status=done` 后可用 `Get-Content -LiteralPath $result.result_path` 查看报告。若仍是 `running`，稍后重跑上面最后两行查询。确认 `can_followup=True` 后再追问。

```powershell
if (-not $result.can_followup) { throw '请先核对首轮状态' }
@{
    request_id = 'demo-next-001'
    dir = $project
    conv_id = $result.conv_id
    parent_task_id = $result.task_id
    text = '继续上一轮模拟任务'
    background = $false
} | ConvertTo-Json | & $py @cli call --profile demo followup -
```

模拟产物在 `$state\spool\<task_id>\published\`。`gd-silent` 和 `gd-silent-mcp --profile` 都只使用模拟库。两轮都结束后，如无需再查结果，可删除本次 `$demo` 指向的目录。其他作业、工作区及原始证据应分别管理。

## 常见问题

| 现象 | 处理方式 |
| --- | --- |
| 工具未出现，或者返回 `probe` / `simulation` | 核对打开的是 `$dock.workspace`，执行 `.\scripts\setup-agent.ps1 -Action Doctor`，重新加载工作区后再调用 `status({})` |
| `MOUNT_NOT_CONNECTED` / `CONTROL_DIRECTORY_EXPOSED` | 确认 `-Mount` 是设置中直接授权的完整目录，控制目录不在任何授权根下 |
| 找不到 Python，或安装时提示无写权限 | 使用 `.\install.ps1 -Python 'C:\Python311\python.exe'` 指向可写的已有解释器。保存的路径失效时脚本会停止，不会自动切换环境 |
| `INSTALLATION_MISMATCH` / `LAYOUT_CHANGED` | 检查宿主、挂载、源码和 Python 路径。切换宿主或解释器前先回滚原注册，见[选择已有 Python](#选择已有-python) |
| `ACCOUNT_UNVERIFIED` / `HANDOFF_REQUIRED` | 检查当前账号、侧栏历史链接和完整挂载路径。首次交接应为空白新对话，未选目录。已有任务保留原会话、挂载和草稿 |
| `USER_TAKEOVER` / `DESKTOP_UNAVAILABLE` | 恢复远程连接和解锁状态，让 Gemini 保持非最小化后台。核对原任务后按[恢复步骤](docs/M6-OPERATIONS.md#应急处置和回滚)处理 |
| `REQUEST_NOT_APPROVED` / `WITNESS_OFFLINE` | 先查原键。检查观察器、批准有效期、参数和输入摘要。新观察期需重新审核原请求 |
| `running` 持续很久、`blocked`、`UNKNOWN` 或宿主断开 | 保留 `task_id`、`stage`、`delivery` 和 `reason_code`，只查原任务。不要清空草稿、删除状态库或换键重发 |
| 显示已连接却读不到文件 | 检查 `file_evidence`、输入副本与实际产物，按[连接器诊断](docs/REPO-OPERATIONS.md#四诊断连接器)核对日志。只看到已连接或回复成功不足以确认读写成功 |

## 停用与回滚

紧急停止新写入用 `.\scripts\setup-agent.ps1 -Action Pause`。暂停及撤销批准都无法撤回已经发出的消息。故障恢复见[应急处置](docs/M6-OPERATIONS.md#应急处置和回滚)。

正常结束时先确认没有在途任务或未知送达，且 `Doctor` 显示 `worker=False`。在原窗口依次执行。若只想保留注册供下次使用，执行完 `End` 即可。

```powershell
.\scripts\setup-agent.ps1 -Action Revoke
# 仅当观察器仍在运行时，使用 start 行中的 token
.\scripts\setup-agent.ps1 -Action End -Token (Read-Host '观察器 token')
# 移除真实工作区注册
.\scripts\setup-agent.ps1 -Action Rollback
```

只读探针独立回滚，执行 `.\scripts\setup-agent.ps1 -Probe -Action Rollback`。`exact=True` 表示恢复原配置字节或原先无文件的状态。回滚会保留其他服务、会话、任务记录、文件和 Gemini 文件夹授权。不要分享含明文请求和配置备份的控制目录。

## 回归验证

本地 `tests/` 由 Git 忽略。复测需要与当前源码配套的测试脚本和 `fixtures/`，无需历史试验库或压缩包。使用 [AGENTS.md](AGENTS.md) 指定的已有 Python，在仓库根运行离线回归。`GDS_TEST_MCP_PYTHON` 可单独指定测试用 MCP 子进程的解释器。该测试不会向 Gemini 派发任务。

```powershell
$run = Join-Path $PWD ('tests\.runs\pytest-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
& 'D:/Win11/Software/Lang/miniconda/envs/audio/python.exe' -B -m pytest -q -p no:cacheprovider --basetemp $run tests
```

当前安装回归使用 `tests/functional/install_windows.ps1 -WheelDir <本机依赖包目录> -TestPython <已有测试解释器路径>`。它会改写该解释器中的可编辑安装，请只指定 `tests/` 下专门用于测试的 Python。脚本使用临时工作区验证四种探针配置，不会向 Gemini 派发真机任务。

| 延伸阅读 | 内容 |
| --- | --- |
| [桌面接入架构与任务流程](docs/ARCHITECTURE.md) | 进程权限、幂等、会话绑定、文件交付与异常恢复 |
| [接入与回退](docs/M6-OPERATIONS.md) · [Agent 操作规则](docs/ANTIGRAVITY.md) | 新建独立试验、批准、暂停、对账和回滚 |
| [多文件操作手册](docs/REPO-OPERATIONS.md) · [技术方案与实测](docs/LARGE-REPOSITORIES.md) | 选取、分包、补充上下文和断连恢复 |
