"""
Multi-criteria routing on the OSM road network.

Edge cost (dimensionless, weights sum to 1):

    cost(e) = w_d * length(e) / L  +  w_t * travel_time(e) / T  +  w_f * flood_cost(e) / L

    L, T        mean edge length / travel time of the network (normalisation)
    flood_cost  exposure-weighted metres from the flood-susceptibility model:
                length * mean_susceptibility + HIGH_RISK_EXTRA * metres in High/Very High

Closures (clicked roads, drawn polygons, flood scenario) are applied by the
weight function returning ``None`` (NetworkX treats that edge as absent), so
the shared graph is never copied or mutated per request.

The A* heuristic  h(n) = haversine(n, target) * (w_d / L + w_t / (T * v_max))
is admissible: every edge is at least as long as the straight line between its
end nodes, travels no faster than v_max, and the flood term is non-negative.
"""

import logging
import math

import networkx as nx
import osmnx as ox
from pyproj import Transformer

logger = logging.getLogger(__name__)

EARTH_RADIUS_M = 6_371_000
GEO_CRS = "EPSG:4326"
METRIC_CRS = "EPSG:32643"  # WGS 84 / UTM Zone 43N (Bengaluru)

# Metres inside High / Very High susceptibility cells cost this much extra
HIGH_RISK_EXTRA = 3.0

# Flood scenario -> close the most flood-susceptible share of the road network.
# The value is the percentile of edge susceptibility above which roads close
# (moderate: top 5% of edges, severe: top 10%). Thresholds are computed from the
# model at start-up (graph.py) so they stay meaningful if the model changes.
FLOOD_SCENARIOS: dict[str, float | None] = {
    "none": None,
    "moderate": 95,
    "severe": 90,
}

PROFILES: dict[str, dict[str, float]] = {
    "shortest": {"distance": 1.0, "time": 0.0, "flood": 0.0},
    "fastest": {"distance": 0.0, "time": 1.0, "flood": 0.0},
    "flood_safe": {"distance": 0.2, "time": 0.0, "flood": 0.8},
}

_TO_UTM43N = Transformer.from_crs(GEO_CRS, METRIC_CRS, always_xy=True)
_TO_WGS84 = Transformer.from_crs(METRIC_CRS, GEO_CRS, always_xy=True)


# ============================================================
# Coordinate helpers
# ============================================================

def to_utm43n(lat: float, lon: float) -> tuple[float, float]:
    """Project WGS84 (lat, lon) to UTM Zone 43N (easting, northing) in metres."""
    easting, northing = _TO_UTM43N.transform(lon, lat)
    return float(easting), float(northing)


