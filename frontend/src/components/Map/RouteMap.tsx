import { useEffect, useState } from "react";
import {
  CircleMarker,
  GeoJSON,
  ImageOverlay,
  LayersControl,
  MapContainer,
  Marker,
  Polygon,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
  useMapEvents,
} from "react-leaflet";
import L from "leaflet";
import {
  API_URL,
  type ClosurePreview,
  type Coordinate,
  type CriticalSegment,
  type FeatureCollection,
  type FloodOverlay,
  type IsochroneResponse,
  type NearestNodeResult,
  type RouteSegment,
} from "../../services/routingService";
import { criticalColor, EXPOSURE_COLORS, gridColor } from "../../mapStyles";

export interface MapRoute {
  id: string;
  label: string;
  color: string;
  coordinates: Coordinate[];
  segments?: RouteSegment[];
  dashed?: boolean;
}

export type MapMode = "points" | "close-road" | "draw-area";

interface RouteMapProps {
  mode: MapMode;
  start: Coordinate | null;
  end: Coordinate | null;
  startSnap: NearestNodeResult | null;
  endSnap: NearestNodeResult | null;
  routes: MapRoute[];
  selectedRouteId: string | null;
  colorByExposure: boolean;
  onMapClick: (coordinate: Coordinate) => void;
  floodOverlay: FloodOverlay | null;
  showFlood: boolean;
  floodOpacity: number;
  floodGrid: FeatureCollection | null;
  showGrid: boolean;
  hotspots: FeatureCollection | null;
  showHotspots: boolean;
  facilities: FeatureCollection | null;
  showFacilities: boolean;
  closurePoints: Coordinate[];
  closurePolygons: Coordinate[][];
  draftPolygon: Coordinate[];
  closurePreview: ClosurePreview | null;
  isochrones: IsochroneResponse | null;
  lostPoints: Coordinate[];
  criticalSegments: CriticalSegment[];
}

const BENGALURU_BOUNDS: [[number, number], [number, number]] = [
  [12.75, 77.35],
  [13.2, 77.85],
];
const BENGALURU_CENTER: Coordinate = [12.975, 77.6];

