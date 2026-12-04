import json
import logging
import os
from pathlib import Path

import networkx as nx
import numpy as np
import osmnx as ox
import pandas as pd

from app.routing import FLOOD_SCENARIOS, HIGH_RISK_EXTRA, METRIC_CRS, get_max_graph_speed, to_utm43n

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

# GEOROUTE_GRAPH lets you load a smaller graph (e.g. koramangala.graphml) for development
GRAPH_PATH = Path(os.getenv("GEOROUTE_GRAPH", DATA_DIR / "bengaluru.graphml"))
EDGE_EXPOSURE_CSV = DATA_DIR / "edge_flood_exposure.csv"
FACILITIES_GEOJSON = DATA_DIR / "facilities.geojson"
LAYER_FILES = {
    "flood_grid": DATA_DIR / "flood_road_grid.geojson",
    "hotspots": DATA_DIR / "waterlogging_hotspots.geojson",
    "facilities": FACILITIES_GEOJSON,
}
FLOOD_OVERLAY_PNG = DATA_DIR / "flood_overlay.png"
FLOOD_OVERLAY_META = DATA_DIR / "flood_overlay.json"
FLOOD_MODEL_REPORT = BASE_DIR.parent / "qgis" / "outputs" / "flood_model_report.json"


def _attach_flood_exposure(G: nx.MultiDiGraph) -> None:
    """
    Join per-edge flood exposure (computed by qgis/flood_susceptibility.py from
    the raster susceptibility model) onto the graph by (u, v, key).
    """
    matched = 0
    lookup = {}
    if EDGE_EXPOSURE_CSV.exists():
        df = pd.read_csv(
            EDGE_EXPOSURE_CSV,
            dtype={"u": np.int64, "v": np.int64, "key": np.int64, "flood_exposure": np.float64, "high_risk_m": np.float64, "max_class": np.int64},
        )
        lookup = {
            (u, v, k): (e, h, c)
            for u, v, k, e, h, c in zip(df.u.values, df.v.values, df.key.values, df.flood_exposure.values, df.high_risk_m.values, df.max_class.values)
        }
    else:
        logger.warning("No flood exposure file at %s: flood criterion disabled. Run qgis/flood_susceptibility.py.", EDGE_EXPOSURE_CSV)

    exposures = []
    for u, v, k, d in G.edges(keys=True, data=True):
        rec = lookup.get((u, v, k)) or lookup.get((v, u, k))
        if rec is not None:
            matched += 1
            e, h, c = rec
        else:
            e, h, c = 0.0, 0.0, 0
        length = float(d.get("length", 0.0))
        d["flood_exposure"] = float(e)
        d["high_risk_m"] = float(min(h, length))
        d["flood_class"] = int(c)
        d["flood_cost_m"] = length * float(e) + HIGH_RISK_EXTRA * d["high_risk_m"]
        exposures.append(e)

    n = G.number_of_edges()
    G.graph["flood_model_loaded"] = matched > 0
    G.graph["flood_edges_matched"] = matched
    if exposures:
        arr = np.asarray(exposures)
        G.graph["flood_exposure_percentiles"] = {
            str(p): round(float(np.percentile(arr, p)), 3) for p in (50, 75, 90, 95, 99)
        }
        G.graph["flood_thresholds"] = {
            name: round(float(np.percentile(arr, pct)), 3)
            for name, pct in FLOOD_SCENARIOS.items()
            if pct is not None
        }
    logger.info(
        "Flood exposure joined to %d / %d edges (%.1f%%). Percentiles: %s",
        matched, n, matched / max(n, 1) * 100, G.graph.get("flood_exposure_percentiles"),
    )


