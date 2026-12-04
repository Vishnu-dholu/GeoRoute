"""
GeoRoute — Flood Susceptibility Model (raster multi-criteria analysis)
=====================================================================
Runs in the QGIS Python environment (GDAL/OGR + NumPy), e.g.:

    "C:\\Program Files\\QGIS 3.44.16\\bin\\python-qgis-ltr.bat" qgis\\flood_susceptibility.py

Prerequisites (backend/data/):
    bengaluru_roads_utm43n.gpkg   OSMnx road network (edges layer, EPSG:32643)
    osm_water.gpkg                from backend/scripts/fetch_gis_layers.py

Pipeline
--------
1. Data acquisition (windowed reads of cloud-optimised GeoTIFFs over HTTP):
     - Copernicus GLO-30 DEM (30 m)          -> elevation, slope, relative elevation
     - ESA WorldCover 2021 (10 m)            -> impervious (built-up) fraction
   Everything is resampled onto one analysis grid: EPSG:32643, 30 m cells.
2. Factor rasters:
     D  distance to water bodies / drains (rasterise OSM + proximity)
     R  relative elevation (topographic position index, 1.5 km window)
     E  absolute elevation
     S  slope (degrees)
     I  impervious fraction
3. Reclassification of each factor to a 1-5 susceptibility score.
4. AHP (Analytic Hierarchy Process) weights from a pairwise-comparison matrix,
   with consistency ratio check (CR < 0.10).
5. Weighted linear combination -> susceptibility index (0-1) and 5 classes.
6. Road exposure: every road edge is sampled every <= 15 m along its geometry;
   per edge we store the length-weighted mean index and the length in the
   High / Very High classes -> backend/data/edge_flood_exposure.csv
7. 1 km grid aggregation of exposed road length (choropleth GeoJSON).
8. Validation against reference waterlogging locations (hit rate + AUC).
9. Web overlay (PNG in EPSG:3857 + bounds) for the Leaflet frontend.
"""

import csv
import json
import math
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
ogr.UseExceptions()
osr.UseExceptions()

