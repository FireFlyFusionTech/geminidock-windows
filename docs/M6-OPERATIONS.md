# M6 操作与回退手册

**已有试验先做[续测检查](#续测已有试验)，保留原始配置备份，不要重跑 `backup`、`init` 或 `generate`。** 只有全新的独立试验才执行[初次部署](#初次部署)。核对历史结果可直接使用[离线审计](VERIFICATION.md#复核既有试验)，无需打开应用。

仅适用于 Windows 单用户交互桌面、唯一可见且非最小化的 Gemini 主窗口。真实派发会生成对话并消耗模型额度。自动派发保持关闭，工作区只提供 [dispatch、followup、status](ANTIGRAVITY.md#三个工具)。M6 拒绝 `--allow-registered-projects`。

## 共用环境

0.7.0 的[仓库作业流程](REPO-OPERATIONS.md)复用下述监督、注册和恢复机制。M6 批准同时固定输入文件内容，其他活动请求会阻止替换批准。不要将新作业混入下方固定 31 轮的归档试验。

在项目根目录运行 PowerShell 7。`$py` 指向已安装 `.[windows,test]` 且符合[项目依赖](../pyproject.toml)的 Python 3.11 环境。下文以 `.venv` 为例，若使用其他环境请改用实际绝对路径。正式启动器在 `tools`，复现固定样本还需要 `tests/functional`。

```powershell
$py = (Resolve-Path .venv\Scripts\python.exe).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = $PWD.Path
$sessions = @('-B','-P','-X','utf8','-m','src.sessions')
$setup = @('-B','-P','-X','utf8','-m','src.setup')
```

| 边界 | 内容 | 检查 |
|---|---|---|
| 私有目录 `$trial` | `private` 中的 SQLite 和恢复快照、`admin` 中的授权与安装记录、`evidence`、`run-*` | 与 Gemini 已挂载根分离，路径身份写入 SQLite 的 boundaries 表，重启时无旧布局兜底 |
| `$trial\host` | Antigravity 工作区及其 `.agents/mcp_config.json` | 只在此处注册。切勿选择整个私有目录作为工作区 |
| `$mount` 下的 `$exchange` | 已登记的两个合成项目、输入、`gemini-work`、`.gemini-task` | 按登记目录和身份校验，拒绝路径越界和不相关产物。交换区不存放管理文件 |
| `%LOCALAPPDATA%\GeminiDockSilent\backups` | 用户级 MCP 配置原始副本、存在性和校验值 | 凭据可能是明文。选用不在 Gemini 授权范围内的本机私有位置，禁止随报告分发 |

控制区必须在所有 Gemini 挂载之外。项目检查无法收回已授予 Gemini 的父目录权限，也不能隔离同一用户下的其他进程。新试验只选含合成数据的专用挂载根。备份和日志可能含明文，留在私有目录。

## 续测已有试验

[现有记录](M6-WINDOWS.md)截至 2027-01-01 已完成 B02，首个未受理步骤为 **A02F**。A02、B02 已验收，不要重发。原交换区为 `D:\Code\vibecode\gd-m6-20261231-1938-exchange`，原配置备份在 `%LOCALAPPDATA%\GeminiDockSilent\backups\gd-m6-20261231-1938`。若已产生新记录，先确认最新完成轮与首个未受理请求。

1. 使用原库检查安装、暂停、执行器和任务状态。以下命令不启动宿主，不批准请求。

```powershell
$trial = (Resolve-Path "$env:LOCALAPPDATA\GeminiDockSilent\experiments\gd-m6-20261231-1938").Path
& $py @setup doctor $trial
if ($LASTEXITCODE -ne 0) { throw 'DOCTOR_REVIEW' }
```

2. 归档时 `installed=false`、`worker=false`、`pause=null`、`layout=separate`、`automatic_dispatch=false`，6 项全部完成。若与记录不符、存在 `STOP`、有效批准或未决任务，先复核原任务。启动新的 MCP 进程可能唤醒未暂停的在途任务。
3. 确认 Gemini 所在 Windows 会话保持连接，输入桌面可用。请操作者确认 Gemini 仍停在最后完成的受管页，输入框为空，无生成、弹窗或菜单，并已退至后台。不能用空白新对话或侧栏排序替代原页。按实际末轮执行[只读交接检查](../tests/functional/m6_cases.py)。它核查账号、地址、完整历史、目录及父轮，不会导航、填写或发送。

```powershell
& $py -B -P -X utf8 tests\functional\m6_cases.py $trial preflight B02
if ($LASTEXITCODE -ne 0) { throw 'HANDOFF_REVIEW' }
```

4. 按上次安装 ID 另存 `evidence` 中的 `rollback.json`、`after.json`、`isolation.json` 以及已有的 `summary.json`，原件留在原位。保留原 `before.json` 与备份目录。`verify` 会更新 `after.json`，原试验不能再次执行 `backup`。

```powershell
& .\tests\functional\m6_config.ps1 -Action verify -Trial $trial
& $py @setup preview $trial
```

5. 四处配置及备份均相符、预览显示受限注册且没有其他 Gemini 写入者时，转到[注册工作区](#注册工作区)。**跳过下方初次部署。** 原试验已保留 `admin\agy.exe` 及校验清单。

## 初次部署

仅用于新工作区。确认 Gemini 已获授权，侧栏有可与当前账号挂载登记核对的历史链接。手动打开空白新对话，不选目录、不输入，再切回其他应用。下列操作在新目录创建控制库、交换区、配置备份和固定样本。逐条检查，任一步失败即停。

```powershell
$mount = (Resolve-Path 'D:\已授权合成根').Path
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

[备份脚本](../tests/functional/m6_config.ps1)记录四处用户级配置的存在性、摘要和已知符号链接，不改写全局配置。预览目标应为 `host/.agents/mcp_config.json`，且 `restricted=true`。需要 CLI 对照时按[官方 CLI 准备方法](ANTIGRAVITY.md#准备官方-cli)放入经过核验的文件。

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

[固定顺序](../tests/functional/m6_cases.py)按项目 A、B 交替。`F` 表示追问原会话的记忆码，不传答案。A02、B02 需读 `seed.json` 并写 `result.json`。B11 是补样，原始失败或静默证据不完整的轮次仍计入统计。

| 范围 | 发起方式 | 操作 |
|---|---|---|
| 全新试验的前四轮 | A01 桌面 → B01 官方 CLI → A01F 桌面 → B01F 取消重连 | 桌面轮按下文逐次放行，CLI 用 `acp B01` 和 `cancel B01F`。已有 B01F 记录时全部跳过 |
| 两个单文件首轮 | `drop A02` 通过并核验后再做 `acp B02` | 原现场均已完成，详见[实测](LARGE-REPOSITORIES.md#a02b02-真机现场记录)。仅全新试验或对应原键确未受理时执行 |
| 后续官方 CLI 样本 | 从首个未受理的步骤开始 | A02F、B02F 只验证历史代号。需要继续原剧本时，再做下一组首轮与追问 |
| 扩大样本 | `direct` 批次 | 使用已注册的 stdio 命令驱动真实 Gemini，不计入真实 Agent 组数 |

**桌面轮**　例如 A01，执行 `& $py -B -P tests\functional\m6_cases.py $trial approve A01`。将输出的精确参数交给 Agent，只调用一次 `dispatch`，再按原键查 `status`。完成后用 `& $py -B -P tests\functional\m6_cases.py $trial check A01` 核验并执行 `& $py @setup revoke $trial`。A01F 使用对应步骤名和 `followup`。不要同时批准不同请求。

**脚本轮**　[批次脚本](../tests/functional/m6_trial.py)逐轮批准，批准有效期 330 秒，结束时撤销。`cancel` 和 `drop` 在确认送达且结果未回时触发，分别取消等待和结束本轮新建的 CLI。重连只重放原键。按已核实的首个未受理步骤选择下列命令，一次一批，禁止整段重跑。

```powershell
& $py -B -P tests\functional\m6_trial.py $trial acp A02F B02F
& $py -B -P tests\functional\m6_trial.py $trial acp A03 B03 A03F B03F
& $py -B -P tests\functional\m6_trial.py $trial direct A04 B04 A04F B04F A05 B05 A05F B05F
& $py -B -P tests\functional\m6_trial.py $trial direct A06 B06 A07 B07 A08 B08 A09 B09 A10 B10 B11
```

若提示 `ALREADY_ACCEPTED`，先按原键查看任务和结果。每批检查剩余观察时间、队列、回执和监测记录。中途停止后仅选尚未受理的步骤，不换键、不跨库重试。

## 应急处置和回滚

| 信号 | 处置 |
|---|---|
| `USER_TAKEOVER`、`INPUT_STATE_UNKNOWN`、`DESKTOP_UNAVAILABLE` | 停止写入。用户确认交回，Windows 交互桌面可读，且原生页面、父链、输入框、挂载都可验证时，重新开启独立观察期。不得自动唤醒、解锁或抢回窗口 |
| `WITNESS_OFFLINE`、`WITNESS_CHANGED`、`MONITOR_LOST` | 先确认有无任务及发送记录。旧批准失效，保留原证据，缺失监测段单列。若越过发送边界，只允许原任务只读对账 |
| `CONTROL_DIRECTORY_EXPOSED`、`LAYOUT_CHANGED`、`UNSAFE_LAYOUT` | 检查目录身份、挂载及重解析点。停止写入，保留状态与备份，拒绝通过重建空库继续同一任务 |
| `PAUSED`、`UNKNOWN` 或草稿存在 | 按原任务查 `status` 和本地日志。对已送达任务使用 `reconcile`。有草稿时不得清空或自动重发。本机 `resume-unstarted` 和 `resume-prepared` 仅适用于 [本机恢复命令](M4-WINDOWS.md#mcp-与本机维护)列出的状态，并需要本次有效监督和原参数批准 |
| 需要紧急停用 | 在私有目录创建 `STOP` 或执行 `& $py @sessions pause $trial`。暂停不会撤回已提交消息。删除 STOP 不会解除已锁存的暂停 |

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

## 留存与复核

只读复核旧记录直接运行[历史审计](VERIFICATION.md#复核既有试验)。以下步骤只在新一轮回滚后执行，会写入新的证据。先确认工作区注册前没有 MCP 配置，回退后也没有该文件。用新官方 CLI 宿主只查工具可见性，这一步使用模型额度。随后检查挂载和九组越界请求，脚本禁止写事务。最后生成本地摘要。只有命令成功时才保存输出。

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

审计脚本针对本次固定样本、两个同名项目和注册前不存在工作区配置文件的场景，断言失败时应复核原始记录。检查 `stats.not_admitted`、`stats.incomplete_silence` 和每条任务的 RPC、发送、结果、父轮及观察期。主机调用链分别统计桌面、官方 CLI 和直连。结束时要看新宿主的探测时间晚于回滚凭据。已有回滚记录的试验再次安装前，按[续测检查](#续测已有试验)保留旧记录并比对配置。
