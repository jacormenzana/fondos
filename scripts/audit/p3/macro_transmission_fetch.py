# scripts/audit/p3/macro_transmission_fetch.py
# -*- coding: utf-8 -*-
"""
FND-0479 transmission study (doc/decisiones/PREREG_FND-0479.md section 10, T1/T3/T4): download the public long-history files and build ONE
monthly table from them. Touches no database. Output (git-ignored): out/audit/fnd0479_macro/transmission/raw/<files> (as downloaded),
provenance.json (URL, download time, SHA-256, rows, first/last month per series, per PROVENANCE_DATOS_MACRO.md) and long_history.parquet.

    python scripts/audit/p3/macro_transmission_fetch.py            # download (skips files already cached) and build
    python scripts/audit/p3/macro_transmission_fetch.py --refresh  # download everything again

Sources: Kenneth French data library (Tuck, Dartmouth: US research factors monthly + daily, Europe and North America 3 factors) and FRED
(fredgraph CSV, no key: DE 10-year yield IRLTLT01DEM156N, Moody's BAA and AAA, WTI WTISPLC, DEM per USD EXGEUS, USD per EUR EXUSEU, VIXCLS).
HY OAS is NOT taken from FRED (its public CSV now holds 3 years only): it comes from bronze.series_macro in the study driver.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
OUT = _ROOT / "out" / "audit" / "fnd0479_macro" / "transmission"
RAW = OUT / "raw"
FF = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv?id="
FILES = {
    "ff_us_monthly": FF + "F-F_Research_Data_Factors_CSV.zip",
    "ff_us_daily": FF + "F-F_Research_Data_Factors_daily_CSV.zip",
    "ff_europe": FF + "Europe_3_Factors_CSV.zip",
    "ff_namerica": FF + "North_America_3_Factors_CSV.zip",
    "fred_de10y": FRED + "IRLTLT01DEM156N",
    "fred_baa": FRED + "BAA",
    "fred_aaa": FRED + "AAA",
    "fred_wti": FRED + "WTISPLC",
    "fred_dem_per_usd": FRED + "EXGEUS",
    "fred_usd_per_eur": FRED + "EXUSEU",
    "fred_vix": FRED + "VIXCLS",
}
DEM_PER_EUR = 1.95583
USER_AGENT = "fondos-research-fetch/1.0"


def _download(name: str, url: str, refresh: bool) -> Path:
    path = RAW / (name + (".zip" if url.endswith(".zip") else ".csv"))
    if path.exists() and not refresh:
        return path
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    path.write_bytes(data)
    return path


def _ff_frame(path: Path, daily: bool = False) -> pd.DataFrame:
    """The first (monthly or daily) block of a French CSV inside its zip, in decimals; -99.99 = missing."""
    with zipfile.ZipFile(path) as z:
        text = z.read(z.namelist()[0]).decode("latin-1")
    width = 8 if daily else 6
    header, rows = None, []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if header is None and len(cells) > 1 and cells[0] == "" and any(cells[1:]):
            header = cells[1:]
            continue
        if header is not None:
            if re.fullmatch(r"\d{%d}" % width, cells[0] or ""):
                rows.append(cells)
            elif rows:
                break                                       # the first block ended (the annual block follows)
    fmt = "%Y%m%d" if daily else "%Y%m"
    df = pd.DataFrame([r[1:len(header) + 1] for r in rows], columns=header).astype(float).replace(-99.99, np.nan) / 100.0
    idx = pd.to_datetime([r[0] for r in rows], format=fmt)
    df.index = idx if daily else idx + pd.offsets.MonthEnd(0)
    return df


def _fred(path: Path) -> pd.Series:
    df = pd.read_csv(path)
    s = pd.to_numeric(df.iloc[:, 1], errors="coerce")
    s.index = pd.to_datetime(df.iloc[:, 0])
    return s.dropna()


def build(paths: dict) -> "tuple[pd.DataFrame, dict]":
    us = _ff_frame(paths["ff_us_monthly"])
    eu = _ff_frame(paths["ff_europe"])
    na = _ff_frame(paths["ff_namerica"])
    daily = _ff_frame(paths["ff_us_daily"], daily=True)
    fred_last = max(_fred(paths[k]).index.max() for k in FILES if k.startswith("fred_")) + pd.offsets.MonthEnd(0)
    out = pd.DataFrame(index=pd.date_range("1926-07-31", max(us.index.max(), fred_last), freq="ME"))
    out["us_mkt_usd"] = us["Mkt-RF"] + us["RF"]                       # US total market return, USD
    out["eq_europe_usd"] = eu["Mkt-RF"] + eu["RF"]
    out["eq_namerica_usd"] = na["Mkt-RF"] + na["RF"]
    out["hml_europe"], out["smb_europe"] = eu["HML"], eu["SMB"]
    mkt_d = daily["Mkt-RF"] + daily["RF"]
    rv = mkt_d.groupby(mkt_d.index + pd.offsets.MonthEnd(0)).apply(lambda x: float(np.sqrt((x ** 2).mean() * 252)))
    out["rv_us"] = rv                                                   # realised annualised volatility of the US market (daily)
    me = lambda s: s.groupby(s.index + pd.offsets.MonthEnd(0)).mean()   # FRED monthly (or daily VIX) -> month-end, monthly mean
    out["de10y"] = me(_fred(paths["fred_de10y"]))
    out["baa_aaa"] = me(_fred(paths["fred_baa"])) - me(_fred(paths["fred_aaa"]))
    out["wti_usd"] = me(_fred(paths["fred_wti"]))
    dem = me(_fred(paths["fred_dem_per_usd"]))
    usd_per_eur = (DEM_PER_EUR / dem).loc[: "1998-12-31"]               # synthetic EUR before 1999 at the fixed conversion
    out["usd_per_eur"] = pd.concat([usd_per_eur, me(_fred(paths["fred_usd_per_eur"])).loc["1999-01-01":]])
    out["vix"] = me(_fred(paths["fred_vix"]))
    spans = {c: {"first": str(out[c].first_valid_index().date()) if out[c].notna().any() else None,
                 "last": str(out[c].last_valid_index().date()) if out[c].notna().any() else None,
                 "rows": int(out[c].notna().sum())} for c in out.columns}
    return out, spans


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--refresh", action="store_true", help="download every file again")
    a = p.parse_args(argv)
    RAW.mkdir(parents=True, exist_ok=True)
    paths, prov = {}, {"study": "FND-0479 transmission (PREREG section 10, T1)", "files": {}}
    for name, url in FILES.items():
        path = _download(name, url, a.refresh)
        paths[name] = path
        prov["files"][name] = {"url": url, "file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                               "downloaded_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")}
        print(f"[FETCH] {name:18s} {path.name}")
    table, spans = build(paths)
    prov["series"] = spans
    prov["notes"] = ["French files: decimals; total return = Mkt-RF + RF (RF = US 1-month T-bill), USD.",
                     "usd_per_eur before 1999 = 1.95583 / (DEM per USD), FRED EXGEUS; from 1999 FRED EXUSEU.",
                     "rv_us = sqrt(mean daily r^2 x 252) of the French daily US market, per calendar month.",
                     "FRED series converted to month-ends by the monthly mean (VIX from daily closes).",
                     "HY OAS is not here: FRED's public CSV holds 3 years only; the driver reads bronze.series_macro spread_hy (2000+)."]
    table.to_parquet(OUT / "long_history.parquet")
    (OUT / "provenance.json").write_text(json.dumps(prov, indent=2), encoding="utf-8")
    for c, s in spans.items():
        print(f"[FETCH] {c:16s} {s['first']} .. {s['last']} ({s['rows']} months)")
    print(f"[FETCH] {OUT / 'long_history.parquet'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
