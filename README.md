# GeminiDock Silent

Windows 独立试验项目。当前版本 0.6.0 正在进行[实施计划](../Gemini-App-Antigravity-Windows-技术方案与实施计划.md)的 M6 受控试验。请先看 [M6 现场与剩余验收项](docs/M6-WINDOWS.md)、[部署和回退手册](docs/M6-OPERATIONS.md)及[逐轮脱敏记录](docs/m6-evidence.json)。

**自动派发关闭，尚未达到试用门槛。** Antigravity 桌面端与官方 CLI 在同一隔离工作区通过 MCP 驱动 Gemini App。两会话交叉完成 4 轮，其中 1 轮取消后跨进程恢复，无重复发送。3 轮具备完整静默证据。桌面不可用时已停止试验并撤销注册。M6 的真实文件任务、强制断连和扩大样本尚待完成。

M6 使用独立于宿主的 Windows 观察器，按次审批并在 UI 写入前复核。将控制目录放在所有 Gemini 挂载之外，将两个合成项目放入单独交换区。授权父目录的现有访问权限仍有效。该部署仅适用于可见、非最小化的后台窗口。

M5 的 7 轮真机完成、1 轮人工接管及 3 次断连重放单独统计，见 [M5 真实宿主验证](docs/M5-WINDOWS.md)、[Agent 使用与回滚](docs/ANTIGRAVITY.md) 和 [M5 脱敏证据](docs/m5-evidence.json)。

历史记录见 [M4 多会话试验与恢复指南](docs/M4-WINDOWS.md)、[M4 脱敏记录](docs/m4-evidence.json)、[M3 静默派发试验](docs/M3-WINDOWS.md)、[M0–M2 本机验证记录](docs/VERIFICATION.md) 和 [宿主协议探针记录](docs/antigravity-probe.json)。

**真机入口会产生真实对话和模型用量。** `gd-silent-sessions` 用独立的 M4 状态库、stdio MCP 和 Windows UIA，支持受管会话间切换、追问、按轮发布文件和中断恢复。M3 单轮合成任务由 [m3_pilot.py](tests/functional/m3_pilot.py) 提供。源码检出和可编辑安装可继续用 `gd-silent-pilot`，普通 wheel 不附带这些测试脚本。两者均需 Gemini 1.29.3 的可见、非最小化后台窗口和预先授权的测试根。测试环境与使用限制见 [M4 操作说明](docs/M4-WINDOWS.md)。这两个入口均不会自动注册到桌面客户端。

**下文使用模拟路径。** `gd-silent-mcp` 的普通配置和 `gd-silent` 管理命令只连接模拟库。模拟器生成固定回复和占位文件。真实宿主试验通过 `gd-silent-setup` 单独注册，默认只接收本机明确批准的写请求。

## 在独立目录试跑

以下 PowerShell 命令在本项目根目录执行，要求 Python 3.11 或更高版本。已有满足 [依赖清单](pyproject.toml) 的解释器可以直接使用，令 `$py` 指向它，并设置 `$env:PYTHONPATH=(Resolve-Path src).Path`。新环境可以这样安装。

```powershell
& 'D:/Win11/Software/Lang/miniconda/envs/audio/python' -m venv .venv
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m pip install -e '.[test]'
```

### 1. 登记模拟工作区

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:PYTHONUTF8 = "1"
$demo = Join-Path $PWD (".lab\demo-" + [guid]::NewGuid().ToString("N"))
$project = (New-Item -ItemType Directory -Path (Join-Path $demo "项目 A")).FullName
$state = Join-Path $demo "state"
$opts = @("-B", "-m", "geminidock_silent.admin", "--home", $state)
& $py @opts init --profile pilot --project $project
Set-Content -LiteralPath (Join-Path $project "输入.txt") -Value "synthetic" -Encoding utf8
```

`init` 仅用于新库。后续用 `register --profile pilot --project <另一个绝对路径>` 追加项目。一个状态库可有多个 profile，工具调用方只能查询其启动配置允许的项目。目录不可嵌套或重复授权，私有状态目录应与项目目录分开。所有演示都显式传 `--home`，省略时使用当前用户的 `%LOCALAPPDATA%\GeminiDockSilent`。

### 2. 提交、等待、追问

```powershell
$first = @{
    request_id = "demo-2026-01"
    dir = $project
    brief_text = "验证文件与回执两个通道"
    inputs = @("输入.txt")
    outputs = @(@{path="output.json"; kind="json"; required_keys=@("id")})
    background = $false
}
$a = $first | ConvertTo-Json -Depth 6 | & $py @opts call --profile pilot dispatch - | ConvertFrom-Json
$a
& $py @opts inspect $a.task_id
@{request_id=$first.request_id} | ConvertTo-Json | & $py @opts call --profile pilot status -

