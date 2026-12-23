"""Screen US listings for research without changing account mandates."""
import io
import json
from datetime import date, datetime

import numpy as np
import pandas as pd
import requests

from . import config as c

DIRECTORY = "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt"
FINRA = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{}.txt"


def fetch(url):
    response = requests.get(url, timeout=25)
    response.raise_for_status()
    return response.text


def screen(directory, trades, day):
    rows, footer = directory.strip().rsplit("\n", 1)
    stamp = datetime.strptime(footer.split("|")[0].strip(), "File Creation Time: %m%d%Y%H:%M").date()
    if not 0 <= (stamp - day).days <= 5:
        raise ValueError("Directory and session dates too far apart")
    listings = pd.read_csv(io.StringIO(rows), sep="|", keep_default_na=False, index_col="Symbol")
    listings = listings.loc[listings["Test Issue"] == "N", ["Security Name", "Listing Exchange", "ETF"]]
    rows, count = trades.strip().rsplit("\n", 1)
    volume = pd.read_csv(io.StringIO(rows), sep="|", keep_default_na=False, index_col="Symbol")
    if len(volume) != int(count) or not (volume.Date == int(day.strftime("%Y%m%d"))).all():
        raise ValueError("Incomplete or wrong-session FINRA file")
    if not (np.isfinite(volume.TotalVolume) & (volume.TotalVolume >= 0)).all():
        raise ValueError("Invalid FINRA volume")
    volume.index = volume.index.str.translate(str.maketrans({"/": ".", "p": "$"}))
    table = listings.join(volume.TotalVolume, validate="one_to_one")
    table["Rules universe"] = table.index.isin(c.UNIVERSE)
    table["Status"] = np.select([table.ETF != "N", table.TotalVolume.isna()],
                                ["ETF or unclassified", "No volume match"], default="Screened")
    ranked = table[table.Status == "Screened"].sort_values("TotalVolume", ascending=False)
    table["Rank"] = pd.Series(range(1, len(ranked) + 1), index=ranked.index, dtype="Int64")
    return stamp, table.sort_values("Rank")


def main():
    c.require_running()
    day = date.fromisoformat(json.loads(c.STATE.read_text())["last_day"])
    c.BRIEFS.mkdir(parents=True, exist_ok=True)
    report = c.BRIEFS / "Discovery.md"
    report.write_text(f"Discovery unavailable or incomplete for {day}. Ignore prior CSV.\n")
    url = FINRA.format(day.strftime("%Y%m%d"))
    stamp, table = screen(fetch(DIRECTORY), fetch(url), day)
    ranked = table.dropna(subset=["Rank"])
    if len(ranked) < 1000 or not set(c.STOCKS).issubset(table.index):
        raise ValueError("Unexpectedly incomplete US coverage")
    leads = ranked[~ranked["Rules universe"]].head(25)
    summary = f"""# US discovery for {day}

[Nasdaq directory]({DIRECTORY}) dated {stamp}. {len(table)} non-test listings including ETFs.
{len(ranked)} non-ETF securities ranked. {(table.Status == 'No volume match').sum()} without matching volume.
[FINRA]({url}) off-exchange share volume only. Includes non-common securities.
Research leads outside Rules, ordered by activity. No trade authorization or directional signal.
Full coverage in Discovery.csv.

""" + "\n".join(f"- {ticker} {row['Security Name']} ({row.TotalVolume:,.0f} shares)"
                 for ticker, row in leads.iterrows())
    table["Session"] = day
    table.to_csv(c.BRIEFS / "Discovery.csv")
    report.write_text(summary + "\n")
    print(summary)


if __name__ == "__main__":
    main()
