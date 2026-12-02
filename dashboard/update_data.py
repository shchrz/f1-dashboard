"""Add F1 results from 2023 onward to the CSVs in ../data.

Sources (both free, no key needed):
  * Jolpica F1 API (https://github.com/jolpica/jolpica-f1, the successor to Ergast): race and sprint
    results, qualifying, grids, fastest laps, pit stops and standings.
  * OpenF1 (https://openf1.org): practice sessions, qualifying lap counts, sprint-qualifying times
    and the time of day of each driver's fastest lap.

Usage:  python dashboard/update_data.py          # fetch seasons that are new or still in progress
        python dashboard/update_data.py --full   # re-fetch every season from 2023

The original CSVs run to the end of 2022. This script owns every season from 2023 on: it rewrites
those years' rows in every CSV, in the same formats as the older rows. Finished seasons are fetched
once and then skipped. data/season_status.csv records how many rounds each fetched season has and
how many are done, so the dashboard knows when a season is still in progress. If OpenF1 can't be
reached for a race weekend (it restricts access during live sessions), that weekend's existing
OpenF1-based rows are kept.

Standard library only - no packages to install.
"""
import csv
import io
import json
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

API = "https://api.jolpi.ca/ergast/f1"
OPENF1 = "https://api.openf1.org/v1"
FIRST_YEAR = 2023                      # first season not in the original CSVs
DATA = Path(__file__).resolve().parent.parent / "data"
STATUS_FILE = DATA / "season_status.csv"

# ---------------------------------------------------------------- name mapping (API -> CSV style)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# "British Grand Prix" -> "Great Britain", matching the formula1.com names the CSVs use.
GP_NAMES = {
    "British": "Great Britain", "Dutch": "Netherlands", "Italian": "Italy", "Spanish": "Spain",
    "Austrian": "Austria", "Hungarian": "Hungary", "Belgian": "Belgium", "Japanese": "Japan",
    "Chinese": "China", "Australian": "Australia", "Canadian": "Canada", "French": "France",
    "Portuguese": "Portugal", "German": "Germany", "Russian": "Russia", "Turkish": "Turkey",
    "Brazilian": "Brazil", "São Paulo": "Brazil", "Sao Paulo": "Brazil", "Mexico City": "Mexico",
    "Mexican": "Mexico", "Saudi Arabian": "Saudi Arabia", "Styrian": "Styria", "Tuscan": "Tuscany",
    "Eifel": "Eifel", "Sakhir": "Sakhir", "70th Anniversary": "70th Anniversary",
}

# Chassis + engine names in the style of the CSVs. The dashboard groups teams by the first word(s).
CARS = {
    "red_bull": [(2023, "Red Bull Racing Honda RBPT"), (2026, "Red Bull Racing Ford")],
    "ferrari": [(2023, "Ferrari")],
    "mercedes": [(2023, "Mercedes")],
    "mclaren": [(2023, "McLaren Mercedes")],
    "aston_martin": [(2023, "Aston Martin Aramco Mercedes"), (2026, "Aston Martin Aramco Honda")],
    "alpine": [(2023, "Alpine Renault"), (2026, "Alpine Mercedes")],
    "williams": [(2023, "Williams Mercedes")],
    "haas": [(2023, "Haas Ferrari")],
    "alfa": [(2023, "Alfa Romeo Ferrari")],
    "alphatauri": [(2023, "AlphaTauri Honda RBPT")],
    "rb": [(2024, "RB Honda RBPT"), (2025, "Racing Bulls Honda RBPT"), (2026, "Racing Bulls Ford")],
    "sauber": [(2024, "Kick Sauber Ferrari")],
    "audi": [(2026, "Audi")],
    "cadillac": [(2026, "Cadillac Ferrari")],
}

NATIONALITY = {
    "Dutch": "NED", "British": "GBR", "Monegasque": "MON", "Spanish": "ESP", "Mexican": "MEX",
    "Australian": "AUS", "French": "FRA", "German": "GER", "Finnish": "FIN", "Danish": "DEN",
    "Canadian": "CAN", "Japanese": "JPN", "Chinese": "CHN", "Thai": "THA", "American": "USA",
    "New Zealander": "NZL", "Argentine": "ARG", "Argentinian": "ARG", "Italian": "ITA",
    "Brazilian": "BRA", "Swedish": "SWE", "Swiss": "SUI", "Austrian": "AUT", "Belgian": "BEL",
    "Polish": "POL", "Russian": "RUS", "Indian": "IND", "Irish": "IRL", "Colombian": "COL",
    "Venezuelan": "VEN", "Portuguese": "POR", "Malaysian": "MAS", "Indonesian": "INA",
    "South African": "RSA", "Hungarian": "HUN", "Estonian": "EST", "Israeli": "ISR",
}

