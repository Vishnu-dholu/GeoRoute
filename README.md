# GeoRoute

**Flood-aware multi-criteria route optimisation and road-network analysis for Bengaluru.**

GeoRoute finds and compares routes on the OpenStreetMap road network using a weighted
combination of **distance**, **travel time** and **exposure to flooding**. Flood exposure
comes from a raster **flood-susceptibility model** (DEM, drainage, land cover, AHP weights)
built with GDAL/QGIS. Users can close individual roads or draw closure areas, switch on
waterlogging scenarios, and see how routes, service areas and access to hospitals change.

---

## GIS workflow

```
 OSM roads (OSMnx) ─────────────┐
 OSM lakes / drains / hospitals ─┤                    ┌─► edge_flood_exposure.csv ─┐
 Copernicus GLO-30 DEM ──────────┼─► 30 m grid ─► factor rasters ─► reclass 1–5 ─► AHP weighted
 ESA WorldCover 2021 ────────────┘   EPSG:32643                                     overlay
                                                       ├─► flood_overlay.png (EPSG:3857)
                                                       ├─► 1 km choropleth of exposed roads
                                                       └─► validation vs reference sites (AUC)
                                                                     │
   FastAPI + NetworkX: multi-criteria A*/Dijkstra, closures, isochrones,◄───┘
   accessibility, criticality  ──►  React + Leaflet web map
```

| Step | Technique (GIS concept) | Where |
|---|---|---|
| Data acquisition | Windowed reads of cloud-optimised GeoTIFFs; Overpass API | `qgis/flood_susceptibility.py`, `backend/scripts/fetch_gis_layers.py` |
| Projection | All analysis in WGS 84 / UTM 43N (EPSG:32643), metres | everywhere |
| Factor rasters | Proximity (distance to water), slope, topographic position index, built-up fraction | `flood_susceptibility.py` |
| Multi-criteria evaluation | Reclassification + **AHP** pairwise weights (consistency ratio < 0.10) + weighted linear combination | `flood_susceptibility.py` |
| Raster → vector | Every road edge sampled every 15 m → mean susceptibility + metres in High/Very High | `flood_susceptibility.py` |
| Aggregation | 1 km grid choropleth of exposed road length | `flood_road_grid.geojson` |
| Validation | Hit rate + ROC AUC at reference waterlogging sites; app routes vs QGIS `shortestpathpointtopoint` (length, Hausdorff distance) | `flood_susceptibility.py`, `route_validation.py` |
| Network analysis | Multi-criteria shortest paths, linear-referenced snapping, spatial closures (STRtree overlay), isochrones, multi-source facility coverage, criticality | `backend/app/routing.py`, `backend/app/spatial.py` |
| Cartography | QGIS print layout with legend, scale bar, north arrow | `qgis/qgis_analysis.py` |

### Multi-criteria edge cost

```
cost(e) = w_d · length/L̄  +  w_t · travel_time/T̄  +  w_f · flood_cost/L̄
flood_cost = length · mean_susceptibility + 3 · (metres in High/Very High cells)
```

`L̄`, `T̄` are network means (normalisation); weights are set with sliders and normalised to 1.
The A* heuristic `haversine · (w_d/L̄ + w_t/(T̄·v_max))` is admissible, so A* and Dijkstra
return the same optimum (see the benchmark appendix).

### Flood scenarios

`moderate` / `severe` close the 5% / 10% most flood-susceptible road edges. The index thresholds
are the 95th / 90th percentiles of edge susceptibility, computed when the graph loads
(`FLOOD_SCENARIOS` in `backend/app/routing.py`).

---

## Features

- **Route comparison** — shortest, fastest, flood-safe and custom-weight routes side by side with a
  trade-off table (distance, time, high-risk metres, mean susceptibility, detour index).
- **Exposure colouring** — the selected route is coloured by the susceptibility class of each segment.
- **Spatial closures** — click a road to close it, or draw a polygon to close every road it intersects.
- **Snapping to roads** — clicks are projected onto the nearest road edge (not just the nearest node),
  respecting one-way streets.
- **Isochrones** — 5/10/15-minute service areas, normal vs scenario.
- **Emergency access** — share of the network within N minutes of a hospital / fire station,
  normal vs flood scenario, with the locations that lose coverage.
- **Critical segments** — closes sampled segments of a route one by one and measures the detour.
- **Layers** — susceptibility raster, exposed-road choropleth, reference waterlogging sites, facilities.
- **GeoJSON export** of the selected route with per-segment susceptibility.
- **Appendix** — Dijkstra vs A* benchmark.

