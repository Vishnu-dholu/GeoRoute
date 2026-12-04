from contextlib import asynccontextmanager
import json
import logging
import os

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from app.benchmark import compare_algorithms
from app.graph import (
    FLOOD_MODEL_REPORT,
    FLOOD_OVERLAY_META,
    FLOOD_OVERLAY_PNG,
    LAYER_FILES,
    get_graph_statistics,
    load_facilities,
    load_road_graph,
)
from app.models import (
    AccessibilityRequest,
    BenchmarkRequest,
    BenchmarkResponse,
    ClosurePreviewRequest,
    CompareRequest,
    CoordinateRequest,
    CriticalityRequest,
    IsochroneRequest,
    NearestNodeResponse,
    RouteRequest,
    ScenarioMixin,
)
from app.routing import (
    FLOOD_SCENARIOS,
    METRIC_CRS,
    PROFILES,
    CostModel,
    flood_scenario_threshold,
    to_utm43n,
)
from app.spatial import (
    EdgeIndex,
    closed_edges_geojson,
    facility_coverage,
    isochrones,
    lost_coverage_points,
    plan_route,
    resolve_closures,
    route_criticality,
)

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "GeoRoute API")
DEBUG = os.getenv("DEBUG", "false").lower() in ("true", "1")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(
        level=logging.DEBUG if DEBUG else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger.info("Starting %s...", APP_NAME)
    G = load_road_graph()
    app.state.road_graph = G
    app.state.edge_index = EdgeIndex(G)
    app.state.facilities = load_facilities(G)
    app.state.coverage_cache = {}
    logger.info("Facilities snapped to network: %d", len(app.state.facilities))
    yield
    app.state.road_graph = None


app = FastAPI(
    title=APP_NAME,
    description="Flood-aware multi-criteria routing and road-network analysis for Bengaluru",
    version="2.0.0",
    lifespan=lifespan,
)

allowed_origins = list({FRONTEND_URL, "http://localhost:5173", "http://127.0.0.1:5173"})
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ============================================================
# Helpers
# ============================================================

def _scenario(req: ScenarioMixin, request: Request):
    """Resolve clicked/drawn closures and the flood scenario threshold."""
    closures = resolve_closures(
        request.app.state.edge_index,
        req.closures.points,
        req.closures.polygons,
        req.closures.edges,
    )
    threshold = flood_scenario_threshold(request.app.state.road_graph, req.flood_scenario)
    return closures, threshold


def _closure_meta(closures, req: ScenarioMixin, threshold=None) -> dict:
    return {
        "closed_road_segments": len(closures.edges) // 2,
        "closed_by_click": closures.from_points,
        "closed_by_polygon": closures.from_polygons,
        "closed_by_node_pair": closures.from_node_pairs,
        "flood_scenario": req.flood_scenario,
        "flood_threshold": threshold,
        "closes_top_pct_of_roads": (100 - FLOOD_SCENARIOS[req.flood_scenario]) if FLOOD_SCENARIOS[req.flood_scenario] else 0,
    }


def _bad_request(error: Exception):
    logger.warning("Request failed: %s", error)
    return HTTPException(status_code=404, detail=str(error))


# ============================================================
# Status & layers
# ============================================================

@app.get("/")
def root():
    return {"message": f"Welcome to {APP_NAME}", "status": "running"}


@app.get("/api/health")
def health_check():
    return {"status": "healthy"}


@app.get("/api/graph_stats")
async def graph_stats(request: Request):
    stats = await run_in_threadpool(get_graph_statistics, request.app.state.road_graph)
    stats["facilities"] = len(request.app.state.facilities)
    thresholds = stats.get("flood_thresholds", {})
    stats["flood_scenarios"] = {k: thresholds.get(k) for k in FLOOD_SCENARIOS}
    stats["profiles"] = PROFILES
    return stats


@app.get("/api/flood_model")
def flood_model():
    """AHP weights, class areas, road exposure and validation of the susceptibility model."""
    if not FLOOD_MODEL_REPORT.exists():
        raise HTTPException(404, "Flood model report not found. Run qgis/flood_susceptibility.py")
    return json.loads(FLOOD_MODEL_REPORT.read_text(encoding="utf-8"))


@app.get("/api/layers/flood_overlay")
def flood_overlay_meta():
    if not FLOOD_OVERLAY_META.exists():
        raise HTTPException(404, "Flood overlay not generated")
    meta = json.loads(FLOOD_OVERLAY_META.read_text(encoding="utf-8"))
    meta["image_url"] = "/api/layers/flood_overlay.png"
    return meta


@app.get("/api/layers/flood_overlay.png")
def flood_overlay_png():
    if not FLOOD_OVERLAY_PNG.exists():
        raise HTTPException(404, "Flood overlay not generated")
    return FileResponse(FLOOD_OVERLAY_PNG, media_type="image/png")


@app.get("/api/layers/{name}")
def get_layer(name: str):
    path = LAYER_FILES.get(name)
    if path is None:
        raise HTTPException(404, f"Unknown layer '{name}'")
    if not path.exists():
        return JSONResponse({"type": "FeatureCollection", "features": []}, media_type="application/geo+json")
    return FileResponse(path, media_type="application/geo+json")


# ============================================================
# Snapping & closures
# ============================================================

@app.post("/api/nearest_node", response_model=NearestNodeResponse)
async def nearest_road(req: CoordinateRequest, request: Request):
    """Snap a point to the nearest road (not just the nearest node)."""
    G = request.app.state.road_graph
    index = request.app.state.edge_index
    try:
        snap = await run_in_threadpool(index.snap, G, req.coordinates[0], req.coordinates[1], "start")
        lat, lon = snap.snapped
        e, n = to_utm43n(lat, lon)
        u, v, k = snap.edge
        name = G.edges[u, v, k].get("name")
        return {
            "node_id": int(snap.node),
            "lat": lat,
            "lon": lon,
            "snap_distance_m": round(snap.snap_distance_m, 2),
            "utm_easting": round(e, 2),
            "utm_northing": round(n, 2),
            "metric_crs": METRIC_CRS,
            "road_name": str(name) if name else None,
            "edge": (int(u), int(v)),
        }
    except Exception as error:
        raise _bad_request(error)


@app.post("/api/closures/preview")
async def closures_preview(req: ClosurePreviewRequest, request: Request):
    """GeoJSON of the road segments a set of closures (and flood scenario) would remove."""
    G = request.app.state.road_graph
    closures, threshold = _scenario(req, request)

    def build():
        closed = set(closures.edges)
        flooded = 0
        if threshold is not None:
            for u, v, d in G.edges(data=True):
                if d.get("flood_exposure", 0.0) >= threshold:
                    flooded += 1
        fc = closed_edges_geojson(G, closed)
        return {
            "closed": fc,
            "closed_road_segments": len(closed) // 2,
            "flooded_edges": flooded,
            "flooded_edges_pct": round(flooded / G.number_of_edges() * 100, 2),
        }

    return await run_in_threadpool(build)


# ============================================================
# Routing
# ============================================================

@app.post("/api/route")
async def calculate_route(req: RouteRequest, request: Request):
    G = request.app.state.road_graph
    closures, threshold = _scenario(req, request)
    try:
        model = CostModel(G, req.resolved_weights(), frozenset(closures.edges), threshold)
        result = await run_in_threadpool(plan_route, G, request.app.state.edge_index, req.start, req.end, model, req.algorithm)
    except ValueError as error:
        raise _bad_request(error)
    result["metadata"].update(_closure_meta(closures, req, threshold))
    return result


# Backwards-compatible alias (closures are now part of /api/route)
app.post("/api/route_with_closures")(calculate_route)


@app.post("/api/routes/compare")
async def compare_routes(req: CompareRequest, request: Request):
    """Route profiles side by side with a trade-off table relative to the shortest route."""
    G = request.app.state.road_graph
    index = request.app.state.edge_index
    closures, threshold = _scenario(req, request)
    profiles = dict(PROFILES)
    if req.weights is not None:
        profiles["custom"] = req.weights.model_dump()

    def run():
        out = {}
        for name, w in profiles.items():
            model = CostModel(G, w, frozenset(closures.edges), threshold)
            try:
                r = plan_route(G, index, req.start, req.end, model, req.algorithm)
                r.pop("edges", None)
                out[name] = r
            except ValueError as error:
                out[name] = {"error": str(error)}
        base = out.get("shortest")
        if base and "error" not in base:
            for r in out.values():
                if "error" in r:
                    continue
                r["vs_shortest"] = {
                    "distance_pct": round((r["distance_m"] / base["distance_m"] - 1) * 100, 1) if base["distance_m"] else 0.0,
                    "time_pct": round((r["travel_time_s"] / base["travel_time_s"] - 1) * 100, 1) if base["travel_time_s"] else 0.0,
                    "high_risk_m_change": round(r["flood"]["high_risk_m"] - base["flood"]["high_risk_m"], 1),
                    "exposure_pct": round((r["flood"]["exposure_weighted_m"] / base["flood"]["exposure_weighted_m"] - 1) * 100, 1)
                    if base["flood"]["exposure_weighted_m"] else 0.0,
                }
        return out

    routes = await run_in_threadpool(run)
    return {"routes": routes, "scenario": _closure_meta(closures, req, threshold)}


@app.post("/api/route/geojson")
async def export_route_geojson(req: RouteRequest, request: Request):
    result = await calculate_route(req, request)
    feature = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in result["coordinates"]]},
        "properties": {
            "distance_m": result["distance_m"],
            "travel_time_s": result["travel_time_s"],
            **{f"flood_{k}": v for k, v in result["flood"].items()},
            **{k: v for k, v in result["metadata"].items() if not isinstance(v, dict)},
            **{f"weight_{k}": v for k, v in result["metadata"]["weights"].items()},
        },
    }
    return JSONResponse({"type": "FeatureCollection", "features": [feature]}, media_type="application/geo+json")


