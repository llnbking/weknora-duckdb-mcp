-- =====================================================================
-- import_big.sql —— 把 data\ 目录下所有 CSV 大表合并进 match.duckdb 的 big 表
-- 用法：双击 rebuild_big.bat；或在本目录执行：
--       duckdb match.duckdb ".read import_big.sql"
--
-- 约定：
--   1. data\*.csv 都是机具台账，列顺序固定：
--        CODE,NAME,VCODE,CODE,NAME,CODE,NAME,VDEF1,VDEF19
--      （表头有重复列名，这里按位置统一命名为
--        CODE / NAME / VCODE / CODE2 / NAME2 / CODE3 / NAME3 / VDEF1 / VDEF19）
--   2. source 自动取文件名（不含扩展名）：dongwang.csv -> dongwang
--   3. 全部按文本读（all_varchar=true），长数字、前导 0 不变
--   4. 新加的 CSV 必须是 UTF-8；若是 GBK，把下面 encoding 改成 'gbk'
--      （或先用 Excel/记事本另存为 UTF-8 CSV）
--   5. 整个过程在事务里：失败会回滚，旧的 big 表不受影响
-- =====================================================================

BEGIN TRANSACTION;

CREATE OR REPLACE TABLE big_new AS
SELECT
    s.*,
    trim(s.VCODE) AS vcode_key            -- 匹配键：去前后空格
FROM (
    SELECT
        c.* EXCLUDE (filename),
        lower(regexp_extract(c.filename, '([^/\\]+)\.csv$', 1)) AS source
    FROM read_csv(
             'data/*.csv',
             header      = true,          -- 第一行是表头
             all_varchar = true,          -- 全部按文本读
             filename    = true,          -- 额外带出文件名，用来生成 source
             encoding    = 'utf-8',
             columns = {
                 'CODE'  : 'VARCHAR', 'NAME'  : 'VARCHAR', 'VCODE' : 'VARCHAR',
                 'CODE2' : 'VARCHAR', 'NAME2' : 'VARCHAR', 'CODE3' : 'VARCHAR',
                 'NAME3' : 'VARCHAR', 'VDEF1' : 'VARCHAR', 'VDEF19': 'VARCHAR'
             }
         ) c
) s;

DROP TABLE IF EXISTS big;
ALTER TABLE big_new RENAME TO big;
CREATE INDEX IF NOT EXISTS idx_big_vcode ON big(vcode_key);

COMMIT;

-- ---------- 导入摘要 ----------
SELECT source, count(*) AS rows, count(DISTINCT vcode_key) AS uniq_vcode
FROM big GROUP BY 1 ORDER BY 2 DESC;

SELECT count(*) AS total_rows FROM big;