# Ergast-style positionText codes -> the CSVs' result codes
RESULT_CODES = {"R": "DNF", "D": "DSQ", "E": "EXR", "W": "DNS", "F": "DNQ", "N": "NC"}

FILES = {
    "race_summaries.csv": ["Grand Prix", "Date", "Winner", "Car", "Laps", "Time", "WinnerCode", "Year"],
    "driver_details.csv": ["Car", "Date", "Driver", "Grand Prix", "PTS", "Race Position", "Year"],
    "driver_standings.csv": ["Pos", "Driver", "Nationality", "Car", "PTS", "DriverCode", "Year"],
    "constructor_standings.csv": ["Pos", "Team", "PTS", "Year"],
    "pitstops.csv": ["Stops", "No", "Driver", "Car", "Lap", "Time of day", "Time", "Total", "Year",
                     "Grand Prix", "Detail", "DriverCode"],
    "race_details.csv": ["Pos", "No", "Driver", "Car", "Laps", "Time/Retired", "PTS", "Year",
                         "Grand Prix", "Detail", "DriverCode"],
    "team_details.csv": ["Grand Prix", "Date", "PTS", "Year", "Team"],
    "qualifyings.csv": ["Car", "Detail", "Driver", "DriverCode", "Grand Prix", "Laps", "No", "Pos",
                        "Q1", "Q2", "Q3", "Time", "Year"],
    "starting_grids.csv": ["Car", "Detail", "Driver", "DriverCode", "Grand Prix", "No", "Pos", "Time", "Year"],
    "sprint_results.csv": ["Pos", "No", "Driver", "Car", "Laps", "Time/Retired", "PTS", "Year",
                           "Grand Prix", "Detail", "DriverCode"],
    "sprint_grid.csv": ["Pos", "No", "Driver", "Car", "Time", "Year", "Grand Prix", "Detail", "DriverCode"],
    "fastest_laps.csv": ["Grand Prix", "Driver", "Car", "Time", "DriverCode", "Year"],
    "fastestlaps_detailed.csv": ["Avg Speed", "Car", "Detail", "Driver", "DriverCode", "Grand Prix", "Lap",
                                 "No", "Pos", "Time", "Time of day", "Year"],
    "practices.csv": ["Car", "Detail", "Driver", "DriverCode", "Gap", "Grand Prix", "Laps", "No", "Pos",
                      "Time", "Year"],
}
# Files with columns filled from OpenF1: kept as they were for a weekend OpenF1 couldn't serve.
OPENF1_FILES = ["practices.csv", "qualifyings.csv", "sprint_grid.csv", "fastestlaps_detailed.csv"]


def gp_name(race_name, taken):
    base = race_name.replace(" Grand Prix", "").strip()
    name = GP_NAMES.get(base, base)
    return name if name not in taken else base       # two races can't share a name in one season


def car_name(constructor, year):
    choices = [n for y, n in CARS.get(constructor["constructorId"], []) if y <= year]
    if choices:
        return choices[-1]
    return constructor["name"].replace(" F1 Team", "").replace(" Team", "").strip()


def fmt_date(iso):
    y, m, d = iso.split("-")
    return f"{d} {MONTHS[int(m) - 1]} {y}"


def num(s):
    return str(float(s))           # most CSVs write numbers as 25.0, 57.0 ...


def whole(s):
    return str(int(float(s)))      # ... the sprint files as 8, 21


def seconds(duration):
    """'27.823' or '1:02.345' -> 27.823 / 62.345; None when there's no usable duration."""
    try:
        parts = (duration or "").split(":")
        return round(sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts))), 3)
    except ValueError:
        return None


