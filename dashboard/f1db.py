"""The F1 database, data/f1.db (SQLite).

Layout
  grand_prix, driver, car   names, stored once (a "car" is a chassis + engine name such as
                            "McLaren Mercedes"; constructor and team names live there too)
  race                      one row per race: year, grand prix, date (ISO)
  race_winner ... practice  one table per kind of result, each pointing at race / driver / car
  season_status             seasons from 2023 on: rounds scheduled and completed

The rest of the code works with "CSV-shaped" rows: dicts keyed by the original CSV column names
("Grand Prix", "PTS", ...) with values as they'd be written in a CSV. read_rows() returns them,
insert_rows() takes them, so the updater and the CSV export don't need to know the layout.

Command line (standard library only):
  python dashboard/f1db.py --to-csv DIR     export every table as the original CSVs
  python dashboard/f1db.py --from-csv DIR   rebuild data/f1.db from such CSVs
"""
import csv
import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "f1.db"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# How each CSV maps onto a table: (CSV column, database column, kind)
#   year        the season (tables that aren't per race)
#   race_year   the season of a per-race table (stored on the race)
#   race        "Grand Prix" -> race_id; date -> the race's date
#   driver/car  name -> driver_id / car_id (a NULL id for an empty name)
#   int/float   numbers; float ones are written "25.0" in CSVs, int ones "25"
#   text        kept as written
#   session     "Practice-2" -> 2
#   const:X     always X: not stored
TABLES = {
    "race_summaries.csv": ("race_winner", [
        ("Grand Prix", "race_id", "race"), ("Date", None, "date"), ("Winner", "driver_id", "driver"),
        ("Car", "car_id", "car"), ("Laps", "laps", "float"), ("Time", "time", "text"),
        ("WinnerCode", "driver_code", "text"), ("Year", None, "race_year")]),
    "driver_details.csv": ("driver_result", [
        ("Car", "car_id", "car"), ("Date", None, "date"), ("Driver", "driver_id", "driver"),
        ("Grand Prix", "race_id", "race"), ("PTS", "points", "float"), ("Race Position", "position", "text"),
        ("Year", None, "race_year")]),
    "driver_standings.csv": ("driver_standing", [
        ("Pos", "position", "text"), ("Driver", "driver_id", "driver"), ("Nationality", "nationality", "text"),
        ("Car", "car_id", "car"), ("PTS", "points", "float"), ("DriverCode", "driver_code", "text"),
        ("Year", "year", "year")]),
    "constructor_standings.csv": ("constructor_standing", [
        ("Pos", "position", "text"), ("Team", "team_id", "car"), ("PTS", "points", "float"), ("Year", "year", "year")]),
    "pitstops.csv": ("pit_stop", [
        ("Stops", "stop", "int"), ("No", "number", "int"), ("Driver", "driver_id", "driver"), ("Car", "car_id", "car"),
        ("Lap", "lap", "int"), ("Time of day", "time_of_day", "text"), ("Time", "duration", "text"),
        ("Total", "total", "text"), ("Year", None, "race_year"), ("Grand Prix", "race_id", "race"),
        ("Detail", None, "const:Pit-Stop-Summary"), ("DriverCode", "driver_code", "text")]),
    "race_details.csv": ("race_result", [
        ("Pos", "position", "text"), ("No", "number", "int"), ("Driver", "driver_id", "driver"), ("Car", "car_id", "car"),
        ("Laps", "laps", "float"), ("Time/Retired", "time_retired", "text"), ("PTS", "points", "float"),
        ("Year", None, "race_year"), ("Grand Prix", "race_id", "race"), ("Detail", None, "const:Race-Result"),
        ("DriverCode", "driver_code", "text")]),
    "team_details.csv": ("team_result", [
        ("Grand Prix", "race_id", "race"), ("Date", None, "date"), ("PTS", "points", "float"),
        ("Year", None, "race_year"), ("Team", "team_id", "car")]),
    "qualifyings.csv": ("qualifying", [
        ("Car", "car_id", "car"), ("Detail", None, "const:Qualifying"), ("Driver", "driver_id", "driver"),
        ("DriverCode", "driver_code", "text"), ("Grand Prix", "race_id", "race"), ("Laps", "laps", "float"),
        ("No", "number", "int"), ("Pos", "position", "text"), ("Q1", "q1", "text"), ("Q2", "q2", "text"),
        ("Q3", "q3", "text"), ("Time", "time", "text"), ("Year", None, "race_year")]),
    "starting_grids.csv": ("starting_grid", [
        ("Car", "car_id", "car"), ("Detail", None, "const:Starting-Grid"), ("Driver", "driver_id", "driver"),
        ("DriverCode", "driver_code", "text"), ("Grand Prix", "race_id", "race"), ("No", "number", "int"),
        ("Pos", "position", "int"), ("Time", "time", "text"), ("Year", None, "race_year")]),
    "sprint_results.csv": ("sprint_result", [
        ("Pos", "position", "text"), ("No", "number", "int"), ("Driver", "driver_id", "driver"), ("Car", "car_id", "car"),
        ("Laps", "laps", "int"), ("Time/Retired", "time_retired", "text"), ("PTS", "points", "int"),
        ("Year", None, "race_year"), ("Grand Prix", "race_id", "race"), ("Detail", None, "const:Sprint-Results"),
        ("DriverCode", "driver_code", "text")]),
    "sprint_grid.csv": ("sprint_grid", [
        ("Pos", "position", "int"), ("No", "number", "int"), ("Driver", "driver_id", "driver"), ("Car", "car_id", "car"),
        ("Time", "time", "text"), ("Year", None, "race_year"), ("Grand Prix", "race_id", "race"),
        ("Detail", None, "const:Sprint-Grid"), ("DriverCode", "driver_code", "text")]),
    "fastest_laps.csv": ("fastest_lap", [
        ("Grand Prix", "race_id", "race"), ("Driver", "driver_id", "driver"), ("Car", "car_id", "car"),
        ("Time", "time", "text"), ("DriverCode", "driver_code", "text"), ("Year", None, "race_year")]),
    "fastestlaps_detailed.csv": ("fastest_lap_detail", [
        ("Avg Speed", "avg_speed", "float"), ("Car", "car_id", "car"), ("Detail", None, "const:Fastest-Laps"),
        ("Driver", "driver_id", "driver"), ("DriverCode", "driver_code", "text"), ("Grand Prix", "race_id", "race"),
        ("Lap", "lap", "float"), ("No", "number", "int"), ("Pos", "position", "int"), ("Time", "time", "text"),
        ("Time of day", "time_of_day", "text"), ("Year", None, "race_year")]),
    "practices.csv": ("practice", [
        ("Car", "car_id", "car"), ("Detail", "session", "session"), ("Driver", "driver_id", "driver"),
        ("DriverCode", "driver_code", "text"), ("Gap", "gap", "text"), ("Grand Prix", "race_id", "race"),
        ("Laps", "laps", "float"), ("No", "number", "int"), ("Pos", "position", "int"), ("Time", "time", "text"),
        ("Year", None, "race_year")]),
    "season_status.csv": ("season_status", [
        ("Year", "year", "year"), ("Rounds", "rounds", "int"), ("Completed", "completed", "int")]),
}

