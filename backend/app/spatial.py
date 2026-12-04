"""
Spatial operations on the road network in EPSG:32643 (metres):

- EdgeIndex: STRtree over every road edge geometry, used for
    * snapping clicked points onto the nearest road (linear referencing),
    * click-to-close a road and draw-a-polygon closures (spatial overlay).
- Network analyses built on the multi-criteria cost model:
    * route planning with partial first/last segments,
    * isochrones (service areas),
    * facility accessibility under flood scenarios,
    * criticality of the segments of a route.
"""

import logging
import math
from dataclasses import dataclass, field

import networkx as nx
import numpy as np
import shapely
from shapely import LineString, Point, Polygon
from shapely.ops import substring

from app.routing import (
    _TO_UTM43N,
    _TO_WGS84,
    CostModel,
    get_edge_coordinates,
    path_summary,
    shortest_path,
)

logger = logging.getLogger(__name__)


def _to_wgs84_coords(geom) -> list[tuple[float, float]]:
    xy = shapely.get_coordinates(geom)
    lon, lat = _TO_WGS84.transform(xy[:, 0], xy[:, 1])
    return [(float(a), float(b)) for a, b in zip(lat, lon)]


def _latlon_to_utm(lat: float, lon: float) -> Point:
    x, y = _TO_UTM43N.transform(lon, lat)
    return Point(x, y)


@dataclass
class Snap:
    node: int
    edge: tuple[int, int, int]
    snapped: tuple[float, float]          # (lat, lon) on the road
    snap_distance_m: float
    partial_coords: list[tuple[float, float]]
    partial_length_m: float = 0.0
    partial_time_s: float = 0.0
    partial_exposure_m: float = 0.0
    partial_high_risk_m: float = 0.0


class EdgeIndex:
    """STRtree of all road edges projected to UTM 43N."""

    def __init__(self, G: nx.MultiDiGraph):
        self.keys: list[tuple[int, int, int]] = []
        present_geoms, present_idx = [], []
        node_pairs = []
        for i, (u, v, k, d) in enumerate(G.edges(keys=True, data=True)):
            self.keys.append((u, v, k))
            g = d.get("geometry")
            if g is not None:
                present_geoms.append(g)
                present_idx.append(i)
            else:
                node_pairs.append(i)

        parts_xy, parts_idx = [], []
        if present_geoms:
            xy, which = shapely.get_coordinates(np.array(present_geoms, dtype=object), return_index=True)
            parts_xy.append(xy)
            parts_idx.append(np.asarray(present_idx, dtype=np.int64)[which])
        if node_pairs:
            xy = np.empty((2 * len(node_pairs), 2))
            for j, i in enumerate(node_pairs):
                u, v, _ = self.keys[i]
                xy[2 * j] = (G.nodes[u]["x"], G.nodes[u]["y"])
                xy[2 * j + 1] = (G.nodes[v]["x"], G.nodes[v]["y"])
            parts_xy.append(xy)
            parts_idx.append(np.repeat(np.asarray(node_pairs, dtype=np.int64), 2))

        xy = np.concatenate(parts_xy)
        idx = np.concatenate(parts_idx)
        order = np.argsort(idx, kind="stable")
        xy, idx = xy[order], idx[order]
        ex, ny = _TO_UTM43N.transform(xy[:, 0], xy[:, 1])
        self.lines = shapely.linestrings(np.column_stack([ex, ny]), indices=idx)
        self.tree = shapely.STRtree(self.lines)
        logger.info("Edge spatial index built: %d road edges (EPSG:32643)", len(self.keys))

    # -------------------------------------------------------- lookups
    def nearest_edge(self, lat: float, lon: float):
        pt = _latlon_to_utm(lat, lon)
        i = int(self.tree.query_nearest(pt)[0])
        return i, pt

    def edge_line_uv(self, G, i: int) -> LineString:
        """Edge geometry in UTM, oriented from u to v."""
        line = self.lines[i]
        u = self.keys[i][0]
        ux, uy = _TO_UTM43N.transform(G.nodes[u]["x"], G.nodes[u]["y"])
        first, last = line.coords[0], line.coords[-1]
        if math.dist(last, (ux, uy)) < math.dist(first, (ux, uy)):
            line = line.reverse()
        return line

    def snap(self, G, lat: float, lon: float, role: str) -> Snap:
        """
        Linear referencing: project the point onto the nearest road and return
        the graph node to route from/to plus the partial segment between the
        projected point and that node. One-way roads are respected.
        """
        i, pt = self.nearest_edge(lat, lon)
        u, v, k = self.keys[i]
        d = G.edges[u, v, k]
        line = self.edge_line_uv(G, i)
        L = line.length
        t = line.project(pt)
        oneway = bool(d.get("oneway", False))

        if role == "start":
            to_v = oneway or (L - t) < t
            node = v if to_v else u
            part = substring(line, t, L) if to_v else substring(line, t, 0)
        else:
            from_u = oneway or t <= (L - t)
            node = u if from_u else v
            part = substring(line, 0, t) if from_u else substring(line, L, t)

        ratio = (part.length / L) if L > 0 else 0.0
        snapped_ll = _to_wgs84_coords(line.interpolate(t))[0]
        return Snap(
            node=node,
            edge=(u, v, k),
            snapped=snapped_ll,
            snap_distance_m=float(line.distance(pt)),
            partial_coords=_to_wgs84_coords(part) if part.length > 0 else [snapped_ll],
            partial_length_m=ratio * float(d.get("length", 0.0)),
            partial_time_s=ratio * float(d.get("travel_time", 0.0)),
            partial_exposure_m=ratio * float(d.get("length", 0.0)) * float(d.get("flood_exposure", 0.0)),
            partial_high_risk_m=ratio * float(d.get("high_risk_m", 0.0)),
        )

    # -------------------------------------------------------- closures
    def edges_at_points(self, points: list[tuple[float, float]]) -> set[tuple[int, int]]:
        closed = set()
        for lat, lon in points:
            i, _ = self.nearest_edge(lat, lon)
            u, v, _ = self.keys[i]
            closed.update({(u, v), (v, u)})
        return closed

    def edges_in_polygons(self, polygons: list[list[tuple[float, float]]]) -> set[tuple[int, int]]:
        closed = set()
        for ring in polygons:
            if len(ring) < 3:
                continue
            lats, lons = zip(*ring)
            xs, ys = _TO_UTM43N.transform(lons, lats)
            poly = Polygon(zip(xs, ys))
            if not poly.is_valid:
                poly = poly.buffer(0)
            for i in self.tree.query(poly, predicate="intersects"):
                u, v, _ = self.keys[int(i)]
                closed.update({(u, v), (v, u)})
        return closed


