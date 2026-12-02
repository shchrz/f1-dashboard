"""Build dashboard/data.js from the CSVs in ../data.

Usage (from anywhere):  python dashboard/build_data.py
Standard library only - no packages to install.
"""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE.parent / "data"
OUT = HERE / "data.js"

# Month names parsed by hand so the result doesn't depend on the system locale.
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}


def read_csv(name):
    with open(DATA_DIR / name, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def iso_date(s):
    """'21 May 1950' -> '1950-05-21'; '' if it can't be parsed."""
    try:
        day, mon, year = (s or "").split()
        return f"{int(year):04d}-{MONTHS[mon[:3].title()]:02d}-{int(day):02d}"
    except (ValueError, KeyError):
        return ""


def num(s):
    """Parse a number; whole numbers come back as int (70.0 -> 70). None if not a number."""
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return int(v) if v.is_integer() else v


def year(s):
    return int(float(s))


def lap_seconds(s):
    """'1:31.471' -> 91.471, '58.2' -> 58.2; None if it isn't a lap time."""
    try:
        parts = (s or "").strip().split(":")
        secs = sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))
    except ValueError:
        return None
    return secs if 20 < secs < 600 else None


def main():
    print("Reading race summaries...")
    races = [[year(r["Year"]), r["Grand Prix"], iso_date(r["Date"]), r["Winner"], r["WinnerCode"],
              r["Car"], num(r["Laps"]), r["Time"]]
             for r in read_csv("race_summaries.csv")]

    print("Reading driver standings...")
    dstand = [[year(r["Year"]), r["Pos"], r["Driver"], r["Nationality"], r["Car"], num(r["PTS"]), r["DriverCode"]]
              for r in read_csv("driver_standings.csv")]

    print("Reading constructor standings...")
    cstand = [[year(r["Year"]), r["Pos"], r["Team"], num(r["PTS"])]
              for r in read_csv("constructor_standings.csv")]

    print("Reading per-race driver results...")
    results = [[year(r["Year"]), r["Grand Prix"], iso_date(r["Date"]), r["Driver"], r["Car"],
                num(r["PTS"]), r["Race Position"]]
               for r in read_csv("driver_details.csv")]

    print("Reading pit stops...")
    # One row per stop: [year, grand prix, driver, car, seconds in pit lane].
    # Keeps plausible pit-lane times only; drops penalties, red-flag stops and parse junk.
    pit = []
    for r in read_csv("pitstops.csv"):
        t = num(r["Time"])
        if t is not None and 10 < t < 60:
            pit.append([year(r["Year"]), r["Grand Prix"], r["Driver"], r["Car"], num(round(t, 3))])

    # Written by update_data.py: [year, scheduled rounds, completed rounds] for seasons from 2023 on.
    status = []
    if (DATA_DIR / "season_status.csv").exists():
        status = [[year(r["Year"]), int(r["Rounds"]), int(r["Completed"])]
                  for r in read_csv("season_status.csv")]

    # Qualifying and practice are big (60k+ rows), so names are stored once in lookup tables
    # (F1.names: drivers, cars, grands prix) and the rows hold indexes into them.
    tables = {"d": [], "c": [], "g": []}
    index = {k: {} for k in tables}

    def ix(kind, value):
        i = index[kind].get(value)
        if i is None:
            i = index[kind][value] = len(tables[kind])
            tables[kind].append(value)
        return i

    def best_ms(*times):
        """The fastest of a row's lap times, in whole milliseconds; None if it has none."""
        secs = [lap_seconds(t) for t in times]
        secs = [s for s in secs if s]
        return round(min(secs) * 1000) if secs else None

    print("Reading qualifying...")
    # [year, gp, driver, car, position (None if not classified), best lap ms]
    quali, seen = [], set()
    for r in read_csv("qualifyings.csv"):
        key = (r["Year"], r["Grand Prix"], r["Driver"])
        if key in seen:          # some seasons list a session twice
            continue
        seen.add(key)
        quali.append([year(r["Year"]), ix("g", r["Grand Prix"]), ix("d", r["Driver"]), ix("c", r["Car"]),
                      num(r["Pos"]), best_ms(r["Time"], r["Q1"], r["Q2"], r["Q3"])])

    print("Reading practice...")
    # [year, gp, session number, driver, car, position, best lap ms]
    practice, seen = [], set()
    for r in read_csv("practices.csv"):
        session = int(r["Detail"].rsplit("-", 1)[1])
        key = (r["Year"], r["Grand Prix"], session, r["Driver"])
        if key in seen:
            continue
        seen.add(key)
        practice.append([year(r["Year"]), ix("g", r["Grand Prix"]), session, ix("d", r["Driver"]),
                         ix("c", r["Car"]), num(r["Pos"]), best_ms(r["Time"])])

    payload = {"races": races, "dstand": dstand, "cstand": cstand, "results": results, "pit": pit,
               "status": status, "names": tables, "quali": quali, "practice": practice}
    js = "window.F1 = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    OUT.write_text(js, encoding="utf-8")
    print(f"Wrote {OUT} ({OUT.stat().st_size / 1024 / 1024:.2f} MB)")


if __name__ == "__main__":
    main()