def utm43n_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Planar Euclidean distance in metres in EPSG:32643."""
    e1, n1 = to_utm43n(lat1, lon1)
    e2, n2 = to_utm43n(lat2, lon2)
    return math.hypot(e2 - e1, n2 - n1)


def haversine_distance(node1, node2, G):
    """Great-circle distance between two graph nodes in metres."""
    lat1 = math.radians(G.nodes[node1]["y"])
    lon1 = math.radians(G.nodes[node1]["x"])
    lat2 = math.radians(G.nodes[node2]["y"])
    lon2 = math.radians(G.nodes[node2]["x"])
    a = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, a)))


def find_nearest_node(G, coordinates):
    """Nearest graph node to [lat, lon] (used by the benchmark module)."""
    lat, lon = coordinates
    return ox.distance.nearest_nodes(G, X=lon, Y=lat)


def select_best_edge(G, u, v, weight):
    """Minimum-weight parallel edge for a string attribute or a cost function."""
    edges = G.get_edge_data(u, v)
    if not edges:
        raise ValueError(f"No edge found between {u} and {v}")
    if callable(weight):
        costs = {k: weight(d) for k, d in edges.items()}
        costs = {k: c for k, c in costs.items() if c is not None}
        key = min(costs, key=costs.get) if costs else next(iter(edges))
    else:
        key = min(edges, key=lambda k: float(edges[k].get(weight, math.inf)))
    return edges[key]


def get_edge_coordinates(G, u, v, edge_data):
    """Edge geometry as [(lat, lon), ...] oriented from u to v."""
    geometry = edge_data.get("geometry")
    if geometry is not None:
        coords = list(geometry.coords)
    else:
        coords = [(G.nodes[u]["x"], G.nodes[u]["y"]), (G.nodes[v]["x"], G.nodes[v]["y"])]

    ux, uy = G.nodes[u]["x"], G.nodes[u]["y"]
    d_first = (coords[0][0] - ux) ** 2 + (coords[0][1] - uy) ** 2
    d_last = (coords[-1][0] - ux) ** 2 + (coords[-1][1] - uy) ** 2
    if d_last < d_first:
        coords.reverse()
    return [(lat, lon) for lon, lat in coords]


def get_max_graph_speed(G):
    """Maximum effective edge speed in m/s (for the time heuristic)."""
    max_speed = 0.0
    for _, _, data in G.edges(data=True):
        length = float(data.get("length", 0))
        travel_time = float(data.get("travel_time", 0))
        if length > 0 and travel_time > 0:
            max_speed = max(max_speed, length / travel_time)
    if max_speed <= 0:
        raise ValueError("Could not determine a valid maximum graph speed")
    return max_speed


def build_heuristic(G, criteria: str):
    """Single-criterion admissible heuristic (benchmark module)."""
    if criteria == "distance":
        return lambda u, v: haversine_distance(u, v, G)
    if criteria == "time":
        max_speed = G.graph.get("max_speed_mps") or get_max_graph_speed(G)
        return lambda u, v: haversine_distance(u, v, G) / max_speed
    raise ValueError(f"Invalid criteria for heuristic: {criteria}")


# ============================================================
# Multi-criteria cost model
# ============================================================

def normalise_weights(weights: dict[str, float]) -> dict[str, float]:
    w = {k: max(0.0, float(weights.get(k, 0.0))) for k in ("distance", "time", "flood")}
    total = sum(w.values())
    if total <= 0:
        raise ValueError("At least one criterion weight must be greater than zero")
    return {k: v / total for k, v in w.items()}


class CostModel:
    """Edge cost function + matching A* heuristic for one request."""

    def __init__(self, G, weights, closed_edges=frozenset(), flood_threshold=None):
        self.G = G
        self.w = normalise_weights(weights)
        self.closed = closed_edges
        self.threshold = flood_threshold
        self.L = G.graph["mean_edge_length_m"]
        self.T = G.graph["mean_edge_time_s"]
        self.vmax = G.graph["max_speed_mps"]
        self._wd = self.w["distance"] / self.L
        self._wt = self.w["time"] / self.T
        self._wf = self.w["flood"] / self.L

    def edge_cost(self, d) -> float | None:
        if self.threshold is not None and d.get("flood_exposure", 0.0) >= self.threshold:
            return None
        return (
            self._wd * d["length"]
            + self._wt * d["travel_time"]
            + self._wf * d.get("flood_cost_m", 0.0)
        )

    def weight(self, u, v, keydict) -> float | None:
        """NetworkX weight callable (multigraph: receives {key: attrs})."""
        if (u, v) in self.closed:
            return None
        best = None
        for d in keydict.values():
            c = self.edge_cost(d)
            if c is not None and (best is None or c < best):
                best = c
        return best

    def heuristic(self, u, v) -> float:
        per_metre = self._wd + self._wt / self.vmax
        if per_metre == 0:
            return 0.0
        return haversine_distance(u, v, self.G) * per_metre


def flood_scenario_threshold(G, scenario: str) -> float | None:
    """Susceptibility index above which roads are closed in this scenario."""
    if scenario not in FLOOD_SCENARIOS:
        raise ValueError(f"Unknown flood scenario '{scenario}'")
    if FLOOD_SCENARIOS[scenario] is None or not G.graph.get("flood_model_loaded"):
        return None
    return G.graph["flood_thresholds"][scenario]


def shortest_path(G, source, target, model: CostModel, algorithm="astar"):
    try:
        if algorithm == "dijkstra":
            return nx.dijkstra_path(G, source, target, weight=model.weight)
        return nx.astar_path(G, source, target, heuristic=model.heuristic, weight=model.weight)
    except nx.NetworkXNoPath:
        raise ValueError("No route found between the selected locations (roads may be closed)")
    except nx.NodeNotFound:
        raise ValueError("Selected road node does not exist")


def path_summary(G, path, model: CostModel) -> dict:
    """Geometry + distance/time/flood metrics for a node path."""
    coords: list[tuple[float, float]] = []
    edges: list[list[int]] = []
    dist = time_s = flood_m = high_m = exp_len = cost = 0.0
    max_class = 0
    segments = []  # per-edge exposure for map styling

    for u, v in zip(path[:-1], path[1:]):
        d = select_best_edge(G, u, v, model.edge_cost)
        length = float(d.get("length", 0.0))
        dist += length
        time_s += float(d.get("travel_time", 0.0))
        exp = float(d.get("flood_exposure", 0.0))
        exp_len += length * exp
        high_m += float(d.get("high_risk_m", 0.0))
        flood_m += float(d.get("flood_cost_m", 0.0))
        max_class = max(max_class, int(d.get("flood_class", 0)))
        c = model.edge_cost(d)
        cost += c if c is not None else 0.0
        edge_coords = get_edge_coordinates(G, u, v, d)
        segments.append({"coordinates": edge_coords, "exposure": round(exp, 3), "flood_class": int(d.get("flood_class", 0))})
        if coords:
            edge_coords = edge_coords[1:]
        coords.extend(edge_coords)
        edges.append([int(u), int(v)])

    if not coords:
        n = G.nodes[path[0]]
        coords = [(n["y"], n["x"])]

    return {
        "coordinates": coords,
        "edges": edges,
        "segments": segments,
        "distance_m": dist,
        "travel_time_s": time_s,
        "exposure_weighted_m": exp_len,
        "high_risk_m": high_m,
        "flood_cost_m": flood_m,
        "max_flood_class": max_class,
        "objective_cost": cost,
    }
