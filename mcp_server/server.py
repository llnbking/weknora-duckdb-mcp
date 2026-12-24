#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
WeKnora × 本地 DuckDB MCP 服务（通用内核）
------------------------------------------------------------------
把本地 DuckDB 数据库只读暴露为 MCP（Streamable HTTP，端点 /mcp），
让 WeKnora 等智能体在对话里查表、统计、批量核对文件、导出 xlsx。

- 传输：Streamable HTTP，POST /mcp
- 认证：Bearer token / X-API-Key（环境变量 MCP_TOKEN 或同目录 token.txt；没有则自动生成）
- 数据源：默认上级目录 match.duckdb（可用 MCP_DB 指定任意 .duckdb 文件），只读打开

通用工具（内核自带，6 个）：
    db_schema / preview_table / run_sql / export_sql / list_files / match_file

业务示例插件（business/ 目录，默认 machine_ledger）：
    business/machine_ledger.py 在检测到 big 表时注册 4 个机具台账工具：
    summary / lookup_vcode / find_duplicates / group_stats
    可用环境变量 MCP_BUSINESS=off 关闭，或 = 我的插件名（多个用逗号分隔）加载自己的插件。
"""
from __future__ import annotations

import importlib.util
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import duckdb
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

# ------------------------- 配置区 -------------------------
BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
DB_PATH = Path(os.environ.get("MCP_DB", str(PROJECT_DIR / "match.duckdb")))
TOKEN_FILE = BASE_DIR / "token.txt"
HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MCP_PORT", "8765"))
QUERY_TIMEOUT = float(os.environ.get("MCP_QUERY_TIMEOUT", "20"))  # 秒，单次查询上限
MAX_ROWS = 200      # 每个工具最多返回行数
MAX_CELL = 200      # 单元格最大字符数
CACHE_TTL = 600     # 统计类结果缓存秒数

# 文件工具允许读取的目录（防止模型乱读本机文件）；导出文件写到 OUT_DIR
READ_DIRS = [PROJECT_DIR, BASE_DIR / "inbox"]
OUT_DIR = BASE_DIR / "output"

# 业务插件：默认加载 machine_ledger；设 MCP_BUSINESS=off / none 可关闭
BUSINESS_DIR = BASE_DIR / "business"
_env_biz = os.environ.get("MCP_BUSINESS", "machine_ledger").strip()
BUSINESS_MODULES = [] if _env_biz.lower() in ("", "off", "none", "0") else [
    x.strip() for x in _env_biz.split(",") if x.strip()
]
# ---------------------------------------------------------


def _load_token() -> str:
    t = (os.environ.get("MCP_TOKEN") or "").strip()
    if t:
        return t
    if TOKEN_FILE.exists():
        t = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if t:
            return t
    t = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(t, encoding="utf-8")
    return t


TOKEN = _load_token()


# ------------------------- 查询层 -------------------------
class QueryError(Exception):
    pass


def run_query(sql: str, params: list | None = None, timeout: float = QUERY_TIMEOUT):
    """短连接只读查询：打开 -> 执行 -> 关闭，避免长期占锁。"""
    if not DB_PATH.exists():
        raise QueryError(f"数据库文件不存在: {DB_PATH}")
    try:
        con = duckdb.connect(str(DB_PATH), read_only=True)
    except duckdb.Error as e:
        raise QueryError(f"打开数据库失败（可能正在被写入程序占用，稍后重试）: {e}")
    timer = threading.Timer(timeout, con.interrupt)
    timer.start()
    try:
        cur = con.execute(sql, params or [])
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
    except duckdb.InterruptException:
        raise QueryError(f"查询超过 {timeout:.0f} 秒被中断，请缩小范围")
    except duckdb.Error as e:
        raise QueryError(f"SQL 执行失败: {e}")
    finally:
        timer.cancel()
        con.close()
    return cols, rows


_CACHE: dict = {}


def cached(key: str, fn, ttl: float = CACHE_TTL):
    now = time.time()
    hit = _CACHE.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    val = fn()
    _CACHE[key] = (now, val)
    return val


def _fmt(v) -> str:
    if v is None:
        return ""
    s = str(v).replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    if len(s) > MAX_CELL:
        s = s[:MAX_CELL] + "…"
    return s


def to_md(cols, rows, note: str = "") -> str:
    out = ["| " + " | ".join(_fmt(c) for c in cols) + " |",
           "| " + " | ".join(["---"] * len(cols)) + " |"]
    for r in rows:
        out.append("| " + " | ".join(_fmt(v) for v in r) + " |")
    if note:
        out.append("")
        out.append(note)
    return "\n".join(out)


# ------------------------- MCP 服务 -------------------------
BASE_INSTRUCTIONS = """\
本服务通过 DuckDB 对本地数据库文件做只读查询，供你在对话里查数、统计、批量核对文件。