gdal.SetConfigOption("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
gdal.SetConfigOption("CPL_VSIL_CURL_ALLOWED_EXTENSIONS", ".tif")
gdal.SetConfigOption("GDAL_HTTP_MAX_RETRY", "4")
gdal.SetConfigOption("GDAL_HTTP_RETRY_DELAY", "2")

# ----------------------------------------------------------------------------
# Paths & configuration
# ----------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent.parent
BACKEND_DATA = ROOT / "backend" / "data"
QGIS_DATA = ROOT / "qgis" / "data"
QGIS_OUT = ROOT / "qgis" / "outputs"

ROADS_GPKG = BACKEND_DATA / "bengaluru_roads_utm43n.gpkg"
WATER_GPKG = BACKEND_DATA / "osm_water.gpkg"

DEM_TIF = QGIS_DATA / "dem_utm43n.tif"
LANDCOVER_TIF = QGIS_DATA / "worldcover_10m_utm43n.tif"
FACTOR_TIF = {k: QGIS_DATA / f"factor_{k}.tif" for k in ("distance_water", "relative_elevation", "elevation", "slope", "impervious")}
SCORE_TIF = {k: QGIS_DATA / f"score_{k}.tif" for k in FACTOR_TIF}
SUSCEPTIBILITY_TIF = QGIS_DATA / "flood_susceptibility_utm43n.tif"
CLASS_TIF = QGIS_DATA / "flood_class_utm43n.tif"

EDGE_EXPOSURE_CSV = BACKEND_DATA / "edge_flood_exposure.csv"
GRID_GEOJSON = BACKEND_DATA / "flood_road_grid.geojson"
HOTSPOTS_GEOJSON = BACKEND_DATA / "waterlogging_hotspots.geojson"
OVERLAY_PNG = BACKEND_DATA / "flood_overlay.png"
OVERLAY_META = BACKEND_DATA / "flood_overlay.json"
REPORT_JSON = QGIS_OUT / "flood_model_report.json"

BBOX_WGS84 = (77.35, 12.75, 77.85, 13.20)  # west, south, east, north
METRIC_EPSG = 32643
CELL = 30.0  # metres
SAMPLE_STEP = 15.0  # metres between samples along road edges
GRID_CELL = 1000.0  # metres, choropleth grid
HIGH_CLASS = 4  # classes 4 (High) and 5 (Very High) count as "high risk"

DEM_URLS = [
    "/vsicurl/https://copernicus-dem-30m.s3.amazonaws.com/"
    f"Copernicus_DSM_COG_10_N{lat}_00_E077_00_DEM/Copernicus_DSM_COG_10_N{lat}_00_E077_00_DEM.tif"
    for lat in (12, 13)
]
WORLDCOVER_URL = (
    "/vsicurl/https://esa-worldcover.s3.eu-central-1.amazonaws.com/"
    "v200/2021/map/ESA_WorldCover_10m_2021_v200_N12E075_Map.tif"
)
WC_BUILT_UP = 50
WC_WATER = 80

CLASS_NAMES = {1: "Very Low", 2: "Low", 3: "Moderate", 4: "High", 5: "Very High"}

# Factor order used in the AHP matrix
FACTORS = ["distance_water", "relative_elevation", "elevation", "slope", "impervious"]
# Saaty pairwise comparisons: row factor importance relative to column factor.
# Rationale: proximity to lakes / storm-water drains (rajakaluves) and local
# depressions are the dominant drivers of Bengaluru's urban waterlogging;
# absolute elevation and imperviousness are secondary; slope (from a 30 m DSM
# in a flat city) is the weakest discriminator.
AHP_MATRIX = np.array(
    [
        [1,     2,     3,   4,   3],
        [1 / 2, 1,     2,   3,   2],
        [1 / 3, 1 / 2, 1,   2,   1],
        [1 / 4, 1 / 3, 1 / 2, 1, 1 / 2],
        [1 / 3, 1 / 2, 1,   2,   1],
    ],
    dtype=float,
)
RANDOM_INDEX = {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32}

# Reclassification breaks -> score 5 (most susceptible) ... 1 (least).
# Each entry: list of (upper_bound_exclusive, score) evaluated in order.
RECLASS = {
    "distance_water": [(100, 5), (250, 4), (500, 3), (1000, 2), (math.inf, 1)],  # metres
    "relative_elevation": [(-8, 5), (-4, 4), (-1, 3), (3, 2), (math.inf, 1)],  # metres vs 1.5 km mean
    "slope": [(1, 5), (2, 4), (4, 3), (8, 2), (math.inf, 1)],  # degrees
    "impervious": None,  # handled explicitly (higher fraction = higher score)
    "elevation": None,  # quintiles of the study area (lower = higher score)
}

# Reference waterlogging / flood-prone locations frequently reported in
# Bengaluru (lake basins, Silk Board junction, Koramangala valley).  They are
# used ONLY to validate the model — they do not feed into it.  Replace or
# extend with BBMP's official flood-vulnerable locations for a stronger test.
REFERENCE_HOTSPOTS = [
    ("Bellandur Lake outflow area", 12.9279, 77.6762),
    ("Varthur Lake area", 12.9420, 77.7400),
    ("Madiwala Lake area", 12.9056, 77.6194),
    ("Agara Lake area", 12.9205, 77.6410),
    ("Ulsoor Lake area", 12.9818, 77.6197),
    ("Hebbal Lake area", 13.0462, 77.5867),
    ("Sankey Tank area", 13.0095, 77.5735),
    ("Kaikondrahalli Lake area", 12.9154, 77.6788),
    ("Puttenahalli Lake area", 12.8886, 77.5855),
    ("Yelahanka Lake area", 13.1007, 77.5963),
    ("Silk Board junction", 12.9177, 77.6238),
    ("Koramangala valley (ST Bed)", 12.9376, 77.6172),
]
HOTSPOT_RADIUS_M = 200.0


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------
def srs(epsg: int) -> osr.SpatialReference:
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


SRS_METRIC = srs(METRIC_EPSG)
SRS_WGS84 = srs(4326)
TO_METRIC = osr.CoordinateTransformation(SRS_WGS84, SRS_METRIC)
TO_WGS84 = osr.CoordinateTransformation(SRS_METRIC, SRS_WGS84)


def analysis_grid() -> tuple[float, float, float, float]:
    """Snap the projected study-area bounds to the 30 m grid."""
    w, s, e, n = BBOX_WGS84
    corners = [TO_METRIC.TransformPoint(x, y)[:2] for x, y in ((w, s), (w, n), (e, s), (e, n))]
    xs, ys = zip(*corners)
    xmin = math.floor(min(xs) / CELL) * CELL
    ymin = math.floor(min(ys) / CELL) * CELL
    xmax = math.ceil(max(xs) / CELL) * CELL
    ymax = math.ceil(max(ys) / CELL) * CELL
    return xmin, ymin, xmax, ymax


def write_raster(path: Path, array: np.ndarray, bounds, cell: float, gdal_type, nodata=None) -> None:
    xmin, _, _, ymax = bounds
    rows, cols = array.shape
    ds = gdal.GetDriverByName("GTiff").Create(
        str(path), cols, rows, 1, gdal_type, options=["COMPRESS=DEFLATE", "TILED=YES"]
    )
    ds.SetGeoTransform((xmin, cell, 0, ymax, 0, -cell))
    ds.SetProjection(SRS_METRIC.ExportToWkt())
    band = ds.GetRasterBand(1)
    if nodata is not None:
        band.SetNoDataValue(nodata)
    band.WriteArray(array)
    ds = None


def read_array(path: Path) -> np.ndarray:
    ds = gdal.Open(str(path))
    arr = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return arr


def focal_mean(a: np.ndarray, radius: int) -> np.ndarray:
    """Moving-window mean via an integral image (edge cells use the valid window)."""
    padded = np.pad(a.astype(np.float64), radius, mode="edge")
    ii = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    k = 2 * radius + 1
    total = ii[k:, k:] - ii[:-k, k:] - ii[k:, :-k] + ii[:-k, :-k]
    return (total / (k * k)).astype(np.float32)


def reclass_breaks(values: np.ndarray, breaks) -> np.ndarray:
    out = np.zeros(values.shape, dtype=np.uint8)
    assigned = np.zeros(values.shape, dtype=bool)
    for upper, score in breaks:
        mask = (~assigned) & (values < upper)
        out[mask] = score
        assigned |= mask
    return out


def ahp_weights(matrix: np.ndarray) -> dict:
    eigvals, eigvecs = np.linalg.eig(matrix)
    idx = int(np.argmax(eigvals.real))
    lam = float(eigvals.real[idx])
    w = np.abs(eigvecs[:, idx].real)
    w = w / w.sum()
    n = matrix.shape[0]
    ci = (lam - n) / (n - 1)
    cr = ci / RANDOM_INDEX[n]
    return {"weights": w, "lambda_max": lam, "ci": ci, "cr": cr}


def auc(pos: np.ndarray, neg: np.ndarray) -> float:
    """Area under ROC curve via the Mann-Whitney U statistic."""
    allv = np.concatenate([pos, neg])
    ranks = allv.argsort().argsort().astype(float) + 1
    # average ranks for ties
    order = np.argsort(allv)
    sorted_v = allv[order]
    i = 0
    while i < len(sorted_v):
        j = i
        while j + 1 < len(sorted_v) and sorted_v[j + 1] == sorted_v[i]:
            j += 1
        if j > i:
            ranks[order[i : j + 1]] = (i + j + 2) / 2.0
        i = j + 1
    r_pos = ranks[: len(pos)].sum()
    u = r_pos - len(pos) * (len(pos) + 1) / 2.0
    return float(u / (len(pos) * len(neg)))


# ----------------------------------------------------------------------------
# 1. Data acquisition
# ----------------------------------------------------------------------------
def acquire_rasters(bounds) -> None:
    if not DEM_TIF.exists():
        print("Fetching Copernicus GLO-30 DEM (windowed COG read)...")
        gdal.Warp(
            str(DEM_TIF),
            DEM_URLS,
            dstSRS=f"EPSG:{METRIC_EPSG}",
            outputBounds=bounds,
            xRes=CELL,
            yRes=CELL,
            resampleAlg="bilinear",
            outputType=gdal.GDT_Float32,
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
        )
    if not LANDCOVER_TIF.exists():
        print("Fetching ESA WorldCover 2021 (windowed COG read)...")
        gdal.Warp(
            str(LANDCOVER_TIF),
            WORLDCOVER_URL,
            dstSRS=f"EPSG:{METRIC_EPSG}",
            outputBounds=bounds,
            xRes=CELL / 3,
            yRes=CELL / 3,
            resampleAlg="near",
            creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
        )


# ----------------------------------------------------------------------------
# 2-3. Factor rasters and scores
# ----------------------------------------------------------------------------
def rasterize_water(bounds, shape) -> np.ndarray:
    rows, cols = shape
    xmin, _, _, ymax = bounds
    mem = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Byte)
    mem.SetGeoTransform((xmin, CELL, 0, ymax, 0, -CELL))
    mem.SetProjection(SRS_METRIC.ExportToWkt())
    if WATER_GPKG.exists():
        src = ogr.Open(str(WATER_GPKG))
        for layer_name in ("water_polygons", "waterways"):
            layer = src.GetLayerByName(layer_name)
            gdal.RasterizeLayer(mem, [1], layer, burn_values=[1], options=["ALL_TOUCHED=TRUE"])
    else:
        print("WARNING: osm_water.gpkg missing - using WorldCover open water only (no drains)")
    water = mem.GetRasterBand(1).ReadAsArray()

    prox = gdal.GetDriverByName("MEM").Create("", cols, rows, 1, gdal.GDT_Float32)
    prox.SetGeoTransform(mem.GetGeoTransform())
    prox.SetProjection(mem.GetProjection())
    gdal.ComputeProximity(mem.GetRasterBand(1), prox.GetRasterBand(1), ["VALUES=1", "DISTUNITS=GEO"])
    dist = prox.GetRasterBand(1).ReadAsArray()
    return water, dist