def lap_time(secs):
    """96.302 -> '1:36.302'."""
    if secs is None:
        return ""
    m, s = divmod(round(secs, 3), 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def name_key(name):
    """Loose key so 'Nico Hülkenberg' matches 'Nico Hulkenberg' and 'Guanyu Zhou' matches 'Zhou Guanyu'."""
    s = unicodedata.normalize("NFD", name).encode("ascii", "ignore").decode().lower()
    return " ".join(sorted("".join(c if c.isalpha() else " " for c in s).split()))


def retired(res, winner_laps):
    """The CSVs' Time/Retired column: race time, '+5.598s', '+1 lap', 'DNF', 'DNS' or 'DSQ'."""
    pt = res["positionText"]
    if pt == "W":
        return "DNS"
    if pt == "D":
        return "DSQ"
    t = res.get("Time", {}).get("time", "")
    status = res.get("status", "")
    behind = winner_laps - int(res["laps"])
    # Lapped finishers: Jolpica gives them a time too (the gap to the car a lap ahead), but the CSVs say '+1 lap'.
    if pt.isdigit() and behind > 0 and (t or status.startswith("+") or status in ("Lapped", "Finished")):
        return f"+{behind} lap" + ("s" if behind > 1 else "")
    if t:
        if not t.startswith("+"):
            return t                                   # the winner's race time
        gap = seconds(t[1:])
        return f"+{gap:.3f}s" if gap is not None else t + "s"
    return "DNF"


# ---------------------------------------------------------------- API access
_last_call = {}


def fetch_json(url, gap):
    """GET a URL, politely, retrying on rate limits and server errors."""
    host = url.split("/")[2]
    for attempt in range(6):
        wait = gap - (time.time() - _last_call.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.time()
        retry_after = None
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "f1-dashboard-updater"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise
            retry_after = e.headers.get("Retry-After")
        except (urllib.error.URLError, TimeoutError):
            if attempt == 5:
                raise
        time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt * 2)


def get(path, **params):
    """One Jolpica page (the API allows ~4 requests/s and 500/hour)."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return fetch_json(f"{API}/{path}.json" + (f"?{query}" if query else ""), 0.35)["MRData"]


class OpenF1Unavailable(Exception):
    pass


def of1(path, **params):
    """One OpenF1 query, or OpenF1Unavailable if it can't be had right now."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    try:
        data = fetch_json(f"{OPENF1}/{path}?{query}", 2.1)   # free tier: 30 requests/minute
    except urllib.error.HTTPError as e:
        if e.code == 404:                    # OpenF1's answer to a query with no rows
            return []
        raise OpenF1Unavailable(str(e)) from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise OpenF1Unavailable(str(e)) from e
    if not isinstance(data, list):           # e.g. {"detail": "..."} while a session is live
        raise OpenF1Unavailable(str(data)[:200])
    return data


def races(path, key):
    """All races for a paginated endpoint, merging a race's rows that are split across pages."""
    by_round, offset = {}, 0
    while True:
        data = get(path, limit=100, offset=offset)
        for race in data["RaceTable"]["Races"]:
            r = by_round.setdefault(race["round"], {**race, key: []})
            r[key].extend(race.get(key, []))
        offset += 100
        if offset >= int(data["total"]):
            return by_round


def by_grid(results):
    """Results in starting-grid order; pit-lane starters (grid 0) go to the back."""
    ordered = sorted(results, key=lambda r: (int(r["grid"]) == 0, int(r["grid"])))
    return [(i + 1, r) for i, r in enumerate(ordered)]


# ---------------------------------------------------------------- OpenF1, one race weekend
def parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def offset(gmt):
    sign = -1 if gmt.startswith("-") else 1
    h, m, s = (int(x) for x in gmt.lstrip("+-").split(":"))
    return sign * timedelta(hours=h, minutes=m, seconds=s)


def openf1_weekend(sessions):
    """Everything the CSVs need from OpenF1 for one meeting's (finished) sessions."""
    now = datetime.now(timezone.utc)
    done = {s["session_name"]: s for s in sessions
            if not s.get("is_cancelled") and parse_ts(s["date_end"]) < now}
    out = {"drivers": {}, "practice": {}, "quali_laps": {}, "sprint_quali": {}, "lap_end": {}}
    if not done:
        return out
    meeting = sessions[0]["meeting_key"]
    for d in of1("drivers", meeting_key=meeting):
        out["drivers"][d["driver_number"]] = d
    for n in (1, 2, 3):
        s = done.get(f"Practice {n}")
        if s:
            out["practice"][n] = of1("session_result", session_key=s["session_key"])
    if "Qualifying" in done:
        for r in of1("session_result", session_key=done["Qualifying"]["session_key"]):
            out["quali_laps"][r["driver_number"]] = r.get("number_of_laps")
    sq = done.get("Sprint Qualifying") or done.get("Sprint Shootout")
    if sq:
        for r in of1("session_result", session_key=sq["session_key"]):
            times = r.get("duration") or []
            times = [t for t in (times if isinstance(times, list) else [times]) if t]
            out["sprint_quali"][r["driver_number"]] = times[-1] if times else None
    race = done.get("Race")
    if race:
        shift = offset(race.get("gmt_offset") or "00:00:00")
        for lap in of1("laps", session_key=race["session_key"]):
            if lap.get("date_start") and lap.get("lap_duration"):
                end = parse_ts(lap["date_start"]) + timedelta(seconds=lap["lap_duration"]) + shift
                out["lap_end"][(lap["driver_number"], lap["lap_number"])] = end.strftime("%H:%M:%S")
    return out


def match_meetings(schedule, sessions):
    """Jolpica round -> that weekend's OpenF1 sessions, matched on the race date (±1 day)."""
    by_meeting = {}
    for s in sessions:
        by_meeting.setdefault(s["meeting_key"], []).append(s)
    races_ = [(parse_ts(s["date_start"]).date(), s["meeting_key"])
              for s in sessions if s["session_name"] == "Race"]
    out = {}
    for race in schedule:
        day = date.fromisoformat(race["date"])
        near = [mk for d, mk in races_ if abs((d - day).days) <= 1]
        if near:
            out[race["round"]] = by_meeting[near[0]]
    return out


def circuit_length(circuit, year, cache):
    """A circuit's lap length in km, from the latest earlier season with average speeds
    (one request per season, via the fastest-lap-of-each-race endpoint)."""
    for y in range(year - 1, 2017, -1):
        if y not in cache:
            cache[y] = {}
            for race in races(f"{y}/fastest/1/results", "Results").values():
                fl = race["Results"][0].get("FastestLap", {}) if race["Results"] else {}
                speed, secs = fl.get("AverageSpeed", {}).get("speed"), seconds(fl.get("Time", {}).get("time"))
                if speed and secs:
                    cache[y][race["Circuit"]["circuitId"]] = float(speed) * secs / 3600
        if circuit in cache[y]:
            return cache[y][circuit]
    return None


# ---------------------------------------------------------------- one season
def fetch_season(year, known_names, known_nat, circuit_km):
    schedule = get(str(year), limit=100)["RaceTable"]["Races"]
    results = races(f"{year}/results", "Results")
    sprints = races(f"{year}/sprint", "SprintResults")
    qualis = races(f"{year}/qualifying", "QualifyingResults")
    out = {f: [] for f in FILES}
    partial = set()          # GPs where OpenF1 data is missing

    taken, gp_of = set(), {}
    for race in schedule:
        gp_of[race["round"]] = gp_name(race["raceName"], taken)
        taken.add(gp_of[race["round"]])

    try:
        meetings = match_meetings(schedule, of1("sessions", year=year))
    except OpenF1Unavailable as e:
        print(f"  OpenF1 unavailable ({e}); keeping existing practice/lap data", flush=True)
        meetings = None

    def driver_name(d):
        n = f"{d['givenName']} {d['familyName']}"
        return known_names.get(name_key(n), n)

    def code(d):
        return d.get("code") or d["familyName"][:3].upper()

    last_car = {}
    team_rows = []
    for race in schedule:
        rnd = race["round"]
        gp, day = gp_of[rnd], fmt_date(race["date"])
        res_list = results.get(rnd, {}).get("Results", [])
        spr_list = sprints.get(rnd, {}).get("SprintResults", [])
        q_list = qualis.get(rnd, {}).get("QualifyingResults", [])

        # Who drove what this weekend, by car number (OpenF1 identifies drivers by number).
        info, car_of_team = {}, {}
        for res in q_list + spr_list + res_list:
            d = res["Driver"]
            info[int(res["number"])] = (driver_name(d), car_name(res["Constructor"], year), code(d))

        weekend = {"drivers": {}, "practice": {}, "quali_laps": {}, "sprint_quali": {}, "lap_end": {}}
        if meetings is None:
            partial.add(gp)
        elif rnd in meetings:
            try:
                weekend = openf1_weekend(meetings[rnd])
            except OpenF1Unavailable as e:
                print(f"  OpenF1 unavailable for {gp} ({e}); keeping existing rows", flush=True)
                partial.add(gp)
        for no, d in weekend["drivers"].items():
            if no in info and d.get("team_name"):
                car_of_team[d["team_name"]] = info[no][1]

        def who(no):
            """(name, car, code) for a car number, from Jolpica or else OpenF1 (reserve drivers)."""
            if no in info:
                return info[no]
            d = weekend["drivers"].get(no, {})
            full = f"{d.get('first_name') or ''} {d.get('last_name') or ''}".strip() or d.get("full_name", str(no))
            car = car_of_team.get(d.get("team_name"), d.get("team_name") or "")
            return known_names.get(name_key(full), full), car, d.get("name_acronym") or full[:3].upper()

        # Practice
        for n, rows in sorted(weekend["practice"].items()):
            rows = sorted(rows, key=lambda r: (r.get("position") is None, r.get("position") or 0))
            for i, r in enumerate(rows, 1):
                name, car, drv = who(r["driver_number"])
                t, g = r.get("duration"), r.get("gap_to_leader")
                out["practices.csv"].append({
                    "Car": car, "Detail": f"Practice-{n}", "Driver": name, "DriverCode": drv,
                    "Gap": f"+{g:.3f}s" if t and g else "", "Grand Prix": gp,
                    "Laps": num(r.get("number_of_laps") or 0), "No": r["driver_number"],
                    "Pos": r.get("position") or i, "Time": lap_time(t), "Year": year,
                })

        # Qualifying and the race's starting grid
        best_q = {}
        for res in q_list:
            no = int(res["number"])
            name, car, drv = info[no]
            laps = weekend["quali_laps"].get(no)
            best_q[no] = next((res[q] for q in ("Q3", "Q2", "Q1") if res.get(q)), "")
            out["qualifyings.csv"].append({
                "Car": car, "Detail": "Qualifying", "Driver": name, "DriverCode": drv, "Grand Prix": gp,
                "Laps": num(laps) if laps is not None else "", "No": no, "Pos": res["position"],
                "Q1": res.get("Q1", ""), "Q2": res.get("Q2", ""), "Q3": res.get("Q3", ""),
                "Time": "", "Year": year,
            })
        for pos, res in by_grid(res_list):
            no = int(res["number"])
            name, car, drv = info[no]
            out["starting_grids.csv"].append({
                "Car": car, "Detail": "Starting-Grid", "Driver": name, "DriverCode": drv,
                "Grand Prix": gp, "No": no, "Pos": pos, "Time": best_q.get(no, ""), "Year": year,
            })

        # Sprint
        team_pts = {}
        if spr_list:
            winner_laps = max(int(r["laps"]) for r in spr_list)
            for pos, res in by_grid(spr_list):
                no = int(res["number"])
                name, car, drv = info[no]
                out["sprint_grid.csv"].append({
                    "Pos": pos, "No": no, "Driver": name, "Car": car,
                    "Time": lap_time(weekend["sprint_quali"].get(no)), "Year": year,
                    "Grand Prix": gp, "Detail": "Sprint-Grid", "DriverCode": drv,
                })
            for res in spr_list:
                no = int(res["number"])
                name, car, drv = info[no]
                pt = res["positionText"]
                team_pts[car] = team_pts.get(car, 0) + float(res["points"])
                out["sprint_results.csv"].append({
                    "Pos": pt if pt.isdigit() else ("DQ" if pt == "D" else "NC"), "No": no, "Driver": name,
                    "Car": car, "Laps": whole(res["laps"]), "Time/Retired": retired(res, winner_laps),
                    "PTS": whole(res["points"]), "Year": year, "Grand Prix": gp,
                    "Detail": "Sprint-Results", "DriverCode": drv,
                })

        if not res_list:
            continue

        # Race
        sprint_pts = {s["Driver"]["driverId"]: float(s["points"]) for s in spr_list}
        winner_laps = max(int(r["laps"]) for r in res_list)
        fastest = []
        for res in res_list:
            d, no = res["Driver"], int(res["number"])
            name, car, drv = info[no]
            last_car[d["driverId"]] = car
            pos = res["positionText"]
            team_pts[car] = team_pts.get(car, 0) + float(res["points"])
            out["driver_details.csv"].append({
                "Car": car, "Date": day, "Driver": name, "Grand Prix": gp,
                "PTS": num(float(res["points"]) + sprint_pts.get(d["driverId"], 0)),
                "Race Position": pos if pos.isdigit() else RESULT_CODES.get(pos, pos), "Year": year,
            })
            out["race_details.csv"].append({
                "Pos": pos if pos.isdigit() else ("DQ" if pos == "D" else "NC"), "No": no, "Driver": name,
                "Car": car, "Laps": num(res["laps"]), "Time/Retired": retired(res, winner_laps),
                "PTS": num(res["points"]), "Year": year, "Grand Prix": gp,
                "Detail": "Race-Result", "DriverCode": drv,
            })
            if res["position"] == "1":
                out["race_summaries.csv"].append({
                    "Grand Prix": gp, "Date": day, "Winner": name, "Car": car, "Laps": num(res["laps"]),
                    "Time": res.get("Time", {}).get("time", ""), "WinnerCode": drv, "Year": year,
                })
            fl = res.get("FastestLap")
            if fl and fl.get("Time", {}).get("time"):
                fastest.append((fl, no, name, car, drv))
        for car in sorted({info[int(r["number"])][1] for r in res_list}):
            team_rows.append((car.title(), int(rnd), {
                "Grand Prix": gp, "Date": day, "PTS": num(team_pts.get(car, 0)), "Year": year,
                "Team": car.title(),
            }))

        # Fastest laps. Jolpica stopped giving average speeds in 2026, so fall back to the
        # circuit's length (learned from earlier seasons) divided by the lap time.
        circuit = race["Circuit"]["circuitId"]
        fastest.sort(key=lambda f: seconds(f[0]["Time"]["time"]) or 1e9)
        for i, (fl, no, name, car, drv) in enumerate(fastest, 1):
            secs = seconds(fl["Time"]["time"])
            speed = fl.get("AverageSpeed", {}).get("speed")
            if not speed and secs:
                km = circuit_length(circuit, year, circuit_km)
                speed = round(km / secs * 3600, 3) if km else None
            if i == 1:
                out["fastest_laps.csv"].append({
                    "Grand Prix": gp, "Driver": name, "Car": car, "Time": fl["Time"]["time"],
                    "DriverCode": drv, "Year": year,
                })
            out["fastestlaps_detailed.csv"].append({
                "Avg Speed": float(speed) if speed else "", "Car": car, "Detail": "Fastest-Laps",
                "Driver": name, "DriverCode": drv, "Grand Prix": gp, "Lap": num(fl["lap"]), "No": no,
                "Pos": i, "Time": fl["Time"]["time"],
                "Time of day": weekend["lap_end"].get((no, int(fl["lap"])), ""), "Year": year,
            })

        # Pit stops
        stops = races(f"{year}/{rnd}/pitstops", "PitStops").get(rnd, {}).get("PitStops", [])
        by_id = {r["Driver"]["driverId"]: int(r["number"]) for r in res_list}
        totals = {}
        for p in stops:
            if p["driverId"] not in by_id:
                continue
            no = by_id[p["driverId"]]
            name, car, drv = info[no]
            t = seconds(p.get("duration"))
            if t is not None:
                totals[no] = round(totals.get(no, 0) + t, 3)
            out["pitstops.csv"].append({
                "Stops": p["stop"], "No": no, "Driver": name, "Car": car, "Lap": p["lap"],
                "Time of day": p.get("time", ""), "Time": "" if t is None else t,
                "Total": totals.get(no, ""), "Year": year,
                "Grand Prix": gp, "Detail": "Pit-Stop-Summary", "DriverCode": drv,
            })

    # team_details is ordered by team, then by round (like the original file)
    out["team_details.csv"] = [row for *_, row in sorted(team_rows, key=lambda t: (t[0], t[1]))]

    ds = get(f"{year}/driverstandings", limit=100)["StandingsTable"]["StandingsLists"]
    for s in (ds[0]["DriverStandings"] if ds else []):
        d = s["Driver"]
        name = driver_name(d)
        pos = s.get("positionText", s.get("position", ""))
        cons = s["Constructors"][-1] if s["Constructors"] else {"constructorId": "", "name": ""}
        out["driver_standings.csv"].append({
            "Pos": pos if pos.isdigit() else ("DQ" if pos == "D" else pos), "Driver": name,
            "Nationality": known_nat.get(name_key(name)) or NATIONALITY.get(d["nationality"], d["nationality"][:3].upper()),
            "Car": last_car.get(d["driverId"]) or car_name(cons, year), "PTS": num(s["points"]),
            "DriverCode": code(d), "Year": year,
        })

    cs = get(f"{year}/constructorstandings", limit=100)["StandingsTable"]["StandingsLists"]
    for s in (cs[0]["ConstructorStandings"] if cs else []):
        out["constructor_standings.csv"].append({
            "Pos": s.get("positionText", s["position"]), "Team": car_name(s["Constructor"], year),
            "PTS": num(s["points"]), "Year": year,
        })
    return out, len(schedule), len(results), partial


# ---------------------------------------------------------------- CSV I/O
def read_csv(path):
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    """Write only if something changed; returns True when the file was rewritten."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\r\n")   # the CSVs use CRLF
    w.writeheader()
    w.writerows(rows)
    text = buf.getvalue()
    if path.exists() and path.read_bytes().decode("utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8", newline="")
    return True


def year_of(row):
    return int(float(row["Year"]))


def main():
    full = "--full" in sys.argv
    status = {int(r["Year"]): r for r in read_csv(STATUS_FILE)}
    current = int(get("current")["RaceTable"]["season"])

    # Reuse the CSVs' spelling and nationality for drivers already in them.
    known_names, known_nat = {}, {}
    for r in read_csv(DATA / "driver_details.csv"):
        if year_of(r) < FIRST_YEAR:
            known_names.setdefault(name_key(r["Driver"]), r["Driver"])
    for r in read_csv(DATA / "driver_standings.csv"):
        known_names.setdefault(name_key(r["Driver"]), r["Driver"])
        known_nat.setdefault(name_key(r["Driver"]), r["Nationality"])

    # A season needs fetching if it's new, unfinished, or its rows are missing from any CSV
    # (e.g. a CSV added to FILES after the season was first fetched).
    existing = {name: read_csv(DATA / name) for name in FILES}
    have = {name: {year_of(r) for r in rows} for name, rows in existing.items()}
    todo = [y for y in range(FIRST_YEAR, current + 1)
            if full or y not in status or status[y]["Completed"] != status[y]["Rounds"] or y == current
            or any(y not in have[name] and int(status[y]["Completed"]) > 0 for name in FILES
                   if name not in ("sprint_results.csv", "sprint_grid.csv"))]
    if not todo:
        print("Everything is up to date.")
        return

    fetched, partial = {}, {}
    circuit_km = {}
    for year in todo:
        print(f"Fetching {year}...", flush=True)
        rows, rounds, done, part = fetch_season(year, known_names, known_nat, circuit_km)
        fetched[year], partial[year] = rows, part
        status[year] = {"Year": year, "Rounds": str(rounds), "Completed": str(done)}
        print(f"  {done}/{rounds} rounds: " + ", ".join(
            f"{len(v)} {k[:-4]}" for k, v in rows.items() if v), flush=True)

    changed = []
    for name, fields in FILES.items():
        old = existing[name]
        rows = [r for r in old if year_of(r) not in fetched]
        for year in sorted(fetched):
            new = fetched[year][name]
            if name in OPENF1_FILES and partial[year]:
                # Keep the old rows of weekends OpenF1 couldn't serve this time.
                new_gps = {r["Grand Prix"] for r in new}
                keep = [r for r in old if year_of(r) == year and r["Grand Prix"] in partial[year]]
                if name == "practices.csv":
                    new += [r for r in keep if r["Grand Prix"] not in new_gps]
                else:   # these have Jolpica rows too: take only the OpenF1 columns from the old rows
                    old_by = {(r["Grand Prix"], str(r["No"])): r for r in keep}
                    col = {"qualifyings.csv": "Laps", "sprint_grid.csv": "Time",
                           "fastestlaps_detailed.csv": "Time of day"}[name]
                    for r in new:
                        o = old_by.get((r["Grand Prix"], str(r["No"])))
                        if o and not r[col]:
                            r[col] = o[col]
            rows += new
        rows.sort(key=year_of)        # stable: keeps race order within a year
        if write_csv(DATA / name, fields, rows):
            changed.append(name)
    status_rows = [{k: str(v) for k, v in status[y].items()} for y in sorted(status)]
    if write_csv(STATUS_FILE, ["Year", "Rounds", "Completed"], status_rows):
        changed.append(STATUS_FILE.name)
    print("Updated: " + ", ".join(changed) if changed else "No changes.")


if __name__ == "__main__":
    main()