@app.post("/api/criticality")
async def criticality(req: CriticalityRequest, request: Request):
    """Close each sampled segment of the route in turn and measure the detour."""
    G = request.app.state.road_graph
    closures, threshold = _scenario(req, request)
    try:
        model = CostModel(G, req.resolved_weights(), frozenset(closures.edges), threshold)

        def run():
            route = plan_route(G, request.app.state.edge_index, req.start, req.end, model, req.algorithm)
            return route_criticality(G, route, model, req.samples, req.algorithm)

        segments = await run_in_threadpool(run)
    except ValueError as error:
        raise _bad_request(error)
    return {"segments": segments}


# ============================================================
# Accessibility
# ============================================================

@app.post("/api/isochrones")
async def get_isochrones(req: IsochroneRequest, request: Request):
    G = request.app.state.road_graph
    index = request.app.state.edge_index
    closures, threshold = _scenario(req, request)
    time_only = {"distance": 0.0, "time": 1.0, "flood": 0.0}

    def run():
        node = index.snap(G, req.origin[0], req.origin[1], "start").node
        scenario_model = CostModel(G, time_only, frozenset(closures.edges), threshold)
        result = {"scenario": isochrones(G, node, req.minutes, scenario_model)}
        has_scenario = bool(closures.edges) or threshold is not None
        if req.compare_normal and has_scenario:
            result["normal"] = isochrones(G, node, req.minutes, CostModel(G, time_only))
        return result

    try:
        out = await run_in_threadpool(run)
    except ValueError as error:
        raise _bad_request(error)
    out["meta"] = _closure_meta(closures, req, threshold)
    return out


