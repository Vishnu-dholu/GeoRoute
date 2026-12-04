"""
Download the OpenStreetMap thematic layers used by the flood-susceptibility
pipeline and the accessibility analysis.

Outputs (backend/data/):
    osm_water.gpkg        layers: water_polygons (lakes, tanks, wetlands),
                                  waterways (rivers, streams, storm-water drains)
                          stored in EPSG:32643 (UTM 43N, metres)
    facilities.geojson    hospitals and fire stations as points, EPSG:4326

Run with the backend virtual environment:
    python scripts/fetch_gis_layers.py
"""

import os
import time
from pathlib import Path

import geopandas as gpd
import osmnx as ox
import pandas as pd

# Same study area as scripts/download_graph.py: (west, south, east, north)
BBOX = (77.35, 12.75, 77.85, 13.20)
METRIC_CRS = "EPSG:32643"

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
WATER_GPKG = DATA_DIR / "osm_water.gpkg"
FACILITIES_GEOJSON = DATA_DIR / "facilities.geojson"

WATER_TAGS = {
    "natural": ["water", "wetland"],
    "landuse": ["reservoir", "basin"],
}
WATERWAY_TAGS = {"waterway": ["river", "stream", "canal", "drain", "ditch"]}
FACILITY_TAGS = {"amenity": ["hospital", "fire_station"]}


def _keep(gdf: gpd.GeoDataFrame, columns: list[str]) -> gpd.GeoDataFrame:
    """Keep a fixed set of attribute columns (OSM features have hundreds)."""
    out = gpd.GeoDataFrame(geometry=gdf.geometry.values, crs=gdf.crs)
    for col in columns:
        values = gdf[col] if col in gdf.columns else pd.Series([None] * len(gdf))
        out[col] = [None if pd.isna(v) else str(v) for v in values]
    return out


def fetch_water() -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    print("Downloading OSM water bodies...")
    water = ox.features_from_bbox(bbox=BBOX, tags=WATER_TAGS)
    water = water[water.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    water = _keep(water, ["name", "natural", "water", "landuse"]).to_crs(METRIC_CRS)
    water["area_ha"] = (water.geometry.area / 10_000).round(2)
    # Drop tiny ponds / swimming pools (< 0.5 ha): too small to drive urban flooding
    water = water[water["area_ha"] >= 0.5].reset_index(drop=True)
    print(f"  {len(water)} water polygons, {water['area_ha'].sum():,.0f} ha")

    print("Downloading OSM waterways (rivers, streams, storm-water drains)...")
    ways = ox.features_from_bbox(bbox=BBOX, tags=WATERWAY_TAGS)
    ways = ways[ways.geometry.geom_type.isin(["LineString", "MultiLineString"])]
    ways = _keep(ways, ["name", "waterway"]).to_crs(METRIC_CRS)
    ways["length_m"] = ways.geometry.length.round(1)
    print(f"  {len(ways)} waterways, {ways['length_m'].sum() / 1000:,.0f} km")
    return water, ways


def fetch_facilities() -> gpd.GeoDataFrame:
    print("Downloading OSM hospitals and fire stations...")
    fac = ox.features_from_bbox(bbox=BBOX, tags=FACILITY_TAGS)
    fac = _keep(fac, ["name", "amenity"]).to_crs(METRIC_CRS)
    # Polygons (hospital campuses) -> representative point inside the footprint
    fac["geometry"] = fac.geometry.representative_point()
    fac = fac.rename(columns={"amenity": "type"}).to_crs("EPSG:4326")
    fac["name"] = fac["name"].fillna("Unnamed")
    print(f"  {fac['type'].value_counts().to_dict()}")
    return fac.reset_index(drop=True)


# Public Overpass instances are frequently overloaded; try each in turn.
# Set OVERPASS_URL to force a single endpoint.
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api",
    "https://overpass.kumi.systems/api",
    "https://overpass.private.coffee/api",
    "https://maps.mail.ru/osm/tools/overpass/api",
]


def with_mirrors(fn, rounds: int = 3):
    mirrors = [os.environ["OVERPASS_URL"]] if os.getenv("OVERPASS_URL") else OVERPASS_MIRRORS
    last_error = None
    for attempt in range(rounds):
        for url in mirrors:
            ox.settings.overpass_url = url
            try:
                return fn()
            except Exception as error:  # network / overloaded server
                last_error = error
                print(f"  {url} failed ({type(error).__name__}); trying next mirror...")
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"All Overpass mirrors failed: {last_error}")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ox.settings.use_cache = True
    ox.settings.log_console = False
    ox.settings.requests_timeout = 240
    ox.settings.overpass_rate_limit = False
    ox.settings.http_user_agent = "GeoRoute-GIS-course-project/1.0"

    water, ways = with_mirrors(fetch_water)
    if WATER_GPKG.exists():
        WATER_GPKG.unlink()
    water.to_file(WATER_GPKG, layer="water_polygons", driver="GPKG")
    ways.to_file(WATER_GPKG, layer="waterways", driver="GPKG")
    print(f"Saved -> {WATER_GPKG}")

    fac = with_mirrors(fetch_facilities)
    fac.to_file(FACILITIES_GEOJSON, driver="GeoJSON")
    print(f"Saved -> {FACILITIES_GEOJSON}")


if __name__ == "__main__":
    main()
