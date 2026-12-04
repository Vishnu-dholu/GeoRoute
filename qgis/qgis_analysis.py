"""
GeoRoute — PyQGIS network diagnostics, flood-exposure overlay & cartography
==========================================================================
Runs inside the QGIS Python environment (run AFTER flood_susceptibility.py and,
optionally, route_validation.py):

    "C:\\Program Files\\QGIS 3.44.16\\bin\\python-qgis-ltr.bat" qgis\\qgis_analysis.py

Performs:
1. Road-network topology diagnostics (dead ends, intersections, road classes,
   physical road length — two-way streets counted once).
2. Selects road edges exposed to High / Very High flood susceptibility
   (from edge_flood_exposure.csv) -> qgis/data/exposed_roads_utm43n.gpkg
3. Loads the susceptibility class raster, OSM water layers, reference
   waterlogging sites and the QGIS validation routes, styles them, and builds
   an A4 Print Layout (legend, scale bar, north arrow, CRS note).
4. Saves qgis/GeoRoute_Bengaluru.qgz and exports qgis/outputs/bengaluru_gis_map.png
"""

import csv
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsFillSymbol,
    QgsLayoutExporter,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalettedRasterRenderer,
    QgsPointXY,
    QgsPrintLayout,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsSingleSymbolRenderer,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "backend" / "data"
GPKG_PATH = DATA / "bengaluru_roads_utm43n.gpkg"
WATER_GPKG = DATA / "osm_water.gpkg"
EDGE_EXPOSURE_CSV = DATA / "edge_flood_exposure.csv"
HOTSPOTS = DATA / "waterlogging_hotspots.geojson"
QGIS_DIR = ROOT / "qgis"
QGIS_DATA = QGIS_DIR / "data"
QGIS_OUT = QGIS_DIR / "outputs"
CLASS_TIF = QGIS_DATA / "flood_class_utm43n.tif"
EXPOSED_GPKG = QGIS_DATA / "exposed_roads_utm43n.gpkg"
VALIDATION_ROUTES = QGIS_OUT / "qgis_validation_routes.geojson"

CLASS_STYLE = {
    1: ("Very Low", "#f1f5f9"),
    2: ("Low", "#fef08a"),
    3: ("Moderate", "#fbbf24"),
    4: ("High", "#ea580c"),
    5: ("Very High", "#b91c1c"),
}
# Map frame: central / south-east Bengaluru (Koramangala - Bellandur lake system)
MAP_CENTER_WGS84 = (77.645, 12.935)
MAP_HALF_WIDTH_M = 6500


