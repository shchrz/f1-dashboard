# F1 Data Dashboard

An interactive dashboard of Formula 1 results from 1950 to 2022: drivers and teams, any range of seasons, with a focus view for a single driver or team.

## Run it locally

```
python dashboard/build_data.py   # turns the CSVs in data/ into dashboard/data.js
python dashboard/serve.py        # then open http://localhost:8765/
```

Opening `dashboard/index.html` directly in a browser also works once `data.js` is built. Charts load Chart.js from a CDN, so they need an internet connection.

## Deploying

Every push to `main` runs `.github/workflows/deploy.yml`, which rebuilds `data.js` from the CSVs and publishes the dashboard to GitHub Pages. To update the site, change the CSVs in `data/` and push.

## Layout

| Path | What it is |
| --- | --- |
| `data/` | Source CSVs (races, results, standings, pit stops, …) |
| `dashboard/build_data.py` | Converts the CSVs into `dashboard/data.js` |
| `dashboard/index.html` | The dashboard (single page, no build step) |
| `dashboard/serve.py` | Optional local web server |
