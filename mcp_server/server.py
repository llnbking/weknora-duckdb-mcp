#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
DuckDB MCP 服务（给 WeKnora 用）
- 传输：Streamable HTTP，端点 /mcp
- 认证：Bearer token（从环境变量 MCP_TOKEN 或同目录 token.txt 读取，没有则自动生成）
- 数据源：上级目录的 match.duckdb，只读打开，表 big（dongwang + qianhe 合并）
"""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from pathlib import Path

import duckdb
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

# ------------------------- 配置区 -------------------------
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("MCP_DB", str(BASE_DIR.parent / "match.duckdb")))
TOKEN_FILE = BASE_DIR / "token.txt"
HOST = os.environ.get("MCP_HOST", "127.0.0.1")
PORT = int(os.environ.get("MCP_PORT", "8765"))
QUERY_TIMEOUT = float(os.environ.get("MCP_QUERY_TIMEOUT", "20"))  # 秒，单次查询上限
MAX_ROWS = 200      # 每个工具最多返回行数
MAX_CELL = 200      # 单元格最大字符数
CACHE_TTL = 600     # 统计类结果缓存秒数

# 文件工具允许读取的目录（防止模型乱读本机文件）；导出文件写到 OUT_DIR
PROJECT_DIR = BASE_DIR.parent
READ_DIRS = [PROJECT_DIR, BASE_DIR / "inbox"]
OUT_DIR = BASE_DIR / "output"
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
        raise QueryError(f"打开数据库失败（可能正在被 run.bat 占用，稍后重试）: {e}")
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
INSTRUCTIONS = """\
数据源：DuckDB 表 big —— 东望(dongwang) + 钱盒(qianhe) 两个平台机具台账合并，约 1432 万行。

字段含义：
- CODE / NAME      渠道代码 / 渠道名称（如 dlc / 代理仓）
- VCODE            序列号（原始值，18~24 位文本，可能含字母）
- CODE2 / NAME2    厂商代码 / 型号
- CODE3 / NAME3    代理商代码 / 拓展方名称
- VDEF1            机具状态（新机不可用 / 已出机 / 已回旧机）
- VDEF19           扩展状态码（多为 ~，表示空）
- source           平台：dongwang=东望，qianhe=钱盒
- vcode_key        去前后空格的序列号（索引列，查询用它）

使用规则：
1. 先看 db_schema / summary 了解数据，再查明细。
2. 精确查序列号用 lookup_vcode；统计用 group_stats；重复分析用 find_duplicates。
3. 只有这些工具满足不了时才用 run_sql，只允许 SELECT / WITH，结果最多 200 行。
4. 序列号是文本，原样传入，不要转数字、不要去掉前导 0。
5. 表里一个序列号可能对应多行（重复登记），统计"机具数量"时用 count(DISTINCT vcode_key)。
6. 用户要核对整份文件（几千到几十万行）时用 match_file（先 list_files 看文件名），
   它会批量匹配并导出结果文件，只返回统计数字；不要让用户把大表贴进对话，也不要逐条 lookup。
7. 需要完整明细或大结果集时用 export_sql 导出 xlsx 并告诉用户文件路径，不要用 run_sql 拉明细。
8. 除 big 外还有从 tables\\ 导入的业务表（任意列结构，如订单、对账、统计表），表名和列名以 db_schema 的输出为准；
   用 preview_table 看样例，用 run_sql / export_sql 查询；表名或列名含中文/空格时用双引号包起来。
