# 机具序列号匹配 + DuckDB MCP 数据服务

本目录做两件事：

1. **本地批处理**：用 DuckDB 把 `search.xlsx` 里的序列号与 1432 万行机具台账（`big` 表，来自 dongwang / qianhe）精确匹配，输出 `结果.xlsx`。不依赖 Python，双击 `run.bat` 即可。
2. **MCP 数据服务**：把 `match.duckdb` 通过 MCP（Streamable HTTP）暴露给远程 WeKnora，让智能体在对话里查数、统计、批量核对大文件。数据表不进知识库（1432 万行会被解析失败），知识库只放说明文档。

```
WeKnora 服务器
   │  Streamable HTTP + X-API-Key
   ▼
ngrok 固定域名隧道  https://<xxx>.ngrok-free.app/mcp
   │
   ▼
本机 Windows：mcp_server\server.py（只读 DuckDB）──► match.duckdb（big 表 14,320,797 行）
                                                   └─► inbox\ 待核对文件 ─► output\ 导出结果
```

---

## 1. 目录与文件清单

```
search pingtaifang\
├─ data\                   大表 CSV 放这里（dongwang.csv、qianhe.csv；同类新表也放这里）
├─ match.duckdb            数据库（big 表 1432 万行，约 1.7 GB；**不入库**，用 rebuild_big.bat 重建）
├─ import_big.sql          重建 big 表的 SQL（读 data\*.csv）
├─ rebuild_big.bat         双击：按 data\ 下的 CSV 重建 big 表（约 1~2 分钟）
├─ match.sql               本地匹配脚本（首次运行导入 big，每次 LEFT JOIN 小表）
├─ run.bat                 双击：读 search.xlsx 匹配，输出 结果.xlsx（约 20~60 秒）
├─ search.xlsx             本地批处理的小表（第一列/表头「序列号」）
├─ 结果.xlsx               本地批处理的输出
├─ tables\                任意结构的业务表放这里（xlsx / csv，每个文件 → match.duckdb 里一张独立表）
├─ import_tables.ps1      导入 tables\ 下所有 xlsx/csv（每文件一张表，自动记录 table_meta）
├─ import_tables.bat      双击入口（调 import_tables.ps1）
└─ mcp_server\
   ├─ server.py            MCP 服务本体（mcp 2.x，只读 DuckDB，10 个工具）
   ├─ requirements.txt     Python 依赖（mcp==2.4.0 / duckdb==2.0.1 / uvicorn==0.58.0）
   ├─ setup_env.bat        双击：建 .venv 并安装依赖（新机器只需跑一次）
   ├─ start_all.ps1        一键启动：起 server + 建隧道（ngrok 优先 → pinggy → cloudflared）+ 打印配置
   ├─ start_all.bat        双击入口（调 start_all.ps1）
   ├─ ngrok_domain.txt     ngrok 静态域名（一行，如 xxxx.ngrok-free.app）
   ├─ token.txt            MCP 认证 token（首次启动自动生成，改它即换 token）
   ├─ bin\                 ngrok.exe、cloudflared.exe（隧道客户端）
   ├─ inbox\               待核对文件放这里（可放多个）
   ├─ output\              导出结果（match_*.xlsx、export_sql 的导出）
   ├─ server.log / tunnel.log
   └─ README.md            侧重 MCP 服务本身的说明
```

