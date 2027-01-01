# 多文件作业操作手册

适用开发版 0.7.0，配套[技术方案与验收记录](LARGE-REPOSITORIES.md)。先使用合成数据演练。`gd-silent-repo` 只做本机操作，不会启动 Gemini、MCP 或第三方模型。`prepare` 会将选中的分包写进 Gemini 已获授权的目录。批准后经受限 MCP 路径实际派发会消耗模型用量。

## 一、选择任务范围

在 PowerShell 7 项目根运行。需要绝对路径的 Python 3.11、项目依赖和本地 Git，仓库须已有 HEAD。安装 0.7.0 后，命令前缀 `& $py @repoCli` 也可替换为 `gd-silent-repo`。下列示例按检出目录执行，避免混用旧安装。

```powershell
$py = 'D:/Win11/Software/Lang/miniconda/envs/audio/python.exe'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = $PWD.Path
$repoCli = @('-B','-P','-X','utf8','-m','src.repo')
$setup = @('-B','-P','-X','utf8','-m','src.setup')
& $py @repoCli --help

$src = (Resolve-Path .).Path
$private = Join-Path $env:LOCALAPPDATA 'GeminiDockSilent\jobs'
New-Item -ItemType Directory -Path $private -Force | Out-Null
$job = Join-Path $private ([guid]::NewGuid().ToString('N'))
& $py @repoCli plan --repo $src --job $job --task '检查发布时是否复核输入，并指出遗漏的测试' --focus src/managed.py --extra src/managed.py --extra tests/test_m6.py --limit 8
if ($LASTEXITCODE -ne 0) { throw '检查范围和路径后再继续' }
$plan = Get-Content -Raw -LiteralPath "$job\plan.json" | ConvertFrom-Json -AsHashtable
$plan.source.coverage
$plan.source.files.GetEnumerator() | ForEach-Object { [pscustomobject]@{Path=$_.Key; Reason=$_.Value.reason; Bytes=$_.Value.bytes} }
```

示例同时给出 `--focus` 和 `--extra src/managed.py`，便于在移动源码后、Git 尚未跟踪新路径时运行。Git 已跟踪该文件时可省略对应的 `--extra`。若要选入其他未跟踪的依赖文件，也要逐一显式指定。

`$job` 必须为新目录，其父目录已存在。私有目录内有源码原文、请求、模型结果和摘要，禁止放入源码树、交换根与其他已登记的挂载中。若原仓库已在任一 Gemini 授权根下，桌面准备会中止。先在隔离的合成仓库验证。仅限制提示词不会撤销旧的父目录权限。操作者负责核查本机上所有共享、同步与授权路径。

| 需求 | 使用参数和含义 |
|---|---|
| 检查某个改动 | `--changed` 选中范围内有暂存或未暂存变更的合格文件，传递实际工作树版本，删除项仅记在 `coverage.deleted` |
| 追踪某次调用 | `--symbol SessionQueue` 或 `--focus src/managed.py`，可重复，按词法定义、引用和同名测试排序，显式种子全部保留 |
| 选择子树 | `--include 'src/*.py'`。按区分大小写的 `fnmatchcase` 匹配完整相对路径，`*` 可跨 `/`。可给多个模式 |
| 补充未跟踪或忽略文件 | 重复 `--extra 相对路径`。路径统一使用 `/`。显式文件可在 include 范围外，仍须通过安全过滤。此仓库 `tests/` 被 Git 忽略，未提交的新源码也须显式选择 |
| 全范围核对 | 不给 focus、symbol、changed 时处理范围内所有合格文件。`--limit` 只限制聚焦模式，默认 64，超过预算的种子会报错 |
| 分包 | `--part-kib 16`、`32` 或 `64`，默认 32。`--batch-size` 取 1 至 4，默认 2。先看总批次再决定是否送入桌面 |
| 候选修改 | 规划时加 `--patch`。不跨批切开待修改文件。若直接拒绝 `PATCH_FILE_OVER_BUDGET`，可在新计划增大预算，或改为只读分析 |

