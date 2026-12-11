# Loom walkthrough script (target: about 8 minutes)

Times are cumulative. Each block has **what to show** and **what to say**. The words are a guide: say them in your own voice and don't read them out.

---

## Before you record (10 minutes of prep)

1. **Wake the app.** Open the hosted URL about 5 minutes before you start (the free Render instance sleeps). Then plan **Chicago → Denver** once, so routes and weather are cached and the live demo answers in about 1 second instead of about 7.
2. **Find today's interesting weather.** Real forecasts change every day, so the risk you see depends on the weather. Before recording:
   - Plan Chicago → Denver at **25,000 lb** and then at **45,000 lb** (same departure). Note whether any checkpoint changes level. A change only shows up where the wind is 35–54 mph.
   - If both are all Low, try a windier corridor such as **Denver, CO → Cheyenne, WY**, **Amarillo, TX → Albuquerque, NM** or **Billings, MT → Rapid City, SD**, or move the departure a day ahead. Use the heatmap's **Wind** layer and the slider to find a windy day.
   - If no corridor is windy today, show the load rules **in the code and tests** in block 6 instead. Say so plainly: the forecast is calm today.
3. **Prepare the screen.**
   - Browser window at least 1366 × 800, zoom 100%, other tabs closed, notifications off.
   - Your editor open on the repo, with these tabs ready in this order:
     1. `backend/risk/classify.py`
     2. `backend/risk/tests/test_classify.py`
     3. `backend/risk/recommend.py`
     4. `backend/risk/sampling.py`
     5. `backend/weather/open_meteo.py`
     6. `frontend/src/components/MapView.tsx`
   - A terminal in `backend/`, ready to run `pytest -q`.
4. **Don't show `.env`.** It holds your TomTom key. Keep it closed and out of the file tree on screen.

---

## 0:00 – 0:30 · Intro

**Show:** the app's start screen (empty map, the form on the left).

**Say:**
> "Hi, I'm ___. This is my Weather-Aware Truck Routing app for the Spotter assessment. A driver enters where they're going, when they leave and how heavy the load is. The app plans three truck routes, checks the forecast at every checkpoint *at the time the truck will actually be there*, rates each checkpoint with the given wind, rain, snow and load rules, and recommends the safest route. It's React and TypeScript on the front, Django on the back, TomTom for truck routing and Open-Meteo for weather."

---

## 0:30 – 1:15 · Planning a trip

**Show:**
1. Type "Chic" into Origin. The suggestions appear; pick **Chicago, IL**. Point at the ✓.
2. Pick **Denver, CO** for Destination.
3. Leave the departure on the next whole hour. Set the load to **45,000**.
4. Click **Plan routes**.

**Say:**
> "Addresses autocomplete through TomTom, and the check mark means we have exact coordinates. Departure is in my local time. Load is in pounds, because the load rules are in pounds. When I plan, the server asks TomTom for truck routes using the truck's weight, so it avoids roads trucks can't use. If TomTom returns fewer than three, it builds extra candidates and only keeps ones that are genuinely different, so I never show three copies of the same road."

---

## 1:15 – 2:30 · The three routes and the recommendation

**Show:**
1. The map fitting to three routes with the A/B/C labels.
2. The **recommendation box** at the top of the sidebar. Read its reason out.
3. Move the mouse down the **route cards**: distance, drive time, arrival, the coloured risk bar, risk miles, average risk and worst level.
4. Click **Route C** (or a card with some risk), then click back to the recommended one.

**Say:**
> "Here are three routes. Each card has distance, drive time, arrival, and how many miles fall into each risk level. The bar shows that split. The recommendation follows the ranking in the brief: fewest Severe miles first, then fewest High miles, then the lowest average risk, and only then the shortest time. I put No Travel miles above all of that, because a mile you're not allowed to drive is worse than a Severe one.
>
> The reason is written to answer the driver's real question: *why not the fastest route?* Here it says ___ [read it]. Clicking a card selects that route on the map."

---

## 2:30 – 3:45 · Checkpoints, ETAs and risk on the map

**Show:**
1. The **interval** control: switch 10 → 25 → 50 mi and back to 10. Point out the checkpoint count changing in the table header.
2. Scroll the **checkpoint table**: mile, ETA, wind (gusts), rain, snow and the risk badge.
3. Click a row (a Moderate or higher one if any). The map flies to it and a popup pins open. Read the popup: ETA, wind and gusts, rain, snow and the reason.
4. Hover a few checkpoints on the map to show the tooltip.
5. Point at the coloured stretches of the selected route.
6. Hover the **Wind and risk along Route X** chart in the sidebar: the readout above it follows the cursor. Click a peak to jump to that checkpoint.