> 拷给新机器时：`mcp_server\.venv` 不要拷（重新跑 setup_env.bat）；`match.duckdb` 必须带；`data\` 可带可不带（只影响以后重建）。
> 用 git 分发时：仓库只含代码与文档（详见 Step 0 和 `.gitignore`），数据文件与数据库需单独准备。
> 仓库根目录有 `.gitignore`（排除数据/密钥/运行产物）和 `.gitattributes`（`* -text`，防止 git 改坏 GBK 编码的 `.bat` 行尾）。

---

## 2. 环境要求

| 项 | 要求 | 用途 |
|---|---|---|
| 系统 | Windows 10 / 11 | 脚本为 bat + PowerShell |
| DuckDB CLI | 已安装且在 PATH（`duckdb --version` 能输出） | run.bat / rebuild_big.bat / server.py |
| Python | 3.10+（`python --version`） | mcp_server |
| ngrok 账号 | 已注册，领取免费静态域名 | 固定公网地址（推荐） |
| WeKnora | 空间 **Admin** 权限（能进「工具箱 → MCP 服务」） | 添加 MCP 服务 |
| 网络 | 本机可访问 pypi（装依赖）、可访问 ngrok/WeKnora | — |
| 可选 | Git for Windows | 仅备用 pinggy 隧道需要 |

---

## 3. 一次性配置步骤（新电脑 / 给别人配，按顺序照做）

### Step 0 从 git 克隆后的初始化（只需克隆仓库时）

仓库只存代码、脚本和文档；数据与大文件被 `.gitignore` 排除（约 3.5 GB），克隆后需自备：

| 缺失项 | 处理 |
|---|---|
| `match.duckdb` | 把 `data\dongwang.csv`、`data\qianhe.csv`（及同结构 CSV）放进 `data\`，双击 `rebuild_big.bat` 重建 |
| `tables\*.xlsx` | 业务表文件另外放进去，双击 `import_tables.bat` |
| `search.xlsx` / `结果.xlsx` | 按需放入；`run.bat` 需要 `search.xlsx`（表头要有「序列号」列） |
| `mcp_server\bin\ngrok.exe` | 按 Step 5 第 5 条下载 |
| `mcp_server\.venv` | 双击 `mcp_server\setup_env.bat` 重建 |
| `mcp_server\token.txt` | 首次启动自动生成；或设环境变量 `MCP_TOKEN` |
| `mcp_server\ngrok_domain.txt` | 按 Step 5 写入自己的 ngrok 静态域名 |

> 不提交：`match.duckdb`、`data\`、`tables\` 里的数据文件、`search.xlsx`/`结果.xlsx`、`.venv`、`bin\*.exe`、`inbox\`、`output\`、`*.log`、`token.txt`、`ngrok_domain.txt`、`.workbuddy\`。`token.txt` 是认证密钥，绝不能提交。

### Step 1 复制目录

把整个 `search pingtaifang\` 拷过去（建议放**不含中文和空格**的路径更省事，但中文路径已验证可用），排除 `mcp_server\.venv`。
确保存在：`match.duckdb`、`mcp_server\server.py`、`mcp_server\bin\ngrok.exe`（没有就按 Step 5 下载）。

### Step 2 装 DuckDB CLI

从 https://duckdb.org/docs/installation/ 下载 Windows CLI（`duckdb_cli-windows-amd64.zip`），解压出 `duckdb.exe`，放到 `C:\duckdb\` 并把该目录加入系统 PATH。
验证：新开 cmd 执行 `duckdb --version` 有输出。

### Step 3 装 Python 依赖

1. 安装 Python 3.10+，安装时勾选 **Add python.exe to PATH**。
2. 双击 `mcp_server\setup_env.bat`（创建 `.venv`、`pip install -r requirements.txt`）。
3. 验证：
   ```
   mcp_server\.venv\Scripts\python.exe -c "import mcp, duckdb, uvicorn; print('ok')"
   ```

### Step 4 准备数据库

- 已有 `match.duckdb` → 直接下一步。
- 没有 → 确保 `data\` 里有 `dongwang.csv`、`qianhe.csv`（及同类表），双击 `rebuild_big.bat`（约 1~2 分钟）。
- 验证：
  ```
  duckdb -readonly match.duckdb -c "SELECT source, count(*) FROM big GROUP BY 1 ORDER BY 2 DESC;"
  ```
  应输出 dongwang 12,750,899 / qianhe 1,569,898（合计 14,320,797）。

### Step 5 配 ngrok 固定域名

1. 登录 https://dashboard.ngrok.com ，复制 authtoken：https://dashboard.ngrok.com/get-started/your-authtoken
2. 在本目录执行（把 `<TOKEN>` 换成你的 authtoken）：
   ```
   mcp_server\bin\ngrok.exe config add-authtoken <TOKEN>
   ```
   成功后会在 `%LOCALAPPDATA%\ngrok\ngrok.yml` 生成配置。
3. 领免费静态域名：打开 https://dashboard.ngrok.com/domains → **Create domain / Claim one free static domain**，得到形如 `abc123.ngrok-free.app` 的域名。
4. 把**纯域名**（不带 `https://`、不带路径）写进 `mcp_server\ngrok_domain.txt`，一行即可：
   ```
   abc123.ngrok-free.app
   ```