@app.post("/api/accessibility")
async def accessibility(req: AccessibilityRequest, request: Request):
    """
    Share of the road network (nodes) within N minutes of the nearest facility,
    normally and under the flood scenario / closures.
    """
    G = request.app.state.road_graph
    facilities = [f for f in request.app.state.facilities if f["type"] == req.facility_type]
    if not facilities:
        raise HTTPException(404, f"No {req.facility_type} facilities loaded. Run scripts/fetch_gis_layers.py")
    closures, threshold = _scenario(req, request)
    time_only = {"distance": 0.0, "time": 1.0, "flood": 0.0}
    nodes = [f["node"] for f in facilities]
    cache = request.app.state.coverage_cache

    def run():
        key = (req.facility_type, req.minutes)
        if key not in cache:
            cache[key] = facility_coverage(G, nodes, req.minutes, CostModel(G, time_only))
        normal = cache[key]
        if closures.edges or threshold is not None:
            scen = facility_coverage(G, nodes, req.minutes, CostModel(G, time_only, frozenset(closures.edges), threshold))
        else:
            scen = normal
        lost = normal - scen
        n = G.number_of_nodes()
        return {
            "facility_type": req.facility_type,
            "facilities": len(facilities),
            "minutes": req.minutes,
            "normal_coverage_pct": round(len(normal) / n * 100, 2),
            "scenario_coverage_pct": round(len(scen) / n * 100, 2),
            "coverage_loss_pct_points": round((len(normal) - len(scen)) / n * 100, 2),
            "nodes_losing_coverage": len(lost),
            "lost_points": lost_coverage_points(G, lost),
        }

    out = await run_in_threadpool(run)
    out["meta"] = _closure_meta(closures, req, threshold)
    return out


# ============================================================
# Appendix: algorithm benchmark (Dijkstra vs A*)
# ============================================================

@app.post("/api/benchmark", response_model=BenchmarkResponse)
async def benchmark_route(req: BenchmarkRequest, request: Request):
    G = request.app.state.road_graph
    try:
        result = await run_in_threadpool(
            compare_algorithms, G=G, start=req.start, end=req.end, criteria=req.criteria, repetitions=req.repetitions
        )
    except ValueError as error:
        raise _bad_request(error)
    if not result["comparison"]["optimality_verified"]:
        raise HTTPException(status_code=500, detail="Dijkstra and A* returned different optimal costs")
    return result