通用规则：
1. 开始前先调 db_schema 看库里的表、列和行数；再看具体表的列前用 preview_table。
2. 小结果集用 run_sql（只允许 SELECT / WITH，单条语句，最多 500 行，20 秒超时）。
3. 需要完整明细或上百上千行结果时用 export_sql 导出 xlsx，只把文件路径和统计告诉用户，不要用 run_sql 拉明细。
4. 用户要核对整份 xlsx/csv 文件（几千到几十万行）时用 match_file（先用 list_files 找文件名）：
   它会批量 JOIN 并导出结果，只返回统计；不要让用户把大表贴进对话，也不要逐条查询。
5. 表名或列名含中文、空格时，SQL 里用双引号，如 "订单明细"。
6. 文件工具只能读项目根目录和 mcp_server/inbox 目录，导出文件写到 mcp_server/output 目录。
7. 不要编造数据；查不到就说查不到，并贴出用到的 SQL 或筛选条件。
"""

mcp = MCPServer(
    name="weknora-duckdb-mcp",
    instructions=BASE_INSTRUCTIONS,
)

# 由插件填充：表名 -> 额外说明（拼在 db_schema 对应表后面）
_TABLE_DOCS: dict[str, str] = {}
# 插件注册的预热函数（启动时后台跑一次，避免首次调用超时）
_WARMUPS: list = []


# ------------------------- 插件加载 -------------------------
def _load_business_plugins() -> None:
    extra_instructions: list[str] = []
    for mod_name in BUSINESS_MODULES:
        path = BUSINESS_DIR / f"{mod_name}.py"
        if not path.exists():
            print(f"[business] 跳过插件 {mod_name}：找不到 {path}", flush=True)
            continue
        spec = importlib.util.spec_from_file_location(f"business_{mod_name}", path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        try:
            spec.loader.exec_module(mod)
            api = SimpleNamespace(
                run_query=run_query, to_md=to_md, cached=cached,
                QueryError=QueryError, MAX_ROWS=MAX_ROWS,
            )
            info = mod.register(mcp, api)
        except Exception as e:  # 插件挂了不能拖垮内核
            print(f"[business] 插件 {mod_name} 加载失败，已跳过: {e}", flush=True)
            continue
        if not info:
            print(f"[business] 插件 {mod_name} 不适用当前数据库（如无 big 表），已跳过", flush=True)
            continue
        _TABLE_DOCS.update(info.get("table_docs") or {})
        extra_instructions.append(info.get("instructions") or "")
        if info.get("warmup"):
            _WARMUPS.append(info["warmup"])
        print(f"[business] 已加载插件 {mod_name}（{info.get('name', mod_name)}）", flush=True)
    if extra_instructions:
        # instructions 属性只读，改底层 lowlevel server 的说明
        mcp._lowlevel_server.instructions = (
            BASE_INSTRUCTIONS + "\n" + "\n".join(x for x in extra_instructions if x)
        )


_load_business_plugins()


# ------------------------- 通用工具（6 个）-------------------------
@mcp.tool(description=(
    "查看数据库里有哪些表、每张表的列名/类型/行数，以及来源文件（如从 tables 目录导入）。"
    "开始任何查询前先调这个；表名和列名以它的输出为准。"
))
def db_schema() -> str:
    try:
        _, tbls = run_query(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' ORDER BY 1"
        )
    except QueryError as e:
        return f"查询失败：{e}"
    # table_meta 是导入脚本的内部表格，不展示
    names = [r[0] for r in tbls if r[0] != "table_meta"]
    if not names:
        return "数据库里还没有表。把 xlsx/csv 放进 tables\\ 后运行 import_tables.bat。"

    meta: dict[str, tuple] = {}
    try:
        _, mrows = run_query("SELECT table_name, rows, source_file FROM table_meta")
        meta = {r[0]: (r[1], r[2]) for r in mrows}
    except QueryError:
        pass

    lines = ["## 数据库表清单", ""]
    for name in names:
        try:
            _, cols = run_query(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                [name],
            )
            _, cnt = run_query(f"SELECT count(*) FROM {_qident(name)}")
        except QueryError as e:
            lines.append(f"### {name}（读取失败：{e}）")
            continue
        n = cnt[0][0]
        src = meta.get(name)
        title = f"### {name}（{n:,} 行"
        if src and src[1]:
            title += f"，来源 {src[1]}"
        title += "）"
        lines.append(title)
        lines.append("列：" + "，".join(f"{c[0]}({c[1]})" for c in cols))
        doc = _TABLE_DOCS.get(name)
        if doc:
            lines.append(doc)
        lines.append("")

    lines.append(
        "查询方式：preview_table 看样例；run_sql 写 SELECT（表名/列名含中文或空格用双引号）；"
        "export_sql 导出完整结果；match_file 批量核对文件。"
    )
    return "\n".join(lines)


@mcp.tool(description=(
    "预览一张表：返回总行数、列名与类型、前 limit 行样例。"
    "table 填 db_schema 里列出的表名；写 run_sql 前先用它看清列名和数据长什么样。"
))
def preview_table(table: str, limit: int = 10) -> str:
    try:
        t = (table or "").strip().strip('"')
        if not t:
            return "请提供表名。"
        _, ex = run_query(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' AND table_name = ?", [t]
        )
        if ex[0][0] == 0:
            _, names = run_query(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' ORDER BY 1"
            )
            return f"没有表「{t}」。现有表：{', '.join(str(r[0]) for r in names)}"
        limit = max(1, min(int(limit), 50))
        q = _qident(t)
        _, cnt = run_query(f"SELECT count(*) FROM {q}")
        _, cols = run_query(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position", [t]
        )
        c, rows = run_query(f"SELECT * FROM {q} LIMIT {limit + 1}")
        trunc = len(rows) > limit
        if trunc:
            rows = rows[:limit]
        head = (
            f"表 {t}，共 {cnt[0][0]:,} 行。\n列："
            + "，".join(f"{x[0]}({x[1]})" for x in cols)
        )
        note = f"前 {len(rows)} 行样例" + ("（结果已截断）" if trunc else "")
        return head + "\n\n" + to_md(c, rows, note)
    except QueryError as e:
        return f"查询失败：{e}"


_FORBIDDEN = re.compile(
    r"\b(attach|detach|copy|install|load|pragma|export|import|create|insert|update|"
    r"delete|drop|alter|call|set|checkpoint|vacuum|use|grant|revoke|begin|commit|rollback)\b",
    re.I,
)


def _check_select(q: str) -> str:
    if not q:
        return "SQL 为空。"
    if not re.match(r"^(select|with)\b", q, re.I):
        return "只允许 SELECT 或 WITH 查询。"
    if ";" in q:
        return "只允许单条语句，不要包含分号。"
    m = _FORBIDDEN.search(q)
    if m:
        return f"SQL 含禁止的关键字：{m.group(1)}。只允许只读查询。"
    return ""


@mcp.tool(description=(
    "执行自定义只读 SQL（仅 SELECT / WITH，单条语句）。"
    "表名和列名以 db_schema 为准；表名/列名含中文或空格用双引号。"
    "最多返回 limit 行（默认 200，最大 500），单次查询 20 秒超时。"
    "只用于小结果集；完整清单/大结果用 export_sql。"
))
def run_sql(sql: str, limit: int = 200) -> str:
    try:
        q = (sql or "").strip().rstrip(";").strip()
        err = _check_select(q)
        if err:
            return err
        limit = max(1, min(int(limit), 500))
        wrapped = f"SELECT * FROM ({q}) AS _sub LIMIT {limit + 1}"
        cols, rows = run_query(wrapped, timeout=min(QUERY_TIMEOUT, 20))
        truncated = len(rows) > limit
        if truncated:
            rows = rows[:limit]
        note = f"返回 {len(rows)} 行。" + (f" 结果超过 {limit} 行已截断。" if truncated else "")
        return to_md(cols, rows, note)
    except QueryError as e:
        return f"查询失败：{e}"


# ------------------------- 文件级工具：批量核对 / 导出 -------------------------
def _qident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _open_ro():
    if not DB_PATH.exists():
        raise QueryError(f"数据库文件不存在: {DB_PATH}")
    try:
        con = duckdb.connect(str(DB_PATH), read_only=True)
        con.execute("LOAD excel")
        return con
    except duckdb.Error as e:
        raise QueryError(f"打开数据库失败（可能正在被写入程序占用）: {e}")


def _resolve_read(name: str) -> Path:
    if not name or not str(name).strip():
        raise QueryError("请提供文件名")
    raw = Path(str(name).strip().strip('"'))
    cands = [raw] if raw.is_absolute() else [d / raw for d in READ_DIRS]
    for c in cands:
        if c.exists() and c.is_file():
            rp = c.resolve()
            for d in READ_DIRS:
                try:
                    rp.relative_to(d.resolve())
                    return rp
                except ValueError:
                    pass
            raise QueryError("路径不在允许目录内")
    raise QueryError(
        f"文件不存在: {name}。可读取目录: {', '.join(str(d) for d in READ_DIRS)}"
    )


def _out_path(out_name: str, default_prefix: str) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    nm = (out_name or "").strip().strip('"')
    if not nm:
        nm = f"{default_prefix}_{time.strftime('%Y%m%d_%H%M%S')}.xlsx"
    nm = re.sub(r'[\\/:*?"<>|]+', "_", nm)
    if not nm.lower().endswith(".xlsx"):
        nm += ".xlsx"
    return OUT_DIR / nm


@mcp.tool(description=(
    "列出本机允许读取的目录里有哪些 .xlsx / .csv 文件（含大小、修改时间）。"
    "调用 match_file 前用它确认文件名。"
))
def list_files() -> str:
    rows = []
    for d in READ_DIRS:
        if not d.exists():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix.lower() in (".xlsx", ".csv") and not p.name.startswith("~$"):
                st = p.stat()
                rows.append((
                    str(d), p.name,
                    f"{st.st_size / 1024:,.0f} KB",
                    time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                ))
    if not rows:
        return "允许目录里没有 .xlsx / .csv 文件。"
    return to_md(["目录", "文件", "大小", "修改时间"], rows)


def _resolve_read_many(spec: str) -> list[Path]:
    """filename 支持：单个文件名、逗号/分号分隔多个、* / all / inbox 表示 inbox 下全部文件。"""
    s = (spec or "").strip().strip('"')
    if s.lower() in ("*", "all", "inbox", "全部"):
        d = BASE_DIR / "inbox"
        if not d.exists():
            return []
        return sorted(
            p for p in d.iterdir()
            if p.is_file() and p.suffix.lower() in (".xlsx", ".csv") and not p.name.startswith("~$")
        )
    parts = [x.strip().strip('"') for x in re.split(r"[,，;；\n]+", s) if x.strip()]
    if not parts:
        raise QueryError("请提供文件名")
    return [_resolve_read(x) for x in parts]


def _match_one(path: Path, table: str, key_column: str, table_key_column: str,
               out_name: str, sample: int) -> str:
    suf = path.suffix.lower()
    if suf not in (".xlsx", ".csv"):
        return f"文件: {path.name}\n只支持 .xlsx 和 .csv 文件。"
    con = _open_ro()
    try:
        # ---- 目标表与键列校验 ----
        if not table:
            rows = con.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='main' AND table_type='BASE TABLE' "
                "AND table_name <> 'table_meta' ORDER BY 1"
            ).fetchall()
            if len(rows) == 1:
                table = rows[0][0]
            else:
                return (
                    "请指定要匹配的表 table（多张表时必填）。现有表："
                    + ", ".join(r[0] for r in rows)
                )
        tcols = [d[0] for d in con.execute(f"SELECT * FROM {_qident(table)} LIMIT 0").description]
        tkc = (table_key_column or "").strip()
        if not tkc:
            if key_column in tcols:
                tkc = key_column
            elif "vcode_key" in tcols:
                tkc = "vcode_key"
            else:
                return (
                    f"请指定 table_key_column（表 {table} 里用来匹配的列）。表的列：{', '.join(tcols)}"
                )
        if tkc not in tcols:
            return f"表 {table} 没有列「{tkc}」。表的列：{', '.join(tcols)}"

        # ---- 读文件 ----
        reader = (
            f"read_xlsx('{path.as_posix()}', all_varchar = true)"
            if suf == ".xlsx"
            else f"read_csv('{path.as_posix()}', header = true, all_varchar = true)"
        )
        fcols = [d[0] for d in con.execute(f"SELECT * FROM {reader} LIMIT 0").description]
        kc = (key_column or "").strip()
        if not kc:
            kc = fcols[0]
        if kc not in fcols:
            return f"文件: {path.name}\n文件里没有列「{kc}」。实际列: {', '.join(fcols)}"
        con.execute(
            f'CREATE OR REPLACE TEMP TABLE _src AS '
            f'SELECT row_number() OVER () AS _rn, s.*, '
            f'trim(CAST(s.{_qident(kc)} AS VARCHAR)) AS _key FROM {reader} s'
        )

        # ---- LEFT JOIN：输入整行 + 表整行 + 命中标记 ----
        tq = _qident(table)
        on = f"t._key = trim(CAST(b.{_qident(tkc)} AS VARCHAR))"
        if "source" in tcols:
            # 表里有 source 列：沿用它的值，未命中写「未命中」
            flag_name = "source"
            table_cols_sql = f"b.* EXCLUDE ({_qident('source')})"
            flag_sql = f"coalesce(CAST(b.{_qident('source')} AS VARCHAR), '未命中')"
        else:
            flag_name = "匹配状态"
            table_cols_sql = "b.*"
            flag_sql = (
                "CASE WHEN b." + _qident(tkc) + " IS NULL THEN '未命中' ELSE '命中' END"
            )
        con.execute(
            f"CREATE OR REPLACE TEMP TABLE _res AS "
            f"SELECT t._rn, t._key, t.* EXCLUDE (_rn, _key), {table_cols_sql}, "
            f"{flag_sql} AS {_qident(flag_name)} "
            f"FROM _src t LEFT JOIN {tq} b ON {on} ORDER BY t._rn"
        )
        flag_q = _qident(flag_name)
        total, hit_rows, miss_rows, in_keys, miss_keys = con.execute(
            f"SELECT (SELECT count(*) FROM _src), "
            f"(SELECT count(*) FROM _res WHERE {flag_q} <> '未命中'), "
            f"(SELECT count(*) FROM _res WHERE {flag_q} = '未命中'), "
            f"(SELECT count(DISTINCT _key) FROM _src), "
            f"(SELECT count(DISTINCT _key) FROM _res WHERE {flag_q} = '未命中')"
        ).fetchone()
        out = _out_path(out_name, f"match_{path.stem}")
        con.execute(
            f"COPY (SELECT * EXCLUDE (_rn, _key) FROM _res) "
            f"TO '{out.as_posix()}' (FORMAT xlsx, HEADER true)"
        )
        sample = max(0, min(int(sample), 50))
        ex = ""
        if miss_keys and sample:
            rows = con.execute(
                f"SELECT DISTINCT _key FROM _res WHERE {flag_q} = '未命中' ORDER BY 1 LIMIT ?",
                [sample],
            ).fetchall()
            ex = "\n未命中示例（前 %d 个）:\n" % len(rows) + "\n".join("- " + str(r[0]) for r in rows)
        return (
            f"文件: {path.name}\n匹配表: {table}（键列 {tkc}）\n输入行数: {total:,}\n"
            f"命中行数: {hit_rows:,}\n未命中行数: {miss_rows:,}\n"
            f"输入唯一键数: {in_keys:,}\n未命中键数: {miss_keys:,}\n"
            f"完整结果已导出: {out}{ex}"
        )
    finally:
        con.close()


@mcp.tool(description=(
    "批量核对本机文件（不走对话逐条查，适合几千到几十万行）："
    "读取允许目录（项目根目录、mcp_server/inbox）里的 .xlsx/.csv，"
    "按 key_column（不填用文件第一列）去空格后，与数据库表 table 的 table_key_column 列（同样去空格）做 LEFT JOIN；"
    "返回 输入行数/命中行数/未命中行数/未命中键数 + 前 sample 个未命中示例，"
    "并把完整结果（输入列 + 表整行；表有 source 列时未命中标「未命中」，否则追加一列 匹配状态）导出到 output 的 xlsx。"
    "table 不填：库里只有一张表时自动用它。filename 支持单个文件名、逗号分隔多个、* / all 表示 inbox 全部文件。"
    "示例：match_file(filename='xxx.xlsx', table='big', key_column='序列号', table_key_column='VCODE')"
))
def match_file(filename: str, table: str = "", key_column: str = "",
               table_key_column: str = "", out_name: str = "", sample: int = 10) -> str:
    try:
        paths = _resolve_read_many(filename)
        if not paths:
            return "没有找到可核对的 .xlsx / .csv 文件（inbox 是空的？）。"
        tbl = (table or "").strip().strip('"')
        if len(paths) == 1:
            return _match_one(paths[0], tbl, key_column, table_key_column, out_name, sample)
        blocks = []
        for i, p in enumerate(paths, 1):
            nm = f"{out_name}_{p.stem}" if out_name else ""
            try:
                txt = _match_one(p, tbl, key_column, table_key_column, nm, sample)
            except (QueryError, duckdb.Error) as e:
                txt = f"文件: {p.name}\n查询失败：{e}"
            blocks.append(f"[{i}/{len(paths)}] " + txt)
        return "\n\n".join(blocks)
    except (QueryError, duckdb.Error) as e:
        return f"查询失败：{e}"


@mcp.tool(description=(
    "把自定义只读 SQL 的完整结果直接导出成 xlsx（不走对话，不占上下文）。"
    "仅 SELECT / WITH，单条语句；最多 limit 行（默认 200000，最大 500000）；20 秒超时。"
    "返回导出路径、总行数、前 5 行预览。需要完整清单或大结果集时用它，不要用 run_sql 拉明细。"
))
def export_sql(sql: str, out_name: str = "", limit: int = 200000) -> str:
    try:
        q = (sql or "").strip().rstrip(";").strip()
        err = _check_select(q)
        if err:
            return err
        limit = max(1, min(int(limit), 500000))
        con = _open_ro()
        try:
            out = _out_path(out_name, "export")
            q2 = f"SELECT * FROM ({q}) AS _sub LIMIT {limit + 1}"
            con.execute(f"COPY ({q2}) TO '{out.as_posix()}' (FORMAT xlsx, HEADER true)")
            n = con.execute(f"SELECT count(*) FROM ({q2})").fetchone()[0]
            truncated = n > limit
            cur = con.execute(f"SELECT * FROM ({q}) AS _sub LIMIT 5")
            cols = [d[0] for d in cur.description]
            preview = to_md(cols, cur.fetchall())
            note = f"已导出 {min(n, limit):,} 行到: {out}"
            if truncated:
                note += f"（超过 limit={limit} 已截断）"
            return note + "\n\n前 5 行预览:\n" + preview
        finally:
            con.close()
    except (QueryError, duckdb.Error) as e:
        return f"查询失败：{e}"


# ------------------------- HTTP 层：Bearer 校验 -------------------------
class BearerAuth:
    def __init__(self, app, token: str):
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.lower(): v for k, v in (scope.get("headers") or [])}
        auth = headers.get(b"authorization", b"").decode("latin-1").strip()
        api_key = headers.get(b"x-api-key", b"").decode("latin-1").strip()
        # 兼容多种写法：Bearer <token> / 裸 token / X-API-Key: <token>
        cands = []
        if auth:
            if auth.lower().startswith("bearer "):
                cands.append(auth[7:].strip())
            else:
                cands.append(auth)
        if api_key:
            cands.append(api_key)
        if any(secrets.compare_digest(c, self.token) for c in cands):
            return await self.app(scope, receive, send)
        print(
            f"[auth] 401 path={scope.get('path')} "
            f"auth={auth[:16]!r} x-api-key={api_key[:8]!r}",
            flush=True,
        )
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [(b"content-type", b"application/json; charset=utf-8")],
        })
        await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})


app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    stateless_http=True,
    json_response=True,
    host=HOST,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)
app = BearerAuth(app, TOKEN)


if __name__ == "__main__":
    # 启动后台预热插件统计缓存（如 summary），避免第一次调用超时
    for fn in _WARMUPS:
        threading.Thread(target=fn, daemon=True).start()
    print("=" * 60)
    print("WeKnora DuckDB MCP 服务启动")
    print(f"  数据库   : {DB_PATH}")
    print(f"  插件     : {', '.join(BUSINESS_MODULES) if BUSINESS_MODULES else '无（仅通用工具）'}")
    print(f"  本地地址 : http://{HOST}:{PORT}/mcp")
    print(f"  Bearer   : {TOKEN}")
    print("=" * 60)
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
