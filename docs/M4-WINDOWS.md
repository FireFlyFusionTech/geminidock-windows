# M4 多会话、文件交付与进程恢复

2026-12-31，Windows、Gemini App 1.29.3、Python 3.11.11、MCP SDK 2.3.0、comtypes 1.5.1。[独立 stdio 客户端](../tests/functional/stdio_client.py)按 `2025-11-25` 协议调用真实 Gemini。M4 重启了 MCP 前端和执行器，Gemini 一直运行。Antigravity 宿主结果另见 [M5](M5-WINDOWS.md) 和 [M6](M6-WINDOWS.md)。

**历史库 `gd-m4-20261231-pilot` 保留会话分歧现场。** A5 已暂停，不能重跑或当作 M6 续测入口。见[脱敏证据](m4-evidence.json)、[离线复核](VERIFICATION.md#复核既有试验)和[本机恢复命令](#mcp-与本机维护)。

## 真机结果

2 个新任务、6 次追问均回收正确，每轮仅调用一次发送。其中 5 次从另一会话切回，1 次接续当前页。5 轮由首个执行器直接完成，2 轮发送前暂停后经人工批准恢复，1 轮在确认送达后中断执行器并只读回收。另有 1 次人工插入后的负例，发送次数为 0。

A 和 B 分别对应 `A\project`、`B\project`，原生路由摘要为 `1992f58f7fb0`、`5b7c7e97b7a2`。总耗时从受理到完成，包含人工交接。确认时间从发送意图落库到首次有效回显。

| 顺序 | 测试及实际结果 | 总耗时 / 秒 | 确认 / 秒 | 调用发送次数 |
|---|---|---:|---:|---:|
| A1 | 空白页新建 A，读本轮 seed，写出正确 ref 和 sum，记住 A 代号 | 42.95 | 8.267 | 1 |
| B1 | 从 A 新建 B，使用同名项目目录和同名文件，ref、sum 与 B 输入相符 | 38.74 | 8.565 | 1 |
| A2 | 切回 A，未在追问内提供答案，返回 A 代号。只读预检阶段真人主动切入，原任务恢复 | 87.78 | 2.497 | 1 |
| B2 | 切回 B，读取 B1 已发布结果及新 ticket、delta，正确写出 ref、ticket、total。前端中断并重连 | 37.25 | 2.610 | 1 |
| A3 | 切回 A，父轮 A2，显式读取祖先 A1 的已发布结果及 A 的新输入。导航后读取失败，经复核从已加载页面完成 | 116.85 | 2.595 | 1 |
| B3 | 切回 B，确认送达后中断执行器和前端。新执行器取得正确 B 代号，恢复阶段 0 次提交 | 22.10 | 3.310 | 1 |
| B4 | 同一原生页直接追问，未调用侧栏链接，仍为 B 代号 | 19.65 | 2.630 | 1 |
| A4 | 再从 B 返回 A，核对前三轮，仍为 A 代号 | 20.48 | 2.630 | 1 |
| A5 | 真人在 A 中发出额外消息并收到回复。旧父轮追问进入 `PAUSED / NOT_SENT / SESSION_DIVERGED` | — | — | 0 |

### 关键证据

- **会话与文件**　输入使用独立随机值，记忆追问不含答案且不授权文件。客户端逐项核对 4 份 JSON、宿主副本、清单和报告。A5 前只读预检确认 A 已有额外的第 5 对消息。A 的 `last_ready` 保持 A4，绑定转为 `suspended`。A5 无基线、发送意图或界面写操作。库级暂停也阻止 B 的新写入。
- **恢复**　B2 仅终止前端。B3 使用[故障注入入口](../tests/functional/m4_cut.py)在 `after_ack` 退出，执行代次从 9 变为 10，新进程从 `WAIT_RESULT` 对账，无新增导航、填写或发送。A2 的用户切入发生在 `PREPARING` 前。A3 在 `open_route` 返回后遇到 `UIA_UNAVAILABLE`，只读核对已加载的父轮后首次编辑。后加的控件失效重试仅做过离线验证。
- **静默**　剔除已确认真人切入的 A2 片段后，11 段共 51,450 个样本，1,292 次几何检查均为完全遮挡，最长间隔 47 ms。未观测到 Gemini 或执行器取得前台、占用前台焦点或捕获鼠标，剪贴板序号无变化。期间其他前台窗口变化 8 次，前台句柄瞬时为空 2 次。采样不能排除所有瞬态。

[历史解析](../tests/test_history.py)、[导航策略](../tests/test_m4_navigation.py)与[会话和交付](../tests/test_m4.py)另用离线替身覆盖账号冲突、重名地址、伪造回执、跨会话产物及发布中断。未通过改变真实账号或原始交付文件来验证这些负例。

## 实现与边界

### 受理、定位、提交

- [服务与运行入口](../src/geminidock_silent/sessions.py)支持命令行和工作区宿主。M4 的 SQLite application_id 为 `0x47445334`。模拟、M3、M4 使用独立数据库类型，交叉打开将报 `BACKEND_MISMATCH`。M3 与 M4 使用同一个 Windows 实机互斥体。多个会话按队列串行占用同一个窗口。
- [请求与会话预留](../src/geminidock_silent/queue.py)先裁决同键重放，然后在短事务中校验项目、账号、绑定、当前占用和父轮。使用版本条件更新占用。后台执行器与 stdio 管道解耦。前端重新启动时可唤醒未暂停的未决任务。`status` 本身不操作桌面。
- [页面适配器](../src/geminidock_silent/win/managed.py)用侧栏原生链接与本机 `connected_folders.json` 交叉识别账号，先核查可离开的来源页。追问仅使用唯一可用的原生路由链接，忽略显示标题，不猜测近似地址。目标未加载、地址冲突、目录不符和身份不确定均不发送。新会话从空白页开始，提交后要求独立的新地址、目标账号下的挂载记录与完整用户消息。
- [历史投影](../src/geminidock_silent/history.py)依据数据库父链逐轮核对用户、复制提示、助手区、完整提示文本、回复和末行随机标记。历史截断或人工插入时拒绝推进。只把本轮的消息交给[回执判定](../src/geminidock_silent/receipts.py)。M4 仅支持经验证的单行短提示和两行纯文本回复，组合后的提示上限 1,600 字符，UI 结构或语言变化可能触发保守拒绝。
- [唯一发送点](../src/geminidock_silent/delivery.py)在填入前、填入后、记账前后再次检查受管页面、输入、监测及租约。发送前先持久化 `FENCED / UNKNOWN` 和永久 `send_intents`。重启后没有提交资格，仅可观察和对账。这个约束保障同一健康状态库内每个任务至多发起一次发送调用，不能保证服务端恰好处理一次。
- 保留 M3 的 MTA、`AutoSetFocus=False`、可见性及接管保护。完全遮挡时本次显式选择 `--refresh bounded`，使用有时间上限、无激活的 DWM 缩略图帮助刷新。观察控件失效时可在原等待期限内重新读取，任何 UI 写动作都不因超时自动重做。

### 文件与结果

[文件适配器](../src/geminidock_silent/managed.py)按路径和目录身份识别项目。每个任务有独占的 `gemini-work/<task_id>/in` 输入副本和 `out` 输出目录。追问可用 `.gemini-task/<祖先任务 ID>/files/<文件名>` 声明同一会话的历史产物。先核对归属、已发布字节和哈希，再复制到新一轮的输入目录。拒绝直接引用可变的 `gemini-work`。文件上限和链接防护沿用[公共工作区实现](../src/geminidock_silent/workspace.py)。

输出要经过两次相隔至少 1 秒的稳定读取，满足类型和声明字段，且本轮回复稳定、送达确认后才发布。`.gemini-task/<task_id>/` 下依次写入 `files`、`manifest.json` 和宿主生成的 `result.md`。清单含交付版本、项目、会话、父轮、提示摘要、输入和结果摘要。只有宿主在报告末行加 `DONE`。发布中断可以只从本机核验并补齐，后续单查发现内容变更返回 `ARTIFACT_CHANGED`。通用服务校验结构与来源，本次业务值由独立脚本另行核验。真机文件样本仅覆盖 JSON。

## 新建 M4 对照试验

从项目根目录运行，`$py` 指向已安装 `.[windows]` 的 Python 3.11。M4 的状态与项目同在挂载下，原有授权可能覆盖同级目录，只选已授权的专用合成根。确认侧栏有可核对挂载账号的历史链接。手动交接空白新对话，不选目录、不留草稿，窗口可见且非最小化，再切回其他应用。

**下列命令会真实发送。** 逐步检查后继续。遇到暂停先查最后的任务和日志。A2 接管和 A3 读取异常是原试验中的事件，无需刻意触发。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:PYTHONUTF8 = '1'
$mount = (Resolve-Path 'D:\已授权合成根').Path
$trial = Join-Path $mount ('gd-m4-' + [guid]::NewGuid().ToString('N'))
$a = (New-Item -ItemType Directory -Path "$trial\A\project").FullName
$b = (New-Item -ItemType Directory -Path "$trial\B\project").FullName
$cmd = @('-B', '-P', '-X', 'utf8', '-m', 'geminidock_silent.sessions')
& $py @cmd init $trial --project $a --project $b
& $py -B -P tests\functional\m4_trial.py $trial prepare
& $py -B -P tests\functional\m4_trial.py $trial A1
& $py -B -P tests\functional\m4_trial.py $trial B1
& $py -B -P tests\functional\m4_trial.py $trial A2
& $py -B -P tests\functional\m4_trial.py $trial B2 --drop
& $py -B -P tests\functional\m4_trial.py $trial A3
& $py -B -P tests\functional\m4_trial.py $trial B3 --cut-worker
& $py -B -P tests\functional\m4_trial.py $trial B4
& $py -B -P tests\functional\m4_trial.py $trial A4
```

A4 完成后，在当前 A 会话由真人发一次「只回复 MANUAL-47Q，不使用工具，不读写文件。」收到回复并退回其他应用后执行 `& $py -B -P tests\functional\m4_trial.py $trial A5 --negative`。脚本要求先独立证明确有新增轮次，再提交旧父轮的负例。正常服务代码中没有这个测试标记或故障开关。

## MCP 与本机维护

仅 M4 的普通 MCP 客户端使用 `& $py @cmd serve $trial --refresh bounded`。首次从空白页交接时加 `--handoff`，后续从已验证受管页接续。`dispatch`、`followup`、`status` 使用[公共请求结构](../src/geminidock_silent/contracts.py)。M5、M6 使用已注册工作区的启动参数。本机管理操作不暴露为 MCP 工具。表中 `@cmd` 对应 M6 手册的 `@sessions`。M6 恢复写入仍需当前安装、观察期和原请求批准。

| 子命令，放在 `@cmd` 之后 | 处理范围 |
|---|---|
| `pause $trial` | 锁存暂停。也可在试验目录建立 `STOP` 文件阻止后续动作，删除该文件不会自动解除已锁存的暂停 |
| `work $trial --refresh bounded` | 唤醒未暂停的队列。已记账任务只能恢复观察 |
| `resume-unstarted $trial --task-id <ID> --refresh bounded` | 显式批准原任务重新预检，仅限尚未进入准备阶段、无基线和发送意图的 `USER_TAKEOVER`、`INPUT_STATE_UNKNOWN`、`HANDOFF_REQUIRED`、`APP_UNAVAILABLE` 或 `MONITOR_LOST` |
| `resume-prepared $trial --task-id <ID> --refresh bounded` | 限 `UIA_UNAVAILABLE`、`ROUTE_NOT_STABLE` 或 `PREPARE_INTERRUPTED`，且追问已切到正确父轮、尚未编辑。重新核查历史和输入，从已加载页面继续，不调用导航 |
| `reconcile $trial --task-id <ID> --refresh bounded` | 已提交任务只读对账，当前页必须可验证。若已进入最终发布，只复核本机文件 |
| `abandon $trial --task-id <ID> --reason "核查说明"` | 结束本地等待并保留审计证据。不会撤回消息或清空草稿 |
| `release $trial --handoff` | 完成人工审查、处置未决任务并交接新空白页后解锁。也可在其他已验证受管页省略 `--handoff`。不会重绑定发生分歧的会话 |

会话分歧后应保留原有消息和证据。当前版本没有自动采纳人工消息或向未知会话补发的功能。若需要继续新工作，应由本机操作者明确处理暂停，重新从可信页面开始。