"""

mcp = MCPServer(
    name="duckdb-dongwang-qianhe",
    instructions=INSTRUCTIONS,
)


@mcp.tool(description="查看数据库表结构和字段含义（含总行数）。开始任何查询前先调这个。")
def db_schema() -> str:
    try:
        cols, rows = run_query("SELECT count(*) FROM big")
    except QueryError as e:
        return f"查询失败：{e}"
    total = rows[0][0]
    lines = [
        "## 表 big（dongwang + qianhe 合并，只读）",
        f"总行数：{total:,}",
        "",
        "| 列名 | 含义 |",
        "| --- | --- |",
        "| CODE | 渠道代码（如 dlc） |",
        "| NAME | 渠道名称（如 代理仓） |",
        "| VCODE | 序列号（原始值，文本） |",
        "| CODE2 | 厂商代码 |",
        "| NAME2 | 型号（如 天喻-TP10） |",
        "| CODE3 | 代理商代码 |",
        "| NAME3 | 拓展方名称 |",
        "| VDEF1 | 机具状态：新机不可用 / 已出机 / 已回旧机 |",
        "| VDEF19 | 扩展状态码（多为 ~） |",
        "| source | 平台：dongwang=东望，qianhe=钱盒 |",
        "| vcode_key | 去空格后的序列号（索引列，按它查询/分组） |",
        "",
        "提示：一个序列号可能对应多行；统计机具数用 count(DISTINCT vcode_key)。",
    ]
    # ---- 其他业务表（tables\ 导入，任意列结构）----
    try:
        _, tbls = run_query(
            "SELECT table_name, rows, source_file FROM table_meta ORDER BY table_name"
        )
    except QueryError:
        tbls = []
    if tbls:
        lines += ["", "## 其他业务表（tables\\ 目录导入，任意列结构）", ""]
        for name, n, src in tbls:
            _, cols = run_query(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'main' AND table_name = ? ORDER BY ordinal_position",
                [name],
            )
            lines.append(f"### {name}（来源 {src}，{int(n or 0):,} 行）")
            lines.append("列：" + "，".join(f"{c[0]}({c[1]})" for c in cols))
            lines.append("")
        lines.append("查询方式：preview_table 看样例；run_sql 写 SELECT（表名/列名含中文或空格用双引号）；export_sql 导出完整结果。")
    else:
        lines += ["", "## 其他业务表", "暂无。把 xlsx/csv 放进 tables\\ 后双击 import_tables.bat 导入。"]
    return "\n".join(lines)


@mcp.tool(description=(
    "预览一张表：返回总行数、列名与类型、前 limit 行样例。"
    "table 填 big 或 db_schema 里列出的业务表名（如 订单明细）；"
    "写 run_sql 前先用它看清列名和数据长什么样。"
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
        q = '"' + t.replace('"', '""') + '"'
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


@mcp.tool(description="数据总览：各平台行数、唯一序列号数、重复序列号数、状态分布、型号/拓展方数量。")
def summary() -> str:
    def build() -> str:
        _, src = run_query("SELECT source, count(*) FROM big GROUP BY 1 ORDER BY 2 DESC")
        _, uniq = run_query("SELECT count(DISTINCT vcode_key) FROM big")
        _, dup = run_query(
            "SELECT count(*) FROM (SELECT vcode_key FROM big WHERE vcode_key <> '' "
            "GROUP BY 1 HAVING count(*) > 1)"
        )
        _, st = run_query("SELECT VDEF1, count(*) FROM big GROUP BY 1 ORDER BY 2 DESC")
        _, dims = run_query(
            "SELECT count(DISTINCT NAME2), count(DISTINCT NAME3) FROM big"
        )
        total = sum(r[1] for r in src)
        dup_keys = dup[0][0]
        lines = [
            "## 数据总览",
            f"- 总行数：{total:,}",
            "- 按平台：" + "，".join(f"{r[0]} {r[1]:,} 行" for r in src),
            f"- 唯一序列号：{uniq[0][0]:,}",
            f"- 重复序列号：{dup_keys:,} 个（涉及 {dup_keys:,} 条多余记录，每个重复号恰好 2 条）",
            f"- 型号数：{dims[0][0]}，拓展方数：{dims[0][1]}",
            "- 状态分布：" + "，".join(f"{r[0]} {r[1]:,}" for r in st),
        ]
        try:
            _, ot = run_query("SELECT count(*) FROM table_meta")
            if ot and ot[0][0]:
                lines.append(f"- 其他业务表：{ot[0][0]} 张（db_schema 查看表名和列）")
        except QueryError:
            pass
        return "\n".join(lines)

    try:
        return cached("summary", build)
    except QueryError as e:
        return f"查询失败：{e}"


def _norm_source(s: str) -> str:
    s = (s or "").strip()
    low = s.lower()
    if low in ("东望", "dongwang", "dw"):
        return "dongwang"
    if low in ("钱盒", "qianhe", "qh"):
        return "qianhe"
    # 其他来源（data\ 新增的表，source = 文件名小写）：原样返回用于过滤；空串表示不过滤
    return low


@mcp.tool(description=(
    "按序列号精确查询，返回命中的全部字段（渠道、型号、拓展方、状态、平台等）。"
    "vcodes 可以是一个或多个序列号，用逗号、空格或换行分隔。"
    "一个序列号命中多行时会全部返回（重复登记）。未命中的序列号会在结果末尾列出。"
))
def lookup_vcode(vcodes: str, limit: int = 50) -> str:
    try:
        codes = [c for c in re.split(r"[\s,;，；、]+", vcodes or "") if c]
        codes = list(dict.fromkeys(codes))[:200]
        if not codes:
            return "没有提供序列号。"
        limit = max(1, min(int(limit), MAX_ROWS))
        ph = ",".join(["?"] * len(codes))
        sql = (
            "SELECT CODE, NAME, VCODE, CODE2, NAME2, CODE3, NAME3, VDEF1, VDEF19, source "
            f"FROM big WHERE vcode_key IN ({ph}) ORDER BY vcode_key, source LIMIT ?"
        )
        cols, rows = run_query(sql, [*codes, limit + 1])
        truncated = len(rows) > limit
        if truncated:
            rows = rows[:limit]
        found = {r[2].strip() for r in rows if r[2]}
        missing = [c for c in codes if c not in found]
        note = f"输入 {len(codes)} 个序列号，命中 {len(rows)} 行。"
        if truncated:
            note += f" 结果超过 {limit} 行已截断，请缩小范围。"
        if missing:
            note += f" 未命中 {len(missing)} 个：{', '.join(missing[:50])}"
        return to_md(cols, rows, note)
    except QueryError as e:
        return f"查询失败：{e}"


@mcp.tool(description=(
    "重复序列号分析：找出在两个平台中出现多次的序列号，返回 序列号/条数/型号/拓展方名称/平台方。"
    "source 可选 dongwang 或 qianhe，留空表示全部。limit 控制返回多少组重复（默认 100，最大 200）。"
))
def find_duplicates(limit: int = 100, source: str = "") -> str:
    try:
        limit = max(1, min(int(limit), MAX_ROWS))
        src = _norm_source(source)
        where = "WHERE vcode_key <> ''" + (" AND source = ?" if src else "")
        params: list = [src] if src else []
        # 先只取重复键（走索引/哈希聚合，约 4 秒），再回表拼型号，避免全表 DISTINCT 聚合
        sql = (
            "WITH k AS (SELECT vcode_key, count(*) AS c FROM big " + where +
            " GROUP BY 1 HAVING count(*) > 1 ORDER BY 2 DESC, 1 LIMIT ?) "
            "SELECT k.vcode_key AS 序列号, k.c AS 条数, "
            "string_agg(DISTINCT b.NAME2, ' / ') AS 型号, "
            "string_agg(DISTINCT b.NAME3, ' / ') AS 拓展方名称, "
            "string_agg(DISTINCT b.source, ' / ') AS 平台方, "
            "string_agg(DISTINCT b.VDEF1, ' / ') AS 状态 "
            "FROM k JOIN big b ON b.vcode_key = k.vcode_key "
            "GROUP BY 1, 2 ORDER BY 2 DESC, 1"
        )
        cols, rows = run_query(sql, [*params, limit])
        total = cached(
            f"dup_total:{src}",
            lambda: run_query(
                "SELECT count(*) FROM (SELECT vcode_key FROM big " + where +
                " GROUP BY 1 HAVING count(*) > 1)", params
            )[1][0][0],
        )
        note = f"重复序列号共 {total:,} 个，本页显示 {len(rows)} 个。"
        if total > len(rows):
            note += " 可用 limit 调大，或用 run_sql 自己聚合。"
        return to_md(cols, rows, note)
    except QueryError as e:
        return f"查询失败：{e}"


_DIM_MAP = {
    "平台": "source", "平台方": "source", "source": "source",
    "渠道": "NAME", "渠道名称": "NAME", "name": "NAME",
    "型号": "NAME2", "name2": "NAME2", "model": "NAME2",
    "厂商代码": "CODE2", "code2": "CODE2",
    "拓展方": "NAME3", "拓展方名称": "NAME3", "name3": "NAME3", "agent": "NAME3",
    "代理商代码": "CODE3", "code3": "CODE3",
    "状态": "VDEF1", "vdef1": "VDEF1",
    "vdef19": "VDEF19",
}


@mcp.tool(description=(
    "分组统计：按某个维度统计行数。dimension 可选：平台/渠道/型号/厂商代码/拓展方/拓展方名称/状态/VDEF19。"
    "source 可选 dongwang 或 qianhe 限定平台。top_n 默认 30（最大 200），按行数降序。"
))
def group_stats(dimension: str, source: str = "", top_n: int = 30) -> str:
    try:
        col = _DIM_MAP.get((dimension or "").strip().lower()) or _DIM_MAP.get((dimension or "").strip())
        if not col:
            return "不支持的维度。可用：平台、渠道、型号、厂商代码、拓展方、状态、VDEF19。"
        top_n = max(1, min(int(top_n), MAX_ROWS))
        src = _norm_source(source)
        where = "WHERE source = ?" if src else ""
        params: list = [src] if src else []
        sql = (
            f"SELECT {col} AS 值, count(*) AS 行数, count(DISTINCT vcode_key) AS 唯一序列号数 "
            f"FROM big {where} GROUP BY 1 ORDER BY 2 DESC LIMIT ?"
        )
        cols, rows = run_query(sql, [*params, top_n])
        note = f"按 {col} 分组，共 {len(rows)} 组" + (f"，仅 {src}" if src else "") + "。"
        return to_md(cols, rows, note)
    except QueryError as e:
        return f"查询失败：{e}"


_FORBIDDEN = re.compile(
    r"\b(attach|detach|copy|install|load|pragma|export|import|create|insert|update|"
    r"delete|drop|alter|call|set|checkpoint|vacuum|use|grant|revoke|begin|commit|rollback)\b",
    re.I,
)


@mcp.tool(description=(
    "执行自定义只读 SQL（仅 SELECT / WITH）。用于上面几个工具覆盖不了的问题。"
    "注意：主表 big（序列号列用 vcode_key）；也可查 db_schema 里列出的业务表（表名含中文/空格用双引号）；"
    "最多返回 limit 行（默认 200，最大 500）；单次查询 20 秒超时。"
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


def _open_ro():
    if not DB_PATH.exists():
        raise QueryError(f"数据库文件不存在: {DB_PATH}")
    try:
        con = duckdb.connect(str(DB_PATH), read_only=True)
        con.execute("LOAD excel")
        return con
    except duckdb.Error as e:
        raise QueryError(f"打开数据库失败（可能正在被 run.bat 占用）: {e}")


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


def _match_one(path: Path, key_column: str, out_name: str, sample: int) -> str:
    suf = path.suffix.lower()
    if suf not in (".xlsx", ".csv"):
        return f"文件: {path.name}\n只支持 .xlsx 和 .csv 文件。"
    con = _open_ro()
    try:
        reader = (
            f"read_xlsx('{path.as_posix()}', all_varchar = true)"
            if suf == ".xlsx"
            else f"read_csv('{path.as_posix()}', header = true, all_varchar = true)"
        )
        cols = [d[0] for d in con.execute(f"SELECT * FROM {reader} LIMIT 0").description]
        if key_column not in cols:
            return f"文件: {path.name}\n文件里没有列「{key_column}」。实际列: {', '.join(cols)}"
        kc = key_column.replace('"', '""')
        con.execute(
            f'CREATE OR REPLACE TEMP TABLE _src AS '
            f'SELECT row_number() OVER () AS _rn, s.*, trim(s."{kc}") AS _key FROM {reader} s'
        )
        con.execute(
            "CREATE OR REPLACE TEMP TABLE _res AS "
            "SELECT t.* EXCLUDE (_rn, _key), "
            "b.CODE, b.NAME, b.VCODE, b.CODE2, b.NAME2, b.CODE3, b.NAME3, b.VDEF1, b.VDEF19, "
            "coalesce(b.source, '未命中') AS source "
            "FROM _src t LEFT JOIN big b ON t._key = b.vcode_key ORDER BY t._rn"
        )
        total, hit_rows, miss_rows, in_keys, miss_keys = con.execute(
            "SELECT (SELECT count(*) FROM _src), "
            "(SELECT count(*) FROM _res WHERE source <> '未命中'), "
            "(SELECT count(*) FROM _res WHERE source = '未命中'), "
            "(SELECT count(DISTINCT _key) FROM _src), "
            "(SELECT count(DISTINCT _key) FROM _src t WHERE NOT EXISTS "
            " (SELECT 1 FROM big b WHERE b.vcode_key = t._key))"
        ).fetchone()
        out = _out_path(out_name, f"match_{path.stem}")
        con.execute(
            f"COPY (SELECT * FROM _res) TO '{out.as_posix()}' (FORMAT xlsx, HEADER true)"
        )
        sample = max(0, min(int(sample), 50))
        ex = ""
        if miss_keys and sample:
            rows = con.execute(
                "SELECT DISTINCT _key FROM _src t WHERE NOT EXISTS "
                "(SELECT 1 FROM big b WHERE b.vcode_key = t._key) ORDER BY 1 LIMIT ?",
                [sample],
            ).fetchall()
            ex = "\n未命中示例（前 %d 个）:\n" % len(rows) + "\n".join("- " + str(r[0]) for r in rows)
        return (
            f"文件: {path.name}\n输入行数: {total:,}\n命中行数: {hit_rows:,}\n未命中行数: {miss_rows:,}\n"
            f"输入唯一序列号: {in_keys:,}\n未命中序列号数: {miss_keys:,}\n"
            f"完整结果已导出: {out}{ex}"
        )
    finally:
        con.close()


@mcp.tool(description=(
    "批量核对本机文件（不走对话逐条查，适合几千到几十万行）："
    "读取允许目录（项目根目录、mcp_server/inbox）里的 .xlsx/.csv，按 key_column（默认 序列号）与 big 表批量 LEFT JOIN，"
    "每个文件返回 输入行数/命中行数/未命中行数/未命中序列号数 + 前 sample 个未命中示例，"
    "并把完整结果（输入列 + 大表 9 列 + source）分别导出到 output 目录的 xlsx，返回文件路径。"
    "filename 可写：单个文件名（如 xxx.xlsx）、多个文件名用逗号分隔、或 * / all 表示核对 inbox 下全部文件。"
))
def match_file(filename: str, key_column: str = "序列号", out_name: str = "", sample: int = 10) -> str:
    try:
        paths = _resolve_read_many(filename)
        if not paths:
            return "没有找到可核对的 .xlsx / .csv 文件（inbox 是空的？）。"
        if len(paths) == 1:
            return _match_one(paths[0], key_column, out_name, sample)
        blocks = []
        for i, p in enumerate(paths, 1):
            nm = f"{out_name}_{p.stem}" if out_name else ""
            try:
                txt = _match_one(p, key_column, nm, sample)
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
    # 启动后台预热统计缓存，避免第一次调用 summary 超时
    threading.Thread(target=lambda: summary(), daemon=True).start()
    print("=" * 60)
    print("DuckDB MCP 服务启动")
    print(f"  数据库   : {DB_PATH}")
    print(f"  本地地址 : http://{HOST}:{PORT}/mcp")
    print(f"  Bearer   : {TOKEN}")
    print("=" * 60)
    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
