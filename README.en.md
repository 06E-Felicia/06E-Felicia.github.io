# Shenzhen Middle School Weather Club

[简体中文](README.md) · English

The Shenzhen Middle School Weather Club website brings together local weather and warnings, severe-convection simulations for South China, an interactive warm-sector rainfall game, a Japanese railway and rail pass map, and flight data pages. GitHub Pages hosts the site. GitHub Actions updates weather snapshots, and simulations run in the visitor’s browser.

[Home](https://06e-felicia.github.io/) · [School Closure Simulator](https://06e-felicia.github.io/Vacation.html) · [StormSim Astra](https://06e-felicia.github.io/simulator.html) · [StormSim Sol](https://06e-felicia.github.io/simulator-sol.html) · [JPRail](https://06e-felicia.github.io/JPRail.html)

## Pages and features

| Page | Features |
| --- | --- |
| [index.html](index.html) | Current Shenzhen weather, site navigation, and year-round precipitation alerts |
| [forecast.html](forecast.html) | Seven-day weather forecast |
| [nowcast.html](nowcast.html) | GitHub-generated radar nowcasts, strong-echo monitoring by district, and persistent radar coverage |
| [warnings.html](warnings.html) | Snapshot of official warnings and links to the issuing authority |
| [Vacation.html](Vacation.html) | Warm-sector downpours, training echoes, simulated Shenzhen warnings, and a three-day homework decision game |
| [simulator.html](simulator.html) | StormSim 2.5 Astra, a more detailed severe-convection simulation for South China |
| [simulator-sol.html](simulator-sol.html) | StormSim 2.5 Sol, a multiscale stochastic squall-line model |
| [VacationReplay.html](VacationReplay.html) | Offline viewer for previously generated School Closure Simulator replays |
| [Flightdat.html](Flightdat.html) | Selected flights across seven airports, with automated collection attempts every ten minutes |
| [JPRail.html](JPRail.html) | Japanese railway map with pass coverage, including Seishun 18, fares, operator selection, main-line groupings, and metropolitan areas |
| [Feimadat.html](Feimadat.html) | Legacy VariFlight page and data tools. Access is through its direct URL, and the collection workflow runs manually. |
| [agent.html](agent.html) | Link to the weather assistant |

The weather pages show public data snapshots. The radar nowcast follows Flightdat updates year-round and uses the National Meteorological Centre’s South China radar composite to monitor 74 representative subdistrict points in Shenzhen. The earliest time in the arrival window must be at least 60 minutes after publication to qualify for the “one hour or more” label. The nowcast tracks radar echoes aloft. Consult the meteorological authorities for official warnings. [South China radar composite](https://www.nmc.cn/publish/radar/huanan.html)

### Precipitation nowcasting and verification

The backend reads scans from the preceding 36 minutes. The reflectivity legend identifies yellow and stronger echoes from 30 dBZ and strong cores from 40 dBZ. Shenzhen target points use an approximate alignment to the Pearl River estuary coastline. The radar view is cropped to about 200 km around Shenzhen. Echoes, the basemap, and motion arrows share the original image’s pixel coordinates.

The algorithm associates neighboring cells separated by roughly 20 km or less and shows one outline and representative motion arrow for each line or dense cluster. Joint matching preserves gaps between echoes so district warnings reflect actual coverage. It also matches portions of rainbands and handles short-lived cells and persistent coverage. If independent peak matches produce an unstable trajectory, the model fits one velocity across the full overlap scores and rejects near-stationary or inconsistent solutions. Small or low-confidence matches are limited to 60 minutes, and cells supported only by the two latest scans are limited to 30 minutes. A long-lead forecast from the joint fit requires all five speed and direction perturbations to reach the same target within a 24-minute arrival window. Each scenario must reach the same representative point on two consecutive steps.

Discontinuous lines use local matching windows. Beyond 45 minutes, line-segment forecasts keep only pixels supported by both aligned earlier scans. Compact cells apply the same rule beyond 60 minutes. Similar matching peaks favor the smaller displacement. After two consecutive periods of observed expansion, the model can project the cell edge by up to about 3 km over 24 minutes. A point is marked as experiencing renewed echo coverage when at least two scans separate two rainfall pulses and both latest scans still cover that point.

### Early flood season verification

This cross-source evaluation uses 12-minute composite images from the Hong Kong University of Science and Technology archive. The archive’s 3 and 15 mm/h color bins approximate the South China composite’s 30 and 40 dBZ thresholds. Each window uses nine forecast start times with a simulated six-minute publication delay. Withheld scans show whether the same representative point was covered persistently. The eight windows contain 72 starts. The table reports hits / false alarms / misses for the first persistent coverage of areas that were clear at the start. [HKUST radar archive](https://envf.ust.hk/dataview/hko_radar/current/)

| Event | Area | 1–120 min, baseline → revised | 60–120 min, baseline → revised |
| --- | --- | --- | --- |
| Bow echo, squall lines, and frontal severe convection (3 windows) | Fixed points in the Pearl River Delta | 242 / 204 / 359 → 256 / 184 / 345 | 6 / 14 / 283 → 5 / 8 / 284 |
| Same events | Shenzhen districts | 16 / 18 / 29 → 15 / 17 / 30 | 1 / 1 / 44 → 1 / 2 / 44 |
| Warm-sector rainstorm, 20–21 May 2026 (3 windows) | Fixed points in the Pearl River Delta | 85 / 151 / 291 → 82 / 148 / 294 | 0 / 6 / 174 → 0 / 7 / 174 |
| Same event | Shenzhen districts | 3 / 7 / 39 → 3 / 8 / 39 | 0 / 1 / 15 → 0 / 1 / 15 |
| Independent warm-sector rainstorm test, 4 May 2024 (2 windows) | Fixed points in the Pearl River Delta | 19 / 72 / 347 → 21 / 71 / 345 | 0 / 3 / 157 → 0 / 4 / 157 |
| Same event | Shenzhen districts | 5 / 4 / 69 → 5 / 4 / 69 | 0 / 0 / 28 → 0 / 0 / 28 |

For linear convection across the Pearl River Delta, the revised two-hour forecast added 14 hits and reduced false alarms by 20. Shenzhen district results were mixed, and neither warm-sector event produced a hit there at 60–120 minutes. Constructed sequences verified short-term expansion, short-range nowcasting when the latest six-minute scan is missing, discontinuous-line handling, and renewed-coverage detection. [Bow echo](https://www.hko.gov.hk/en/publica/mws/files/mws202503.pdf#page=12) · [Squall lines on 17 April 2026](https://www.weather.com.cn/video/2026/04/4597081.shtml) · [Frontal convection on 3 May](https://www.hko.gov.hk/sc/%E5%A4%A9%E6%B0%A3%E9%9A%8F%E7%AC%94/110522/%EF%BB%BF%E7%BB%86%E7%9C%8B%E6%98%A5%E6%9C%AB%E5%87%89%E6%84%8F) · [2026 Shenzhen warm-sector rainstorm](https://weather.sz.gov.cn/xingxigongkai/gongzuodongtai/content/post_12800675.html) · [2024 Shenzhen warm-sector rainstorm](https://www.sznews.com/news/content/2024-05/06/content_30917596.htm)

The window start times in UTC+8 are 2025-03-15T12:36, 2026-04-17T12:36, 2026-05-03T11:36, 2026-05-20T17:36, 2026-05-21T03:36, 2026-05-21T07:36, 2024-05-04T05:36, and 2024-05-04T11:36. Save archive images as `YYYYMMDDHHMM.png` in a temporary directory. Install the dependencies in `auto_update/requirements-radar.txt`, set `RADAR_FRAMES_DIR` and `RADAR_BASELINE_FILE` to the corresponding paths, and run:

```sh
python -B development/scripts/verify_radar_nowcast.py 2026-05-20T17:36 --step 12 --cases 9 --lag 6 --source hkust --frames-dir "$RADAR_FRAMES_DIR" --region shenzhen --baseline "$RADAR_BASELINE_FILE"
```

Use `--region prd` for the fixed Pearl River Delta points and `--source nmc` for original South China frames. The script outputs statistics only.

## JPRail map

The interactive map shows Japanese rail lines and coverage for JR and private railway passes, Seishun 18, and urban transit passes. It includes adult fares in yen, validity, train restrictions, and operator references. [JPRail](https://06e-felicia.github.io/JPRail.html)

- **Subways and passes** cover 41 lines across nine cities, using operator reference colors and independent toggles. The catalog includes 23 common daily, hourly, and combined tickets. Pass details identify fares, validity, train limits, and stations where trains may pass through without allowing boarding or alighting.
- **Pass filters** cover all JR or any of its six operators, all private railways or individual pass issuers, and the nine subway cities.
- **Operator selection** lets you search and combine six JR and 112 non-JR conventional rail operators.
- **Line groups** cover Shinkansen, main lines, local and other JR lines, and private railways. The 28 main-line groups combine same-name segments across companies and transferred sections while retaining current operators and line colors.
- **Metropolitan areas** cover 11 regions, using documented central stations and radii to select complete station-to-station segments. Shinkansen lines remain visible in light gray with station details and search available. Leaving the regional view restores normal Shinkansen browsing.
- **Map comparison** keeps matching lines in their original colors. Other lines appear in `#7A828A` at 80% opacity with the same width, for both line filtering and pass selection. Gray lines are visual references.
- **Operator boundaries** use blue diamonds. Station tooltips and details indicate whether a boundary also limits the selected pass.
- **Controls** allow one pass at a time. Applying a line filter clears the pass selection, and selecting a pass clears line filters. “All lines” restores the full network and keeps the current map position and zoom. Station names appear as you zoom in. Scroll-wheel, trackpad pinch, and mobile navigation are supported.

For local use, open “启动本地预览.command” and select JPRail from the home page. Metropolitan regions are browsing aids. Consult operator rules for travel and purchases, since line geometry and facilities can change. [JPRail data and sources](assets/data/jprail/README.md) · [Validation summary](development/docs/jprail-validation.md)

## School Closure Simulator

Current model version **vacation-1.53.0**. The game uses a parameterized South China warm-sector rainstorm model. Randomized environments can produce a range of rainfall outcomes. Use the simulator for exploration.

Initiation favors broad areas near Yangchun and Shanwei, with local variation controlled by the seed. Terrain exposure, jet deceleration, and humidity must still support initiation. A more westerly flow can trigger cells along eastern Guangdong’s hills, while a more southerly flow can supply the western foothills. Training roots and cells can shift within a limited range. New sources can form southward or eastward along the warm side of a cold pool. Cold pools mature locally as precipitation and cold air accumulate. Young cold pools spread slowly, and mature pools spread asymmetrically with wind and terrain. Stratiform cloud water is gradually transported from the vicinity of convective cores. Offshore initiation and cold-pool redevelopment require a current jet deceleration zone.

Version 1.49 expands the candidate zone 2–12 km ahead of mature training echoes and adjusts initiation probability with distance and jet deceleration. In more southerly flow, initiation over the Pearl River Delta becomes more likely with higher humidity and an approaching cold pool from the west. Persistent sources and new sources use the same slope-lift criterion. Cooperating training groups share small oscillations.

Version 1.50 adds moisture-fed connections between sources and limited deflection of steering. Convective cores are about 16% narrower across the flow. A group oscillates in phase, and individual cells can shift laterally by up to 4.5 km. Initiation and persistence over the mountains of the Shangchuan, Xiachuan, and Nan’ao islands also depend on the jet deceleration zone.

Version 1.51 revises the along-flow and cross-flow axes of precipitation cores and delays decay in cells with sustained inflow. Along-flow and cross-flow spacing reduces duplicate initiation and limits new sources deep inland in eastern Guangdong.

Version 1.52 removes duplicate along-path decay from the updraft-area calculation, allowing moisture-fed training to extend farther in more southerly flow. Coastal hills at least 12 km apart can independently regenerate cells if each meets windward-lift and warm-moist connectivity criteria. Ordinary candidates use a wider minimum spacing. Westerly conditions further reduce the weight of inland hills in western Guangdong, and the cold-pool leading edge follows the same directional constraints. The compact validation run also counts active sources in each connected strong-echo area to distinguish regeneration at multiple sites from a single source persisting.

Version 1.53 compares available warm-moist inflow along connected paths, so drying near rain areas can redirect supply to a better inlet. Lateral moisture uptake is limited to the vicinity of the training root. Farther away, inflow is checked along the monsoon direction to avoid routing around broad cold pools. Cells decay after descending across a ridge, even when a smoothed ridge aligns with the wind. Mixed coastal cells use the actual windward foothills on adjacent land, recovering initiation east of Fenghuang Mountain while retaining the constraints on its northern lee slopes and on the sea.

### Simulation process

- Each run starts at 20:00 on the previous day and spans 72 hours. The main physics step is ten minutes. Conservative transport and cold-pool propagation use stable substeps when needed.
- Each run generates a random environment. The monsoon turns gradually in one direction over three days, while the jet and deceleration zones evolve continuously. Background flow is roughly 10–13 m/s and the jet roughly 13–15 m/s.
- Terrain, jet deceleration, humidity, lift, and the warm side of the cold pool govern initiation. Favorable conditions at the initiation source generate new cells, which then move with the flow.
- Windward and leeward terrain, plus the angle between wind and ridges, affect initiation and maintenance. North–south training is limited by the southernmost qualifying hills. More east–west training can develop offshore along a suitable cold-pool leading edge.
- Convective condensation, fallout, evaporation, cold pools, and stratiform echoes share a finite water budget. Core rain rates are capped at 100 mm/h, with excess water retained in the precipitation reservoir. Weak rain keeps the intensity produced by the model.
- Afternoon heating and moisture exchange modify humidity. Sources and cells decay when warm-moist inflow weakens. Wind, terrain, and random environments shift initiation locations and event durations between runs.

Version 1.47 broadens wind-angle sampling for the two starting regimes and randomizes the endpoint and pace of the three-day wind shift. Geographic inlet selection prioritizes the sampled wind direction. Local downslope checks apply in both westerly and southerly regimes, including when multiple coastal sources cooperate.

Version 1.43 adjusts early updraft size around training sources, allowing strong cores to form sooner near the initiation point. Downstream supply decays with distance from the source and after crossing ridges. Source areas near Enping and north of Zhuhai are narrower, and flow across organized ridges also limits regeneration from an existing source. Cell lifetimes and strong-core extension are shorter. Existing stratiform cloud and rain follow the transport equations.

The domain is 1,280 × 800 km. Numerical grid spacing is 5 km for the environment, 2.5 km for cold pools, 2 km for precipitation, and 1 km for rainfall accounting. Forecast skill depends on the model and observations. Display quality settings affect the rendered products.

### Maps, observations, and replay

| Map | Layer order |
| --- | --- |
| Regional map | Radar, southwest monsoon, one-hour rain, 24-hour rain, total rain |
| Shenzhen map | Radar, subdistrict warnings, one-hour rain, 24-hour rain, total rain |

The two maps support independent zooming, panning, and user-selected observation points. Observations stay synchronized with the displayed time. Replay covers the full period already calculated for the current run. Rolling and event-total precipitation are computed separately. Progress stays in browser local storage. A model upgrade may require a fresh run if a saved checkpoint becomes incompatible.

### Shenzhen warnings and the three-day game

The game uses **74 simulated representative subdistrict points**. Each independently samples model precipitation. The map displays warnings at those points, and neighbor links control propagation in the game.

Rolling one-, three-, and six-hour rainfall totals and recent rain persistence trigger yellow, orange, and red warnings. An orange-trigger point passes a yellow warning to adjacent points. A red-trigger point passes orange to its first ring of neighbors and yellow to the second ring. A warning can be downgraded after at least one continuous hour below its threshold. Reaching the threshold again resets the timer. The thresholds govern the game. [Rules and threshold sources](VACATION.md) · [Representative point data](assets/data/vacation-warning-stations.json)

Each day offers up to two decisions.

1. At **21:00**, choose whether to do your homework. Doing it skips the second decision for that night.
2. At **00:00**, if the homework is still undone, choose to catch up, go to sleep, or stay up.
3. While staying up, use the “回头是岸” button to catch up on homework.
4. The game settles the day by **07:30**. A simulated red rainstorm warning at any subdistrict from 00:00 to 07:30 can settle school closure early.

| Choice and outcome | Daily score |
| --- | --- |
| Do homework at 21:00 and school stays open | 1,000 |
| Skip homework, go to sleep, and school closes | 1,000 |
| Stay up from 00:00 without catching up, and school closes | 666 |
| Catch up at 00:00 and school stays open | 667 |
| Catch up after staying up and school stays open | `round(667 × (1 − minutes stayed up / 450))` |
| Make the wrong call, including catching up when school closes | 0 |

If a red warning follows doing or catching up on homework, the game displays “不赌就是赌自己输” (“Playing it safe is a bet you’ll lose”) and awards zero points. The regional and Shenzhen maps default to the southwest monsoon and subdistrict warning views respectively.

The maximum is 1,000 points per day and 3,000 across the three days. If you have zero points at 07:30 and skipped homework, a red warning later that day through 16:30 displays “在功亏一篑中屈服” (“So close, then defeated”). The score stays at zero. The simulation pauses for decisions, and replay leaves scores settled.

## StormSim Astra / Sol

StormSim uses models separate from the School Closure Simulator. Astra runs its Python, NumPy, and SciPy core through Pyodide in a browser worker. It simulates layered wind, temperature and moisture, fronts, convection, precipitation, cold pools, and gusts, with radar, wind by level, MUCAPE, observation points, and replay.

Astra defaults to a 6 km grid. Sol uses a separate JavaScript worker to generate a seeded pre-trough environment and local convergence before evolving cells, moisture, precipitation, and cold pools. Under vertical wind shear, the warm sector can develop a regenerating line of storms or discrete supercell-like cores. Playback can start as soon as the first frame is ready, and you can review completed frames while the simulation runs. The environment uses a 5 km grid, terrain forcing and cold pools use 2.5 km grids, precipitation uses a 2 km grid, and accumulation uses a 1 km grid. Main integration steps and replay intervals are ten minutes. Both simulators run in the browser without WRF, a compute server, or API keys. The first visit loads runtime and terrain assets. Runtime and storage requirements depend on device, grid, and simulated duration. [StormSim operation and validation](simulation/README.md)

## Run locally

Install Python 3, download the full project, and run this from the project root:

```sh
python3 -m simulation.preview
```

Keep the terminal running and open the displayed URL in a browser. For the School Closure Simulator alone, run:

```sh
python3 development/scripts/preview_vacation.py
```

On macOS, use the [double-click launchers](development/launchers) for the site preview, School Closure Simulator, and [local radar nowcast](development/launchers/启动本地雷达预警.command). The radar launcher runs analysis locally and opens the two-panel district warning view. Use HTTP to load the simulators, since browser workers, terrain, and binary assets depend on it.

The site uses prebuilt assets and can run without an npm build. Terrain and simulation code are included. Online basemaps, external runtimes, and linked sources may require an internet connection. Computed simulation products remain available if the basemap fails to load.

## Project layout and processing

| Path | Purpose |
| --- | --- |
| HTML files at the project root | Website and simulator entry points |
| `assets/scripts/` and `assets/styles/` | Page logic, styles, and frontend modules |
| `assets/scripts/vacation-model.js` | Warm-sector model, initiation, cell lifecycle, and water budget |
| `vacation-worker.js` and `vacation-wasm.js` in the scripts directory | Background simulation and numerical runtime integration |
| `vacation-game.js` and `vacation-warning.js` | Homework choices, daily scoring, and simulated subdistrict warnings |
| `vacation-store.js` and `vacation-resource.js` | Local progress, resource loading, and compatibility |
| `assets/data/`, `assets/wasm/`, and `assets/vendor/` | Terrain, stations, numerical binaries, and frontend dependencies |
| `simulation/` | Astra Python model, historical Sol reference core, browser preview, and documentation |
| `config.json` and `auto_update/` | Weather snapshots and update programs |
| `flightdata/` and `feimadata/` | Flight collection, snapshots, and documentation |
| `development/` | Launchers, reusable tests, statistical tools, and current validation summaries |
| `.github/workflows/` | Weather updates, Pages publishing, and manually runnable simulation and flight jobs |

The School Closure Simulator loads terrain and version information, initializes a random environment in a worker, advances transport and cold pools, diagnoses the environment, and handles cell initiation and evolution. It then produces precipitation and accumulation, evaluates subdistrict warnings and game events, and displays the results with local replay. The main physics step stays at ten minutes at all playback speeds.

## GitHub Pages deployment

1. Keep the complete entry points, `assets/`, `simulation/`, and `.nojekyll` in the deployment. The School Closure Simulator requires version scripts, workers, WASM, terrain metadata, and compressed and raw terrain assets.
2. In the repository’s **Settings → Pages**, select **GitHub Actions** and allow workflows to write to the repository and deploy Pages.
3. Pushing simulator changes to `main` triggers the weather update and site deployment workflow. You can also run “自动更新天气数据” manually. README-only changes may be skipped by the workflow’s path filters.
4. Check the update and Pages deployment in Actions. Weather updates may commit `config.json` separately. Sync those commits before pushing.

Routine weather and radar updates follow Flightdat completion. Site pushes and manual workflow runs can also trigger updates. GitHub scheduling may be delayed. Refreshing a page reads the latest published snapshot.

## Development and verification

Run targeted warm-sector checks in Node.js to avoid generating a full replay:

```sh
node development/tests/test_vacation_source_support.cjs
node development/tests/test_vacation_marine_initiation.cjs
node development/tests/test_vacation_windward_front.cjs
node development/tests/test_vacation_core_rate.cjs
```

For compact statistics, use `development/scripts/summarize_vacation_run.cjs`. Set `validationHours` to shorten checks while keeping `hours: 72` for the production background evolution. Existing Playwright tests cover initialization, maps, decision pauses, and checkpoint recovery. They require the test dependencies and Chrome.

The [current simulation validation summary](development/docs/vacation-validation.md) lists the tested cases and results. Targeted tests cover a subset of random seeds and three-day weather sequences.

Follow [AGENTS.md](AGENTS.md) for debug output. Put temporary configurations, screenshots, caches, and trial runs in a task-specific system temporary directory and remove the directory when finished. The default workflow avoids saving whole grids, frame-by-frame replays, and checkpoints. Retain reusable tests and one current validation summary. Keep account state, `.env`, browser authentication data, databases, and local archives out of Git. The user’s `trash/` directory is excluded from automatic cleanup.

## Data sources and credits

Retain attribution and licenses for basemaps, terrain, stations, and third-party runtime dependencies. Each component is governed by its own license. [Warm-sector terrain license](assets/data/vacation-terrain-LICENSE.md) · [Upstream attribution](assets/data/vacation-terrain-UPSTREAM-ATTRIBUTION.md) · [StormSim terrain license](assets/data/simulation-terrain-LICENSE.md)

[Warm-sector model and game rules](VACATION.md) · [Development tools](development/README.md) · [StormSim](simulation/README.md) · [Flightdat](flightdata/README.md) · [Feimadat](feimadata/README.md)

### Website publishing

In GitHub, use **Settings → Pages → Build and deployment → Source → GitHub Actions**. On site code pushes, `.github/workflows/update.yml` updates weather, restores simulation artifacts, and deploys the site. Scheduled weather and flight updates use the same publishing chain. Keep “Deploy from a branch” disabled so the two deployment mechanisms cannot compete.

Version 1.48 checks upstream paths behind warm-moist inlets to limit inflow when a cold pool has cut off local air. Initiation and leading-edge regeneration obey the same connectivity requirements. Open lateral inlets and warm-moist columns above shallow cold air remain available.