查看 `coverage.tracked/eligible/selected/omitted/skipped`、文件原因和摘要，核对 `packets` 下的真实内容。`omitted` 指可入选却未选中的数量，不含被过滤项和未声明的忽略文件。单个源文件上限 10 MiB，只处理允许类型的 UTF-8 文本。词法检索只看每个候选文件开头 262,144 个字符，名称相似可能误召回。注释、动态加载、生成代码和未登记的测试需另行核对。按需启用 `--include` 缩小读取范围。筛选规则不能替代保密审查。

## 二、选一条通道

[Windows 同源实测](LARGE-REPOSITORIES.md#实测结论)中，每轮 8 个合成文件共 60,000 B。先以默认 `--part-kib 32 --batch-size 2` 评估聚焦范围。若要限制单包长度，可预检 `--part-kib 16 --batch-size 4`，同时核对批次数、提示长度和入选文件。2 包节省了读取请求，仍出现草稿校验和界面观察暂停。授权目录保持精简，检查点、控制库和原 Git 工作树放在所有挂载之外。

### A. 受限 M6 桌面

本机扫描和离线文件交付可使用上文解释器。进入 M6 前按[共用环境](M6-OPERATIONS.md#共用环境)切换 `$py` 到装有项目 Windows 依赖与 MCP 2.3.0 的解释器。`GDS_TEST_MCP_PYTHON` 仅为回归测试指定子进程，不改变真实注册入口。准备时必须能读取当前用户的挂载登记，实际根须属于该项目登记的账号，且不能同时向其他账号开放该项目。

仅使用单独新建的已登记试验库，保留[原固定样本库](M6-OPERATIONS.md#续测已有试验)。参考[首次部署与注册](M6-OPERATIONS.md#初次部署)，普通作业跳过固定样本生成和批量剧本。`$trial` 是该库的根目录，`$a` 是该库中已登记的专用小项目，二者均为绝对路径。挂载应只包含允许交给 Gemini 的材料。检查工作区、单一写入者、账号、页面和空草稿后，按[独立监测](M6-OPERATIONS.md#独立监测和派发)启动观察器，先查空队列。

```powershell
& $py @setup doctor $trial
$round = & $py @repoCli prepare --job $job --lab $trial --project $a | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $round.stage -ne 'PREPARED') { throw '按原键核查任务' }
$round | Select-Object stage,request_id,tool,prompt_chars,request
Get-Content -Raw -LiteralPath $round.request
```

操作者检查提示目的、项目、分包原文、摘要和输出契约。只有本次准备好的请求可获批准，确认 `installed=true`、`watch=active`、无暂停和其他活跃任务。以下批准有效 330 秒。单独执行并检查返回状态。

```powershell
& $py @setup approve $trial --tool $round.tool --request $round.request
```

将审核过的 `request.json` 参数原样交给该工作区的 Agent，仅调用一次 `$round.tool`。如需取回参数，用 `Get-Content -Raw -LiteralPath $round.request`。禁止将整份私有作业目录授权给 Agent 或 Gemini。不要把文件路径当成 MCP 参数的替代物。

> 仅提交所附 JSON 一次。后续只用原 request_id 查询 status。若出现 UNKNOWN、暂停、断开或异常，请报告原 task_id、stage、delivery 和 reason_code，停止后续写操作。不要自行改键、重试、切换会话、重设授权或执行候选代码。

```powershell
& $py @repoCli status --job $job
# 仅在阶段为 COLLECT 时执行
& $py @repoCli collect --job $job
# 原任务收尾后撤销本轮批准，不影响已完成的历史记录
& $py @setup revoke $trial
```

`collect` 先按原键查询，核对请求、项目、任务、发布目录、实际结果、输入分片证据和源版本，再更新私有进度。聊天显示成功或文件已出现都不能单独推进。如果还要处理下一批，待 `READY` 后明确选择以下两种命令之一，并对新请求重新执行上述检查与批准。

```powershell
# 仅在最新父任务仍具备 can_followup 时追问
& $py @repoCli prepare --job $job --lab $trial --project $a --followup
# 或者明确开始新的独立会话
& $py @repoCli prepare --job $job --lab $trial --project $a --new-session
```

新会话只能看到本批、任务和前一轮已核验答复的短摘要。前轮内容仍须视为不可信数据。不会把旧会话全部正文复制进去。连续使用时检查历史长度、授权窗口和累积文件，按[回退说明](M6-OPERATIONS.md)结束观察和注册。

### B. 独立文件交付

在从未准备过桌面请求的新计划上执行。无需 Gemini 账号、桌面窗口、宿主注册或网络。工具只导出文件，外部审阅由操作者另行决定，注意所选渠道的保密和成本要求。

```powershell
$round = & $py @repoCli export --job $job | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or $round.stage -ne 'EXPORTED') { throw '核对原导出' }
Get-ChildItem -LiteralPath $round.export
Get-Content -Raw -LiteralPath (Join-Path $round.export 'task.txt')
```

仅交付本轮 `task.txt` 和编号 `.txt` 输入。将收到的 UTF-8 JSON 对象原样另存为 `v.json`，去掉聊天界面的代码围栏，不手填缺失的证据。然后执行下列命令。`READY` 表示仍有下一批，重复导出并重新审阅。

```powershell
$answer = Join-Path $round.export 'v.json'
& $py @repoCli import-result --job $job --result $answer
& $py @repoCli status --job $job
```

### 需要补充上下文

两条通道都支持 `NEED_CONTEXT`。先检查 `need` 和 `last_result`。模型的请求仅供参考。操作者需明确列出本轮允许增加的具体相对文件，系统不会自动读取模型给的路径。

```powershell
& $py @repoCli supplement --job $job --extra src/recovery.py
```

该示例仅在对应文件尚未包含于本批时适用。原始本批保留，所有输入更换随机值，整轮总计不超过 5 包。再次补充时重列仍需保留的额外文件，原有证据不会被删除。超限时缩小新增范围，不会静默丢弃原始分包。仍无法提供必要资料时保留未完成状态。随后沿原通道重新 `prepare`（选择会话）或 `export`。

## 三、判定结果与恢复

| 作业阶段 | 操作 |
|---|---|
| `READY` | 尚有本批或下一批待准备，可检查 `completed/batches` |
| `PREPARING` | 已持久化请求，复制或写入未完成。恢复原位置和原文件后，重复相同准备命令。遇到内容冲突先停止 |
| `PREPARED` / `EXPORTED` | 尚无已验收结果。对桌面先查原键再批准，对离线先检查导出目录 |
| `SUBMITTED` / `BLOCKED` | 只查原任务。`FENCED`、`UNKNOWN`、接管、授权异常和暂停按[M6 恢复规则](M6-OPERATIONS.md)处理，不再发起提交 |
| `COLLECT` | 真实任务已完成，作业仍需 `collect`。队列有暂停或其他在途任务时先排除阻塞 |
| `NEED_CONTEXT` | 该轮有读入证据，但尚未完成当前批次。须由人指定补充文件 |
| `COMPLETED` | 计划内的批次已核验。检查覆盖、未选中项、结论和候选修改，勿当作全库正确性证明 |

```powershell
& $py @repoCli report --job $job | ConvertFrom-Json -Depth 50
```

`report` 重新校验当前入选源码、已接受的分包和结果，在标准输出返回有序的 `results`，未完成报告带 `complete=false`。`cited_selected` 为已完成批次中直接引用的入选文件数，`uncited_selected` 列出其余入选文件，`cited_extra` 单列只在补充轮加入的被引用文件。即使每包证明有效，仍可能有文件未被引用。`patched_files` 与 `unchanged` 分别统计获验候选修改涉及的文件数和明确无需修改的批数。结果项的 `candidate` 指向私有的 `rounds/<序号>/candidate.diff`。本机核对原行号、上下文和 Git 适用性，报告阶段再次核对文件字节。

报告含内容，保存时应放在私有目录。`status` 是进度快照，不能替代 `report`。打开作业时会检查 `plan.json`、`progress.json`、本地目录身份及内容摘要。单批使用前后复核涉及的文件与 HEAD，最后一批和报告复核全部入选文件。更换分支、改源码或改变目录后，不要手改检查点。先核对原任务，再按新版本重新规划。程序不会迁移已提交的请求到其他通道。

- `APPROVED_INPUT_CHANGED`、`BUNDLE_CHANGED` 或 `INPUT_CHANGED` 表明所批准、受理或复制的内容不一致。保留证据检查，不要用另一键覆盖。
- `INCOMPLETE_READ`、`MISSING_CITATION`、`BAD_CITATION`、`INVALID_PROOF` 表明证据不足。检查文件工具与当前输出。不得代填随机值、凭聊天回复补造输出或把旧答复当新结果。
- `PATCH_SCOPE`、`INVALID_PATCH`、`PATCH_NOT_APPLICABLE`、`PATCH_CONFLICT` 表明补丁超出本批、格式不正确、不能应用或与既有批次重叠。保留待审状态，没有自动写回路径。
- `CHANNEL_MISMATCH`、`PRIVATE_PATH_EXPOSED`、`MOUNTS_UNAVAILABLE`、`MOUNT_UNVERIFIED`、`MOUNT_ACCOUNT_CONFLICT`、`JOB_CHANGED`、`SOURCE_CHANGED`、`CHECKPOINT_CHANGED` 等需核对实际目录、账号授权、计划、版本与证据。`QUEUE_BUSY` 时先查在途任务。`UNSUPPORTED_PROMPT` 要在首轮准备前检查单行要求、零宽空格、目标长度和交换路径。`IDEMPOTENCY_CONFLICT` 表示原键内容已变，保留原批准及已受理记录，禁止用改写参数继续提交。

### 文件契约

每包为 UTF-8 JSONL。每个片段记录 `path/sha256/offset/line/column/text`，摘要针对整个原文件，offset 按字节从零计，column 按 Unicode 字符从零计，line 按 LF 从一计。末行含本包独立的 128 位随机值 `ticket`。这只能检查答复掌握了对应值，不能证明模型通读或理解每一行。

输出 `v.json` 的键必须完全匹配，不接受重复键、非有限数字或额外字段，最多 512 KiB。

| 字段 | 验证 |
|---|---|
| `state`、`summary` | `complete` 或 `need_context`，补丁模式另允许 `no_change`。非空分析至多 8,000 字符 |
| `seen` | 依输入顺序逐一列出每包末行随机值，禁止重复、漏包和旧值 |
| `citations` | 至多 128 条。每个含非空白原文的包至少一条。`part`、`path`、`line`、`quote` 精确对应本包原文件中的单行连续片段，包号和行号从一计，引用至多 200 字符 |
| `need` | 缺失资料和原因的字符串数组。仅 `need_context` 非空，至多 16 项，每项 512 字符 |
| `diff` | 仅在补丁模式出现。`complete` 需非空，`no_change` 需解释原因且差异为空，`need_context` 的差异也为空 |

候选差异使用 `--- a/相对路径`、`+++ b/相对路径`、标准 `@@` 行块，结尾保留换行。只接受本轮完整文件，禁止更名、增删文件、二进制和模式变更。对无末尾换行、混合换行、特殊路径等无法准确生成此格式的文件，优先选只读分析。验证运行 `git apply --no-index --check`，只用临时副本，语义正确性和项目测试仍需独立评审。作业从不执行输出中的脚本或命令。

## 四、诊断连接器

用已知完整日志路径对照时间范围或原任务，两个选择器不能混用。时间按本机时区解释，最长 24 小时。日志缺年份，跨年、轮转和多会话并发会限制归因。下例的 `$taskId` 是原任务的 `task_id`，从 `status` 返回的 `desktop` 中取得。

```powershell
$log = Join-Path $env:LOCALAPPDATA 'Gemini\connector.log'
& $py @repoCli diagnose --log $log --start '2026-12-31T16:06:19' --end '2026-12-31T16:06:46'
& $py @repoCli diagnose --log $log --lab $trial --task-id $taskId
```

`HANDSHAKE_ONLY` 只见握手，`NO_KNOWN_FILE_TOOL` 包括只发现工具，`READ_OR_LIST_SEEN` 和 `WRITE_REQUEST_SEEN` 表示看见相应请求，`ERROR_SIGNAL` 包括拒绝访问或连接失败。`LOG_UNAVAILABLE` 和 `NO_TOOL_EVIDENCE` 均不能证明连接已断。`files_before_receipt` 表示当前已验证输出、尚无持久化最终答复，不用于还原历史事件的精确先后。结合截图、任务标记、实际输出和会话绑定排查，诊断不会自动重发或操作窗口。

已发出界面发送动作却遇到 `UIA_UNAVAILABLE` 时，先保存原任务号、请求键和观察日志。`UNKNOWN` 仍可能有结果到达。只读查 `status`，核实原会话、挂载、账号和草稿，等待原回复稳定，再按[本机对账步骤](M4-WINDOWS.md#mcp-与本机维护)处理。禁止换键重发。若在发送前遇 `DRAFT_MISMATCH`，保留草稿并暂停。G7 的单次授权恢复仅限该条合成试验，产品没有通用的草稿自动重发入口。

## 五、复核整个试验

针对 2027-01-01 的逐文件、2 包和 4 包对照，可直接查阅[分组结果与建议](LARGE-REPOSITORIES.md#g7-多文件真机对照)。[专用复核步骤](VERIFICATION.md#g7-多文件对照复核)还会逐项验证 8 个源文件的答案、断连前后是否为同一任务，以及受理到读回期间有无人工介入。下列通用审计适合其他 M6 试验。

在观察结束、队列静止后运行[只读审计](../tests/functional/audit_repo.py)。使用与当前检出配套的测试源码，`$trial` 指向该次 M6 试验库，`$log` 为连接器日志路径。审计不会切换窗口、批准或补发，检测到任务记录在复核期间变化会以 `TRIAL_CHANGED` 中止。缺日志的样本仍保留在受理总数中。

```powershell
$field = & $py -B -P -X utf8 tests\functional\audit_repo.py $trial --log $log | ConvertFrom-Json -Depth 50
if ($LASTEXITCODE -ne 0) { throw '核查试验目录与账本，确保没有并发写入' }
$field | Select-Object admitted,file_tasks,review_tasks,arms
$field.groups | ConvertTo-Json -Depth 10
$field.tasks | Select-Object task_id,arm,turn,inputs,delivery,stage,signal,read_proof,answer_state,error,flags
```

- 第一级按所有已受理任务、文件任务、可对照审阅任务分别计数。`groups` 以通道布局、输入数、首轮或追问分组。仅支持[对照试验](../tests/test_repo_matrix.py)的逐文件证据格式和分包审阅。普通文件、补丁和纯文本轮单列。首次准备或批准被拒的任务尚未进入账本，需另行记录。
- `content_group` 只在能够还原本轮全部源文件时给出。它基于相对路径和原文摘要，忽略分包布局和每轮随机值。仅将此值、任务目标及环境一致的组用于对照。跨批截断的样本需另审。
- `confirmed`、`published`、`proof_passed` 和 `completed_with_proof` 分别为确认送达、已核对发布物、通过读取证明和有证明的完成轮数。`need_context` 不计入完成。`completed_seconds` 只统计核验完成轮的受理至发布耗时，使用最近秩 P50/P95，空组只返回 `n=0`。
- `flags` 记录监督、发送和时钟异常。`proof_and_observation` 仅统计有证明的完成轮中未发现这些异常的数量。`pauses` 是暂停事件数。原始 UI、外部提示、人工干预、输入范围和结论正确性仍需逐项复核。任务时间段可能重叠，连接器事件不能凭时间唯一归属某次调用。