def build_factors(bounds) -> tuple[dict, dict, np.ndarray]:
    dem = read_array(DEM_TIF).astype(np.float32)
    # Copernicus is a surface model (buildings, trees): smooth 3x3 to damp noise
    dem_s = focal_mean(dem, 1)
    shape = dem.shape

    water_mask, dist_water = rasterize_water(bounds, shape)

    # Slope (degrees) from the smoothed DEM
    gy, gx = np.gradient(dem_s, CELL)
    slope = np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32)

    # Relative elevation / topographic position: cell minus 1.5 km window mean
    relative = (dem_s - focal_mean(dem_s, 25)).astype(np.float32)

    # Impervious fraction: share of 10 m WorldCover pixels that are built-up
    lc = read_array(LANDCOVER_TIF)
    r3, c3 = (lc.shape[0] // 3) * 3, (lc.shape[1] // 3) * 3
    lc = lc[:r3, :c3]
    built = (lc == WC_BUILT_UP).reshape(r3 // 3, 3, c3 // 3, 3).mean(axis=(1, 3)).astype(np.float32)
    lc_water = (lc == WC_WATER).reshape(r3 // 3, 3, c3 // 3, 3).mean(axis=(1, 3))
    impervious = np.zeros(shape, dtype=np.float32)
    impervious[: built.shape[0], : built.shape[1]] = built[: shape[0], : shape[1]]
    # satellite-observed open water also counts as water for the distance factor
    water_any = water_mask.astype(bool)
    wc_water = np.zeros(shape, dtype=bool)
    wc_water[: lc_water.shape[0], : lc_water.shape[1]] = lc_water[: shape[0], : shape[1]] >= 0.5
    if wc_water.any():
        tmp = gdal.GetDriverByName("MEM").Create("", shape[1], shape[0], 1, gdal.GDT_Byte)
        tmp.SetGeoTransform((bounds[0], CELL, 0, bounds[3], 0, -CELL))
        tmp.SetProjection(SRS_METRIC.ExportToWkt())
        tmp.GetRasterBand(1).WriteArray((water_any | wc_water).astype(np.uint8))
        prox = gdal.GetDriverByName("MEM").Create("", shape[1], shape[0], 1, gdal.GDT_Float32)
        prox.SetGeoTransform(tmp.GetGeoTransform())
        prox.SetProjection(tmp.GetProjection())
        gdal.ComputeProximity(tmp.GetRasterBand(1), prox.GetRasterBand(1), ["VALUES=1", "DISTUNITS=GEO"])
        dist_water = prox.GetRasterBand(1).ReadAsArray()

    factors = {
        "distance_water": dist_water.astype(np.float32),
        "relative_elevation": relative,
        "elevation": dem_s,
        "slope": slope,
        "impervious": impervious,
    }

    scores = {}
    for name in ("distance_water", "relative_elevation", "slope"):
        scores[name] = reclass_breaks(factors[name], RECLASS[name])
    q = np.percentile(dem_s, [20, 40, 60, 80])
    scores["elevation"] = reclass_breaks(dem_s, [(q[0], 5), (q[1], 4), (q[2], 3), (q[3], 2), (math.inf, 1)])
    # impervious fraction >= .75 -> 5 ... < .1 -> 1
    scores["impervious"] = np.select(
        [impervious >= 0.75, impervious >= 0.5, impervious >= 0.25, impervious >= 0.1],
        [5, 4, 3, 2],
        default=1,
    ).astype(np.uint8)

    elevation_breaks = [round(float(v), 1) for v in q]
    return factors, scores, np.array(elevation_breaks)


# ----------------------------------------------------------------------------
# 6. Road exposure sampling
# ----------------------------------------------------------------------------
def sample_roads(bounds, index: np.ndarray, classes: np.ndarray):
    xmin, ymin, xmax, ymax = bounds
    rows, cols = index.shape

    src = ogr.Open(str(ROADS_GPKG))
    layer = src.GetLayerByName("edges")
    n_feat = layer.GetFeatureCount()
    print(f"Sampling {n_feat:,} road edges every {SAMPLE_STEP:.0f} m...")

    keys = []
    mid_x, mid_y, seg_len, edge_idx = [], [], [], []
    for i, feat in enumerate(layer):
        keys.append((feat.GetField("u"), feat.GetField("v"), feat.GetField("key")))
        geom = feat.GetGeometryRef()
        if geom is None:
            continue
        g = geom.Clone()
        g.Segmentize(SAMPLE_STEP)
        pts = np.asarray(g.GetPoints(), dtype=np.float64)[:, :2]
        if len(pts) < 2:
            continue
        mids = (pts[1:] + pts[:-1]) / 2.0
        lens = np.hypot(*(pts[1:] - pts[:-1]).T)
        mid_x.append(mids[:, 0])
        mid_y.append(mids[:, 1])
        seg_len.append(lens)
        edge_idx.append(np.full(len(lens), i, dtype=np.int32))
        if (i + 1) % 100_000 == 0:
            print(f"  {i + 1:,} edges read")

    mx = np.concatenate(mid_x)
    my = np.concatenate(mid_y)
    ln = np.concatenate(seg_len)
    ei = np.concatenate(edge_idx)

    c = np.clip(((mx - xmin) / CELL).astype(np.int64), 0, cols - 1)
    r = np.clip(((ymax - my) / CELL).astype(np.int64), 0, rows - 1)
    val = index[r, c].astype(np.float64)
    cls = classes[r, c]

    n = len(keys)
    tot_len = np.bincount(ei, weights=ln, minlength=n)
    exp_sum = np.bincount(ei, weights=ln * val, minlength=n)
    high_len = np.bincount(ei, weights=ln * (cls >= HIGH_CLASS), minlength=n)
    max_cls = np.zeros(n, dtype=np.uint8)
    np.maximum.at(max_cls, ei, cls)
    mean_exp = np.divide(exp_sum, tot_len, out=np.zeros(n), where=tot_len > 0)

    with EDGE_EXPOSURE_CSV.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["u", "v", "key", "flood_exposure", "high_risk_m", "max_class"])
        for (u, v, k), e, h, m in zip(keys, mean_exp, high_len, max_cls):
            w.writerow([u, v, k, f"{e:.4f}", f"{h:.1f}", int(m)])
    print(f"Saved edge exposure -> {EDGE_EXPOSURE_CSV}")

    return {"mx": mx, "my": my, "len": ln, "cls": cls, "edge_len": tot_len, "high_len": high_len, "max_cls": max_cls}


# ----------------------------------------------------------------------------
# 7. Grid aggregation (choropleth of exposed road length)
# ----------------------------------------------------------------------------
def grid_aggregation(bounds, samples) -> dict:
    xmin, ymin, xmax, ymax = bounds
    gcols = int(math.ceil((xmax - xmin) / GRID_CELL))
    grows = int(math.ceil((ymax - ymin) / GRID_CELL))
    gc = np.clip(((samples["mx"] - xmin) // GRID_CELL).astype(np.int64), 0, gcols - 1)
    gr = np.clip(((ymax - samples["my"]) // GRID_CELL).astype(np.int64), 0, grows - 1)
    gid = gr * gcols + gc
    # Directed graph stores two-way streets twice; halve for physical road length
    total = np.bincount(gid, weights=samples["len"], minlength=grows * gcols) / 2.0
    high = np.bincount(gid, weights=samples["len"] * (samples["cls"] >= HIGH_CLASS), minlength=grows * gcols) / 2.0

    features = []
    for g in np.nonzero(total > 0)[0]:
        r, c = divmod(int(g), gcols)
        x0 = xmin + c * GRID_CELL
        y1 = ymax - r * GRID_CELL
        ring = [(x0, y1), (x0 + GRID_CELL, y1), (x0 + GRID_CELL, y1 - GRID_CELL), (x0, y1 - GRID_CELL), (x0, y1)]
        coords = [list(TO_WGS84.TransformPoint(x, y)[:2]) for x, y in ring]
        coords = [[round(x, 6), round(y, 6)] for x, y in coords]
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [coords]},
                "properties": {
                    "cell_id": int(g),
                    "road_km": round(float(total[g]) / 1000, 3),
                    "high_risk_km": round(float(high[g]) / 1000, 3),
                    "high_risk_pct": round(float(high[g] / total[g] * 100), 1),
                },
            }
        )
    GRID_GEOJSON.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    print(f"Saved {len(features)} grid cells -> {GRID_GEOJSON}")
    return {
        "cells_with_roads": len(features),
        "road_km_physical": round(float(total.sum()) / 1000, 1),
        "high_risk_road_km_physical": round(float(high.sum()) / 1000, 1),
    }


# ----------------------------------------------------------------------------
# 8. Validation
# ----------------------------------------------------------------------------
def validate(bounds, index: np.ndarray, classes: np.ndarray) -> dict:
    xmin, ymin, xmax, ymax = bounds
    rows, cols = index.shape
    rad = int(round(HOTSPOT_RADIUS_M / CELL))

    feats, hot_vals, hot_cls = [], [], []
    for name, lat, lon in REFERENCE_HOTSPOTS:
        x, y = TO_METRIC.TransformPoint(lon, lat)[:2]
        c, r = int((x - xmin) / CELL), int((ymax - y) / CELL)
        win_i = index[max(0, r - rad) : r + rad + 1, max(0, c - rad) : c + rad + 1]
        win_c = classes[max(0, r - rad) : r + rad + 1, max(0, c - rad) : c + rad + 1]
        v, k = float(win_i.max()), int(win_c.max())
        hot_vals.append(v)
        hot_cls.append(k)
        feats.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [lon, lat]},
                "properties": {"name": name, "model_index": round(v, 3), "model_class": k, "class_name": CLASS_NAMES[k]},
            }
        )
    HOTSPOTS_GEOJSON.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=1), encoding="utf-8")

    # Background: random cells summarised the same way (max within radius)
    rng = np.random.default_rng(42)
    rr = rng.integers(rad, rows - rad, 3000)
    cc = rng.integers(rad, cols - rad, 3000)
    bg = np.array([index[r - rad : r + rad + 1, c - rad : c + rad + 1].max() for r, c in zip(rr, cc)])
    bg_cls = np.array([classes[r - rad : r + rad + 1, c - rad : c + rad + 1].max() for r, c in zip(rr, cc)])

    hit = sum(k >= HIGH_CLASS for k in hot_cls) / len(hot_cls)
    base = float((bg_cls >= HIGH_CLASS).mean())
    return {
        "reference_points": len(REFERENCE_HOTSPOTS),
        "radius_m": HOTSPOT_RADIUS_M,
        "hit_rate_high_or_very_high": round(hit, 3),
        "random_baseline_rate": round(base, 3),
        "auc": round(auc(np.array(hot_vals), bg), 3),
        "note": "Small reference set; replace with BBMP flood-vulnerable locations for a robust test.",
    }


