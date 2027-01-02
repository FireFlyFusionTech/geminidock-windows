# Antigravity Agent 工具与本机授权

[接入架构](ARCHITECTURE.md) · [新建试验](M6-OPERATIONS.md#初次部署) · [故障处理](M6-OPERATIONS.md#应急处置和回滚)

本页适用于通过[工作区配置](https://antigravity.google/docs/mcp/)接入的真实宿主。`dispatch` 和 `followup` 会让 Gemini App 处理实际任务并消耗额度。`gd-silent-mcp --profile` 使用[模拟库](../README.md)，不能用于真机验收。

## 交给 Agent 的操作规则

> 只在指定工作区使用 geminidock-silent 的 dispatch、followup、status。每项业务请求首次调用前固定 request_id 和完整参数。按原样提交一次，先记录 task_id 和 conv_id。等待期间可以继续其他独立工作。超时、取消或重连时先按原键查 status。禁止改键重试、改写提示绕过去重或自动新开会话替代追问。
>
> 新会话用 dispatch。同会话追问必须先查最近成功轮，确认 can_followup 为 true。followup 复用原项目目录和 conv_id，parent_task_id 填最近完成的 task_id，另用新的 request_id。不要从窗口标题、当前可见卡片或会话顺序猜测目标。
>
> 只在单查 status 为 done 时引用经验证的 result、result_path 和 artifacts。遇到 blocked、REVIEW、请求冲突、授权或文件异常，暂停写入。若 delivery 为 UNKNOWN，只查原任务，不得再次发起写请求。异常时报告任务 ID、stage、delivery、reason_code 和 next_action，由本机操作者处理。禁止自行操作窗口、解除暂停、修改配置、删除数据库或清空草稿。

工作区中实际出现的名称形如 `mcp_geminidock-silent_dispatch`。若工具尚未发现，先等待 MCP 加载并另发一轮只读请求。只接受本服务的预期工具，切勿因缺工具改用终端操控 Gemini。

## 三个工具

| 工具 | 最小参数 | 注意事项 |
|---|---|---|
| `dispatch` | `request_id`、`dir`、`brief_text` | 新会话。`dir` 是本机登记项目的绝对目录 |
| `followup` | `request_id`、`dir`、`conv_id`、`parent_task_id`、`text` | 已绑定的同项目会话且父轮仍为最新，不允许跨项目引用 |
| `status` | `{}` 列活动与阻塞任务。单查只填 `request_id` 或 `task_id` 之一 | 列表可加 `all=true`、`limit` 和 `offset`。单查已完成任务时重新核对发布文件 |

- 写请求键为 8 至 128 位英文字母、数字、下划线、点或短横线。可选 `inputs` 是项目相对路径数组，`outputs` 是含 `path`、`kind` 及仅适用于 JSON 的可选 `required_keys` 的数组。输出类型支持 `json`、`text` 和 `markdown`。真实页面拼装后的完整提示限单行 1,600 个字符。大内容用已声明输入文件传递。
- 默认 `background=true`，返回受理状态。若显式设为 `false`，`wait_seconds` 取 1 至 120 秒，默认 30 秒。任务自身 `timeout_min` 默认 15 分钟。等待结束不会撤回任务。`running` 时遵循 `poll_after_ms`。`status` 本身不发消息，MCP 新进程启动可能唤醒已有且未暂停的任务。
- 单一请求键命中相同业务参数时返回旧任务。不同参数会被本机授权或 `IDEMPOTENCY_CONFLICT` 阻止。未决或 24 小时内的同意图换键会触发 `POSSIBLE_DUPLICATE`。这只覆盖同一状态库中可确定相同的意图，无法判断任意改写是否语义等价。
- 结果存在 `<项目>/.gemini-task/<task_id>/`，含 `result.md`、`manifest.json` 和 `files/`。需要上一轮文件时显式声明 `.gemini-task/<祖先任务 ID>/files/<文件名>`，执行器核对父链和摘要。`gemini-work` 是交换目录，禁止把未发布文件当交付结果。

## 人工批准单次业务请求

本机操作者负责安装、授权、暂停和回退，MCP 不暴露管理命令。`$py`、`@setup`、`$trial` 和 `$a` 取自相应工作区的部署步骤。下面的示例仅用于另建的普通对照工作区。固定样本试验使用专用工作区。

```powershell
$file = Join-Path $trial 'admin\review.json'
@{
    request_id = 'sample-' + [guid]::NewGuid().ToString('N')
    dir = $a
    brief_text = '请记住代号 EXAMPLE-73，结果第一行只写已记住。'
    background = $true
} | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $file -Encoding utf8
Get-Content -LiteralPath $file
& $py @setup approve $trial --tool dispatch --request $file
```

仅将经审核的 JSON 参数交给 Agent，要求用指定工具调用一次。默认本机一次只批准一个请求，330 秒过期。授权绑定安装 ID、请求键和解析后的参数摘要，允许改变 `background` 与 `wait_seconds`。过期后可继续查状态，重放写请求需要有效授权。追问按上表生成新参数，再用 `--tool followup` 批准。

M6 在批准时固定声明输入的内容摘要，首次受理和实际发送前复核。已有活动任务时拒绝用其他键覆盖批准或入队。多文件模式由[本机作业命令](REPO-OPERATIONS.md)生成 `bundle`、输入和输出契约，Agent 应原样提交。单查的 `file_evidence` 表示当前证据。文件已交付后还要在本机执行 `collect`，遇到 `NEED_CONTEXT` 由操作者选择补充资料。

```powershell
& $py @setup revoke $trial
& $py @setup doctor $trial
```

[授权检查](../src/host.py)和[安装器](../src/setup.py)按工作区限制请求。撤销后，已经入队的任务仍有记录。M6 的[写入前检查](../src/witness.py)还要求原请求摘要、当前观察期和目录身份全部匹配。撤销或替换批准会阻止该任务继续写界面，不会撤回已发送的消息。M6 不接受 `--allow-registered-projects`。

## 准备官方 CLI

只有需要 ACP 的试验才准备官方 CLI。日常使用桌面宿主可以跳过。使用来自[官方渠道](https://antigravity.google/docs/getting-started/?app=antigravity&tab=cli)的 Windows `agy.exe`，先核对发布版本和来源，再验证签名并固定本次副本的摘要。ACP 客户端（`tests/functional/agy_session.py`）每次启动前都会核对该摘要。不要复制令牌、用户配置或会话数据。

```powershell
$exe = (Resolve-Path -LiteralPath (Read-Host '输入已核验的官方 agy.exe 绝对路径')).Path
$version = (Read-Host '输入已核验的 CLI 版本号').Trim()
$signature = Get-AuthenticodeSignature -LiteralPath $exe
if (!$version -or $signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Google LLC') {
    throw '请核对官方 CLI 版本和签名'
}
$dest = Join-Path $trial 'admin\agy.exe'
$spec = Join-Path $trial 'admin\cli-manifest.json'
if ((Test-Path -LiteralPath $dest) -or (Test-Path -LiteralPath $spec)) {
    throw '试验目录已有 CLI 或清单，请保留原文件'
}
$sha = (Get-FileHash -LiteralPath $exe -Algorithm SHA512).Hash.ToLowerInvariant()
[IO.File]::Copy($exe, $dest, $false)
if ((Get-FileHash -LiteralPath $dest -Algorithm SHA512).Hash -ne $sha) {
    throw '试验副本与原文件不一致'
}
@{version=$version; sha512=$sha} | ConvertTo-Json | Set-Content -LiteralPath $spec -Encoding utf8NoBOM
```

## 注册与回滚检查

- 先确认没有其他 Gemini 写入者。安装器只检查当前工作区中已知的冲突名称。备份在 `admin/backups/<安装 ID>` 内，已有原文件时保存 `before.bin`，原文件缺失时用 `receipt.json` 记录。备份可能包含明文凭据。
- `doctor` 显示注册、队列暂停和执行器登记。崩溃后还要比对任务 ID、PID、执行代次与 `run-*`。`evidence/agent.jsonl`、`calls-*`、`wire-*` 分别记录 ACP 会话、业务调用和协议事件。
- `exact=true` 表示恢复了原字节或原缺失状态。遇到无关配置增量，安装器保留增量并只移除匹配的服务。若本服务条目或备份被改动，保留当前文件和回执，先人工比对。具体步骤见 [M6 应急与回滚](M6-OPERATIONS.md#应急处置和回滚)。