5. 若 `mcp_server\bin\ngrok.exe` 不存在：下载
   https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip 解压到 `mcp_server\bin\`。
6. 验证：`mcp_server\bin\ngrok.exe config check`；一键验证隧道可等 Step 6 启动后看输出。

### Step 6 启动服务

双击 `mcp_server\start_all.bat`，窗口会依次打印：

```
[1/2] 启动 DuckDB MCP 服务 ...
[2/2] 建立公网隧道（ngrok 固定域名 abc123.ngrok-free.app）...
================ WeKnora MCP 服务配置 ================
MCP 地址 : https://abc123.ngrok-free.app/mcp
传输方式 : Streamable HTTP
认证方式 : API Key / Token，请求头名称 X-API-Key，密钥值填下面 Token
Token    : <token.txt 里的字符串>
超时     : 建议 120 秒
```

验证（任选）：

```bash
# 1) 无 token 应返回 401
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://abc123.ngrok-free.app/mcp \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# 2) 带 token 应返回 10 个工具
curl -s -X POST https://abc123.ngrok-free.app/mcp \
  -H "X-API-Key: <TOKEN>" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
```

> 启动后 python 与 ngrok 在后台运行，**关掉这个窗口不影响服务**；但电脑休眠/关机/断网服务就断。
> 隧道优先级：`ngrok`（配了 ngrok_domain.txt 时）→ `pinggy`（60 分钟过期）→ `cloudflared`（随机域名）。后两个只是兜底。

### Step 7 WeKnora 配置 MCP 服务

WeKnora → 左侧「工具箱」→「MCP 服务」→ 新建：

| 字段 | 填写 |
|---|---|
| 名称 | 如 `机具台账` |
| 传输类型 | **Streamable HTTP** |
| URL | `https://<你的域名>/mcp` |
| 认证方式 | **API Key / Token** |
| 请求头名称 | `X-API-Key`（若留空默认也是它，但建议显式填） |
| 密钥值 | `token.txt` 里的 Token（**不要**自己加 `Bearer ` 前缀） |
| 超时 | **120 秒**（默认 30 秒不够 `match_file` 跑大文件） |

保存 → 点「刷新 / 拉取工具」，应看到 10 个工具：`db_schema`、`preview_table`、`summary`、`lookup_vcode`、`find_duplicates`、`group_stats`、`run_sql`、`list_files`、`match_file`、`export_sql`。
全部启用；建议把 `run_sql`、`export_sql` 设为「调用需审批」。

> 排错：报 401 / `Failed to refresh MCP tools` 时先看 `mcp_server\server.log` 里的 `[auth] 401 auth='...' x-api-key='...'` 行，能看出对方发了什么头；最常见是把 Token 填到了「请求头名称」里而「密钥值」空着。

### Step 8 配置智能体

WeKnora → 智能体 → 新建/编辑：