if ($a.can_followup) {
    $next = @{
        request_id = "demo-2026-02"
        dir = $project
        conv_id = $a.conv_id
        parent_task_id = $a.task_id
        text = "同会话追加一轮"
        background = $false
    }
    $next | ConvertTo-Json | & $py @opts call --profile pilot followup -
}
& $py @opts doctor
```

默认 `background=true`，受理提交后返回任务编号。例子用 `false` 最多等 30 秒。若仍为 `running`，按 `poll_after_ms` 查 `status`，用查询到的最新结果决定能否追问。重放同一个 `$first` 会返回原任务。调用方必须在首次请求前持久保存 `request_id`，整个业务意图内复用该键。状态读取不唤醒执行器。

### 3. MCP 入口

```powershell
# 任选一种作为 stdio 宿主的启动命令，每个参数单独传入
& $py -I -B -X utf8 tools\run_mcp.py --probe
& $py -I -B -X utf8 tools\run_mcp.py --profile pilot --home $state
```

启动器不依赖工作目录，接入宿主时把解释器、脚本和状态目录换成绝对路径。`--probe` 只返回固定状态，拒绝写调用。`--profile` 模式只连接已登记的模拟库。启动时可唤醒未完成任务，随后只在新受理时通知独立进程。标准输出只写 MCP 协议。

| 工具 | 契约 |
|---|---|
| `dispatch` | 必填 `request_id, dir, brief_text`。新任务占用新会话，送达后再绑定模拟原生地址 |
| `followup` | 必填 `request_id, dir, conv_id, parent_task_id, text`。只接受该会话当前最后成功的父轮 |
| `status` | 单查用 `task_id` 或 `request_id`。无参数列活跃及阻塞任务。`all=true` 可分页查历史，`limit` 默认 20，最大 100，`offset` 默认 0。列表不含正文 |

写请求支持 `inputs`、`outputs`、`background`、`wait_seconds`（1–120 秒）、`timeout_min`（1–120 分钟，默认 15）及兼容别名 `timeout`。排队到首次提交上限 120 秒。业务键为 8–128 个字母、数字、点、短横线或下划线。完整模拟提示最长 8,000 字符。输出格式支持 `json`、`text`、`markdown`。输入和输出均采用相对路径，每类最多 20 项、单文件 10 MiB、每类合计 50 MiB。模拟器只读取项目中显式声明的输入，输入副本、输出和交付报告都在 `<home>\spool\<task_id>`。请使用合成数据。

## 可靠性边界

- [受理](src/geminidock_silent/queue.py) 以请求键和请求摘要裁决重放。换行统一为 LF，保留缩进和空白。等待参数不参与摘要。业务时限参与请求摘要，不参与跨键意图摘要。新键遇到相同未决意图或 24 小时内的相同意图返回 `POSSIBLE_DUPLICATE`。不同措辞的语义相似请求无法可靠识别。
- [持久化](src/geminidock_silent/db.py) 用建库迁移 v1、短事务、唯一约束和状态检查保护提交。绑定、占用、请求和队列同事务提交。[执行器](src/geminidock_silent/worker.py) 用每个模拟状态目录独立的 Windows 命名互斥体串行执行，先恢复未决任务再按队列序号推进。代次、执行实例、版本和会话占用共同防止陈旧写入。心跳超时不授予接管权限。
- [提交](src/geminidock_silent/delivery.py) 先写入永久 `send_intents` 和 `FENCED / UNKNOWN`。只有成功提交该事务的当前调用栈，在再次通过检查后可调用一次模拟发送。后续 [恢复](src/geminidock_silent/recovery.py) 只检查证据与本地交付。已记账但调用前崩溃可能导致零次发送。这是本版本主动接受的可用性代价。
- [回执](src/geminidock_silent/receipts.py) 要求账号、挂载、地址、轮次及唯一完整的用户消息一致。草稿清空且开始生成或出现随后助手消息才能确认送达。助手成功末行、两次稳定观察、空闲及 [文件核验](src/geminidock_silent/workspace.py) 齐备后才可成功。文件提前到达可处于 `VERIFIED + UNKNOWN`。本地快照和报告可幂等补登记，冲突保留。
- 状态库、模拟页面和文件包含明文。不能删除状态库来解除阻塞。不要在多份独立库中重放同一任务。现阶段没有跨库去重、凭据管理或生产文件系统隔离保证。

## 异常处置

以下为本机命令，均接在 `& $py @opts` 后。MCP 不提供任何管理操作。

| 情形 | 建议操作 |
|---|---|
| 调用超时或响应丢失 | 用同键 `status` 找回并查看 `inspect <task_id>`。未决时不更换键。已受理但唤醒失败时可执行 `drain` |
| 主动阻止新写入 | `pause` 锁存暂停。`doctor` 查询数据库版本、完整性与执行器状态。`unpause` 要求模拟页面安全空闲且无未决现场，之后执行 `drain` |
| 已记账或可能手动提交 | `reconcile <task_id>` 只读复核页面与文件。`resume <task_id>` 对已记账任务同样只对账。人工复核观察窗口约 2 秒，迟到证据可再次检查 |
| 未提交的已核验草稿 | 只有 `DRAFT_INTERRUPTED`、无发送记录、无手发证据、未过期、页面和全文一致时允许 `resume <task_id> --confirm-unsent`。不会重填草稿 |
| 无法判清归属 | `abandon <task_id> --reason "已人工核对"` 终止本机等待并隔离会话，保留证据。安全确认后单独解除暂停 |
| 明确重新受理 | 仅对已完成且空闲的首轮，或在准备页面前已确认未发的失败任务，使用 `permit-repeat <旧任务ID> <新请求键>`。120 秒内可按相同意图提交一次，原请求键仍指向原任务。未决任务永不放行 |
| 库忙、损坏、版本不符或磁盘满 | 停止新写入，保留原库和私有快照，修复存储后重启前端，优先对账。不得自动建空库继续运行 |

## 回归验证

`tools/` 只保留 [Antigravity 工作区启动器](tools/run_host.py) 和 [模拟及探针启动器](tools/run_mcp.py)。[功能测试目录](tests/functional/)存放独立运行的协议探针、真机剧本、故障注入与离线审计。日常 pytest 不自动启动真机剧本。M6 续测请按[操作手册](docs/M6-OPERATIONS.md)核对现场。

```powershell
$py = 'D:/Win11/Software/Lang/miniconda/envs/audio/python'
$env:PYTHONDONTWRITEBYTECODE = '1'
New-Item -ItemType Directory -Force -Path tests\.runs | Out-Null
$base = Join-Path $PWD ("tests\.runs\pt-" + [guid]::NewGuid().ToString("N"))
& $py -m pytest -q -rs -p no:cacheprovider --basetemp $base

# 可选，需本地 Antigravity SDK
& $py -I -B -X utf8 tests\functional\antigravity_probe.py
```

本机测试解释器遵循 [AGENTS.md](AGENTS.md)。stdio 子进程要求 [项目指定的 MCP 版本](pyproject.toml)。若测试解释器使用其他版本，可将 `$env:GDS_TEST_MCP_PYTHON` 设为已安装项目依赖的隔离环境解释器绝对路径。该变量只用于 pytest 的模拟 MCP 客户端和回环探针。探针优先使用 `.lab\host` 的 SDK，工作文件写入 `tests\.runs`。受限沙箱可能无法创建硬链接或目录联接，须检查 `-rs` 输出。历史验证口径见[验证记录](docs/VERIFICATION.md)。
