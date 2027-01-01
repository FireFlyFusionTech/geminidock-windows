# 离线核验与 M0–M2 验证记录

0.7.0 的大仓库选取、分包、审批绑定、证据核对、跨进程恢复、离线交付及压力测试见[分阶段实施与验证](LARGE-REPOSITORIES.md#七实施与验证记录)。M6 的 A02、B02 单文件试验与 [G7 多文件真机对照](LARGE-REPOSITORIES.md#g7-多文件真机对照)使用不同的控制库和样本。

## 复核既有试验

[当前回归命令与解释器要求](../README.md#回归验证)适用于源码检出。测试脚本位于 `tests/functional`，临时文件使用 `tests/.runs`。运行回归前确认本地保留了被 Git 忽略的 `tests` 目录。正式宿主无需从该目录加载测试模块。

在项目根目录的 PowerShell 7 中运行下列命令。各审计器读取相应的历史库、日志及产物，在标准输出生成脱敏 JSON。无需启动 Gemini、Antigravity 或重新注册 MCP。保留原始记录和下列证据快照，续测后按新增批次比对。

```powershell
$py = 'D:/Win11/Software/Lang/miniconda/envs/audio/python'
$env:PYTHONPATH = $PWD.Path
$env:PYTHONUTF8 = '1'
$m6 = Join-Path $env:LOCALAPPDATA 'GeminiDockSilent\experiments\gd-m6-20261231-1938'
& $py -B -P -X utf8 tests\functional\audit_pilot.py (Resolve-Path -LiteralPath '..\gd-m3-20261231-pilot').Path
& $py -B -P -X utf8 tests\functional\audit_m4.py (Resolve-Path -LiteralPath '..\gd-m4-20261231-pilot').Path
& $py -B -P -X utf8 tests\functional\audit_m5.py (Resolve-Path -LiteralPath '..\gd-m5-20261231-pilot').Path
& $py -B -P -X utf8 tests\functional\audit_m6.py $m6
# 原试验已完成 A02、B02 且已回滚。复算两个单文件任务与中断时间线。
& $py -B -P -X utf8 tests\functional\audit_m6_files.py $m6 --log "$env:LOCALAPPDATA\Gemini\connector.log"
```

| 记录 | 核对重点 |
|---|---|
| [M3](M3-WINDOWS.md) · [逐案证据](m3-evidence.json) | 12 个请求、11 次发送，真人在编辑前接管的任务未发送 |
| [M4](M4-WINDOWS.md) · [逐案证据](m4-evidence.json) | 8 轮完成，人工插入后 A5 被阻止，4 份文件正确 |
| [M5](M5-WINDOWS.md) · [逐案证据](m5-evidence.json) | 8 个任务、7 次发送、3 次重放，B4 保留草稿 |
| [M6](M6-WINDOWS.md) · [六轮快照](m6-evidence.json) | 截至 B02 完成 6 轮，5 轮静默证据完整，2 份 JSON 通过业务核验。续测按[操作手册](M6-OPERATIONS.md)执行 |

最后一条命令在常规 M6 审计基础上，复核原输入与工作副本、严格整数求和、文件内随机值、原始输出、私有快照、发布物和两层恢复计时。需要保留试验目录及原文件时间，启用 Python 断言。连接器日志可能轮转，复核时只按当时可见记录返回时间关联的计数。日志缺失不能推翻文件核验，也不能由文件倒推工具调用次数。每项指标的含义见[真机记录](LARGE-REPOSITORIES.md#a02b02-真机现场记录)。

### G7 多文件对照复核

**只查看脱敏数据**　在检出根运行以下 PowerShell 7 命令即可列出三类布局的首轮和追问统计，以及六次实际发生的中断。`r4b` 为独立补样，保留在中断表中。时间单位为秒。此方式只读取 JSON，无需现场目录、第三方依赖或 Gemini，不能代替原始文件核验。

```powershell
$summary = Get-Content -LiteralPath 'docs/g7-evidence.json' -Raw -Encoding utf8 | ConvertFrom-Json -Depth 64
$groups = foreach ($n in 8,2,4) {
    foreach ($phase in 'first','followup') {
        $s = $summary.groups."$n/$phase"
        [pscustomobject]@{
            Inputs=$n
            Phase=$phase
            Read="$($s.read)/$($s.accepted)"
            Published="$($s.written)/$($s.accepted)"
            NoIntervention=$s.verified_without_manual_recovery
            Silent=$s.silent
            P50=$s.elapsed.median.ToString('F3')
            P95=$s.elapsed.p95.ToString('F3')
        }
    }
}
$groups | Format-Table -AutoSize
$all = $summary.tasks + $summary.supplement.tasks
$all | Where-Object disconnected |
    ForEach-Object {
        [pscustomobject]@{
            Series=$_.series
            Turn=$_.turn
            Recovered=$_.recovered
            Status=$_.drop_to_status_s.ToString('F3')
            Complete=$_.drop_to_finish_s.ToString('F3')
            Readback=$_.drop_to_readback_s.ToString('F3')
        }
    } | Format-Table -AutoSize
```

**从原始记录重新验收**

本机有原始私有库、合成 Git 工作树、交换根和输出副本时，在项目根运行下列只读命令。保留当时的目录位置及文件身份，无需重连本地文件夹。其他机器可直接查看[本批脱敏快照](g7-evidence.json)，或按[离线测试步骤](LARGE-REPOSITORIES.md#九复现和上线前检查)执行合成反例。测试压缩包依赖同版本完整源码检出（含 `tools/`），不包含现场数据库、授权文件或原始日志。

```powershell
$py = 'D:/Win11/Software/Lang/miniconda/envs/audio/python.exe'
$env:PYTHONPATH = $PWD.Path
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$g7 = Join-Path $env:LOCALAPPDATA 'GeminiDockSilent\experiments\gd-m6-g7-20270101-0851'
$samples = Join-Path $env:LOCALAPPDATA 'GeminiDockSilent\tests\g7-20270101-0851'
$log = Join-Path $env:LOCALAPPDATA 'Gemini\connector.log'
$json = & $py -B -P -X utf8 tests\functional\audit_g7.py $g7 $samples --log $log --final
if ($LASTEXITCODE -ne 0) { throw '保留现场，检查原始证据和目录身份' }
$report = $json | ConvertFrom-Json -Depth 64
$report.total
$report.supplement.total
($report.tasks + $report.supplement.tasks) | Select-Object series,turn,passed,pauses,flags,seconds,drop_to_status_s
```

[现场审计器](../tests/functional/audit_g7.py)默认报告包含未完结和失败的任务，建议在队列状态稳定时调用。`--final` 还会检查原定顺序、会话数、每轮验收记录、实际中断恢复和工作区回滚，并保留观察告警。本批中原组 27 轮、9 条独立会话、18 次原页追问，原定 6 次中断实际触发 5 次。另有一条独立补样会话，3 轮中触发 1 次中断。没有触发的原始记录不得替换成补样。

- `tasks`、`groups`、`total`、`routes` 只含原组。`supplement.tasks` 和 `supplement.total` 仅为补样。`all_accepted`、`host`、`watches` 覆盖两个部分。`mode=disconnect` 是预定场景，实际中断须核对 `disconnected`、原调用的 `CancelledError`、不同进程的原键查询及最终读回。
- `groups` 的键以输入文件数开头，`8` 代表逐文件，`2` 和 `4` 代表分包。`elapsed` 包含暂停，`elapsed_without_manual_recovery` 只保留无人工介入的完整任务，`elapsed_normal_only` 进一步排除注入中断的任务。日志轮转后，工具计数和时段可能与归档时不同。

## M0–M2 的验证范围

2026-12-31，Windows build 26300、Python 3.11.11、SQLite 3.45.3、MCP Python SDK 2.3.0。参见[实施计划](../../Gemini-App-Antigravity-Windows-技术方案与实施计划.md#verify)。M0 使用官方 SDK 和本机回环模型，M1、M2 使用真实进程、SQLite 和模拟桌面。真实宿主调用与 Gemini 操作另按上表统计。

- 只读参考的本机版本为 `geminidock@e0f7c71e9387062ebeb22c651f088eb21c1ef572` 和 `geminidock-win@34dac70c82b2fa015f9cd27688cfd0aa6671b13b`。运行时、测试和安装过程都不导入旧项目代码。
- [事件节选](../tests/fixtures/windows_events.json) 保留源文件相对位置、SHA-256、观察时间和必要标志。已比对两份原文件摘要，核对 `chain01` 各观察点和 `file04` 的前台事件序列。运行回归无需源文件，样本不含原始对话、真实页面地址或账号。
- [宿主协议记录](antigravity-probe.json) 来自 [探针脚本](../tests/functional/antigravity_probe.py) 的四轮实测标准输出，保留工具名、请求方法、声明版本、能力字段名称及结果布尔值。`capabilities=[]` 描述探针在请求参数中提取的字段，不能推断宿主缺乏其他能力。

## M0 协议与权限

使用 `google-antigravity==0.1.24` 的 `LocalOpenAIAgentConfig` 和 SDK 自带 `localharness.exe`。参照 [Antigravity 本地模型接入说明](https://antigravity.google/docs/sdk/local-models/)，将模型请求定向至临时的 `127.0.0.1` HTTP 服务。只有可选测试探针开启这一临时监听。MCP 服务本身仅使用 stdio。

| 轮次 | 本服务提供给宿主的工具 | 观察到的结果 |
|---|---|---|
| 0 | dispatch、followup、status | `server/discover → tools/list → tools/call(status)`，返回固定 `M0_STATUS_OK` |
| 1 | 同上 | 结束上一运行时后以相同工作区重建连接，重新发现并成功查询 |
| 2 | status | 重新加载只读白名单，写工具从模型可见列表消失，查询成功 |
| 3 | status | 处理故意延迟 10 秒，宿主超时配置 5 秒，收到 `notifications/cancelled`，未收到成功标识 |

四轮发现请求均声明 `2026-07-28`。宿主另外提供 `list_resources / read_resource`，不属于本服务注册的三项工具。[直接 stdio 测试](../tests/test_mcp.py) 另验 `2025-11-25` 的传统初始化路径、探针拒绝写入、未初始化状态库的错误、同一连接的并行查询、跨进程同键提交和丢响应恢复。后者使用测试客户端，未把它算作桌面 Agent 的真实派发。

## M1 任务调度与防重

| 验证 | 断言及结果 |
|---|---|
| 同键竞争 | 20 条线程使用独立数据库连接同时受理，只有一个 `created=true`，其余拿到同一任务。两进程 MCP 集成测试另行验证并发入口 |
| 同键异参及换键 | 调整同步等待预算或换行形式可重放。变更缩进、正文、业务时限均冲突。换键提交相同意图会被拦截。显式放行记录旧任务关联 |
| 项目与父轮 | 同秒跨项目的任务编号各异。不同 profile 无法查询对方正文。单个会话上两个不同的追问争用同一父轮只有一个成功，完成后旧父轮失效，旧请求仍可重放 |
| 执行器 | 两子进程竞争同一状态目录，实际模拟动作保持 FIFO。持锁进程仍在时不会按心跳时间强抢。进程退出后新执行器提升代次，拒绝陈旧任务版本 |
| 请求丢失与过期 | 在受理后中断响应，可按原请求键恢复。前端等待取消不撤销任务。超过 120 秒且未开始准备的任务零导航、零发送，人工放行时使用新键 |
| SQLite 故障 | `BEGIN IMMEDIATE` 制造真实写锁竞争，`PRAGMA max_page_count` 触发 SQLite 空间不足。受理失败时无半条会话或任务。发送前锁库保留草稿，调用后锁库只对账。提交回执丢失通过测试包装器在真实提交后抛错模拟 |
| 真实本机 CLI | 在隔离目录创建项目和状态库，读取中文文件名，模拟输出 JSON，收到 `COMPLETED / CONFIRMED / VERIFIED`。同会话追加一轮成功并保留 `conv_id`。核对 `inspect` 事件和 `doctor` 释放锁后的状态 |

## M2 崩溃矩阵

[子进程脚本](../tests/child.py) 在指定位置直接退出，父进程重新打开原库，重复执行恢复，再对照 [模拟器](../src/simulator.py) 在 SQLite 外逐次追加并刷盘的 `actions.jsonl`。模拟器自身不按任务编号去重。下面的计数按单个测试场景列出。

| 中断点 | 位置数 | 退出前调用 | 恢复新增 | 预期结果 |
|---|---:|---:|---:|---|
| 受理提交后、导航已完成 | 2 | 0 | 1 | 可证明未发送且页面可信，完成剩余步骤，已发生的导航不重做 |
| 已进入准备、导航前 | 1 | 0 | 0 | 页面不明，`PREPARE_INTERRUPTED` |
| 标记编辑中、写草稿前 | 1 | 0 | 0 | 不能从空输入框推断未手发，`DELIVERY_UNKNOWN` |
| 写入后、记账前、已插入意图但事务尚未提交 | 3 | 0 | 0 | SQLite 回滚未提交内容，保留草稿并等待本机确认 |
| 发送意图已提交但尚未调用 | 1 | 0 | 0 | 永久保留意图，`UNKNOWN`。即使人工要求 resume 也只能对账 |
| 调用已计数但外部效果未出现 | 1 | 1 | 0 | `UNKNOWN`，不再调用 |
| 已产生效果但未返回、刚返回、已登记返回、首次观察前、确认后 | 5 | 1 | 0 | 找到唯一消息和产物证据，可继续收尾 |
| 文件核验后、已进入 FINALIZING、发布后、完成状态提交前 | 4 | 1 | 0 | 比对快照、报告与清单，只有一个最终完成标识 |

模拟的进程退出覆盖应用崩溃，不等同于物理断电、存储设备失效或外部服务内部的自动重试。每个任务至多一次调用依赖健康且唯一的状态库、持续使用原请求键、单个被授权的桌面执行器。人工发送及其他程序的调用不在该保证内。

### 回执、接管与发布

- `chain01` 记录的发送起点为 10.718 秒。31.656 秒处已有正确文件，草稿非空且发送按钮仍显示可用。32.937 秒处才看到空草稿及生成状态。44.625 秒处核验完成。回放使用记录中的时序和状态，合成新的角色消息、标记和文件，断言文件先达到 `VERIFIED` 时仍是 `UNKNOWN` 且不可追问。模拟本轮只调用一次。
- `file04` 记录 1.859 秒时发生前台切换，用户已确认是主动切入。测试分别把此事件注入导航后、编辑后、记账后和调用后。均锁存接管，回到后台也不自动解除。另测短暂切入后只剩代次变化，以及观察器失效。
- 测试覆盖重复用户块、缺失角色、正文示例、旧标记、错目录、地址冲突、权限确认、文件提前或延迟、无效 JSON 和发布冲突。临时文件占用通过注入 `PermissionError` 模拟。发布前后均校验内容摘要，冲突文件不会被自动覆盖。完成后再次查询发现产物被改写时返回 `ARTIFACT_CHANGED`。
- 硬链接和 Windows 目录联接使用仅包含合成数据的真实测试样本。未对真实 Gemini 的文件访问权限作出推断。


测试入口包括[调度和存储](../tests/test_queue.py)、[真实进程](../tests/test_processes.py)、[恢复和回执](../tests/test_recovery.py)、[边界与故障](../tests/test_boundaries.py)及 [MCP stdio](../tests/test_mcp.py)。模拟时钟只用于控制测试时序，耗时不代表 Gemini 的实际延迟。
