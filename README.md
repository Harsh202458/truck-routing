# Weather-Aware Truck Routing

A React + Django web app that helps a truck driver pick the safest of three routes based on **weather, load weight and travel time**. The driver enters an origin, a destination, a departure time and a load weight. The app then:

- plans **3 truck routes** (TomTom, using the truck's weight),
- samples the weather **every 10 / 25 / 50 miles** at the truck's **estimated arrival time** at each checkpoint (Open-Meteo),
- classifies every checkpoint with the assessment's **wind / rain / snow and load rules**,
- **recommends** a route using the required ranking and explains why in plain words,
- shows routes, checkpoints, risk, ETAs and summaries on a map, plus a **weather heatmap along the trip corridor with a 0–48 h forecast slider**.

> **Live app:** _add the Render URL here_ · **Walkthrough:** _add the Loom link here_
>
> The free Render instance sleeps when idle, so the first request after a while can take up to a minute.

<!-- Screenshot: save one as docs/screenshot.png and uncomment the line below. -->
<!-- ![Chicago to Denver: three routes, risk-coloured checkpoints and the corridor heatmap](docs/screenshot.png) -->

---

## Contents

- [How it works](#how-it-works)
- [Risk rules (exactly as implemented)](#risk-rules-exactly-as-implemented)
- [Route recommendation](#route-recommendation)
- [Checkpoints and ETAs](#checkpoints-and-etas)
- [Weather data](#weather-data)
- [Corridor heatmap](#corridor-heatmap)
- [Interface](#interface)
- [Running locally](#running-locally)
- [Tests and quality checks](#tests-and-quality-checks)
- [API](#api)
- [Project structure](#project-structure)
- [Assumptions and limitations](#assumptions-and-limitations)

---

## How it works

```mermaid
flowchart LR
    UI["React + MapLibre<br/>(Vite, TypeScript)"] -->|POST /api/trip-plan| API[Django REST API]
    UI -->|POST /api/heatmap| API
    UI -->|GET /api/geocode| API
    API -->|truck routes + alternatives,<br/>geocoding| TT[(TomTom)]
    API -->|hourly wind, gusts,<br/>rain, snow| OM[(Open-Meteo)]
    API --> R["risk/ (pure Python)<br/>classify · sample · recommend"]
```

1. **Routes.** TomTom's Routing API is called with `travelMode=truck`, the gross vehicle weight and the departure time, and is asked for 2 alternatives. If it returns fewer than 3 distinct routes, extra candidates are planned through via-points placed beside the trip's midpoint. A candidate is kept only if it shares less than 85% of its road with every route already chosen and takes no more than 1.6× the fastest time.
2. **Checkpoints.** Each route is sampled at 10, 25 and 50 miles in one request, so switching the interval in the UI is instant. Every checkpoint gets an ETA.
3. **Weather.** All checkpoint positions are fetched from Open-Meteo in batched requests, and each checkpoint is read **at its own ETA**. If the server's free quota is used up, the browser fetches the same forecasts instead (see [Browser fallback](#browser-fallback-for-the-weather-quota)).
4. **Risk.** Each checkpoint is classified with the rules below, and each route gets risk miles by level and a mile-weighted average risk.
5. **Recommendation.** Routes are ranked with the required order, and the reason is explained in plain words.
6. **Heatmap.** A second request builds a grid covering every route with 49 hourly frames. The frontend loads it once, and moving the slider never refetches.

All rule logic lives in `backend/risk/` as pure functions with no I/O, which is why it is covered so thoroughly by tests.

---

## Risk rules (exactly as implemented)

The brief's table overlaps at the band edges (e.g. rain "0.10–0.25" and "0.25–0.50"). This implementation uses **half-open bands: a value exactly on a boundary goes to the higher, safer level**. The one exception is where the table itself says ">": rain at exactly 1.00 in/hr and snow at exactly 3.0 in/hr are still **Severe**.

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | < 25 | 25 – < 35 | 35 – < 45 | 45 – < 55 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10 – < 0.25 | 0.25 – < 0.50 | 0.50 – 1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5 – < 1.0 | 1.0 – < 2.0 | 2.0 – 3.0 | > 3.0 |

**Load rules** (they only ever *raise* the wind level):

| Wind | Load | Result |
|---|---|---|
| ≥ 55 mph | any | No Travel |
| 45 – < 55 mph | > 30,000 lb | No Travel (otherwise Severe) |
| 35 – < 45 mph | > 40,000 lb | Severe (otherwise High) |

"More than" is strict: exactly 30,000 lb or 40,000 lb does **not** trigger a rule.

A checkpoint's level is the **worst** of the (load-adjusted) wind, rain and snow levels. The reason names whatever drove it, e.g. *"Severe: wind 40 mph with 42,000 lb load"*. Wind uses the **sustained** 10 m wind speed. Gusts are shown everywhere but are not used for classification, because the brief's thresholds are for wind and the gust forecast is noisier.

Code: [`backend/risk/classify.py`](backend/risk/classify.py). Every edge value in both tables is pinned by tests in [`test_classify.py`](backend/risk/tests/test_classify.py) (24.99 / 25 / 34.99 / 35 …, 30,000 / 30,001 / 40,000 / 40,001 lb).

---

## Route recommendation

Routes are compared on this key; lower is better at each step:

1. **No Travel miles.** This is not in the brief's list, but a mile you must not drive is strictly worse than a Severe one, so it ranks first.
2. **Severe miles**
3. **High miles**
4. **Average risk**: the mile-weighted mean of the level scores (Low 0 … No Travel 4)
5. **Travel time**

Miles are rounded to 0.1 mi and average risk to 0.01 before comparing, so floating-point noise can never decide between routes.

The reason is written in the terms a driver cares about: *why not the fastest route?* For example:

> Route B has fewer Severe miles (0.0 mi vs 69.0 mi) than the fastest route, Route A. It takes 18 min longer, but weather risk comes first. *(illustrative)*

When the risk is equal, it says the fastest route wins and by how much. If **every** route crosses No Travel conditions, the app still ranks them but shows a warning to delay departure or reduce the load.

The recommendation is computed **per interval**, because 10-mile and 50-mile sampling can see different weather.

Code: [`backend/risk/recommend.py`](backend/risk/recommend.py).

---

## Checkpoints and ETAs

- **Placement.** Checkpoints are placed every *N* miles along the actual road geometry, always including the origin (mile 0) and the destination. Mile markers are scaled to TomTom's official route length, so they match the reported distance exactly.
- **ETA.** TomTom returns the cumulative travel time at every turn instruction. That gives a time-vs-distance profile, and each checkpoint's ETA is interpolated along it. Slow city stretches and fast interstate stretches are reflected, rather than assuming an average speed.
- **Risk miles.** Each checkpoint represents the road **halfway to each neighbouring checkpoint**, so the segments add up exactly to the route length. The map colours exactly those stretches, so what you see is what is counted.

Code: [`backend/risk/sampling.py`](backend/risk/sampling.py).

---

## Weather data

[Open-Meteo](https://open-meteo.com/) hourly forecast (free, no key) provides `wind_speed_10m`, `wind_gusts_10m`, `rain` and `snowfall` in mph and inches. The units reported in every response are checked, and values are converted if the provider ever answers in metric.

Reading a value at a checkpoint's ETA:

- **Wind and gusts** are instantaneous values, so they are linearly interpolated between the two surrounding hours.
- **Rain and snow** are hourly totals stamped at the *end* of the hour. The rate the truck drives through at time *t* is therefore the value for the hour that contains *t*. A total over one hour is a rate in in/hr.

**Quota-aware batching.** Open-Meteo's free tier counts every location in a batched request (600 per minute, 10,000 per day). Points are snapped to a grid, and the grid size adapts so that one trip plan uses at most **250 locations** and its heatmap at most **240**:

- Regional trips keep 0.1° (~7 mi) resolution.
- Chicago → Denver with three routes (~3,500 route-miles) uses about 0.25°, the resolution of the global GFS model itself.

Responses are cached for 30 minutes per (cell, day), and TomTom routes for 10 minutes, so repeat plans are fast.

### Browser fallback for the weather quota

Open-Meteo's free quota is counted **per IP address**. On shared hosting such as Render's free plan, many apps share the same outbound IPs, so the server's daily quota can be used up by others. The app handles this without giving up any server-side logic:

1. The frontend sends `X-Client-Weather: 1`, meaning "I can fetch weather myself".
2. If Open-Meteo refuses the server, the API answers **202** with `code: "weather_needed"` and the exact Open-Meteo requests to make (cells, date range, units). These are at most 3 requests of 100 locations each.
3. The browser makes those requests with **its own** quota and repeats the API call with the results attached.
4. The server checks the units exactly as for its own responses, then runs the same sampling, risk rules and ranking.

Browser-supplied weather is used **only for that request** and is never cached, so one visitor can never change another visitor's results. The browser keeps what it fetched for 30 minutes, so re-planning the same trip (for example with another load) needs no new weather requests. If Open-Meteo reports its per-minute limit, the browser waits 15 s and retries once. After a refusal, the server goes straight to the fallback for 10 minutes. Setting `OPEN_METEO_API_KEY` (a paid Open-Meteo plan) removes the need for the fallback.

Code: [`backend/weather/open_meteo.py`](backend/weather/open_meteo.py), [`frontend/src/api/weather.ts`](frontend/src/api/weather.ts).

---

## Corridor heatmap

- **Corridor.** A band about 25 miles either side of every route is covered by grid cells. The finest grid that fits the cell budget is used.
- **Frames.** There are 49 frames: departure +0 h through +48 h, anchored at the exact departure time. Each frame holds the risk level (same rules and same load as the checkpoints), wind, rain and snow for every cell.
- **Layers.** **Risk** uses the same colours as the checkpoints, and Low is left clear. **Wind, Rain and Snow** use a light-to-dark blue scale, with wind colour stops on the risk thresholds (25 / 35 / 45 / 55 mph).
- **Cells, not a blur.** Each cell's colour maps exactly to the legend, and hovering a cell shows its value at that hour.
- **Smooth scrubbing.** Geometry is uploaded once. Each slider step writes one number per cell into MapLibre's *feature-state*, so nothing is re-tiled or re-uploaded. Measured in the browser, a slider step takes **~17 ms median** (one frame at 60 fps). There is also a play button.
- **Truck marker.** It shows where the selected route's truck is at the slider's time, so you can see the weather it will actually meet. The dock under the map says which mile it is at.

## Interface

- **Nothing covers the map.** The heatmap controls and the legend sit in a bar under the map instead of floating over the routes.
- **Results first.** After planning, the form folds into a one-line trip card ("Edit trip" opens it again, with the values kept), so the recommendation and routes are visible without scrolling.
- **Wind and risk along the route.** A chart in the sidebar plots sustained wind and gusts by mile against the 25 / 35 / 45 / 55 mph thresholds. A strip underneath shows each checkpoint's overall risk, including rain, snow and the load rules. Hovering it reads out any checkpoint, and clicking selects it in the table and on the map.
- **Responsive clicks.** Route lines are uploaded to the map once per plan, and selecting a route only changes a layer filter. Same-level stretches of road are merged into one line. Table rows are memoised, and the 100-row table and chart render in a deferred React pass, so the clicked card and the map update immediately. In the browser, switching route or interval went from 90–135 ms long tasks to under 50 ms.
- **Fast plans.** Route geometry is simplified once (with a linear pre-pass before Douglas–Peucker) and cached with the route, and distances along each route are measured once for all three intervals. A repeat Chicago → Denver plan takes about 0.24 s of server time, down from about 3 s.

---

## Running locally

**Requirements:** Python 3.12+, Node 20.19+ (or 22.12+), and a free TomTom developer key ([developer.tomtom.com](https://developer.tomtom.com/): create a key with *Routing API*, *Search API*, *Geocoding API* and *Reverse Geocoding API*).

### 1. Configure

```bash
cp .env.example .env       # Windows PowerShell: Copy-Item .env.example .env
```

Then edit `.env`:

| Variable | Purpose |
|---|---|
| `TOMTOM_API_KEY` | TomTom key (server-side only; never sent to the browser) |
| `OPEN_METEO_API_KEY` | *Optional.* Open-Meteo customer key. Without it the free API is used, whose quota is counted per server IP address |
| `WEATHER_SERVER_FETCH` | *Optional.* `0` makes the browser fetch all weather (used to test the fallback locally). Default `1` |
| `DJANGO_SECRET_KEY` | Any long random string |
| `DJANGO_DEBUG` | `1` for local development, `0` in production |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names (Render's host name is added automatically) |

### 2. Backend (Django, port 8000)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python manage.py migrate
python manage.py runserver
```

### 3. Frontend (Vite, port 5173)

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite proxies `/api` to Django, so no CORS setup is needed.

### Production-style run (one server)

Django serves the built React app itself; this is how it runs when hosted:

```bash
cd frontend && npm run build && cd ../backend
DJANGO_DEBUG=0 python manage.py runserver   # Windows: $env:DJANGO_DEBUG=0; python manage.py runserver
```

Open http://localhost:8000. Run `npm run build` **before** starting Django: with debug off, WhiteNoise indexes the built files at startup.

---

## Tests and quality checks

```bash
# backend (142 tests): risk rules, sampling, ranking, TomTom/Open-Meteo parsing, API
cd backend && pytest && ruff check . && ruff format --check .

# frontend (21 tests): geometry slicing, truck position, heatmap paint, formatting, weather fallback
cd frontend && npm test && npm run typecheck && npm run lint && npm run build
```

The backend tests never call the real APIs: TomTom and Open-Meteo are replaced with deterministic fakes.

---

## API

| Method | Path | Body / query | Returns |
|---|---|---|---|
| `POST` | `/api/trip-plan` | `{origin, destination, departure, load_lbs}`. A place is `{label}` (geocoded on the server) or `{label, lat, lon}` (from autocomplete). | Routes with geometry, checkpoints and summaries for 10/25/50 mi, plus a recommendation per interval |
| `POST` | `/api/heatmap` | `{routes: [[[lon, lat], …], …], departure, load_lbs}` | Corridor cells and 49 hourly frames of risk / wind / rain / snow |

Both `POST` endpoints accept an optional `weather` field holding browser-fetched forecasts (see [Browser fallback](#browser-fallback-for-the-weather-quota)). They may answer `202` with `code: "weather_needed"`.
| `GET` | `/api/geocode?q=` | text, 2+ characters | Up to 6 US/Canada places |
| `GET` | `/api/health` | — | `{"status": "ok"}` |

**Validation:**
- Load must be 0–80,000 lb.
- Departure must be between 1 hour ago and 10 days ahead. The forecast reaches about 16 days, and this leaves room for the drive plus the 48 h heatmap.
- Trips are limited to 3,000 miles.

**Errors** always come back as JSON `{"error": "…"}` and never as a stack trace:
- 400 for invalid input,
- 422 for a trip that can't be planned (unknown place, unroutable, same place),
- 502, 503 or 504 when TomTom or Open-Meteo fails, rate-limits or times out.

Trip plans and heatmaps are limited to 20 requests per minute per client, to protect the API quotas.

---

## Project structure

```
backend/
  config/            settings (env-driven), URLs
  risk/              pure rule logic: classify.py, sampling.py, recommend.py (+ tests)
  routing/           tomtom.py (routes, 3-route fallback, geocoding), geometry.py
  weather/           open_meteo.py (batched, cached, unit-checked), corridor.py (heatmap grid)
  api/               serializers (validation), services (orchestration), views, SPA fallback
  common/            HTTP client with timeouts/retries, typed upstream errors
frontend/src/
  api/               typed client + response types mirroring the backend
  lib/               geo (risk segments, truck position), heatmap, risk colours, formatting
  components/        TripForm, PlaceInput, MapView, RouteCards, CheckpointTable,
                     ForecastControls, Legend, RiskBar, RiskProfile, TripSummary
docs/LOOM_SCRIPT.md  walkthrough script
```

---

## Assumptions and limitations

- **Gross weight for routing.** TomTom needs the gross vehicle weight, so the request adds an assumed 35,000 lb tractor-trailer tare to the entered load. The risk rules use the entered **load**, as the brief specifies.
- **Shared-IP weather quota.** On shared hosting the server's free Open-Meteo quota can run out. The browser then fetches the forecasts instead (one extra round trip, about 1 s). Visitors who are themselves rate-limited by Open-Meteo get a clear "weather service is busy" message.
- **Forecast resolution.** Long trips use a coarser weather grid (see [Weather data](#weather-data)) to stay inside Open-Meteo's free quota. A paid Open-Meteo key would allow 0.1° everywhere.
- **Cold-start time.** A first plan for a long trip takes about 6–8 s, mostly TomTom calculating truck alternatives over 1,000+ miles. Repeats are cached for 10 minutes.
- **Short trips.** These may have fewer than 3 genuinely different routes. The app then shows what exists and says so instead of inventing near-duplicates.
- **Forecast, not observation.** Risk is based on forecasts, which get less reliable further ahead.
- **Region.** Geocoding is limited to the US and Canada.

---

Routing and geocoding © TomTom · Weather data © [Open-Meteo](https://open-meteo.com/) (CC BY 4.0) · Map © OpenStreetMap contributors, tiles by OpenFreeMap.