# ----------------------------------------------------------------------------
# 9. Web overlay (EPSG:3857 PNG for Leaflet ImageOverlay)
# ----------------------------------------------------------------------------
def web_overlay() -> None:
    warped = gdal.Warp("", str(CLASS_TIF), format="MEM", dstSRS="EPSG:3857", xRes=40, yRes=40, resampleAlg="near", dstNodata=0)
    cls = warped.GetRasterBand(1).ReadAsArray()
    gt = warped.GetGeoTransform()
    rows, cols = cls.shape
    palette = {
        1: (0, 0, 0, 0),
        2: (254, 240, 138, 35),
        3: (251, 191, 36, 75),
        4: (234, 88, 12, 165),
        5: (185, 28, 28, 215),
    }
    rgba = np.zeros((4, rows, cols), dtype=np.uint8)
    for k, color in palette.items():
        m = cls == k
        for b in range(4):
            rgba[b][m] = color[b]
    mem = gdal.GetDriverByName("MEM").Create("", cols, rows, 4, gdal.GDT_Byte)
    for b in range(4):
        mem.GetRasterBand(b + 1).WriteArray(rgba[b])
    gdal.GetDriverByName("PNG").CreateCopy(str(OVERLAY_PNG), mem)
    aux = Path(str(OVERLAY_PNG) + ".aux.xml")
    if aux.exists():
        aux.unlink()

    to4326 = osr.CoordinateTransformation(srs(3857), SRS_WGS84)
    west, north = to4326.TransformPoint(gt[0], gt[3])[:2]
    east, south = to4326.TransformPoint(gt[0] + gt[1] * cols, gt[3] + gt[5] * rows)[:2]
    OVERLAY_META.write_text(
        json.dumps(
            {
                "bounds": [[south, west], [north, east]],
                "classes": {str(k): CLASS_NAMES[k] for k in CLASS_NAMES},
                "colors": {str(k): "#%02x%02x%02x" % palette[k][:3] for k in palette},
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"Saved web overlay -> {OVERLAY_PNG}")


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main() -> None:
    QGIS_DATA.mkdir(parents=True, exist_ok=True)
    QGIS_OUT.mkdir(parents=True, exist_ok=True)
    for p in (ROADS_GPKG,):
        if not p.exists():
            raise FileNotFoundError(f"Missing input: {p}")

    bounds = analysis_grid()
    print(f"Analysis grid EPSG:{METRIC_EPSG} {CELL:.0f} m, bounds {bounds}")
    acquire_rasters(bounds)

    factors, scores, elev_breaks = build_factors(bounds)
    for name in FACTORS:
        write_raster(FACTOR_TIF[name], factors[name], bounds, CELL, gdal.GDT_Float32)
        write_raster(SCORE_TIF[name], scores[name], bounds, CELL, gdal.GDT_Byte)

    ahp = ahp_weights(AHP_MATRIX)
    weights = dict(zip(FACTORS, ahp["weights"]))
    print("AHP weights:", {k: round(float(v), 3) for k, v in weights.items()}, f"CR={ahp['cr']:.3f}")
    if ahp["cr"] >= 0.10:
        raise ValueError(f"AHP matrix inconsistent (CR={ahp['cr']:.3f} >= 0.10)")

    weighted = sum(weights[k] * scores[k].astype(np.float32) for k in FACTORS)  # 1..5
    index = ((weighted - 1.0) / 4.0).astype(np.float32)  # 0..1
    classes = np.clip(np.rint(weighted), 1, 5).astype(np.uint8)
    write_raster(SUSCEPTIBILITY_TIF, index, bounds, CELL, gdal.GDT_Float32)
    write_raster(CLASS_TIF, classes, bounds, CELL, gdal.GDT_Byte, nodata=0)

    class_area = {
        CLASS_NAMES[k]: round(float((classes == k).mean() * 100), 2) for k in range(1, 6)
    }
    print("Class area %:", class_area)

    samples = sample_roads(bounds, index, classes)
    grid_stats = grid_aggregation(bounds, samples)
    validation = validate(bounds, index, classes)
    print("Validation:", validation)
    web_overlay()

    exposed_edges = int((samples["max_cls"] >= HIGH_CLASS).sum())
    report = {
        "grid": {"crs": f"EPSG:{METRIC_EPSG}", "cell_m": CELL, "bounds": bounds, "shape": list(index.shape)},
        "data_sources": {
            "dem": "Copernicus GLO-30 DSM (ESA/Airbus), tiles N12/N13 E077",
            "land_cover": "ESA WorldCover 2021 v200, tile N12E075",
            "water": "OpenStreetMap natural=water/wetland, landuse=reservoir/basin, waterway=river/stream/canal/drain/ditch",
            "roads": "OpenStreetMap drive network via OSMnx",
        },
        "factors": {
            "distance_water_m_breaks": RECLASS["distance_water"][:-1],
            "relative_elevation_m_breaks": RECLASS["relative_elevation"][:-1],
            "slope_deg_breaks": RECLASS["slope"][:-1],
            "elevation_quintile_breaks_m": elev_breaks.tolist(),
            "impervious_fraction_breaks": [0.1, 0.25, 0.5, 0.75],
        },
        "ahp": {
            "factors": FACTORS,
            "matrix": AHP_MATRIX.round(4).tolist(),
            "weights": {k: round(float(v), 4) for k, v in weights.items()},
            "lambda_max": round(ahp["lambda_max"], 4),
            "consistency_index": round(ahp["ci"], 4),
            "consistency_ratio": round(ahp["cr"], 4),
        },
        "class_area_percent": class_area,
        "road_exposure": {
            "edges": int(len(samples["edge_len"])),
            "edges_touching_high_or_very_high": exposed_edges,
            "edges_touching_high_pct": round(exposed_edges / len(samples["edge_len"]) * 100, 2),
            **grid_stats,
        },
        "validation": validation,
    }
    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report -> {REPORT_JSON}")


if __name__ == "__main__":
    main()