1. 模式选 **智能推理（smart-reasoning）**（MCP 只在智能推理模式下运行）。
2. **MCP 服务** 勾选 Step 7 建的服务。
3. **知识库范围** 选「不使用知识库」（纯 MCP 场景；要放数据字典再选对应知识库）。
4. 需要多人用时把智能体**共享**给同事（见 4.5）。

### Step 9 开机自启（可选，一次配好永久生效）

ngrok 静态域名下 URL 不变，开机自启后**下次开机不用改任何配置**。

**方式 A：任务计划程序（管理员 PowerShell）**

先用 `mcp_server\start_bg.vbs`（已自带，隐藏窗口 + 设置 `MCP_NO_PAUSE=1`，不用手写一长串命令），再注册登录触发任务：

```powershell
$vbs = "C:\Users\ssaad\Desktop\workfile\search pingtaifang\mcp_server\start_bg.vbs"
$act = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""
$trg = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "WeKnora-DuckDB-MCP" -Action $act -Trigger $trg -Force
```

验证 / 管理：

```powershell
Start-ScheduledTask -TaskName "WeKnora-DuckDB-MCP"      # 立即触发一次
Get-ScheduledTask -TaskName "WeKnora-DuckDB-MCP" | Select-Object TaskName, State
Unregister-ScheduledTask -TaskName "WeKnora-DuckDB-MCP" -Confirm:$false   # 删除
```

> 不要用 `schtasks /Create ... /TR "... & ..."` 这种写法：cmd 风格参数解析会把 `&` 当成独立参数报「无效参数 - '&'」。用上面的 PowerShell cmdlet 或在「任务计划程序」GUI 里：触发器「登录时」、操作 `wscript.exe`、参数填 `"C:\...\mcp_server\start_bg.vbs"` 即可。

**方式 B：启动文件夹（不需要管理员）**

