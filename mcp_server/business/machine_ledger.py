#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
业务示例插件：机具台账（表 big）
------------------------------------------------------------------
这是一个「业务扩展」示例：通用内核 server.py 不含任何机具/序列号逻辑，
只要把它放在 business/ 下并在 MCP_BUSINESS 里启用（默认启用 machine_ledger），
内核会加载本文件并向 MCP 注册 4 个专用工具：

    summary            数据总览（平台/唯一序列号/重复/状态/型号数）
    lookup_vcode       按序列号精确查询（走 vcode_key 索引）
    find_duplicates    重复序列号分析
    group_stats        按维度分组统计

其他数据库（没有 big 表）会把本插件自动跳过，不影响通用工具。
要换/写自己的业务插件：复制本文件改逻辑，改环境变量 MCP_BUSINESS=<模块名> 即可。
"""
from __future__ import annotations

import re

# 表 big 的字段含义（db_schema 会拼在表后面展示给模型）
TABLE_DOC = """字段含义：
- CODE / NAME      渠道代码 / 渠道名称（如 dlc / 代理仓）
- VCODE            序列号（原始值，18~24 位文本，可能含字母）
- CODE2 / NAME2    厂商代码 / 型号（如 天喻-TP10）
- CODE3 / NAME3    代理商代码 / 拓展方名称
- VDEF1            机具状态（新机不可用 / 已出机 / 已回旧机）
- VDEF19           扩展状态码（多为 ~，表示空）
- source           平台：dongwang=东望，qianhe=钱盒
- vcode_key        去前后空格的序列号（索引列，查询/关联用它）
提示：一个序列号可能对应多行（重复登记），统计机具数用 count(DISTINCT vcode_key)。"""

# 追加到 MCP instructions 的业务规则
INSTRUCTIONS = """\
## 业务示例：机具台账（表 big）
表 big = 东望(dongwang) + 钱盒(qianhe) 两个平台的机具台账合并，约 1432 万行。字段含义：
- CODE / NAME      渠道代码 / 渠道名称
- VCODE            序列号（原始值，文本）
- CODE2 / NAME2    厂商代码 / 型号
- CODE3 / NAME3    代理商代码 / 拓展方名称
- VDEF1            机具状态；VDEF19 扩展状态码
- source           平台：dongwang=东望，qianhe=钱盒
- vcode_key        去前后空格的序列号（索引列，查询用）

业务工具：
- 精确查序列号用 lookup_vcode（多个序列号逗号/空格分隔）
- 统计按维度用 group_stats（dimension: 平台/渠道/型号/厂商代码/拓展方/状态/VDEF19）
- 重复序列号分析用 find_duplicates
- 数据总览用 summary
业务规则：
1. 序列号是文本，原样传入，不要转数字、不要去掉前导 0。
2. 统计「机具数量」用 count(DISTINCT vcode_key)，不要直接 count(*)。
3. 批量核对整份文件用：
   match_file(filename='xxx.xlsx', table='big', key_column='序列号', table_key_column='VCODE')
   先 list_files 确认文件名；不要逐条 lookup，也不要把大表贴进对话。
4. big 之外的业务表（tables\\ 导入，任意列结构）用 preview_table / run_sql / export_sql 查。"""


def register(mcp, api):
    """由 server.py 调用。返回 None 表示跳过（本库没有 big 表）。"""
    run_query = api.run_query
    to_md = api.to_md
    cached = api.cached
    QueryError = api.QueryError
    MAX_ROWS = api.MAX_ROWS

    # 库里没有 big 表 → 这是别的项目的数据，不注册机具专用工具
    try:
        _, ex = run_query(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = 'main' AND table_type = 'BASE TABLE' AND table_name = 'big'"
        )
        if not ex[0][0]:
            return None
    except QueryError:
        return None

    def _norm_source(s: str) -> str:
        s = (s or "").strip()
        low = s.lower()
        if low in ("东望", "dongwang", "dw"):
            return "dongwang"
        if low in ("钱盒", "qianhe", "qh"):
            return "qianhe"
        # 其他来源（data\ 新增的表，source = 文件名小写）：原样返回用于过滤；空串表示不过滤
        return low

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
                f"- 重复序列号：{dup_keys:,} 个（一对多：每个键在库里出现多次）",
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
        "重复序列号分析：找出在数据中出现多次的序列号，返回 序列号/条数/型号/拓展方名称/平台方/状态。"
        "source 可选 dongwang 或 qianhe，留空表示全部。limit 控制返回多少组重复（默认 100，最大 200）。"
    ))
    def find_duplicates(limit: int = 100, source: str = "") -> str:
        try:
            limit = max(1, min(int(limit), MAX_ROWS))
            src = _norm_source(source)
            where = "WHERE vcode_key <> ''" + (" AND source = ?" if src else "")
            params: list = [src] if src else []
            # 先只取重复键（走索引/哈希聚合），再回表拼型号，避免全表 DISTINCT 聚合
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

    dim_map = {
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
            col = dim_map.get((dimension or "").strip().lower()) or dim_map.get((dimension or "").strip())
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

    return {
        "name": "machine_ledger",
        "instructions": INSTRUCTIONS,
        "table_docs": {"big": TABLE_DOC},
        "warmup": summary,
    }
