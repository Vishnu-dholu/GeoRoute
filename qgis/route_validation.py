"""
GeoRoute — Route validation against QGIS network analysis
========================================================
Step 2 (run after backend/scripts/validate_routes.py):

    "C:\\Program Files\\QGIS 3.44.16\\bin\\python-qgis-ltr.bat" qgis\\route_validation.py

For every OD pair in qgis/data/app_routes.geojson, QGIS solves the same trip
with `native:shortestpathpointtopoint` on the OSMnx road GeoPackage (EPSG:32643,
directed: each feature is one u->v edge, so "forward direction only").
The two routes are compared by:
    - length difference (m and %)
    - Hausdorff distance between the two geometries (m) — 0 means identical paths

Outputs:
    qgis/outputs/route_validation.json
    qgis/outputs/qgis_validation_routes.geojson
"""

import json
import os
import statistics
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsVectorFileWriter,
    QgsVectorLayer,
)

ROOT = Path(__file__).resolve().parent.parent
ROADS_GPKG = ROOT / "backend" / "data" / "bengaluru_roads_utm43n.gpkg"
APP_ROUTES = ROOT / "qgis" / "data" / "app_routes.geojson"
OUT_JSON = ROOT / "qgis" / "outputs" / "route_validation.json"
OUT_ROUTES = ROOT / "qgis" / "outputs" / "qgis_validation_routes.geojson"
CLIP_MARGIN_M = 2500


def main() -> None:
    prefix = os.environ.get("QGIS_PREFIX_PATH", "C:/Program Files/QGIS 3.44.16/apps/qgis-ltr")
    QgsApplication.setPrefixPath(prefix, True)
    qgs = QgsApplication([], False)
    qgs.initQgis()
    sys.path.append(os.path.join(prefix, "python", "plugins"))
    import processing
    from processing.core.Processing import Processing

    Processing.initialize()

    crs_wgs = QgsCoordinateReferenceSystem("EPSG:4326")
    crs_utm = QgsCoordinateReferenceSystem("EPSG:32643")
    project = QgsProject.instance()
    to_utm = QgsCoordinateTransform(crs_wgs, crs_utm, project)

    edges = QgsVectorLayer(f"{ROADS_GPKG.as_posix()}|layername=edges", "edges", "ogr")
    routes = QgsVectorLayer(str(APP_ROUTES), "app_routes", "ogr")
    if not edges.isValid() or not routes.isValid():
        raise RuntimeError("Could not open road network or app routes")

    out_layer = QgsVectorLayer("LineString?crs=EPSG:32643&field=od_id:integer&field=qgis_m:double", "qgis_routes", "memory")
    results = []

    for feat in routes.getFeatures():
        od = int(feat["od_id"])
        s = to_utm.transform(QgsPointXY(feat["start_lon"], feat["start_lat"]))
        e = to_utm.transform(QgsPointXY(feat["end_lon"], feat["end_lat"]))
        extent = QgsRectangle(
            min(s.x(), e.x()) - CLIP_MARGIN_M, min(s.y(), e.y()) - CLIP_MARGIN_M,
            max(s.x(), e.x()) + CLIP_MARGIN_M, max(s.y(), e.y()) + CLIP_MARGIN_M,
        )
        clipped = processing.run(
            "native:extractbyextent", {"INPUT": edges, "EXTENT": extent, "CLIP": False, "OUTPUT": "memory:"}
        )["OUTPUT"]
        try:
            sp = processing.run(
                "native:shortestpathpointtopoint",
                {
                    "INPUT": clipped,
                    "STRATEGY": 0,  # shortest distance
                    "DIRECTION_FIELD": "",
                    "DEFAULT_DIRECTION": 0,  # forward only: features are directed u->v edges
                    "TOLERANCE": 1.0,
                    "START_POINT": f"{s.x()},{s.y()} [EPSG:32643]",
                    "END_POINT": f"{e.x()},{e.y()} [EPSG:32643]",
                    "OUTPUT": "memory:",
                },
            )["OUTPUT"]
            q_feat = next(sp.getFeatures())
        except Exception as error:  # no path inside the clipped window
            results.append({"od_id": od, "error": str(error)})
            continue

        q_geom = QgsGeometry(q_feat.geometry())
        app_geom = QgsGeometry(feat.geometry())
        app_geom.transform(to_utm)
        qgis_m = float(q_feat["cost"])
        app_m = float(feat["app_distance_m"])
        hausdorff = q_geom.hausdorffDistance(app_geom)

        f = QgsFeature(out_layer.fields())
        f.setGeometry(q_geom)
        f.setAttributes([od, round(qgis_m, 2)])
        out_layer.dataProvider().addFeature(f)

        results.append(
            {
                "od_id": od,
                "app_distance_m": app_m,
                "qgis_distance_m": round(qgis_m, 2),
                "difference_m": round(qgis_m - app_m, 2),
                "difference_pct": round((qgis_m - app_m) / app_m * 100, 3),
                "hausdorff_m": round(hausdorff, 2),
                "same_path": hausdorff < 5.0,
            }
        )
        print(f"OD {od:2d}: app {app_m:8.1f} m | QGIS {qgis_m:8.1f} m | Hausdorff {hausdorff:7.1f} m")

    ok = [r for r in results if "error" not in r]
    summary = {
        "pairs": len(results),
        "solved_by_qgis": len(ok),
        "same_path_count": sum(r["same_path"] for r in ok),
        "median_abs_difference_pct": round(statistics.median(abs(r["difference_pct"]) for r in ok), 3) if ok else None,
        "max_abs_difference_pct": round(max(abs(r["difference_pct"]) for r in ok), 3) if ok else None,
        "median_hausdorff_m": round(statistics.median(r["hausdorff_m"] for r in ok), 2) if ok else None,
        "note": (
            "Hausdorff distance ~0 m means QGIS and GeoRoute chose the same roads. Small length "
            "differences come from measurement, not path choice: QGIS costs are planar lengths of the "
            "EPSG:32643 geometries, while OSMnx 'length' is geodesic and computed before projection."
        ),
    }
    OUT_JSON.write_text(json.dumps({"summary": summary, "pairs": results}, indent=2), encoding="utf-8")

    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GeoJSON"
    opts.ct = QgsCoordinateTransform(crs_utm, crs_wgs, project)
    QgsVectorFileWriter.writeAsVectorFormatV3(out_layer, str(OUT_ROUTES), project.transformContext(), opts)

    print(json.dumps(summary, indent=2), flush=True)
    # QgsApplication.exitQgis() can crash on Windows after processing runs;
    # all outputs are written, so exit the process directly.
    os._exit(0)


if __name__ == "__main__":
    main()