def load_facilities(G) -> list[dict]:
    if not FACILITIES_GEOJSON.exists():
        return []
    data = json.loads(FACILITIES_GEOJSON.read_text(encoding="utf-8"))
    feats = [f for f in data["features"] if f.get("geometry") and f["geometry"]["type"] == "Point"]
    if not feats:
        return []
    xs = [f["geometry"]["coordinates"][0] for f in feats]
    ys = [f["geometry"]["coordinates"][1] for f in feats]
    nodes = ox.distance.nearest_nodes(G, X=xs, Y=ys)
    return [
        {"name": f["properties"].get("name") or "Unnamed", "type": f["properties"].get("type"), "node": int(n), "lat": y, "lon": x}
        for f, n, x, y in zip(feats, nodes, xs, ys)
    ]


def load_road_graph() -> nx.MultiDiGraph:
    if not GRAPH_PATH.exists():
        raise FileNotFoundError(f"Road network not found: {GRAPH_PATH}. Run scripts/download_graph.py first.")

    logger.info("Loading road network from %s...", GRAPH_PATH)
    G = ox.load_graphml(filepath=GRAPH_PATH)
    if G.number_of_nodes() == 0 or G.number_of_edges() == 0:
        raise RuntimeError("Loaded road network is empty.")

    G.graph["metric_crs"] = METRIC_CRS
    G.graph["web_map_crs"] = "EPSG:3857"
    G.graph["max_speed_mps"] = get_max_graph_speed(G)

    lengths = np.fromiter((float(d.get("length", 0.0)) for _, _, d in G.edges(data=True)), dtype=float)
    times = np.fromiter((float(d.get("travel_time", 0.0)) for _, _, d in G.edges(data=True)), dtype=float)
    G.graph["mean_edge_length_m"] = float(lengths.mean())
    G.graph["mean_edge_time_s"] = float(times.mean())

    _attach_flood_exposure(G)

    logger.info(
        "Road network loaded: %d nodes, %d edges, max speed %.1f km/h",
        G.number_of_nodes(), G.number_of_edges(), G.graph["max_speed_mps"] * 3.6,
    )
    return G


def physical_road_length_km(G: nx.MultiDiGraph) -> float:
    """
    Road length without double counting: a two-way street is stored as two
    directed edges (u->v, v->u) but is one physical road.
    """
    seen = set()
    total = 0.0
    for u, v, k, d in G.edges(keys=True, data=True):
        key = (min(u, v), max(u, v), k)
        if key in seen:
            continue
        seen.add(key)
        total += float(d.get("length", 0.0))
    return total / 1000.0


def get_graph_statistics(G: nx.MultiDiGraph) -> dict:
    xs = [d["x"] for _, d in G.nodes(data=True)]
    ys = [d["y"] for _, d in G.nodes(data=True)]
    north, south, east, west = max(ys), min(ys), max(xs), min(xs)
    min_e, min_n = to_utm43n(south, west)
    max_e, max_n = to_utm43n(north, east)

    if "physical_length_km" not in G.graph:
        G.graph["physical_length_km"] = round(physical_road_length_km(G), 1)
        G.graph["directed_length_km"] = round(sum(float(d.get("length", 0)) for _, _, d in G.edges(data=True)) / 1000, 1)

    return {
        "nodes": G.number_of_nodes(),
        "edges": G.number_of_edges(),
        "directed": G.is_directed(),
        "multigraph": G.is_multigraph(),
        "crs": G.graph.get("crs"),
        "metric_crs": G.graph.get("metric_crs", METRIC_CRS),
        "web_map_crs": G.graph.get("web_map_crs", "EPSG:3857"),
        "road_length_km": G.graph["physical_length_km"],
        "directed_edge_length_km": G.graph["directed_length_km"],
        "flood_model_loaded": G.graph.get("flood_model_loaded", False),
        "flood_edges_matched": G.graph.get("flood_edges_matched", 0),
        "flood_exposure_percentiles": G.graph.get("flood_exposure_percentiles"),
        "flood_thresholds": G.graph.get("flood_thresholds", {}),
        "bounds": {"north": north, "south": south, "east": east, "west": west},
        "bounds_utm43n": {
            "min_easting": round(min_e, 2),
            "max_easting": round(max_e, 2),
            "min_northing": round(min_n, 2),
            "max_northing": round(max_n, 2),
        },
    }