1. 在 `mcp_server\` 里右键 `start_bg.vbs` → 创建快捷方式；
2. `Win+R` 输入 `shell:startup` 回车，把**快捷方式**（不是 vbs 本体，本体要留在 mcp_server 目录）拖进去。

**说明**

- `MCP_NO_PAUSE=1` 让脚本不等待回车（脚本已支持）；`start_bg.vbs` 会自动设置。
- 自启后大约 10~20 秒服务可用；电脑必须开机联网、未休眠。
- 若 ngrok 地址没变，WeKnora 侧无需任何改动。

### Step 10 端到端验证

在 WeKnora 对话里对绑定了该 MCP 的智能体说：

```
总结一下台账情况
```
应调 `summary` 返回总行数 14,320,797、重复序列号 70,142 等。

```
核对 inbox 里的 xxx.xlsx
```
应调 `match_file` 返回输入/命中/未命中行数，并在本机 `mcp_server\output\` 生成 `match_xxx_<时间>.xlsx`。

---

## 4. 四个关键机制说明

### 4.1 URL 与开机自启

| 问题 | 说明 |
|---|---|
| URL 会变吗 | 用 **ngrok 固定域名**（`ngrok_domain.txt`）时**永远不变**，WeKnora 配一次即可。若回退到 pinggy（60 分钟过期）或 cloudflared（每次随机域名），重启后要去 WeKnora 改 URL，Token 不变 |
| 要手动启动吗 | 没配自启就双击 `mcp_server\start_all.bat`；配了 Step 9 的计划任务则**登录后自动启动**，零操作 |
| 电脑要求 | 必须开机、联网、未休眠；服务只在本机跑 |
| 另一种免改 URL 法 | 给启动脚本一个 WeKnora 地址 + API Key + MCP 服务 ID，启动后用 `PUT /api/v1/mcp-services/{id}` 自动回写新 URL（需二次开发，默认未启用） |

### 4.2 数据源：`data\` 文件夹

- 大表 CSV 统一放 `data\`：`dongwang.csv`、`qianhe.csv`，以后加同类表也丢这里。
- **新表要求**：与 dongwang/qianhe 列顺序一致
  `CODE,NAME,VCODE,CODE,NAME,CODE,NAME,VDEF1,VDEF19`（表头重复没关系），**UTF-8** 编码，CSV 格式（xlsx 先另存为 CSV）。
- 放好后双击 `rebuild_big.bat`（约 1~2 分钟）：
  - 读 `data\*.csv` 全量重建 `big` 表，`source` 自动取文件名小写（`xxx.csv` → `xxx`），`vcode_key = trim(VCODE)` 并建索引；
  - 在事务里执行，失败回滚，旧表不丢；
  - 不用重启 MCP 服务，下次查询即生效。
- 若 CSV 是 GBK：把 `import_big.sql` 里的 `encoding = 'utf-8'` 改成 `'gbk'` 再跑。
- 结构不同的表（不是机具台账）不要放进这里，放 `tables\`，见 4.3。

### 4.3 任意结构的业务表：`tables\` 文件夹

列结构和机具台账不同的表（订单、对账、库存、统计报表……）**不要放 `data\`**，放 `tables\`：

- 支持 **.xlsx**（读第一个 sheet）和 **.csv**（首行表头，UTF-8），列数、列名、类型随意；
- 放好后双击 `import_tables.bat`：每个文件导入成 `match.duckdb` 里的一张独立表，表名 = 文件名（转小写、空格和符号换成 `_`，中文保留；`订单明细.xlsx` → 表 `订单明细`）；
- 列类型由 DuckDB 自动识别：整数/小数/日期/文本；带前导 0 的编号、超长数字自动当文本或 HUGEINT，不会变科学计数法；
- 文件删掉或改名后再跑一次 `import_tables.bat`，旧表会自动移除（文件→表的映射记在 `table_meta` 表）；
- 导入后 **MCP 不用重启**。对话里：「有哪些表 / 看看有哪些数据」→ `db_schema` 列出所有业务表及列名类型；「看看订单明细前 5 行」→ `preview_table`；统计/筛选用 `run_sql`，大数据导出用 `export_sql`；
- 表名或列名含中文/空格时 SQL 里要用双引号，例如 `SELECT * FROM "订单明细"`；
- 多 sheet 的 xlsx 只导第一个 sheet，其他 sheet 另存为单独文件再导；
- 同名不同扩展名的两个文件会建成 `name` 和 `name_2`。

### 4.4 `inbox\` 多文件与对话模板

`mcp_server\inbox\` 可放 **多个** `.xlsx` / `.csv` 文件（也允许读项目根目录）。表头需含「序列号」列（默认按它匹配，可改）。

| 想干什么 | 对话里这么说 |
|---|---|
| 核对一个 | `帮我核对 inbox 里的 xxx.xlsx` |
| 核对多个 | `核对 inbox 里的 a.xlsx 和 b.xlsx`（或 `a.xlsx, b.xlsx`） |
| 核对 inbox 全部 | `核对 inbox 里所有文件` / `核对 inbox 全部`（工具参数 `*` 或 `all`） |
| 只要未命中清单 | `核对 xxx.xlsx，把未命中的导出来` |
| 列名不是「序列号」 | `核对 xxx.csv，按 VCODE 列匹配` |

- 每个文件返回：输入行数 / 命中行数 / 未命中行数 / 输入唯一序列号 / 未命中序列号数 + 前 N 个未命中示例；
- 完整结果（输入列 + 大表 9 列 + `source`）各导出一个：`mcp_server\output\match_<文件名>_<时间>.xlsx`；
- 一对多（一个序列号命中多条）全部保留；未命中行保留、大表字段为空、`source='未命中'`；
- 为什么不在聊天里传文件：WeKnora 把对话附件给模型时**最多保留前 500 行且 ≤32 KiB**（硬编码，无法调大）。23,000 行的表只能看到 494 行，所以走 inbox 文件工具。

**导出/返回大小约定**（防止塞爆模型上下文）：`run_sql` 最多 500 行回对话，`lookup_vcode` 默认 50、最多 200，`find_duplicates` 最多 200 组；要明细用 `match_file` 或 `export_sql` 落文件。

### 4.5 给别人用（多人）

| 场景 | 做法 |
|---|---|
| 同 WeKnora 空间同事 | 共享智能体即可，他们用同一个 MCP 地址；数据权限= 能问的人都能查到整张台账，导出文件只落在你电脑 `output\`，要给他们得手动发 |
| 文件怎么到 inbox | ① 局域网共享 / 企业微信微盘 / 网盘同步到 `mcp_server\inbox`；② 发给你，你放进去；③ 加「方案 B」桥接工具：他们在对话里直接上传 xlsx，MCP 用 WeKnora API 拉原文件再核对（需 WeKnora 地址 + API Key，需开发） |
| 7×24 稳定 | 找一台常开机器部署同一套（拷目录、setup_env、配 token/ngrok、start_all），或把 `match.duckdb` + server.py 放到能公网访问的服务器/容器（需管理员配合） |
| 并发 | 短连接只读，多人同时查小结果没问题；别多人同时跑几十万行 `match_file`；默认导出文件名带时间戳，不会互相覆盖 |

---

## 5. 日常使用

### 5.1 本地批处理（run.bat）

1. 把待查序列号放进 `search.xlsx`（表头必须叫「序列号」，可多列）；
2. 保存并关闭 Excel（开着会被锁）；
3. 双击 `run.bat` → 约 20~60 秒 → `结果.xlsx`；
4. 控制台摘要：`rows_in_tusn / rows_out / hit_dongwang / hit_qianhe / not_matched`。

### 5.2 MCP 工具（10 个）

| 工具 | 作用 |
|---|---|
| `db_schema` | 表结构 + 字段中文含义 + 总行数；同时列出 `tables\` 导入的所有业务表（表名、列名类型、行数） |
| `preview_table(table, limit)` | 预览任意表（`big` 或业务表）：列名类型 + 前 N 行样例 |
| `summary` | 总览：各平台行数、唯一序列号、重复数、状态分布 |
| `lookup_vcode(vcodes)` | 按序列号精确查（最多 200 个，逗号/空格/换行分隔） |
| `find_duplicates(limit, source)` | 重复序列号分析（条数/型号/拓展方/平台/状态） |
| `group_stats(dimension, source, top_n)` | 按 平台/渠道/型号/厂商代码/拓展方/状态 分组计数 |
| `run_sql(sql, limit)` | 只读 SELECT，强制 LIMIT（默认 200，最大 500），20 秒超时 |
| `list_files()` | 列出可读目录的 .xlsx / .csv |
| `match_file(filename, key_column, out_name, sample)` | 批量核对文件（单文件/多文件/`*`），只回统计，完整结果导出 `output\` |
| `export_sql(sql, out_name, limit)` | 任意 SELECT 结果导出 xlsx（默认≤20 万行，最大 50 万），只回路径+预览 |

### 5.3 字段含义

| 列 | 含义 |
|---|---|
| `CODE` / `NAME` | 渠道代码 / 渠道名称 |
| `VCODE` | 序列号（`vcode_key` = 去前后空格，建了索引，匹配用它） |
| `CODE2` / `NAME2` | 厂商代码 / **型号** |
| `CODE3` / `NAME3` | 代理商代码 / **拓展方名称** |
| `VDEF1` | 机具状态（新机不可用 / 已出机 / 已回旧机） |
| `VDEF19` | 备用字段 |
| `source` | 来源平台：`dongwang`（东望）/ `qianhe`（钱盒） |

台账规模：14,320,797 行；唯一序列号 14,250,655；重复序列号 70,142 个（每个恰好 2 条，两型号）；跨表重复 0。

---

## 6. 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| WeKnora `Failed to refresh MCP tools` / 401 | Token 填错位置或头不对 | 看 `server.log` 的 `[auth] 401 auth='..' x-api-key='..'`；「请求头名称」填 `X-API-Key`，「密钥值」填 Token |
| 刷新超时 / 502 | 隧道断了或 URL 过期 | 重新 `start_all.bat`；用 ngrok 固定域名可避免；确认 `ngrok.exe` 进程在 |
| `ngrok` 起不来 | 没配 authtoken / 域名写错 / 代理环境变量 | `bin\ngrok.exe config add-authtoken <TOKEN>`；`ngrok_domain.txt` 只写域名（`.ngrok-free.app` 或 `.ngrok-free.dev` 都支持）；若日志出现 `ERR_NGROK_9009`，是系统有 `HTTP_PROXY/HTTPS_PROXY`（ngrok 免费版不允许走代理），`start_all.ps1` 已自动清除，手工运行时先 `set HTTP_PROXY=` `set HTTPS_PROXY=`；看 `tunnel.log` / `tunnel.err.log` |
| `match_file` 超时 | WeKnora 超时设太短 | MCP 服务超时改 120 秒 |
| 业务表对话里看不到 | 没导入 / 表名记错 | 双击 `import_tables.bat` 看输出的表名；对话问「有哪些表」让 `db_schema` 列出来 |
| `import_tables.bat` 某个文件 `[失败]` | 文件被 Excel 占用 / 不是标准 xlsx / 纯空表 | 关掉 Excel 再跑；确认第一个 sheet 有表头；看 `[失败]` 上面那行报错 |
| `match_file` 报无列「序列号」 | 表头名不同 | 改表头，或让它传 `key_column` |
| 对话只看到前 500 行 | 聊天附件截断 | 不要把文件发在对话里，放 `inbox\` 用 `match_file` |
| 导入报 unicode 错 | CSV 不是 UTF-8 | 另存为 UTF-8，或把 `import_big.sql` 的 `encoding` 改 `'gbk'` |
| 重建/匹配时 MCP 报打开数据库失败 | 写库时只读打开冲突 | 等重建结束重试；不要同时跑 |
| 输出了旧数据 | `big` 没重建 | 改 `data\` 后必须双击 `rebuild_big.bat` |
| `run.bat` 一闪而过 | 出错没停住 | 目录地址栏输 `cmd` 回车，再敲 `run.bat` 看报错；或删 `match.duckdb` 重来 |

修改 `run.bat` 注意：**GBK 编码 + CRLF 行尾**（UTF-8 会让 cmd 解析中文行失败）。`start_all.ps1` 需要 **UTF-8 带 BOM**。

---

## 7. 安全

- 地址在公网，**必须保留 Token**；`token.txt` 泄露就改内容并重启服务（`start_all.bat`）。
- 服务对 DuckDB 只读打开；`run_sql` / `export_sql` 仅允许单条 `SELECT` / `WITH`，拦截 `ATTACH/COPY/DROP/PRAGMA/INSTALL` 等，`run_sql` 最大 500 行、`export_sql` 最大 50 万行。
- 文件工具只能读：项目根目录、`mcp_server\inbox`；只能写 `mcp_server\output`。
- ngrok 免费版带宽/请求数有限制；仅内部使用，勿公开分享。

---

## 8. 给 AI 的完整配置指令（可直接复制）

> 把下面整段连同本目录一起交给另一个 AI，它就能照做把环境配起来。

```
你在一台 Windows 10/11 电脑上配置「机具序列号匹配 + DuckDB MCP 服务」项目，项目根目录记为 <ROOT>（本文件所在目录）。
按下面顺序执行，每步做完用给出的命令验证；失败先看对应日志再重试：