**Say:**
> "Checkpoints are placed every 10, 25 or 50 miles along the actual road. All three are calculated in one request, so switching is instant. Each ETA comes from TomTom's own travel-time profile along the route, so slow city miles and fast interstate miles are reflected. I don't assume an average speed.
>
> Weather is read at that ETA. Wind is interpolated between forecast hours. Rain and snow use the hour the truck is driving through, as inches per hour.
>
> Each checkpoint stands for the road halfway to its neighbours. That's how risk miles add up exactly to the route length, and the colours on the map are exactly those stretches. What you see is what gets counted."

---

## 3:45 – 5:00 · Corridor heatmap and forecast slider

**Show:**
1. The **Weather heatmap** panel at the bottom. Drag the slider slowly from +0 h to +48 h, then quickly back and forth to show it stays smooth.
2. Press **play** and let it run for a few seconds. Point at the **truck marker** moving along the selected route and the label "+N h, day time".
3. Switch the layer: **Risk → Wind → Rain → Snow**. Point at the legend changing and the **corridor peak** number.
4. Hover a heatmap cell to show its value.
5. Untick **Weather heatmap** and tick it again.

**Say:**
> "This is the weather along the whole corridor, about 25 miles either side of every route, for the next 48 hours from departure. The Risk layer uses the same rules and the same load as the checkpoints, so the colours mean the same thing everywhere. Low is left clear, so only real risk stands out.
>
> The truck marker shows where the truck will be at that hour, so you can see whether it actually meets the weather or misses it.
>
> All 49 hours are loaded once. When I move the slider, the map's geometry isn't touched: each cell just gets a new number through MapLibre's feature-state. I measured each slider step at about 17 milliseconds, which is one frame at 60 fps."

---

## 5:00 – 5:45 · Load weight changes the risk

**Show:** (use what you found during prep)
- **If you found wind of 35–54 mph:** change the load from **25,000** to **45,000**, plan again, and compare the same checkpoint. It goes High → Severe (35–44 mph), or Severe → No Travel (45–54 mph). Read the reason in the popup, "… with 45,000 lb load".
- **If the forecast is calm today:** say so and go straight to block 6, where the tests show it.

**Say:**
> "The load rules only ever raise the wind rating. Above 40,000 pounds, 35 to 44 mph wind becomes Severe. Above 30,000, 45 to 54 becomes No Travel. And 55 or more is No Travel for any load. Here the same checkpoint goes from ___ to ___ just because the trailer is heavier, and the reason says why."

---

## 5:45 – 7:30 · Code tour

**Show and say, file by file:**

1. **`backend/risk/classify.py`** (about 25 s): scroll the band functions and `classify_wind_with_load`.
   > "All rule logic is in one small module of pure functions with no network calls. The brief's table overlaps at its edges, so I chose half-open bands where a value exactly on the line goes to the higher, safer level, except where the table itself says 'greater than'. That's written in the README."

2. **`backend/risk/tests/test_classify.py`** (about 20 s): scroll the parametrized boundary cases, then run `pytest -q` in the terminal and show it passing.
   > "Every boundary is pinned by a test: 24.99 and 25 miles an hour, exactly 30,000 and 30,001 pounds, and so on. There are 142 backend tests, and none of them call the real APIs."

3. **`backend/risk/recommend.py`** (about 20 s): show `rank_key` and `_explain`.
   > "The ranking is a single sort key in the brief's order. Miles are rounded to a tenth before comparing, so floating-point noise can never pick the winner."

4. **`backend/risk/sampling.py`** (about 15 s): show `sample_checkpoints`.
   > "This places checkpoints along the road and interpolates ETAs from TomTom's time profile."

5. **`backend/weather/open_meteo.py`** (about 20 s): show `choose_grid` and `CELL_BUDGET`.
   > "Open-Meteo's free tier counts every location, so I snap points to a grid that adapts to the trip: fine for regional trips, coarser for 1,000-mile ones. That keeps each plan inside the quota. Results are cached, and the units in each response are checked."

6. **`frontend/src/components/MapView.tsx`** (about 20 s): show the `setFeatureState` effect.
   > "On the frontend, everything on the map is a MapLibre layer, not React markers, and the slider writes feature-state. That's why it stays smooth."

---

## 7:30 – 8:15 · Trade-offs and wrap-up

**Show:** the README on GitHub, scrolled to **Assumptions and limitations**.

**Say:**
> "A few honest trade-offs. TomTom needs gross weight, so I add an assumed 35,000-pound tare to the load, but the rules use the load itself, as the brief says. Long trips use a coarser weather grid to stay within the free quota. A first plan for a long trip takes about seven seconds, mostly TomTom calculating truck alternatives, and repeats are cached. And very short trips may not have three genuinely different routes, so the app shows what exists and says so.
>
> With more time I'd add stored trip history and a paid weather tier for finer grids. Everything is in the README: the exact rules, how to run it, and the tests. Thanks for watching."

---

## If something goes wrong while recording

- **Slow first plan:** say "the first request warms the cache" and wait. Don't cut it.
- **An error banner:** that's fine to show. Read it ("errors are always a clear message, never a stack trace"), click **Try again**, and keep going.
- **Over 10 minutes:** cut block 6 down to `classify.py` + the tests only.
