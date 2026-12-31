# M5 Windows 真实 Antigravity CLI 验证

2026-12-31，`gd-m5-20261231-pilot`。见[脱敏证据](m5-evidence.json)、[离线复核](VERIFICATION.md#复核既有试验)和[工具契约](ANTIGRAVITY.md)。桌面图形客户端、独立观察器与分离目录使用 [M6 手册](M6-OPERATIONS.md)。

**原试验目录仅供审计。** 两个首轮和五次追问全部正确回收。第八个任务 B4 在真人接管后停于 `PAUSED / NOT_SENT / USER_TAKEOVER`，当时只读核验了 193 字符草稿，未发送、未解锁。三次断连重放没有新增发送。B2 的首段静默证据不完整。

## 宿主与范围

- 已登录的官方 CLI 1.6.7 经 [ACP](https://antigravity.google/docs/ide/extensions/acp/) 启动，核对过 SHA-512 与签名。模型为 `gemini-4-neon-high`，被控端为 Gemini App 1.29.3。M5 在原授权父目录中使用合成项目，状态文件当时也在授权范围内。
- [ACP 客户端](../tests/functional/agy_session.py)从 `host` 工作区加载 MCP，只允许三项工具的单次权限。[脚本](../tests/functional/m5_trial.py)明确给出工具名和参数。17 个有发现记录的 MCP 进程均核对了父进程、发现、工具列表和 `2026-07-28` 协议。早期三次只发现工具或被权限检查拦截，未产生任务。不能用这些结果推算自由语言下的选工具成功率。
- `dispatch` 2 次、`followup` 9 次、`status` 12 次。11 次写请求含 3 次同键重放，最终为 8 个任务、7 条发送意图和 7 次实际发送。已完成任务各自只匹配 1 条本轮用户提示。实际剧本由测试脚本直接签发短期批准，本机 `approve/revoke` 管理命令另经离线验证。

## 逐轮核验

下表耗时从本地受理至最终落库，含故障恢复和等待真人操作，不含受理前的宿主启动和最终回复转述。送达时间从记录发送意图算至首次观察到对应提示。

| 轮次 | 真机动作及结果 | 耗时（秒） | 送达（秒） | 发送 |
|---|---|---:|---:|---:|
| A1 | 创建 A，读 seed，写 result.json。返回任务后，同一宿主在等待中另查 status，读到 WAIT_ACK | 43.99 | 8.50 | 1 |
| B1 | 创建 B，同名项目子目录、不同输入，写出 B 的 result.json | 44.05 | 8.41 | 1 |
| A2 | 新宿主分别按 request_id、task_id 找回 A1，从 B 切回 A，答对首轮代号 | 19.65 | 2.79 | 1 |
| B2 | 切回 B，读取 B1 已发布产物及变更文件，取消等待并重连，回收 updated.json | 37.68 | 2.83 | 1 |
| A3 | 切回 A，父轮为 A2，读取祖先 A1 产物及变更，宿主进程退出后回收 updated.json | 42.61 | 2.86 | 1 |
| B3 | 切回 B，取消等待后重连，答对 B 的代号 | 20.13 | 2.84 | 1 |
| A4 | 填写前及送达后真人分别切入，经本机显式处置和只读对账回收 A 的代号 | 95.77 | 2.50 | 1 |
| B4 | 切回 B，草稿校验后真人切入。新宿主再次查到暂停及未发送 | — | — | 0 |

### 会话和文件

两个原生地址摘要分别为 `060544bcd48b` 和 `e330e6f496bc`。6 次打开指定原生会话均验证了目标地址、历史消息对数和当前父轮。最后两次切换各出现一次瞬时 UIA 读取中断，经有界重新观察确认正确历史后才继续。读操作可重试，编辑及发送没有因读取失败重做。

[输入准备](../tests/functional/m5_prepare.py)让模型生成两组数据，本机校验数值及字段后为 ref 和 ticket 附加独立随机后缀，并生成不同的会话代号。A1、B1 的加数只在文件中，A3、B2 各读取两个文件。核验了 6 份输入与暂存副本、4 个原始 JSON 与发布副本、7 份 `result.md` 和对应清单，逐个检查 ref、ticket、整数计算、正文、DONE 与文件摘要。A2、B3、A4 未声明文件，追问均不含任何会话代号。代号回读正确支持本次上下文一致性判断，无法证明模型内部的记忆来源。

### 断连与防重

三次均在 `delivery=CONFIRMED` 且尚未返回工具结果时注入。新宿主使用同一请求键和业务参数，仅改变等待策略。每次都关联原任务和原会话。

| 轮次 | 中断证据 | 重放时状态 | 恢复行为 |
|---|---|---|---|
| B2 | ACP 取消，MCP 收到 notifications/cancelled | RECONCILING | 执行代次 4 → 5，新进程从 WAIT_RESULT 对账 |
| A3 | 只终止本轮受控 agy.exe，MCP 等待中断 | WAIT_RESULT | 原执行器代次 6 继续运行，重连未再次派发 |
| B3 | 再次取消，另有独立桌面观测 | COMPLETED | 执行代次 8 → 9，新进程从 WAIT_RESULT 回收，重放时已完成 |

宿主断开可能同时结束执行器。重连后由[恢复逻辑](../src/geminidock_silent/recovery.py)依据[发送意图](../src/geminidock_silent/delivery.py)对账，不能依赖子进程存活。三组结果只支持本次故障下的防重结论。

### 后台静默与人工接管

- 7 个有完整报告且不含接管的执行段共 40,591 个采样，1,018 次遮挡检查全部为完全遮挡，最大采样间隔 31 ms。未观测到 Gemini 或执行器成为前台、占用前台焦点或捕获鼠标，剪贴板序号变化为 0。期间有 2 次其他前台窗口变化、2,246 次指针变化、1,675 次最近输入时间变化。10 个 Gemini 内部对象焦点事件与 Windows 前台焦点分开统计。
- B2、B3 首个执行器被中断，均缺最终监测汇总。发现 B2 缺口后在宿主进程树之外补加观测，A3 全程 15,696 个样本、B3 全程 10,291 个样本，合计 651 次遮挡检查，均未发现上述干扰。两组数据与执行器局部报告重叠，不能直接相加。**B2 首段静默性未完全核实**。采样和事件钩子也无法排除所有瞬态行为。
- 3 次接管均由用户按提示真实切入。A4 第一次停在填写前，无导航、无输入、无发送。本机明确恢复原任务后才首次填写。第二次停在确认送达后，保留送达记录，后续 `reconcile` 零次写入就回收 A4。B4 在完整草稿写入后停下，未建立发送记录。最后只读核验了账号、路由、父链、全文和摘要。3 个接管检查点之后均无新增 UI 写操作，测试等待超时也只会中止。
- A4 第二次接管期间、B4 接管期间和本机解除 A4 暂停期间分别记录了 3、1、1 次剪贴板变化。所有者均为其他进程，未读取剪贴板正文。程序没有模拟全局键鼠、抢回焦点、撤销用户导航或清空草稿。监测覆盖的是已记录执行段，未进行最小化、各种输入法及长时桌面压力测试。

## 回滚记录

试验只注册了 `host/.agents/mcp_config.json`。回滚返回 `exact=true`、`after=absent`，新宿主未再加载服务。用户级 `config`、`antigravity`、`antigravity-ide` 原配置均为空，`antigravity-cli` 位置原本缺失。回退后的存在性和文件摘要均与备份一致。原备份位于 `%LOCALAPPDATA%\GeminiDockSilent\backups\gd-m5-20261231-pilot`。

[审计脚本](../tests/functional/audit_m5.py)读取留存的工作区记录、调用日志、任务库、产物和配置摘要。M5 的 `admin` 中保留 CLI 清单，已移除旧可执行文件，离线复核无需恢复它。

## 新建 M5 对照试验

仅用于复现原 CLI 剧本，真实步骤会消耗模型额度。使用 PowerShell 7 和安装了 `.[windows,test]` 的 Python 3.11，在项目根运行。示例假设该环境位于 `.venv`，也可换成实际解释器的绝对路径。先备份已有用户级配置，确认没有其他 Gemini 写入者。预先授权专用合成根，手动交接可见、非最小化、未选目录的空白新对话，并切回其他应用。需要可与挂载登记核对的侧栏历史。

```powershell
$py = (Resolve-Path .venv\Scripts\python.exe).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = (Resolve-Path src).Path
$mount = (Resolve-Path 'D:\专用合成数据根').Path
$trial = Join-Path $mount ('gd-m5-' + [guid]::NewGuid().ToString('N'))
$a = (New-Item -ItemType Directory -Path "$trial\A\project").FullName
$b = (New-Item -ItemType Directory -Path "$trial\B\project").FullName
New-Item -ItemType Directory -Path "$trial\host","$trial\admin","$trial\evidence" | Out-Null
$sessions = @('-B','-P','-X','utf8','-m','geminidock_silent.sessions')
$setup = @('-B','-P','-X','utf8','-m','geminidock_silent.setup')
& $py @sessions init $trial --project $a --project $b
$installer = $setup
# 仅在重做下文 A1 至 B4 的受控剧本时，取消下一行的注释。
# $installer = @('-I','-B','-X','utf8','tests\functional\m5_host.py')
& $py @installer preview $trial
```

逐步检查结果。预览应为 `restricted=true`，只写 `host/.agents/mcp_config.json`。普通注册使用[正式启动器](../tools/run_host.py)。完整接管剧本必须在预览前选用 [M5 演练入口](../tests/functional/m5_host.py)。它只接受 `gd-m5-*` 试验目录，批准、诊断和回滚仍使用 `@setup`。

```powershell
& $py @installer install $trial
& $py @setup doctor $trial
```

在 `$trial\host` 先调用 `status({})`，确认 `mode=sessions`、队列为空。[准备官方 CLI](ANTIGRAVITY.md#准备官方-cli) 后再启动剧本。若全新空库已误用普通注册，关闭客户端、按下文回滚并确认原配置恢复，再使用演练入口预览和安装。普通宿主不读取接管标记，接管脚本发现入口不匹配会报 `TAKEOVER_HOST_REQUIRED`。

### 复现接管与断连

退出其他试验客户端，按顺序逐步执行，任何异常先停下检查，不要整体重复执行。试验脚本自行签发和清除短期请求摘要。

```powershell
$trialHost = (Resolve-Path tests\functional\m5_host.py).Path
$servers = (Get-Content -LiteralPath "$trial\host\.agents\mcp_config.json" -Raw | ConvertFrom-Json).mcpServers
if ($trialHost -notin $servers.'geminidock-silent'.args) { throw '请检查 M5 演练启动器' }
& $py -B -P tests\functional\m5_prepare.py $trial
& $py -B -P tests\functional\m5_trial.py $trial A1
& $py -B -P tests\functional\m5_trial.py $trial B1
& $py -B -P tests\functional\m5_trial.py $trial A2
& $py -B -P tests\functional\m5_trial.py $trial B2 --scenario cancel
& $py -B -P tests\functional\m5_trial.py $trial A3 --scenario drop
& $py -B -P tests\functional\m5_trial.py $trial B3 --scenario cancel
```

接管段需要真人配合。另一个终端只读查看最新 `run-*.jsonl`，出现 `takeover_wait` 后在 110 秒内切入 Gemini，停留两秒，不编辑、不发送，退回其他应用。`after_ack` 还要等模型结束。若超时，脚本会停止，不能把超时当作真人接管。每条命令执行完成并核实预期状态后再继续。

| 入口，均接在 `& $py -B -P` 后 | 操作及预期 |
|---|---|
| `tests\functional\m5_trial.py $trial A4 --scenario preflight` | 第一次主动切入，填写前暂停 |
| `tests\functional\m5_takeover.py $trial A4 resume-unstarted` | 明确同意原任务继续，将真实发送一次。等 after_ack 后第二次切入 |
| `tests\functional\m5_takeover.py $trial A4 reconcile` | 只读核验已发送的 A4，回收成功后再解除暂停 |
| `tests\functional\m5_takeover.py $trial A4 release` | 核验干净受管页后解锁 |
| `tests\functional\m5_trial.py $trial A4 --scenario verify` | 新宿主只查结果 |
| `tests\functional\m5_trial.py $trial B4 --scenario after_edit` | 第三次切入，保留草稿，禁止发送 |
| `tests\functional\m5_takeover.py $trial B4 inspect-draft` | 只读核验草稿和历史 |
| `tests\functional\m5_check.py $trial` | 全新宿主确认暂停与未发送 |

### 结束试验

停止受理，确认无活动执行器且未决情况已查清。B4 的未发草稿须保留。回滚注册不会撤回消息、删除记录或解除队列暂停。

```powershell
& $py @setup revoke $trial
& $py @setup doctor $trial
& $py @setup rollback $trial
& $py @setup doctor $trial
```

核对 `exact` 及用户级配置。对原本没有工作区配置的试验，可再用 `& $py -B -P tests\functional\m5_check.py $trial --after` 通过新宿主验证服务已消失。这一步会调用模型。