1) 检查前置：`duckdb --version`、`python --version`（>=3.10）；缺 DuckDB CLI 就下载 duckdb_cli-windows-amd64.zip 把 duckdb.exe 放进 C:\duckdb 并加入 PATH；缺 Python 就装 3.10+ 并勾 Add to PATH。
2) 装依赖：双击或在 cmd 运行 `<ROOT>\mcp_server\setup_env.bat`（建 .venv 并 pip install -r requirements.txt，依赖为 mcp==2.4.0 duckdb==2.0.1 uvicorn==0.58.0）。
   验证：`<ROOT>\mcp_server\.venv\Scripts\python.exe -c "import mcp, duckdb, uvicorn; print('ok')"`
3) 数据库：若 `<ROOT>\match.duckdb` 存在跳过；否则确保 `<ROOT>\data\dongwang.csv`、`qianhe.csv` 存在，双击 `<ROOT>\rebuild_big.bat`（约 1-2 分钟）。
   验证：`duckdb -readonly <ROOT>\match.duckdb -c "SELECT count(*) FROM big;"` 应为 14320797。
4) ngrok 固定域名（用户需提供 authtoken 和已在 dashboard 领取的静态域名）：
   `<ROOT>\mcp_server\bin\ngrok.exe config add-authtoken <TOKEN>`
   把纯域名 `xxxx.ngrok-free.app` 写入 `<ROOT>\mcp_server\ngrok_domain.txt`（一行，不带 https://）。
   验证：`<ROOT>\mcp_server\bin\ngrok.exe config check`
