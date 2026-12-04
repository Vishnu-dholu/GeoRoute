"""
Step 1 of route validation: compute GeoRoute shortest-distance routes for a
reproducible sample of origin-destination (OD) pairs and export them for QGIS.

Output: qgis/data/app_routes.geojson (EPSG:4326 LineStrings, one per OD pair)

Step 2 runs in QGIS (qgis/route_validation.py): the same OD pairs are solved
with QGIS `native:shortestpathpointtopoint` and the two results are compared
(length difference and Hausdorff distance between geometries).

    python scripts/validate_routes.py [n_pairs]
"""

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.graph import load_road_graph  # noqa: E402
from app.routing import CostModel, haversine_distance, path_summary, shortest_path  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "qgis" / "data" / "app_routes.geojson"
# Central Bengaluru window, so QGIS can solve each pair on a clipped network
WINDOW = {"south": 12.90, "north": 13.02, "west": 77.53, "east": 77.68}
MIN_M, MAX_M = 2_000, 8_000
SEED = 7


def main(n_pairs: int = 20) -> None:
    G = load_road_graph()
    rng = random.Random(SEED)
    nodes = [
        n for n, d in G.nodes(data=True)
        if WINDOW["south"] <= d["y"] <= WINDOW["north"] and WINDOW["west"] <= d["x"] <= WINDOW["east"]
    ]
    model = CostModel(G, {"distance": 1.0, "time": 0.0, "flood": 0.0})

    features, attempts = [], 0
    while len(features) < n_pairs and attempts < n_pairs * 50:
        attempts += 1
        a, b = rng.sample(nodes, 2)
        if not MIN_M <= haversine_distance(a, b, G) <= MAX_M:
            continue
        try:
            path = shortest_path(G, a, b, model, "astar")
        except ValueError:
            continue
        s = path_summary(G, path, model)
        od_id = len(features) + 1
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in s["coordinates"]]},
                "properties": {
                    "od_id": od_id,
                    "start_lat": G.nodes[a]["y"],
                    "start_lon": G.nodes[a]["x"],
                    "end_lat": G.nodes[b]["y"],
                    "end_lon": G.nodes[b]["x"],
                    "app_distance_m": round(s["distance_m"], 2),
                    "nodes_in_route": len(path),
                },
            }
        )
        print(f"OD {od_id:2d}: {s['distance_m']:8.1f} m")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8")
    print(f"Saved {len(features)} app routes -> {OUT}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
