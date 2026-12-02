# F1 Data Dashboard

An interactive dashboard of Formula 1 results from 1950 to today: drivers and teams, any range of seasons, with a focus view for a single driver or team.

## Data

The CSVs in `data/` up to 2022 come from the original dataset. Seasons from 2023 on are added to every CSV by `dashboard/update_data.py`, in the same formats as the older rows. It uses two free APIs:

- [Jolpica F1](https://github.com/jolpica/jolpica-f1): race and sprint results, qualifying, grids, fastest laps, pit stops and standings.
- [OpenF1](https://openf1.org): practice sessions, qualifying lap counts, sprint-qualifying times and the time of day of fastest laps.

Jolpica has no average lap speeds after 2024. For later seasons the speed is worked out from the circuit's length, taken from earlier seasons, so a brand-new circuit has none. OpenF1 blocks access while a session is live. If it can't be reached for a weekend, that weekend's existing rows are kept, and the next run fills them in. `data/season_status.csv` records how many rounds each of those seasons has and how many are done, so an unfinished season shows a championship *leader* rather than a champion.

## Run it locally

```
python dashboard/update_data.py  # fetch any new races into data/ (optional)
python dashboard/build_data.py   # turns the CSVs in data/ into dashboard/data.js
python dashboard/serve.py        # then open http://localhost:8765/
```

Opening `dashboard/index.html` directly in a browser also works once `data.js` is built. Charts load Chart.js from a CDN, so they need an internet connection.

## Deploying

`.github/workflows/deploy.yml` fetches new results, commits any changed CSVs, rebuilds `data.js` and publishes the dashboard to GitHub Pages. It runs every Monday and Wednesday at 06:00 UTC (after race weekends), on every push to `main`, and on demand from the Actions tab (**Deploy dashboard → Run workflow**).

The workflow commits data updates to `main`, so run `git pull` before working locally.

## Layout

| Path | What it is |
| --- | --- |
| `data/` | Source CSVs (races, results, standings, pit stops, …) |
| `dashboard/update_data.py` | Adds 2023-onward data to every CSV from the Jolpica F1 and OpenF1 APIs |
| `dashboard/build_data.py` | Converts the CSVs into `dashboard/data.js` |
| `dashboard/index.html` | The dashboard (single page, no build step) |
| `dashboard/serve.py` | Optional local web server |