def main() -> None:
    QGIS_DATA.mkdir(parents=True, exist_ok=True)
    QGIS_OUT.mkdir(parents=True, exist_ok=True)

    prefix = os.environ.get("QGIS_PREFIX_PATH", "C:/Program Files/QGIS 3.44.16/apps/qgis-ltr")
    QgsApplication.setPrefixPath(prefix, True)
    qgs = QgsApplication([], False)
    qgs.initQgis()
    sys.path.append(os.path.join(prefix, "python", "plugins"))
    import processing
    from processing.core.Processing import Processing

    Processing.initialize()

    print("=== GeoRoute PyQGIS Analysis Started ===")
    edges_layer = QgsVectorLayer(f"{GPKG_PATH.as_posix()}|layername=edges", "Road network", "ogr")
    nodes_layer = QgsVectorLayer(f"{GPKG_PATH.as_posix()}|layername=nodes", "Road nodes", "ogr")
    if not edges_layer.isValid() or not nodes_layer.isValid():
        raise RuntimeError("Failed to load edges or nodes layer from GeoPackage.")

    # ------------------------------------------------------------------
    # 1. Topology & road-network diagnostics
    # ------------------------------------------------------------------
    dangles = two_way_links = intersections = 0
    for feat in nodes_layer.getFeatures():
        sc = feat["street_count"]
        if sc is None:
            continue
        sc = int(sc)
        if sc <= 1:
            dangles += 1
        elif sc == 2:
            two_way_links += 1
        else:
            intersections += 1

    highway_counts: dict[str, int] = {}
    seen, physical_m, directed_m = set(), 0.0, 0.0
    for feat in edges_layer.getFeatures():
        hw = str(feat["highway"] or "unknown")
        highway_counts[hw] = highway_counts.get(hw, 0) + 1
        length = float(feat["length"] or 0.0)
        directed_m += length
        u, v, k = int(feat["u"]), int(feat["v"]), int(feat["key"])
        key = (min(u, v), max(u, v), k)
        if key not in seen:  # a two-way street is stored as u->v and v->u
            seen.add(key)
            physical_m += length
    top_highways = dict(sorted(highway_counts.items(), key=lambda x: x[1], reverse=True)[:8])
    print(f"Physical road length {physical_m / 1000:,.0f} km (directed edges sum {directed_m / 1000:,.0f} km)")

    # ------------------------------------------------------------------
    # 2. Roads exposed to High / Very High flood susceptibility
    # ------------------------------------------------------------------
    exposed_keys = set()
    if EDGE_EXPOSURE_CSV.exists():
        with EDGE_EXPOSURE_CSV.open(encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                if int(row["max_class"]) >= 4 and float(row["high_risk_m"]) > 0:
                    exposed_keys.add((int(row["u"]), int(row["v"]), int(row["key"])))
    ids = [f.id() for f in edges_layer.getFeatures() if (int(f["u"]), int(f["v"]), int(f["key"])) in exposed_keys]
    edges_layer.selectByIds(ids)
    processing.run("native:saveselectedfeatures", {"INPUT": edges_layer, "OUTPUT": str(EXPOSED_GPKG)})
    edges_layer.removeSelection()
    exposed_layer = QgsVectorLayer(str(EXPOSED_GPKG), "Roads in High/Very High susceptibility", "ogr")
    print(f"Exposed road edges: {len(ids):,}")

    report = {
        "qgis_version": "3.44.16",
        "metric_crs": "EPSG:32643",
        "road_network": {
            "total_edges": edges_layer.featureCount(),
            "total_nodes": nodes_layer.featureCount(),
            "physical_road_length_km": round(physical_m / 1000, 1),
            "directed_edge_length_km": round(directed_m / 1000, 1),
            "topology": {
                "dead_ends": dangles,
                "degree_2_nodes": two_way_links,
                "intersections_degree_3_plus": intersections,
            },
            "top_highway_classes": top_highways,
        },
        "flood_exposure": {
            "edges_touching_high_or_very_high": len(ids),
            "share_pct": round(len(ids) / max(1, edges_layer.featureCount()) * 100, 2),
        },
    }
    (QGIS_OUT / "qgis_analysis_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # 3. Layers & styling
    # ------------------------------------------------------------------
    project = QgsProject.instance()
    project.clear()
    project.setCrs(QgsCoordinateReferenceSystem("EPSG:32643"))

    layers = []
    if CLASS_TIF.exists():
        raster = QgsRasterLayer(str(CLASS_TIF), "Flood susceptibility (AHP)")
        classes = [
            QgsPalettedRasterRenderer.Class(k, QColor(color), name) for k, (name, color) in CLASS_STYLE.items()
        ]
        renderer = QgsPalettedRasterRenderer(raster.dataProvider(), 1, classes)
        raster.setRenderer(renderer)
        raster.setOpacity(0.75)
        layers.append(raster)

    edges_layer.setName("Road network (OSM)")
    edges_layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({"color": "#64748b", "width": "0.2"})))
    layers.append(edges_layer)
    exposed_layer.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({"color": "#7f1d1d", "width": "0.55"})))
    layers.append(exposed_layer)

    if WATER_GPKG.exists():
        water = QgsVectorLayer(f"{WATER_GPKG.as_posix()}|layername=water_polygons", "Lakes & tanks (OSM)", "ogr")
        water.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple({"color": "#60a5fa", "outline_color": "#1d4ed8", "outline_width": "0.2"})))
        drains = QgsVectorLayer(f"{WATER_GPKG.as_posix()}|layername=waterways", "Streams & drains (OSM)", "ogr")
        drains.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({"color": "#2563eb", "width": "0.35"})))
        layers += [water, drains]

    if VALIDATION_ROUTES.exists():
        vr = QgsVectorLayer(str(VALIDATION_ROUTES), "QGIS validation routes", "ogr")
        vr.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple({"color": "#16a34a", "width": "0.9"})))
        layers.append(vr)

    if HOTSPOTS.exists():
        hs = QgsVectorLayer(str(HOTSPOTS), "Reference waterlogging sites", "ogr")
        hs.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({"name": "circle", "color": "white", "outline_color": "black", "size": "2.6"})))
        layers.append(hs)

    for lyr in layers:
        project.addMapLayer(lyr)

    # ------------------------------------------------------------------
    # 4. Print layout
    # ------------------------------------------------------------------
    to_utm = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), project.crs(), project)
    c = to_utm.transform(QgsPointXY(*MAP_CENTER_WGS84))
    extent = QgsRectangle(c.x() - MAP_HALF_WIDTH_M, c.y() - MAP_HALF_WIDTH_M * 0.87, c.x() + MAP_HALF_WIDTH_M, c.y() + MAP_HALF_WIDTH_M * 0.87)

    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName("GeoRoute flood exposure")

    map_item = QgsLayoutItemMap(layout)
    map_item.attemptMove(QgsLayoutPoint(10, 22, QgsUnitTypes.LayoutMillimeters))
    map_item.attemptResize(QgsLayoutSize(198, 172, QgsUnitTypes.LayoutMillimeters))
    map_item.setFrameEnabled(True)
    map_item.setExtent(extent)
    map_item.setBackgroundColor(QColor("#f8fafc"))
    layout.addLayoutItem(map_item)

    def label(text, x, y, w, h, size, bold=False):
        item = QgsLayoutItemLabel(layout)
        item.setText(text)
        fmt = QgsTextFormat()
        fmt.setFont(QFont("Arial", size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
        item.setTextFormat(fmt)
        item.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutMillimeters))
        item.attemptResize(QgsLayoutSize(w, h, QgsUnitTypes.LayoutMillimeters))
        layout.addLayoutItem(item)
        return item

    label("GeoRoute — Flood susceptibility & road exposure, south-east Bengaluru", 10, 6, 277, 12, 14, bold=True)
    label(
        "CRS: WGS 84 / UTM zone 43N (EPSG:32643)\n"
        "Susceptibility: AHP weighted overlay of\n"
        "distance to water/drains, relative elevation,\n"
        "elevation, slope, imperviousness (30 m grid)\n\n"
        f"Road network: {physical_m / 1000:,.0f} km\n"
        f"Exposed edges: {len(ids):,}\n\n"
        "Data: © OpenStreetMap contributors,\nCopernicus GLO-30 DEM, ESA WorldCover 2021",
        214, 128, 78, 70, 8,
    )

    legend = QgsLayoutItemLegend(layout)
    legend.setTitle("Legend")
    legend.setLinkedMap(map_item)
    legend.attemptMove(QgsLayoutPoint(214, 22, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(legend)

    scalebar = QgsLayoutItemScaleBar(layout)
    scalebar.setStyle("Single Box")
    scalebar.setLinkedMap(map_item)
    scalebar.applyDefaultSize()
    scalebar.setUnits(QgsUnitTypes.DistanceUnit.DistanceKilometers)
    scalebar.setUnitLabel("km")
    scalebar.setNumberOfSegments(4)
    scalebar.setUnitsPerSegment(1)
    scalebar.setBackgroundEnabled(True)
    scalebar.setBackgroundColor(QColor(255, 255, 255, 225))
    scalebar.attemptMove(QgsLayoutPoint(15, 178, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(scalebar)

    north = label("N\n▲", 190, 26, 13, 17, 13, bold=True)
    north.setHAlign(Qt.AlignmentFlag.AlignHCenter)
    north.setBackgroundEnabled(True)
    north.setBackgroundColor(QColor(255, 255, 255, 225))

    project.layoutManager().addLayout(layout)

    exporter = QgsLayoutExporter(layout)
    settings = QgsLayoutExporter.ImageExportSettings()
    settings.dpi = 200
    png = QGIS_OUT / "bengaluru_gis_map.png"
    ok = exporter.exportToImage(str(png), settings) == QgsLayoutExporter.Success
    print(f"Print layout exported ({ok}) -> {png}")

    project.write(str(QGIS_DIR / "GeoRoute_Bengaluru.qgz"))
    print("QGIS project saved -> qgis/GeoRoute_Bengaluru.qgz", flush=True)
    os._exit(0)  # exitQgis() may crash on Windows after processing; outputs are written


if __name__ == "__main__":
    main()
