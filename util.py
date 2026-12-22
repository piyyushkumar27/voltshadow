"""Small helpers shared by the Mission 3 scripts."""
import duckdb
import pandas as pd

import sources as S

DB = S.OUT / "voltshadow.duckdb"


def connect(read_only=False):
    return duckdb.connect(str(DB), read_only=read_only)


def section(title):
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def save(con, name, df, csv=True):
    """Write df to DuckDB table <name> and, optionally, data/<name>.csv."""
    df = pd.DataFrame(df).copy()
    if "geometry" in df.columns:
        df["geometry"] = df["geometry"].apply(lambda g: g.wkt if g is not None else None)
    con.register("_df", df)
    con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT * FROM _df")
    con.unregister("_df")
    if csv:
        df.to_csv(S.OUT / f"{name}.csv", index=False)


def stars(p):
    return "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else ""
