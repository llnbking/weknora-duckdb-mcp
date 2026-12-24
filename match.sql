-- =====================================================================
-- match.sql —— 序列号匹配脚本（DuckDB，不依赖 Python）
-- 用法：由 run.bat 调用；也可在本目录执行：
--       duckdb match.duckdb ".read match.sql"
--
-- 逻辑：
--   首次运行  -> 读 dongwang.csv + qianhe.csv，合并成常驻表 big（存 match.duckdb）
--   每次运行  -> 读 tusn.xlsx，与 big 做 LEFT JOIN，导出 结果.xlsx
-- =====================================================================

-- ------------------------- 配置区（以后改路径只改这里） -------------------------
-- 说明：CSV/读取路径支持变量；但 COPY TO 的导出路径 DuckDB 只接受字面量，
--       所以导出文件名写在文件末尾的 COPY 语句里（'结果.xlsx'，相对本目录）。
SET VARIABLE f_dw   = 'C:/Users/ssaad/Desktop/workfile/search pingtaifang/data/dongwang.csv';
SET VARIABLE f_qh   = 'C:/Users/ssaad/Desktop/workfile/search pingtaifang/data/qianhe.csv';
SET VARIABLE f_tusn = 'C:/Users/ssaad/Desktop/workfile/search pingtaifang/search.xlsx';

-- CSV 编码：run.bat 会自动探测后通过环境变量传入；未传时默认 utf-8
SET VARIABLE enc_dw = coalesce(getvariable('csv_enc_dw'), 'utf-8');
SET VARIABLE enc_qh = coalesce(getvariable('csv_enc_qh'), 'utf-8');

-- 匹配键列名（改这两处：左侧小表列名、右侧大表列名）
--   小表 tusn.xlsx : "序列号"
--   大表 csv       : VCODE
-- ------------------------------------------------------------------------------

LOAD excel;   -- xlsx 读写依赖 excel 扩展（首次自动下载，之后走本地缓存）

-- ---------- 1. 大表：首次运行导入，之后自动跳过 ----------
-- 两个 CSV 表头完全相同，而且本身就有重复列名：
--   CODE,NAME,VCODE,CODE,NAME,CODE,NAME,VDEF1,VDEF19
-- 这里用 columns 按位置统一命名成唯一列名，保证 dongwang / qianhe 列对齐，
-- 重复的第 2、3 组 CODE/NAME 命名为 CODE2/NAME2、CODE3/NAME3。
CREATE TABLE IF NOT EXISTS big AS
SELECT
    s.*,
    trim(s.VCODE) AS vcode_key     -- 匹配用键：去前后空格，建索引用它
FROM (
    SELECT
        d.*,
        'dongwang' AS source
    FROM read_csv(
             getvariable('f_dw'),
             header       = true,      -- 第一行是表头
             all_varchar  = true,      -- 全部按文本读，长数字/前导0 不变科学计数法
             encoding     = getvariable('enc_dw'),
             columns = {
                 'CODE'  : 'VARCHAR', 'NAME'  : 'VARCHAR', 'VCODE' : 'VARCHAR',
                 'CODE2' : 'VARCHAR', 'NAME2' : 'VARCHAR', 'CODE3' : 'VARCHAR',
                 'NAME3' : 'VARCHAR', 'VDEF1' : 'VARCHAR', 'VDEF19': 'VARCHAR'
             }
         ) d
    UNION ALL
    SELECT
        q.*,
        'qianhe' AS source
    FROM read_csv(
             getvariable('f_qh'),
             header       = true,
             all_varchar  = true,
             encoding     = getvariable('enc_qh'),
             columns = {
                 'CODE'  : 'VARCHAR', 'NAME'  : 'VARCHAR', 'VCODE' : 'VARCHAR',
                 'CODE2' : 'VARCHAR', 'NAME2' : 'VARCHAR', 'CODE3' : 'VARCHAR',
                 'NAME3' : 'VARCHAR', 'VDEF1' : 'VARCHAR', 'VDEF19': 'VARCHAR'
             }
         ) q
) s;

-- ---------- 2. 匹配键索引：重复运行不报错 ----------
CREATE INDEX IF NOT EXISTS idx_big_vcode ON big(vcode_key);

-- ---------- 3. 读小表（每次运行都读最新内容） ----------
-- _rn 用来保持导出时的原始行顺序；_key 是去空格后的匹配键
-- 注意：若 tusn.xlsx 的匹配列以后改名，改这里的 "序列号"
CREATE OR REPLACE VIEW v_tusn AS
SELECT
    row_number() OVER () AS _rn,
    s.*,
    trim(s."序列号")     AS _key
FROM read_xlsx(getvariable('f_tusn'), all_varchar = true) s;

-- ---------- 4. LEFT JOIN：未命中保留，一对多全部保留 ----------
-- 小表全部列 + 大表整行 9 列 + source（命中标 dongwang/qianhe，未命中标「未命中」）
CREATE OR REPLACE TEMP TABLE result AS
SELECT
    t._rn,
    t.* EXCLUDE (_rn, _key),
    b.CODE, b.NAME, b.VCODE,
    b.CODE2, b.NAME2,
    b.CODE3, b.NAME3,
    b.VDEF1, b.VDEF19,
    coalesce(b.source, '未命中') AS source
FROM v_tusn t
LEFT JOIN big b
       ON t._key = b.vcode_key;      -- 两侧都已是去空格后的键，精确等值匹配

-- ---------- 5. 导出结果（覆盖同名旧文件） ----------
-- HEADER true 必须显式给，否则 DuckDB 写 xlsx 不带表头、首行会变成数据
COPY (
    SELECT * EXCLUDE (_rn) FROM result ORDER BY _rn
) TO '结果.xlsx' (FORMAT xlsx, HEADER true);

-- ---------- 6. 运行摘要（标签用英文，避免控制台中文编码问题） ----------
SELECT
    (SELECT count(*) FROM v_tusn)                            AS rows_in_tusn,
    (SELECT count(*) FROM result)                            AS rows_out,
    (SELECT count(*) FROM result WHERE source = 'dongwang')  AS hit_dongwang,
    (SELECT count(*) FROM result WHERE source = 'qianhe')    AS hit_qianhe,
    (SELECT count(*) FROM result WHERE source = '未命中')     AS not_matched;