---

## Project structure

```
GeoRoute/
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI endpoints
│   │   ├── graph.py         # graph loading, flood-exposure join, statistics
│   │   ├── routing.py       # multi-criteria cost model, A*/Dijkstra, profiles, scenarios
│   │   ├── spatial.py       # STRtree edge index, snapping, closures, isochrones, coverage, criticality
│   │   ├── benchmark.py     # instrumented Dijkstra vs A*
│   │   └── models.py        # request/response schemas
│   ├── scripts/
│   │   ├── download_graph.py     # OSM drive network (OSMnx)
│   │   ├── fetch_gis_layers.py   # OSM lakes, drains, hospitals, fire stations
│   │   ├── validate_routes.py    # app routes for QGIS validation
│   │   └── batch_benchmark.py
│   └── data/                # generated data (not committed)
├── qgis/
│   ├── flood_susceptibility.py   # raster MCA + road exposure + validation + web overlay
│   ├── route_validation.py       # QGIS shortest path vs GeoRoute
│   ├── qgis_analysis.py          # diagnostics, styled .qgz, print layout
│   └── outputs/                  # reports and exported map
└── frontend/                     # React + TypeScript + Leaflet
```

---

## Running locally

### 1. Backend environment

```powershell
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

### 2. Build the data (once)

QGIS 3.44 (LTR) provides GDAL/OGR for the raster steps. Paths below assume the default install.

```powershell
# OSM road network and road GeoPackage (EPSG:32643, layers nodes/edges)
python scripts\download_graph.py

# OSM lakes, drains, hospitals, fire stations (tries several Overpass mirrors)
python scripts\fetch_gis_layers.py

# Flood susceptibility model, road exposure, choropleth, validation, web overlay
& "C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" ..\qgis\flood_susceptibility.py

# Optional: validate routes against QGIS, then build the QGIS project + print layout
python scripts\validate_routes.py
& "C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" ..\qgis\route_validation.py
& "C:\Program Files\QGIS 3.44.16\bin\python-qgis-ltr.bat" ..\qgis\qgis_analysis.py
```

The road GeoPackage `backend/data/bengaluru_roads_utm43n.gpkg` must come from the same graph as
`bengaluru.graphml` (edges are joined on `u, v, key`).

### 3. Run

```powershell
uvicorn app.main:app --port 8000        # in backend/, ~1 min to load the city graph
```

```powershell
cd frontend; npm install; npm run dev  # http://localhost:5173
```

Set `GEOROUTE_GRAPH=data/koramangala.graphml` to develop against a small graph.

---

## REST API

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/graph_stats` | Nodes, edges, physical road length (two-way streets counted once), CRS, flood model status |
| GET | `/api/flood_model` | AHP weights, consistency ratio, class areas, road exposure, validation |
| GET | `/api/layers/flood_overlay` (+ `.png`) | Susceptibility class image and bounds for web mapping |
| GET | `/api/layers/{flood_grid\|hotspots\|facilities}` | GeoJSON layers |
| POST | `/api/nearest_node` | Snap a point onto the nearest road (offset in metres, UTM coordinates, road name) |
| POST | `/api/route` | Multi-criteria route (`weights`, `closures`, `flood_scenario`, `algorithm`) |
| POST | `/api/routes/compare` | Shortest / fastest / flood-safe / custom with trade-offs vs shortest |
| POST | `/api/route/geojson` | Route as GeoJSON |
| POST | `/api/closures/preview` | Road segments removed by clicked points, polygons and the flood scenario |
| POST | `/api/isochrones` | Service areas (scenario and normal) |
| POST | `/api/accessibility` | Facility coverage within N minutes, normal vs scenario |
| POST | `/api/criticality` | Detour caused by closing sampled segments of a route |
| POST | `/api/benchmark` | Dijkstra vs A* (appendix) |

---

## Limitations

- Travel times are free-flow estimates from OSM `maxspeed` tags or road-class defaults; no live traffic.
- Copernicus GLO-30 is a surface model (includes buildings/trees); it is smoothed but still noisy in dense areas.
- The susceptibility model is a relative index, not a hydraulic simulation; rainfall intensity and drain capacity are not modelled.
- The validation set of reference waterlogging sites is small; replacing it with BBMP's official
  flood-vulnerable locations would give a stronger test.
- OSMnx does not model turn restrictions.

## Data credits

© OpenStreetMap contributors (ODbL) · Copernicus GLO-30 DEM © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018,
provided under COPERNICUS by the European Union and ESA · ESA WorldCover 2021 (CC BY 4.0).
