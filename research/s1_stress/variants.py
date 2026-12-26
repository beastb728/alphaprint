"""Create signal runs for S1 variants from the loose run `s1wide` (+ S2 and vetoes of s1v2).

Usage: python variants.py store.duckdb name min_cap max_cap min_mv_cr min_ret|none hold
"""
import sys

import duckdb

path, name, lo, hi, mv, ret, hold = sys.argv[1:8]
c = duckdb.connect(path)
c.execute("SET memory_limit='1GB'")
c.execute("DELETE FROM signals WHERE run_id = ?", [name])
feat = """
  TRY_CAST(replace(regexp_extract(reason, 'mcap ~Rs([0-9,]+)cr', 1), ',', '') AS DOUBLE) AS cap,
  TRY_CAST(regexp_extract(reason, 'median value Rs([0-9.]+)cr/day', 1) AS DOUBLE) AS mv,
  TRY_CAST(regexp_extract(reason, 'session return ([-+0-9.]+)%', 1) AS DOUBLE) / 100 AS ret
"""
ret_cond = "TRUE" if ret == "none" else f"ret >= {float(ret)}"
c.execute(f"""
  INSERT INTO signals
  SELECT * EXCLUDE (cap, mv, ret) REPLACE (? AS run_id, {int(hold)} AS hold_days)
  FROM (SELECT *, {feat} FROM signals WHERE run_id = 's1wide')
  WHERE cap BETWEEN {float(lo)} AND {float(hi)} AND mv >= {float(mv)} AND {ret_cond}
""", [name])
c.execute("""INSERT INTO signals SELECT * REPLACE (? AS run_id) FROM signals
             WHERE run_id = 's1v2' AND signal_code <> 'S1'""", [name])
n = c.execute("SELECT count(*) FROM signals WHERE run_id = ? AND signal_code = 'S1'",
              [name]).fetchall()[0][0]
print(name, "S1 entries", n)