@dataclass
class ClosureSet:
    edges: set = field(default_factory=set)
    from_points: int = 0
    from_polygons: int = 0
    from_node_pairs: int = 0


def resolve_closures(index: EdgeIndex, points, polygons, node_pairs) -> ClosureSet:
    pts = index.edges_at_points(points or [])
    polys = index.edges_in_polygons(polygons or [])
    pairs = set()
    for u, v in node_pairs or []:
        pairs.update({(int(u), int(v)), (int(v), int(u))})
    return ClosureSet(
        edges=pts | polys | pairs,
        from_points=len(pts) // 2,
        from_polygons=len(polys) // 2,
        from_node_pairs=len(pairs) // 2,
    )


def closed_edges_geojson(G, closed: set[tuple[int, int]], limit: int = 3000) -> dict:
    features, seen = [], set()
    for u, v in closed:
        if (v, u) in seen or not G.has_edge(u, v):
            continue
        seen.add((u, v))
        d = next(iter(G.get_edge_data(u, v).values()))
        coords = get_edge_coordinates(G, u, v, d)
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in coords]},
                "properties": {"u": int(u), "v": int(v), "name": str(d.get("name", "") or "")},
            }
        )
        if len(features) >= limit:
            break
    return {"type": "FeatureCollection", "features": features}


# ============================================================
# Route planning
# ============================================================

def plan_route(G, index: EdgeIndex, start, end, model: CostModel, algorithm="astar") -> dict:
    s = index.snap(G, start[0], start[1], "start")
    e = index.snap(G, end[0], end[1], "end")

    path = [s.node] if s.node == e.node else shortest_path(G, s.node, e.node, model, algorithm)
    summ = path_summary(G, path, model)

    coords = list(s.partial_coords)
    for part in (summ["coordinates"], e.partial_coords):
        if coords and part and coords[-1] == part[0]:
            part = part[1:]
        coords.extend(part)

    distance = summ["distance_m"] + s.partial_length_m + e.partial_length_m
    time_s = summ["travel_time_s"] + s.partial_time_s + e.partial_time_s
    exposure_m = summ["exposure_weighted_m"] + s.partial_exposure_m + e.partial_exposure_m
    high_m = summ["high_risk_m"] + s.partial_high_risk_m + e.partial_high_risk_m
    straight = _latlon_to_utm(*s.snapped).distance(_latlon_to_utm(*e.snapped))

    return {
        "coordinates": coords,
        "distance_m": round(distance, 2),
        "travel_time_s": round(time_s, 2),
        "flood": {
            "exposure_weighted_m": round(exposure_m, 1),
            "mean_exposure": round(exposure_m / distance, 3) if distance > 0 else 0.0,
            "high_risk_m": round(high_m, 1),
            "high_risk_pct": round(high_m / distance * 100, 1) if distance > 0 else 0.0,
            "max_class": summ["max_flood_class"],
        },
        "segments": summ["segments"],
        "edges": summ["edges"],
        "metadata": {
            "algorithm": algorithm,
            "weights": {k: round(v, 3) for k, v in model.w.items()},
            "start_node": int(s.node),
            "end_node": int(e.node),
            "nodes_in_route": len(path),
            "straight_line_m": round(straight, 1),
            "detour_index": round(distance / straight, 3) if straight > 0 else None,
            "objective_cost": round(summ["objective_cost"], 4),
            "start_snap": {"lat": s.snapped[0], "lon": s.snapped[1], "distance_m": round(s.snap_distance_m, 1)},
            "end_snap": {"lat": e.snapped[0], "lon": e.snapped[1], "distance_m": round(e.snap_distance_m, 1)},
            "metric_crs": "EPSG:32643",
        },
    }