const dotIcon = (color: string, size = 18) =>
  L.divIcon({
    className: "",
    html: `<div style="width:${size}px;height:${size}px;background:${color};border:3px solid white;border-radius:50%;box-shadow:0 2px 8px #0008"></div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });

const startIcon = dotIcon("#3b82f6");
const endIcon = dotIcon("#a855f7");
const snapIcon = dotIcon("#94a3b8", 10);
const closureIcon = L.divIcon({
  className: "",
  html: `<div style="width:20px;height:20px;background:#dc2626;border:2px solid white;border-radius:4px;color:white;font:bold 12px/16px sans-serif;text-align:center;box-shadow:0 2px 6px #0008">✕</div>`,
  iconSize: [20, 20],
  iconAnchor: [10, 10],
});

function MapEvents({ onClick, onMove }: { onClick: (c: Coordinate) => void; onMove: (c: Coordinate | null) => void }) {
  useMapEvents({
    click: (e) => onClick([e.latlng.lat, e.latlng.lng]),
    mousemove: (e) => onMove([e.latlng.lat, e.latlng.lng]),
    mouseout: () => onMove(null),
  });
  return null;
}

function ScaleControl() {
  const map = useMap();
  useEffect(() => {
    const scale = L.control.scale({ position: "bottomleft", metric: true, imperial: false, maxWidth: 160 });
    scale.addTo(map);
    return () => {
      scale.remove();
    };
  }, [map]);
  return null;
}

function FitToRoutes({ routes }: { routes: MapRoute[] }) {
  const map = useMap();
  const key = routes.map((r) => `${r.id}:${r.coordinates.length}:${r.coordinates[0]?.join(",")}`).join("|");
  useEffect(() => {
    const all = routes.flatMap((r) => r.coordinates);
    if (all.length > 1) {
      map.fitBounds(L.latLngBounds(all), { padding: [45, 45], maxZoom: 16, animate: true });
    } else {
      map.fitBounds(BENGALURU_BOUNDS, { padding: [20, 20], maxZoom: 11 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map, key]);
  return null;
}

function SnapMarker({ snap, label }: { snap: NearestNodeResult; label: string }) {
  return (
    <Marker position={[snap.lat, snap.lon]} icon={snapIcon}>
      <Popup>
        <strong>{label} snapped to road</strong>
        {snap.road_name && (
          <>
            <br />
            {snap.road_name}
          </>
        )}
        <br />
        WGS84: {snap.lat.toFixed(6)}, {snap.lon.toFixed(6)}
        <br />
        Offset from click: {snap.snap_distance_m?.toFixed(1)} m (EPSG:32643)
        <br />
        UTM 43N: {snap.utm_easting?.toFixed(1)} E, {snap.utm_northing?.toFixed(1)} N
      </Popup>
    </Marker>
  );
}

const MODE_HINT: Record<MapMode, string> = {
  points: "Click: set start, then destination",
  "close-road": "Click a road to close it",
  "draw-area": "Click to add polygon vertices, then press Finish area",
};

export default function RouteMap(props: RouteMapProps) {
  const [cursor, setCursor] = useState<Coordinate | null>(null);
  const {
    mode, start, end, startSnap, endSnap, routes, selectedRouteId, colorByExposure,
    floodOverlay, showFlood, floodOpacity, floodGrid, showGrid, hotspots, showHotspots,
    facilities, showFacilities, closurePoints, closurePolygons, draftPolygon, closurePreview,
    isochrones, lostPoints, criticalSegments,
  } = props;

  // Draw the selected route last so it sits on top
  const ordered = [...routes].sort(
    (a, b) => Number(a.id === selectedRouteId) - Number(b.id === selectedRouteId)
  );

  return (
    <div className={`relative h-[600px] w-full overflow-hidden rounded-xl border border-slate-700 ${mode !== "points" ? "cursor-crosshair" : ""}`}>
      <MapContainer center={BENGALURU_CENTER} zoom={11} scrollWheelZoom preferCanvas className="h-full w-full">
        <LayersControl position="topright">
          <LayersControl.BaseLayer checked name="Esri Light Gray Canvas">
            <TileLayer
              attribution="Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors"
              url="https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"
              maxZoom={16}
            />
          </LayersControl.BaseLayer>
          <LayersControl.BaseLayer name="OpenStreetMap Standard">
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
          </LayersControl.BaseLayer>
          <LayersControl.BaseLayer name="Satellite Imagery (Esri)">
            <TileLayer
              attribution="Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics"
              url="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
            />
          </LayersControl.BaseLayer>
        </LayersControl>

        <ScaleControl />
        <MapEvents onClick={props.onMapClick} onMove={setCursor} />
        <FitToRoutes routes={routes} />

        {/* Raster: flood susceptibility classes (EPSG:3857 PNG from the GDAL pipeline) */}
        {showFlood && floodOverlay && (
          <ImageOverlay url={`${API_URL}${floodOverlay.image_url}`} bounds={floodOverlay.bounds} opacity={floodOpacity} />
        )}

        {/* Choropleth: % of road length in High/Very High susceptibility per 1 km cell */}
        {showGrid && floodGrid && (
          <GeoJSON
            key={`grid-${floodGrid.features.length}`}
            data={floodGrid as unknown as GeoJSON.GeoJsonObject}
            style={(f) => {
              const pct = Number(f?.properties?.high_risk_pct ?? 0);
              return { color: "#0f172a", weight: 0.3, fillColor: gridColor(pct), fillOpacity: pct > 0 ? 0.6 : 0.05 };
            }}
            onEachFeature={(f, layer) =>
              layer.bindTooltip(
                `${f.properties.high_risk_pct}% of ${f.properties.road_km} road-km in High/Very High susceptibility`
              )
            }
          />
        )}

        {/* Isochrones: normal (dashed outline) vs scenario (filled) */}
        {isochrones?.normal && (
          <GeoJSON
            key={`iso-n-${JSON.stringify(isochrones.normal.features.map((f) => f.properties.area_km2))}`}
            data={isochrones.normal as unknown as GeoJSON.GeoJsonObject}
            style={{ color: "#475569", weight: 2, dashArray: "6 4", fillOpacity: 0 }}
          />
        )}
        {isochrones && (
          <GeoJSON
            key={`iso-s-${JSON.stringify(isochrones.scenario.features.map((f) => f.properties.area_km2))}`}
            data={isochrones.scenario as unknown as GeoJSON.GeoJsonObject}
            style={(f) => {
              const m = Number(f?.properties?.minutes ?? 0);
              const shade = m <= 5 ? "#1d4ed8" : m <= 10 ? "#3b82f6" : "#93c5fd";
              return { color: shade, weight: 1.5, fillColor: shade, fillOpacity: 0.18 };
            }}
            onEachFeature={(f, layer) =>
              layer.bindTooltip(`${f.properties.minutes} min · ${f.properties.area_km2} km²`, { sticky: true })
            }
          />
        )}

        {lostPoints.map((p, i) => (
          <CircleMarker key={`lost-${i}`} center={p} radius={2} pathOptions={{ color: "#e11d48", weight: 0, fillOpacity: 0.7 }} />
        ))}

        {/* Closures */}
        {closurePreview && closurePreview.closed.features.length > 0 && (
          <GeoJSON
            key={`closed-${closurePreview.closed_road_segments}-${closurePreview.closed.features[0]?.properties.u}`}
            data={closurePreview.closed as unknown as GeoJSON.GeoJsonObject}
            style={{ color: "#dc2626", weight: 5, opacity: 0.9 }}
          />
        )}
        {closurePolygons.map((poly, i) => (
          <Polygon key={`cpoly-${i}`} positions={poly} pathOptions={{ color: "#dc2626", weight: 2, fillOpacity: 0.12, dashArray: "4 3" }} />
        ))}
        {draftPolygon.length > 0 && (
          <Polyline positions={draftPolygon} pathOptions={{ color: "#f97316", weight: 2, dashArray: "4 4" }} />
        )}
        {draftPolygon.map((p, i) => (
          <CircleMarker key={`draft-${i}`} center={p} radius={4} pathOptions={{ color: "#f97316", fillOpacity: 1 }} />
        ))}
        {closurePoints.map((p, i) => (
          <Marker key={`cpt-${i}`} position={p} icon={closureIcon}>
            <Popup>Road closed (click #{i + 1})</Popup>
          </Marker>
        ))}

        {/* Routes */}
        {ordered.map((r) => {
          const selected = r.id === selectedRouteId;
          if (selected && colorByExposure && r.segments?.length) {
            return r.segments.map((s, i) => (
              <Polyline
                key={`${r.id}-seg-${i}`}
                positions={s.coordinates}
                pathOptions={{ color: EXPOSURE_COLORS[s.flood_class] ?? "#22c55e", weight: 7, opacity: 0.95 }}
              >
                <Tooltip sticky>
                  {r.label}: susceptibility {s.exposure.toFixed(2)} (class {s.flood_class})
                </Tooltip>
              </Polyline>
            ));
          }
          return (
            <Polyline
              key={r.id}
              positions={r.coordinates}
              pathOptions={{
                color: r.color,
                weight: selected ? 7 : 4,
                opacity: selected ? 0.95 : 0.65,
                dashArray: r.dashed ? "6 5" : undefined,
              }}
            >
              <Tooltip sticky>{r.label}</Tooltip>
            </Polyline>
          );
        })}

        {criticalSegments.map((s, i) => (
          <Polyline key={`crit-${i}`} positions={s.coordinates} pathOptions={{ color: criticalColor(s), weight: 10, opacity: 0.9 }}>
            <Tooltip sticky>
              {s.disconnects
                ? "Closing this segment disconnects the trip"
                : `Closing this segment: +${s.extra_cost_pct}% cost, +${s.extra_distance_m} m, +${s.extra_time_s} s`}
            </Tooltip>
          </Polyline>
        ))}

        {/* Point layers */}
        {showFacilities &&
          facilities?.features.map((f, i) => {
            const [lon, lat] = f.geometry.coordinates as [number, number];
            const hospital = f.properties.type === "hospital";
            return (
              <CircleMarker
                key={`fac-${i}`}
                center={[lat, lon]}
                radius={hospital ? 4 : 5}
                pathOptions={{ color: "white", weight: 1, fillColor: hospital ? "#0ea5e9" : "#f59e0b", fillOpacity: 0.95 }}
              >
                <Tooltip>
                  {String(f.properties.name)} ({hospital ? "hospital" : "fire station"})
                </Tooltip>
              </CircleMarker>
            );
          })}
        {showHotspots &&
          hotspots?.features.map((f, i) => {
            const [lon, lat] = f.geometry.coordinates as [number, number];
            return (
              <CircleMarker key={`hot-${i}`} center={[lat, lon]} radius={7} pathOptions={{ color: "#0f172a", weight: 2, fillColor: "#ffffff", fillOpacity: 0.9 }}>
                <Popup>
                  <strong>{String(f.properties.name)}</strong>
                  <br />
                  Reference waterlogging location (validation only)
                  <br />
                  Model class within 200 m: {String(f.properties.class_name)} ({String(f.properties.model_index)})
                </Popup>
              </CircleMarker>
            );
          })}

        {start && (
          <Marker position={start} icon={startIcon}>
            <Popup>Start</Popup>
          </Marker>
        )}
        {end && (
          <Marker position={end} icon={endIcon}>
            <Popup>Destination</Popup>
          </Marker>
        )}
        {startSnap && <SnapMarker snap={startSnap} label="Start" />}
        {endSnap && <SnapMarker snap={endSnap} label="Destination" />}
      </MapContainer>

      <div className="pointer-events-none absolute left-14 top-3 z-[400] rounded-md border border-slate-700/80 bg-slate-950/85 px-2.5 py-1 text-[11px] text-slate-200">
        {MODE_HINT[mode]}
      </div>
      <div className="pointer-events-none absolute bottom-3 right-3 z-[400] rounded-md border border-slate-700/80 bg-slate-950/85 px-2.5 py-1 font-mono text-[11px] text-slate-200">
        {cursor ? `Lat ${cursor[0].toFixed(5)}, Lon ${cursor[1].toFixed(5)} (EPSG:4326)` : "Hover map for coordinates (EPSG:4326)"}
      </div>
    </div>
  );
}
