# F1 Data Dashboard

An interactive dashboard of Formula 1 results from 1950 to today: drivers and teams, any range of seasons, with a focus view for a single driver or team.

## Data

All the data is in one SQLite database, `data/f1.db`. Seasons up to 2022 come from the original CSV dataset. Seasons from 2023 on are added by `dashboard/update_data.py`, in the same formats as the older rows. It uses two free APIs:

- [Jolpica F1](https://github.com/jolpica/jolpica-f1): race and sprint results, qualifying, grids, fastest laps, pit stops and standings.
- [OpenF1](https://openf1.org): practice sessions, qualifying lap counts, sprint-qualifying times and the time of day of fastest laps.

Jolpica has no average lap speeds after 2024. For later seasons the speed is worked out from the circuit's length, taken from earlier seasons, so a brand-new circuit has none. OpenF1 blocks access while a session is live. If it can't be reached for a weekend, that weekend's existing rows are kept, and the next run fills them in. The `season_status` table records how many rounds each of those seasons has and how many are done, so an unfinished season shows a championship *leader* rather than a champion.

## Run it locally

```
python dashboard/update_data.py  # fetch any new races into data/f1.db (optional)
python dashboard/serve.py        # then open http://localhost:8765/
```

The page reads the database in the browser with [sql.js](https://github.com/sql-js/sql.js), so it needs a web server (opening `index.html` as a file won't work). sql.js and Chart.js load from a CDN, so an internet connection is needed too.

## The database

Names are stored once (`driver`, `car`, `grand_prix`) and `race` holds each race's season, grand prix and date. Each kind of result has its own table pointing at those: `race_winner`, `driver_result`, `race_result`, `team_result`, `driver_standing`, `constructor_standing`, `qualifying`, `starting_grid`, `sprint_result`, `sprint_grid`, `fastest_lap`, `fastest_lap_detail`, `pit_stop`, `practice` and `season_status`. `dashboard/f1db.py` describes the layout. For example:

```sql
SELECT d.name, COUNT(*) AS wins
FROM race_winner w JOIN driver d ON d.id = w.driver_id
GROUP BY d.name ORDER BY wins DESC LIMIT 5;
```

To get the data as CSV files (the original 14 files and columns), or to rebuild the database from them:

```
python dashboard/f1db.py --to-csv some/folder
python dashboard/f1db.py --from-csv some/folder
```

## Deploying

`.github/workflows/deploy.yml` fetches new results, commits the updated database and publishes the dashboard to GitHub Pages. It runs every Monday and Wednesday at 06:00 UTC (after race weekends), on every push to `main`, and on demand from the Actions tab (**Deploy dashboard → Run workflow**).

The workflow commits data updates to `main`, so run `git pull` before working locally.

## Layout

| Path | What it is |
| --- | --- |
| `data/f1.db` | The database (races, results, standings, pit stops, …) |
| `dashboard/update_data.py` | Adds 2023-onward data to the database from the Jolpica F1 and OpenF1 APIs |
| `dashboard/f1db.py` | The database layout, plus CSV export and import |
| `dashboard/db.js` | Loads the database in the browser |
| `dashboard/index.html` | The dashboard (single page, no build step) |
| `dashboard/serve.py` | Local web server |
