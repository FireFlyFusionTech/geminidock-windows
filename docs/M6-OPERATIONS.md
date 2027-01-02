# Windows 受限桌面操作与试验重建

日常接入用[一键安装](../README.md#一键安装)。已有工作区遇到故障，按[应急处置和回滚](#应急处置和回滚)核验原任务。下面的手工初始化只用于独立验证。此前 M6 试验已经结束，复测从新库的 A01 开始。不要在旧路径建同名空目录尝试恢复原任务。

仅适用于 Windows 单用户交互桌面、唯一可见且非最小化的 Gemini 主窗口。真实派发会生成对话并消耗模型额度。真实写入需要本机批准。工作区只提供 [dispatch、followup、status](ANTIGRAVITY.md#三个工具)。M6 拒绝 `--allow-registered-projects`。

## 共用环境

同一个工作区只运行一套桌面写入服务。多文件作业与固定的 31 轮合成试验分开建库，分别批准和回滚。

在项目根目录使用 PowerShell 7。先按[安装说明](../README.md#选择已有-python)选择已有的 Python 3.11+，下文沿用安装时记录的解释器。正式启动器在 `tools`，复现固定样本还需 `tests/functional` 和[测试依赖](../pyproject.toml)。

```powershell
$py = .\scripts\python.ps1
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = $PWD.Path
$sessions = @('-B','-P','-X','utf8','-m','src.sessions')
$setup = @('-B','-P','-X','utf8','-m','src.setup')
```

关于目录用途和进程边界，见[桌面接入架构](ARCHITECTURE.md#目录与数据边界)。以下合成试验另用 `%LOCALAPPDATA%\GeminiDockSilent\backups` 保存用户级 MCP 配置的原始副本、存在性和摘要。备份可能含明文凭据，必须留在所有挂载范围之外。

## 初次部署

仅用于新工作区。确认 Gemini 已获授权，侧栏有可与当前账号挂载登记核对的历史链接。手动打开空白新对话，不选目录、不输入，再切回其他应用。下列操作在新目录创建控制库、交换区、配置备份和固定样本。普通仓库作业跳过 `m6_cases.py` 的 `generate` 命令。逐条检查，任一步失败即停。

```powershell
$mount = (Resolve-Path -LiteralPath (Read-Host '输入已授权的独立挂载根绝对路径')).Path
$key = 'gd-m6-' + [guid]::NewGuid().ToString('N')
$trial = Join-Path $env:LOCALAPPDATA "GeminiDockSilent\experiments\$key"
$exchange = Join-Path $mount "$key-exchange"
New-Item -ItemType Directory -Path "$trial\host","$trial\admin","$trial\evidence" | Out-Null
$a = (New-Item -ItemType Directory -Path "$exchange\A\project").FullName
$b = (New-Item -ItemType Directory -Path "$exchange\B\project").FullName
& .\tests\functional\m6_config.ps1 -Action backup -Trial $trial
& $py @sessions init $trial --mount $mount --exchange $exchange --project $a --project $b
& $py -B -P tests\functional\m6_cases.py $trial generate
& $py @setup preview $trial
```

备份脚本（`tests/functional/m6_config.ps1`）记录四处用户级配置的存在性、摘要和已知符号链接，不改写全局配置。预览目标应为 `host/.agents/mcp_config.json`，且 `restricted=true`。需要 CLI 对照时按[官方 CLI 准备方法](ANTIGRAVITY.md#准备官方-cli)放入经过核验的文件。

## 注册工作区

确认全局配置、插件和其他客户端没有第二个 Gemini 写入者，再执行安装。出现预览差异、备份错误或注册冲突时停止。

```powershell
& $py @setup install $trial
if ($LASTEXITCODE -ne 0) { throw 'INSTALL_REVIEW' }
& $py @setup doctor $trial
```

在 Antigravity 桌面客户端仅选择 `$trial\host`，保留原项目和个人会话，检查[工作区信任](https://antigravity.google/docs/workspace-trust/)。先让 Agent 调用一次 `status({})`。核对 `mode=sessions`、任务与暂停状态，以及 `evidence\wire-*` 的 `tools/call` 和 `calls-*` 的请求、响应。单纯列出工具不足以证明调用成功。权限只允许本次操作。

## 独立监测和派发

在独立于宿主的第二个 PowerShell 终端设置相同的 `$py`、`$env:PYTHONPATH` 和 `$trial`，保留终端直到观察期结束。

```powershell
& $py -B -P -u -m src.witness $trial --seconds 820
```

记录 `start` 输出的观察编号 `token`。持续时间允许 1 至 860 秒，需覆盖整批及断连恢复。回到操作终端运行 `& $py @setup doctor $trial`，仅在 `installed=true`、`watch=active` 且完成页面交接后继续。

[观察器](../src/witness.py)通过共享内存发布编号、采样时刻、窗口及 PID。采样超过 250 ms 未更新、观察期或窗口变化、`STOP` 和接管事件均可阻止写入。每秒磁盘记录只用于复核。每个新观察期必须重新批准原参数。采样与界面调用间仍有时间差。

### 样本安排

生成器（`tests/functional/m6_cases.py`）在全新的 A、B 两个项目生成随机种子和代号。A01、B01 是两个独立首轮，F 表示追问原会话的代号。A02、B02 另要求读取 `seed.json` 并写出 `result.json`。每轮核对项目、业务参数、唯一发送、父轮和回执，出现暂停就先处理原任务。

| 顺序 | 方式 | 验证内容 |
| --- | --- | --- |
| A01 → B01 → A01F → B01F | 桌面 → `acp` → 桌面 → `cancel` | 首轮与跨会话追问，取消等待后按原键恢复 |
| A02 → B02 → A02F → B02F | `drop` → `acp` → `acp` → `acp` | 先验证中断后的文件交付，再做常规文件交付和记忆追问 |
| A03、B03 及各自追问 | `acp` | 官方 CLI 跨会话验证 |
| A04 至 B05 含追问、A06 至 B10 仅首轮，最后 B11 | `direct` | 按生成器顺序直连已注册的 stdio 服务，B11 为补样。直连不计入官方 Agent 组数 |

**桌面轮**由本机操作者批准，交给 Agent 按输出参数调用一次。A01 用 `dispatch`，A01F 用 `followup`。下列示例第一行批准后先等待宿主查到完成，再运行后两行核验和撤销。

```powershell
& $py -B -P tests\functional\m6_cases.py $trial approve A01
# 宿主按原键查询，确认本轮完成后再执行
& $py -B -P tests\functional\m6_cases.py $trial check A01
& $py @setup revoke $trial
```

**脚本轮**用 `& $py -B -P tests\functional\m6_trial.py $trial acp B01`。依表替换模式和步骤名，每次只执行尚未受理的一轮。批次脚本（`tests/functional/m6_trial.py`）负责逐轮批准和撤销。`cancel` 和 `drop` 分别在确认送达后取消等待或结束本轮新建的 CLI。检查恢复前后任务号一致且只发送一次。出现 `ALREADY_ACCEPTED` 时仅查原键。每批前检查桌面、队列和剩余观察时间。

## 应急处置和回滚

| 信号 | 处置 |
|---|---|
| `USER_TAKEOVER`、`INPUT_STATE_UNKNOWN`、`DESKTOP_UNAVAILABLE` | 停止写入。用户确认交回，Windows 交互桌面可读，且原生页面、父链、输入框、挂载都可验证时，重新开启独立观察期。不得自动唤醒、解锁或抢回窗口 |
| `WITNESS_OFFLINE`、`WITNESS_CHANGED`、`MONITOR_LOST` | 先确认有无任务及发送记录。旧批准失效，保留原证据，缺失监测段单列。若越过发送边界，只允许原任务只读对账 |
| `CONTROL_DIRECTORY_EXPOSED`、`LAYOUT_CHANGED`、`UNSAFE_LAYOUT` | 检查目录身份、挂载及重解析点。停止写入，保留状态与备份，拒绝通过重建空库继续同一任务 |
| `PAUSED`、`UNKNOWN` 或草稿存在 | 按原任务查 `status` 和本地日志。对已提交、送达未知或已确认的暂停任务使用 `reconcile`。有草稿时不得清空或自动重发。本机 `resume-unstarted` 和 `resume-prepared` 仅适用于[本机恢复命令](#本机恢复命令)列出的状态，并需要本次有效监督和原参数批准 |
| 需要紧急停用 | 在控制根创建 `$trial\STOP` 或执行 `& $py @sessions pause $trial`。暂停不会撤回已提交消息。删除 STOP 不会解除已锁存的暂停 |

### 本机恢复命令

由操作者在项目根执行，下面各命令均以 `& $py @sessions` 开头。`$trial` 指向正在处理的控制根，`$id` 是原任务号。先按原键单查 `status`，复核窗口、账号、挂载和观察器。继续写入前还须原请求有效批准。按状态选择对应操作，禁止逐项试跑。

| 命令参数 | 适用条件 |
| --- | --- |
| `reconcile $trial --task-id $id --refresh bounded` | 提交后只读核对原页面与文件，不导航、编辑或重发。若已进入最终发布，只复核并完成本机发布 |
| `resume-unstarted $trial --task-id $id --refresh bounded` | `NOT_SENT` 且未进入准备、无基线和发送意图。仅限预检阶段的 `USER_TAKEOVER`、`INPUT_STATE_UNKNOWN`、`HANDOFF_REQUIRED`、`APP_UNAVAILABLE`、`MONITOR_LOST`。新页交接时按需加 `--handoff` |
| `resume-prepared $trial --task-id $id --refresh bounded` | 仅限未编辑的追问，正确父轮已加载、原输入可验证，因 `UIA_UNAVAILABLE`、`ROUTE_NOT_STABLE` 或 `PREPARE_INTERRUPTED` 暂停 |
| `abandon $trial --task-id $id --reason "核查说明"` | 明确决定结束本机等待，保留发送记录。不会撤回消息或清空草稿 |
| `release $trial --handoff` | 已处置未决任务并重新交接空白页，解除队列暂停。可核验的受管页省略 `--handoff`。不会重新绑定分歧会话 |

`DRAFT_MISMATCH` 不属于上述两种继续派发的条件。保留原草稿和记录，停止自动操作。

### 结束与回滚

正常结束时，先确认任务已收尾、无活动执行器及未知送达，再撤销批准、结束观察期和回滚。在操作终端将 `$watchId` 设为 `start` 记录中的 `token`。若观察器已经退出，跳过 `--end` 命令。若当前用户修改了其他配置，安装器只删除仍然精确匹配的本项目条目，不覆盖无关变动。

```powershell
& $py @setup revoke $trial
& $py @setup doctor $trial
& $py -B -P -m src.witness $trial --end $watchId
$record = & $py @setup rollback $trial
if ($LASTEXITCODE -ne 0) { throw 'ROLLBACK_REVIEW' }
$record | Set-Content -Encoding utf8 -LiteralPath "$trial\evidence\rollback.json"
$record
& $py @setup doctor $trial
& .\tests\functional\m6_config.ps1 -Action verify -Trial $trial
```

`exact=true` 表示工作区恢复到注册前的字节或缺失状态。撤销后旧进程通过安装标识检查拒绝新调用。关闭或切走测试项目，保留用户原窗口与未决现场。配置回滚不会删除会话历史、测试项目记录或 Gemini 产物。若服务本身被改动或备份损坏，保留当前文件与回执，先人工比对，不要强行恢复整个文件。

## 核验新试验

仅对新建的 A/B 固定试验使用以下步骤。注册前工作区无 MCP 文件，回滚后也应无该文件。检查官方宿主的工具可见性会消耗模型额度。随后检查隔离和越界请求，最后生成本轮摘要。普通仓库作业使用[多文件审计](REPO-OPERATIONS.md#五复核整个试验)。

```powershell
& $py -B -P tests\functional\m5_check.py $trial --after
if ($LASTEXITCODE -ne 0) { throw 'HOST_STILL_SEES_SERVICE' }
$checks = & $py -B -P -X utf8 tests\functional\m6_isolation.py $trial
if ($LASTEXITCODE -ne 0) { throw 'ISOLATION_REVIEW' }
$checks | Set-Content -Encoding utf8 -LiteralPath "$trial\evidence\isolation.json"
$summary = & $py -B -P -X utf8 tests\functional\audit_m6.py $trial
if ($LASTEXITCODE -ne 0) { throw 'AUDIT_REVIEW' }
$summary | Set-Content -Encoding utf8 -LiteralPath "$trial\evidence\summary.json"
```

按 `stats.not_admitted`、`stats.incomplete_silence` 及任务级记录分别检查受理数、静默证据、发送、父轮、文件和读回。中止与缺失样本单独报告。桌面、官方 CLI 和直连分开统计。此前 M6 真机试验完成了计划 31 轮中的 6 轮，其中 5 轮具备完整静默证据。历史结果见[单文件实测](LARGE-REPOSITORIES.md#a02b02-单文件任务)。