SQL_TYPE = {"int": "INTEGER", "float": "REAL", "text": "TEXT", "session": "INTEGER", "year": "INTEGER"}
REF = {"race": "race", "driver": "driver", "car": "car"}

BASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS grand_prix (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS driver     (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS car        (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS race (
    id INTEGER PRIMARY KEY,
    year INTEGER NOT NULL,
    grand_prix_id INTEGER NOT NULL REFERENCES grand_prix(id),
    date TEXT,                                  -- ISO, e.g. 1950-05-13
    UNIQUE (year, grand_prix_id)
);
"""


def schema():
    """CREATE statements for every table, generated from TABLES."""
    parts = [BASE_SCHEMA]
    for table, cols in TABLES.values():
        defs = ["id INTEGER PRIMARY KEY"] if table != "season_status" else []
        for _, db_col, kind in cols:
            if db_col is None:
                continue
            if kind in REF:
                defs.append(f"{db_col} INTEGER{' NOT NULL' if kind == 'race' else ''} REFERENCES {REF[kind]}(id)")
            elif table == "season_status" and db_col == "year":
                defs.append("year INTEGER PRIMARY KEY")
            else:
                defs.append(f"{db_col} {SQL_TYPE[kind]}")
        parts.append(f"CREATE TABLE IF NOT EXISTS {table} (\n    " + ",\n    ".join(defs) + "\n);")
        key = "race_id" if any(k == "race" for _, _, k in cols) else "year"
        if table != "season_status":
            parts.append(f"CREATE INDEX IF NOT EXISTS {table}_{key} ON {table}({key});")
    return "\n".join(parts)


def connect(path=DB_PATH):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(schema())
    return conn


# ---------------------------------------------------------------- values
def iso_date(s):
    """'21 May 1950' -> '1950-05-21'."""
    day, mon, year = s.split()
    return f"{int(year):04d}-{MONTHS.index(mon[:3].title()) + 1:02d}-{int(day):02d}"


def csv_date(iso):
    y, m, d = iso.split("-")
    return f"{d} {MONTHS[int(m) - 1]} {y}"


def to_db(value, kind):
    """A CSV-style value -> what goes in the database (None for empty)."""
    s = "" if value is None else str(value)
    if s == "":
        return None
    if kind in ("int", "year"):
        return int(float(s))
    if kind == "float":
        return float(s)
    if kind == "session":
        return int(s.rsplit("-", 1)[1])
    return s


def to_csv(value, kind):
    """A database value -> how the CSVs write it."""
    if value is None:
        return ""
    if kind in ("int", "year"):
        return str(int(value))
    if kind == "float":
        return str(float(value))
    if kind == "session":
        return f"Practice-{value}"
    return str(value)


class Names:
    """name -> id for grand_prix / driver / car, and (year, grand prix) -> race id; created on demand."""

    def __init__(self, conn):
        self.conn = conn
        self.ids = {t: dict(conn.execute(f"SELECT name, id FROM {t}")) for t in ("grand_prix", "driver", "car")}
        self.races = {(y, g): i for i, y, g in conn.execute("SELECT id, year, grand_prix_id FROM race")}

    def id(self, table, name):
        if not name:
            return None
        i = self.ids[table].get(name)
        if i is None:
            i = self.conn.execute(f"INSERT INTO {table} (name) VALUES (?)", (name,)).lastrowid
            self.ids[table][name] = i
        return i

    def race(self, year, gp, date=None):
        key = (int(float(year)), self.id("grand_prix", gp))
        i = self.races.get(key)
        if i is None:
            i = self.conn.execute("INSERT INTO race (year, grand_prix_id, date) VALUES (?, ?, ?)",
                                  (*key, iso_date(date) if date else None)).lastrowid
            self.races[key] = i
        elif date:
            self.conn.execute("UPDATE race SET date = ? WHERE id = ? AND (date IS NULL OR date != ?)",
                              (iso_date(date), i, iso_date(date)))
        return i


# ---------------------------------------------------------------- rows
def insert_rows(conn, csv_name, rows, names=None):
    """Add CSV-shaped rows to the table for csv_name (in the order given)."""
    table, cols = TABLES[csv_name]
    names = names or Names(conn)
    stored = [(c, d, k) for c, d, k in cols if d is not None]
    sql = f"INSERT INTO {table} ({', '.join(d for _, d, _ in stored)}) VALUES ({', '.join('?' * len(stored))})"
    date_col = next((c for c, _, k in cols if k == "date"), None)
    values = []
    for row in rows:
        for c, _, k in cols:
            if k.startswith("const:") and str(row.get(c, "")) not in ("", k[6:]):
                raise ValueError(f"{csv_name}: expected {c} = {k[6:]!r}, got {row[c]!r}")
        v = []
        for c, _, k in stored:
            if k == "race":
                v.append(names.race(row["Year"], row["Grand Prix"], row.get(date_col) if date_col else None))
            elif k == "driver":
                v.append(names.id("driver", row[c]))
            elif k == "car":
                v.append(names.id("car", row[c]))
            else:
                v.append(to_db(row[c], k))
        values.append(v)
    conn.executemany(sql, values)


def _select(csv_name):
    """SELECT returning the CSV columns in order, plus the year for filtering/sorting."""
    table, cols = TABLES[csv_name]
    per_race = any(k == "race" for _, _, k in cols)
    joins, fields = [], []
    if per_race:
        joins += ["JOIN race r ON r.id = t.race_id", "JOIN grand_prix g ON g.id = r.grand_prix_id"]
    for i, (c, d, k) in enumerate(cols):
        if k == "race":
            fields.append("g.name")
        elif k == "race_year":
            fields.append("r.year")
        elif k == "date":
            fields.append("r.date")
        elif k in ("driver", "car"):
            joins.append(f"LEFT JOIN {k} j{i} ON j{i}.id = t.{d}")
            fields.append(f"j{i}.name")
        elif k.startswith("const:"):
            fields.append("NULL")
        else:
            fields.append(f"t.{d}")
    year = "r.year" if per_race else "t.year"
    order = f"{year}, t.id" if table != "season_status" else "t.year"
    return f"SELECT {', '.join(fields)}, {year} FROM {table} t {' '.join(joins)}", year, order


def read_rows(conn, csv_name, years=None):
    """CSV-shaped rows (all values as strings), ordered by season then insertion."""
    _, cols = TABLES[csv_name]
    sql, year, order = _select(csv_name)
    args = []
    if years is not None:
        years = sorted(years)
        sql += f" WHERE {year} IN ({', '.join('?' * len(years))})"
        args = years
    out = []
    for rec in conn.execute(sql + f" ORDER BY {order}", args):
        row = {}
        for (c, _, k), v in zip(cols, rec):
            if k == "date":
                row[c] = csv_date(v) if v else ""
            elif k.startswith("const:"):
                row[c] = k[6:]
            elif k in ("race", "driver", "car", "text"):
                row[c] = "" if v is None else str(v)
            elif k == "race_year":
                row[c] = str(v)
            else:
                row[c] = to_csv(v, k)
        out.append(row)
    return out


def delete_years(conn, csv_name, years):
    table, cols = TABLES[csv_name]
    years = sorted(years)
    marks = ", ".join("?" * len(years))
    if any(k == "race" for _, _, k in cols):
        conn.execute(f"DELETE FROM {table} WHERE race_id IN (SELECT id FROM race WHERE year IN ({marks}))", years)
    else:
        conn.execute(f"DELETE FROM {table} WHERE year IN ({marks})", years)


def replace_years(conn, csv_name, years, rows, names=None):
    """Swap the given seasons' rows for new ones. Returns True if that changed anything."""
    before = read_rows(conn, csv_name, years)
    delete_years(conn, csv_name, years)
    insert_rows(conn, csv_name, rows, names)
    return read_rows(conn, csv_name, years) != before


def tidy(conn):
    """Drop names and races nothing refers to any more, and compact the file."""
    for t, refs in (("race", [(tb, "race_id") for tb, cols in TABLES.values() if any(k == "race" for *_, k in cols)]),):
        conn.execute(f"DELETE FROM {t} WHERE " + " AND ".join(f"id NOT IN (SELECT {c} FROM {tb})" for tb, c in refs))
    for t, kind in (("driver", "driver"), ("car", "car")):
        refs = [(tb, d) for tb, cols in TABLES.values() for _, d, k in cols if k == kind]
        conn.execute(f"DELETE FROM {t} WHERE " + " AND ".join(f"id NOT IN (SELECT {c} FROM {tb} WHERE {c} IS NOT NULL)" for tb, c in refs))
    conn.execute("DELETE FROM grand_prix WHERE id NOT IN (SELECT grand_prix_id FROM race)")
    conn.commit()
    conn.execute("VACUUM")


# ---------------------------------------------------------------- CSV files
def write_csv(path, csv_name, rows):
    fields = [c for c, _, _ in TABLES[csv_name][1]]
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\r\n")
        w.writeheader()
        w.writerows(rows)


def to_csv_dir(out_dir, db_path=DB_PATH):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    for name in TABLES:
        rows = read_rows(conn, name)
        write_csv(out_dir / name, name, rows)
        print(f"{name}: {len(rows)} rows")
    conn.close()


def from_csv_dir(in_dir, db_path=DB_PATH):
    in_dir = Path(in_dir)
    if Path(db_path).exists():
        Path(db_path).unlink()
    conn = connect(db_path)
    names = Names(conn)
    for name in TABLES:
        path = in_dir / name
        if not path.exists():
            print(f"{name}: missing, skipped")
            continue
        with open(path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        insert_rows(conn, name, rows, names)
        print(f"{name}: {len(rows)} rows")
    conn.commit()
    tidy(conn)
    conn.close()
    print(f"Wrote {db_path} ({Path(db_path).stat().st_size / 1024 / 1024:.1f} MB)")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--to-csv":
        to_csv_dir(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "--from-csv":
        from_csv_dir(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