5) 启动：运行 `<ROOT>\mcp_server\start_all.bat`，记下窗口打印的 MCP 地址（https://<域名>/mcp）和 token（也在 `<ROOT>\mcp_server\token.txt`）。
   验证：`curl -s -o - -w "\n%{http_code}\n" -X POST https://<域名>/mcp -H "X-API-Key: <TOKEN>" -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/list\"}"`，应 200 且列出 10 个工具（db_schema, preview_table, summary, lookup_vcode, find_duplicates, group_stats, run_sql, list_files, match_file, export_sql）；无 token 应 401。
6) 开机自启（可选，管理员 PowerShell）：先确认 `<ROOT>\mcp_server\start_bg.vbs` 存在，再注册登录任务：
   $vbs = "<ROOT>\mcp_server\start_bg.vbs"; $act = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""; $trg = New-ScheduledTaskTrigger -AtLogOn; Register-ScheduledTask -TaskName "WeKnora-DuckDB-MCP" -Action $act -Trigger $trg -Force
   （不要用 schtasks /Create /TR "... & ..."，cmd 风格解析会报「无效参数 '&'」；不想用管理员也可把 start_bg.vbs 的快捷方式放进 shell:startup）
7) WeKnora（需空间 Admin）：工具箱 → MCP 服务 → 新建：传输 Streamable HTTP；URL `https://<域名>/mcp`；认证 API Key/Token；请求头名称 `X-API-Key`；密钥值 `<TOKEN>`；超时 120 秒。保存后刷新工具应为 10 个，全部启用，run_sql/export_sql 设为需审批。
   任意结构的业务表：把 xlsx/csv 放进 `<ROOT>\tables\`，双击 `<ROOT>\import_tables.bat`（导入后无需重启 MCP；db_schema 会自动列出这些表及列名类型）。
8) 智能体：模式选「智能推理」，勾选该 MCP 服务，知识库范围「不使用知识库」，共享给使用者。
9) 验证：对话说「总结一下台账情况」应返回 14,320,797 行；把 xlsx 放进 `<ROOT>\mcp_server\inbox\` 后说「核对 inbox 里的 <文件名>」应返回统计并在 `<ROOT>\mcp_server\output\` 生成 match_*.xlsx。

注意：run.bat / rebuild_big.bat / setup_env.bat 是 GBK+CRLF；start_all.ps1 / import_tables.ps1 是 UTF-8 带 BOM；不要在对话里上传大表（附件最多 500 行/32KiB），一律放 inbox 走 match_file。
```