# ============================================================
# Isochrones & accessibility
# ============================================================

def _node_points_utm(G, nodes) -> np.ndarray:
    xs = [G.nodes[n]["x"] for n in nodes]
    ys = [G.nodes[n]["y"] for n in nodes]
    ex, ny = _TO_UTM43N.transform(xs, ys)
    return np.column_stack([ex, ny])


def _service_area(points_utm: np.ndarray):
    if len(points_utm) < 3:
        return None
    hull = shapely.concave_hull(shapely.multipoints(points_utm), ratio=0.08)
    return hull.buffer(120).buffer(-60)


def isochrones(G, node, minutes: list[int], model: CostModel) -> dict:
    """Areas reachable from `node` within each time band (driving, free-flow speeds)."""
    T = model.T
    max_s = max(minutes) * 60
    reached = nx.single_source_dijkstra_path_length(G, node, cutoff=max_s / T, weight=model.weight)
    nodes = np.array(list(reached.keys()))
    secs = np.array(list(reached.values())) * T
    pts = _node_points_utm(G, nodes)

    features = []
    for m in sorted(minutes, reverse=True):
        mask = secs <= m * 60
        area = _service_area(pts[mask])
        if area is None or area.is_empty:
            continue
        geom = shapely.geometry.mapping(
            shapely.ops.transform(lambda x, y, z=None: _TO_WGS84.transform(x, y), area)
        )
        features.append(
            {
                "type": "Feature",
                "geometry": geom,
                "properties": {
                    "minutes": m,
                    "area_km2": round(area.area / 1e6, 2),
                    "nodes_reached": int(mask.sum()),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def facility_coverage(G, facility_nodes: list[int], minutes: int, model: CostModel) -> set:
    """Nodes from which at least one facility is reachable within `minutes`."""
    R = G.reverse(copy=False)  # travel *to* the facility
    T = model.T
    reached = nx.multi_source_dijkstra_path_length(R, set(facility_nodes), cutoff=minutes * 60 / T, weight=model.weight)
    return set(reached.keys())


def lost_coverage_points(G, lost: set, limit: int = 4000) -> list[list[float]]:
    nodes = list(lost)
    if len(nodes) > limit:
        rng = np.random.default_rng(0)
        nodes = list(rng.choice(np.array(nodes), limit, replace=False))
    return [[round(G.nodes[n]["y"], 6), round(G.nodes[n]["x"], 6)] for n in nodes]


# ============================================================
# Criticality (which route segments matter most)
# ============================================================

def route_criticality(G, route: dict, model: CostModel, samples: int = 10, algorithm="astar") -> list[dict]:
    """
    Close each sampled edge of the route (both directions) and re-route.
    Increase in objective cost = how critical that road segment is.
    """
    edges = route["edges"]
    if not edges:
        return []
    n = len(edges)
    picks = sorted({int(round(i)) for i in np.linspace(0, n - 1, min(samples, n))})
    s_node, e_node = route["metadata"]["start_node"], route["metadata"]["end_node"]
    # Baseline on the node-to-node path only (excludes the snapped partial
    # first/last segments) so it is comparable with the re-routed paths.
    base_path = [edges[0][0]] + [v for _, v in edges]
    base_summary = path_summary(G, base_path, model)
    base = base_summary["objective_cost"]

    results = []
    for i in picks:
        u, v = edges[i]
        closed = set(model.closed) | {(u, v), (v, u)}
        m2 = CostModel(G, model.w, frozenset(closed), model.threshold)
        seg = route["segments"][i]
        entry = {"coordinates": seg["coordinates"], "u": u, "v": v}
        try:
            p2 = shortest_path(G, s_node, e_node, m2, algorithm)
            s2 = path_summary(G, p2, m2)
            entry.update(
                {
                    "disconnects": False,
                    "extra_cost_pct": round((s2["objective_cost"] - base) / base * 100, 2) if base > 0 else 0.0,
                    "extra_distance_m": round(s2["distance_m"] - base_summary["distance_m"], 1),
                    "extra_time_s": round(s2["travel_time_s"] - base_summary["travel_time_s"], 1),
                }
            )
        except ValueError:
            entry.update({"disconnects": True, "extra_cost_pct": None, "extra_distance_m": None, "extra_time_s": None})
        results.append(entry)
    return results
