import { useEffect, useMemo, useState } from "react";

import RouteMap, { type MapMode, type MapRoute } from "./components/Map/RouteMap";
import { EXPOSURE_COLORS, GRID_BREAKS, PROFILE_META } from "./mapStyles";
import CoordinateInput from "./components/CoordinateInput";
import WeightSliders from "./components/WeightSliders";
import RouteComparison from "./components/RouteComparison";
import FloodModelPanel from "./components/FloodModelPanel";
import BenchmarkPanel from "./components/BenchmarkPanel";
import { useRouteComparison } from "./hooks/useRoute";
import {
  getAccessibility,
  getCriticality,
  getFloodModel,
  getFloodOverlay,
  getGraphStats,
  getIsochrones,
  getLayer,
  getNearestNode,
  previewClosures,
  type AccessibilityResponse,
  type Algorithm,
  type ClosurePreview,
  type Coordinate,
  type CriticalSegment,
  type FeatureCollection,
  type FloodModelReport,
  type FloodOverlay,
  type FloodScenario,
  type GraphStats,
  type IsochroneResponse,
  type NearestNodeResult,
  type ProfileName,
  type RouteResponse,
  type ScenarioParams,
  type Weights,
} from "./services/routingService";

const cardClass = "rounded-xl border border-slate-800 bg-slate-900 p-5 sm:p-6";
const selectClass =
  "mt-2 w-full rounded-lg border border-slate-700 bg-slate-800 px-3 py-2.5 text-sm text-white outline-none focus:border-blue-500";
const primaryBtn =
  "flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-5 text-sm font-semibold text-white transition hover:bg-blue-500 disabled:cursor-wait disabled:opacity-60";
const secondaryBtn =
  "rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-700 disabled:opacity-50";

const SCENARIO_LABELS: Record<FloodScenario, string> = {
  none: "Normal conditions",
  moderate: "Moderate waterlogging (top 5% roads)",
  severe: "Severe waterlogging (top 10% roads)",
};

function parseCoord(lat: string, lon: string): Coordinate | null {
  const a = Number(lat);
  const b = Number(lon);
  if (!Number.isFinite(a) || !Number.isFinite(b) || Math.abs(a) > 90 || Math.abs(b) > 180) return null;
  return [a, b];
}

function downloadGeoJSON(route: RouteResponse, name: string) {
  const geojson = {
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        geometry: { type: "LineString", coordinates: route.coordinates.map(([lat, lon]) => [lon, lat]) },
        properties: {
          profile: name,
          distance_m: route.distance_m,
          travel_time_s: route.travel_time_s,
          ...Object.fromEntries(Object.entries(route.flood).map(([k, v]) => [`flood_${k}`, v])),
          ...Object.fromEntries(Object.entries(route.metadata.weights).map(([k, v]) => [`weight_${k}`, v])),
        },
      },
      ...route.segments.map((s) => ({
        type: "Feature",
        geometry: { type: "LineString", coordinates: s.coordinates.map(([lat, lon]) => [lon, lat]) },
        properties: { segment: true, susceptibility: s.exposure, flood_class: s.flood_class },
      })),
    ],
  };
  const blob = new Blob([JSON.stringify(geojson, null, 2)], { type: "application/geo+json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `georoute_${name}.geojson`;
  a.click();
  URL.revokeObjectURL(url);
}

export default function App() {
  // Default OD pair: Jayanagar -> Indiranagar
  const [startLat, setStartLat] = useState("12.9250");
  const [startLon, setStartLon] = useState("77.5938");
  const [endLat, setEndLat] = useState("12.9784");
  const [endLon, setEndLon] = useState("77.6408");
  const start = parseCoord(startLat, startLon);
  const end = parseCoord(endLat, endLon);

  const [mode, setMode] = useState<MapMode>("points");
  const [nextPoint, setNextPoint] = useState<"start" | "end">("start");
  const [weights, setWeights] = useState<Weights>({ distance: 40, time: 30, flood: 30 });
  const [algorithm, setAlgorithm] = useState<Algorithm>("astar");
  const [scenario, setScenario] = useState<FloodScenario>("none");

  const [closurePoints, setClosurePoints] = useState<Coordinate[]>([]);
  const [closurePolygons, setClosurePolygons] = useState<Coordinate[][]>([]);
  const [draftPolygon, setDraftPolygon] = useState<Coordinate[]>([]);
  const [closurePreview, setClosurePreview] = useState<ClosurePreview | null>(null);

  const [startSnap, setStartSnap] = useState<NearestNodeResult | null>(null);
  const [endSnap, setEndSnap] = useState<NearestNodeResult | null>(null);

  // Layers
  const [graphStats, setGraphStats] = useState<GraphStats | null>(null);
  const [floodModel, setFloodModel] = useState<FloodModelReport | null>(null);
  const [floodOverlay, setFloodOverlay] = useState<FloodOverlay | null>(null);
  const [floodGrid, setFloodGrid] = useState<FeatureCollection | null>(null);
  const [hotspots, setHotspots] = useState<FeatureCollection | null>(null);
  const [facilities, setFacilities] = useState<FeatureCollection | null>(null);
  const [showFlood, setShowFlood] = useState(true);
  const [floodOpacity, setFloodOpacity] = useState(0.45);
  const [showGrid, setShowGrid] = useState(false);
  const [showHotspots, setShowHotspots] = useState(true);
  const [showFacilities, setShowFacilities] = useState(false);

  // Results
  const compare = useRouteComparison();
  const [selected, setSelected] = useState<ProfileName>("custom");
  const [colorByExposure, setColorByExposure] = useState(true);
  const [critical, setCritical] = useState<CriticalSegment[]>([]);
  const [criticalLoading, setCriticalLoading] = useState(false);
  const [isoMinutes, setIsoMinutes] = useState("5,10,15");
  const [isochrones, setIsochrones] = useState<IsochroneResponse | null>(null);
  const [facilityType, setFacilityType] = useState<"hospital" | "fire_station">("hospital");
  const [accessMinutes, setAccessMinutes] = useState(10);
  const [access, setAccess] = useState<AccessibilityResponse | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState<"" | "iso" | "access">("");
  const [analysisError, setAnalysisError] = useState("");

  const scenarioActive = scenario !== "none" || closurePoints.length > 0 || closurePolygons.length > 0;
  const scenarioParams: ScenarioParams = useMemo(
    () => ({ closures: { points: closurePoints, polygons: closurePolygons }, flood_scenario: scenario }),
    [closurePoints, closurePolygons, scenario]
  );

  useEffect(() => {
    const ignore = () => undefined;
    getGraphStats().then(setGraphStats).catch(ignore);
    getFloodModel().then(setFloodModel).catch(ignore);
    getFloodOverlay().then(setFloodOverlay).catch(ignore);
    getLayer("flood_grid").then(setFloodGrid).catch(ignore);
    getLayer("hotspots").then(setHotspots).catch(ignore);
    getLayer("facilities").then(setFacilities).catch(ignore);
  }, []);

  // Snap start/end to the nearest road (linear referencing on the backend)
  useEffect(() => {
    if (!start) return;
    let live = true;
    getNearestNode(start).then((s) => live && setStartSnap(s)).catch(() => live && setStartSnap(null));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [startLat, startLon]);
  useEffect(() => {
    if (!end) return;
    let live = true;
    getNearestNode(end).then((s) => live && setEndSnap(s)).catch(() => live && setEndSnap(null));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [endLat, endLon]);

  // Preview which roads the current closures / scenario remove
  useEffect(() => {
    if (!closurePoints.length && !closurePolygons.length && scenario === "none") return;
    let live = true;
    previewClosures(scenarioParams).then((p) => live && setClosurePreview(p)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, [scenarioParams, closurePoints.length, closurePolygons.length, scenario]);

  const handleMapClick = (c: Coordinate) => {
    const [lat, lon] = c;
    if (mode === "close-road") {
      setClosurePoints((p) => [...p, c]);
      return;
    }
    if (mode === "draw-area") {
      setDraftPolygon((p) => [...p, c]);
      return;
    }
    if (nextPoint === "start") {
      setStartLat(lat.toFixed(6));
      setStartLon(lon.toFixed(6));
      setNextPoint("end");
    } else {
      setEndLat(lat.toFixed(6));
      setEndLon(lon.toFixed(6));
      setNextPoint("start");
    }
    compare.clear();
    setCritical([]);
  };

  const finishArea = () => {
    if (draftPolygon.length >= 3) setClosurePolygons((p) => [...p, draftPolygon]);
    setDraftPolygon([]);
    setMode("points");
  };

  const clearClosures = () => {
    setClosurePoints([]);
    setClosurePolygons([]);
    setDraftPolygon([]);
  };

  const runCompare = () => {
    if (!start || !end) return;
    setCritical([]);
    compare.run({ start, end, weights, algorithm, ...scenarioParams });
  };

  const selectedRoute = compare.result?.routes[selected];
  const selectedOk = selectedRoute && !("error" in selectedRoute) ? (selectedRoute as RouteResponse) : null;

  const runCriticality = async () => {
    if (!start || !end || !selectedOk) return;
    setCriticalLoading(true);
    try {
      const res = await getCriticality({ start, end, weights: selectedOk.metadata.weights, algorithm, ...scenarioParams }, 10);
      setCritical(res.segments);
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Criticality failed");
    } finally {
      setCriticalLoading(false);
    }
  };

  const runIsochrones = async () => {
    if (!start) return;
    const minutes = isoMinutes
      .split(",")
      .map((m) => Number(m.trim()))
      .filter((m) => m > 0 && m <= 45);
    setAnalysisError("");
    setAnalysisLoading("iso");
    try {
      setIsochrones(await getIsochrones(start, minutes, scenarioParams));
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Isochrones failed");
    } finally {
      setAnalysisLoading("");
    }
  };

  const runAccessibility = async () => {
    setAnalysisError("");
    setAnalysisLoading("access");
    try {
      setAccess(await getAccessibility(facilityType, accessMinutes, scenarioParams));
    } catch (e) {
      setAnalysisError(e instanceof Error ? e.message : "Accessibility failed");
    } finally {
      setAnalysisLoading("");
    }
  };

  const mapRoutes: MapRoute[] = compare.result
    ? (Object.keys(PROFILE_META) as ProfileName[]).flatMap((p) => {
        const r = compare.result!.routes[p];
        if (!r || "error" in r) return [];
        return [{ id: p, label: PROFILE_META[p].label, color: PROFILE_META[p].color, coordinates: r.coordinates, segments: r.segments }];
      })
    : [];

  const floodEnabled = graphStats?.flood_model_loaded ?? false;

  return (
    <div className="min-h-screen bg-[#090e19] text-slate-200">
      <header className="sticky top-0 z-[1000] border-b border-slate-800 bg-slate-950/95 backdrop-blur">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-5 sm:px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-600 text-lg font-bold">G</div>
            <div>
              <h1 className="text-lg font-bold tracking-tight">GeoRoute</h1>
              <p className="text-[9px] tracking-[2px] text-slate-500">FLOOD-AWARE MULTI-CRITERIA ROUTING · BENGALURU</p>
            </div>
          </div>
          {graphStats && (
            <div className="hidden text-right text-[11px] text-slate-400 md:block">
              {graphStats.nodes.toLocaleString()} nodes · {graphStats.road_length_km.toLocaleString()} road-km ·{" "}
              <span className="text-blue-400">{graphStats.metric_crs}</span>
              <br />
              {floodEnabled ? (
                <span className="text-green-400">Flood model joined to {graphStats.flood_edges_matched.toLocaleString()} edges</span>
              ) : (
                <span className="text-amber-400">Flood model not loaded</span>
              )}
            </div>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-7 px-5 py-8 sm:px-8">
        <section>
          <p className="mb-2 text-[10px] font-bold tracking-[2px] text-blue-400">ROUTE PLANNING UNDER FLOOD RISK</p>
          <h2 className="text-3xl font-bold tracking-tight">Which road should you take when it rains?</h2>
          <p className="mt-2 max-w-3xl text-sm text-slate-400">
            Routes are optimised on the OpenStreetMap road network using a weighted combination of distance, travel time and
            exposure to a raster flood-susceptibility model (DEM, drainage, land cover, AHP weights). Close roads or whole areas and
            compare how routes and access to hospitals change.
          </p>
        </section>

        <div className="grid gap-6 lg:grid-cols-[340px_1fr]">
          {/* Controls */}
          <aside className="space-y-5">
            <div className={cardClass}>
              <h3 className="text-sm font-semibold">1 · Trip</h3>
              <div className="mt-4 space-y-3">
                <CoordinateInput title="Start" color="bg-blue-400" latitude={startLat} longitude={startLon} setLatitude={setStartLat} setLongitude={setStartLon} />
                <CoordinateInput title="Destination" color="bg-purple-400" latitude={endLat} longitude={endLon} setLatitude={setEndLat} setLongitude={setEndLon} />
              </div>
              {(startSnap || endSnap) && (
                <p className="mt-3 text-[11px] text-slate-500">
                  Snapped to road: start {startSnap?.snap_distance_m?.toFixed(0)} m{startSnap?.road_name ? ` (${startSnap.road_name})` : ""}, destination{" "}
                  {endSnap?.snap_distance_m?.toFixed(0)} m{endSnap?.road_name ? ` (${endSnap.road_name})` : ""}
                </p>
              )}
            </div>

            <div className={cardClass}>
              <h3 className="text-sm font-semibold">2 · Criteria weights (custom route)</h3>
              <div className="mt-4">
                <WeightSliders weights={weights} onChange={setWeights} floodEnabled={floodEnabled} />
              </div>
              <label className="mt-4 block text-xs text-slate-400">
                Search algorithm
                <select value={algorithm} onChange={(e) => setAlgorithm(e.target.value as Algorithm)} className={selectClass}>
                  <option value="astar">A* (admissible multi-criteria heuristic)</option>
                  <option value="dijkstra">Dijkstra</option>
                </select>
              </label>
            </div>

            <div className={cardClass}>
              <h3 className="text-sm font-semibold">3 · Scenario & closures</h3>
              <label className="mt-4 block text-xs text-slate-400">
                Flood scenario
                <select value={scenario} onChange={(e) => setScenario(e.target.value as FloodScenario)} className={selectClass} disabled={!floodEnabled}>
                  {(Object.keys(SCENARIO_LABELS) as FloodScenario[]).map((s) => (
                    <option key={s} value={s}>
                      {SCENARIO_LABELS[s]}
                      {graphStats?.flood_scenarios?.[s] != null ? ` · index ≥ ${graphStats.flood_scenarios[s]}` : ""}
                    </option>
                  ))}
                </select>
              </label>

              <p className="mt-4 text-xs text-slate-400">Map click mode</p>
              <div className="mt-2 grid grid-cols-3 gap-2">
                {(
                  [
                    ["points", "Start / end"],
                    ["close-road", "Close road"],
                    ["draw-area", "Draw area"],
                  ] as [MapMode, string][]
                ).map(([m, label]) => (
                  <button
                    key={m}
                    onClick={() => {
                      if (mode === "draw-area" && m !== "draw-area") setDraftPolygon([]);
                      setMode(m);
                    }}
                    className={`rounded-lg px-2 py-2 text-xs font-semibold transition ${mode === m ? "bg-red-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"}`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              {mode === "draw-area" && (
                <button onClick={finishArea} disabled={draftPolygon.length < 3} className={`${secondaryBtn} mt-2 w-full`}>
                  Finish area ({draftPolygon.length} vertices)
                </button>
              )}
              <div className="mt-3 text-[11px] text-slate-400">
                {closurePoints.length} clicked roads · {closurePolygons.length} areas
                {scenarioActive && closurePreview && (
                  <>
                    {" "}→ <span className="text-red-400">{closurePreview.closed_road_segments} segments closed</span>
                    {closurePreview.flooded_edges > 0 && (
                      <>
                        , <span className="text-orange-300">{closurePreview.flooded_edges_pct}% of edges flooded</span>
                      </>
                    )}
                  </>
                )}
              </div>
              {(closurePoints.length > 0 || closurePolygons.length > 0) && (
                <button onClick={clearClosures} className={`${secondaryBtn} mt-2`}>
                  Clear closures
                </button>
              )}
            </div>

            <button onClick={runCompare} disabled={compare.loading || !start || !end} className={primaryBtn}>
              {compare.loading ? (
                <>
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" /> Computing routes…
                </>
              ) : (
                "▶ Compare routes"
              )}
            </button>
            {compare.error && <p className="rounded-lg border border-red-900 bg-red-950/50 p-3 text-sm text-red-300">{compare.error}</p>}
          </aside>

          {/* Map + layers */}
          <div className="space-y-3">
            <RouteMap
              mode={mode}
              start={start}
              end={end}
              startSnap={start ? startSnap : null}
              endSnap={end ? endSnap : null}
              routes={mapRoutes}
              selectedRouteId={selectedOk ? selected : null}
              colorByExposure={colorByExposure}
              onMapClick={handleMapClick}
              floodOverlay={floodOverlay}
              showFlood={showFlood}
              floodOpacity={floodOpacity}
              floodGrid={floodGrid}
              showGrid={showGrid}
              hotspots={hotspots}
              showHotspots={showHotspots}
              facilities={facilities}
              showFacilities={showFacilities}
              closurePoints={closurePoints}
              closurePolygons={closurePolygons}
              draftPolygon={draftPolygon}
              closurePreview={scenarioActive ? closurePreview : null}
              isochrones={isochrones}
              lostPoints={access?.lost_points ?? []}
              criticalSegments={critical}
            />
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-xl border border-slate-800 bg-slate-900 px-4 py-3 text-xs">
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={showFlood} onChange={(e) => setShowFlood(e.target.checked)} disabled={!floodOverlay} />
                Flood susceptibility (raster)
              </label>
              <input type="range" min={0.1} max={1} step={0.05} value={floodOpacity} onChange={(e) => setFloodOpacity(Number(e.target.value))} className="w-20" title="Opacity" />
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={showGrid} onChange={(e) => setShowGrid(e.target.checked)} disabled={!floodGrid?.features.length} />
                Exposed roads per km² (choropleth)
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={showHotspots} onChange={(e) => setShowHotspots(e.target.checked)} />
                Reference waterlogging sites
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={showFacilities} onChange={(e) => setShowFacilities(e.target.checked)} disabled={!facilities?.features.length} />
                Hospitals / fire stations
              </label>
            </div>
            <div className="flex flex-wrap gap-x-6 gap-y-2 px-1 text-[11px] text-slate-400">
              <span className="flex items-center gap-1.5">
                Susceptibility:
                {floodOverlay &&
                  Object.entries(floodOverlay.classes).map(([k, name]) => (
                    <span key={k} className="flex items-center gap-1">
                      <span className="h-2.5 w-2.5 rounded-sm" style={{ background: k === "1" ? "transparent" : floodOverlay.colors[k], border: "1px solid #475569" }} />
                      {name}
                    </span>
                  ))}
              </span>
              {showGrid && (
                <span className="flex items-center gap-1.5">
                  High-risk road share:
                  {GRID_BREAKS.slice(0, 5)
                    .reverse()
                    .map(([lim, c]) => (
                      <span key={lim} className="flex items-center gap-1">
                        <span className="h-2.5 w-2.5 rounded-sm" style={{ background: c }} />≥{lim}%
                      </span>
                    ))}
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Route comparison */}
        {compare.result && (
          <section className={cardClass}>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-[10px] font-bold tracking-widest text-blue-400">MULTI-CRITERIA TRADE-OFF</p>
                <h3 className="mt-1 text-xl font-bold">Route comparison</h3>
                <p className="mt-1 text-xs text-slate-500">
                  {SCENARIO_LABELS[compare.result.scenario.flood_scenario]} · {compare.result.scenario.closed_road_segments} closed segments
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <label className="flex items-center gap-2 text-xs">
                  <input type="checkbox" checked={colorByExposure} onChange={(e) => setColorByExposure(e.target.checked)} />
                  Colour selected route by exposure
                </label>
                <button className={secondaryBtn} disabled={!selectedOk || criticalLoading} onClick={runCriticality}>
                  {criticalLoading ? "Testing segments…" : "Find critical segments"}
                </button>
                <button className={secondaryBtn} disabled={!selectedOk} onClick={() => selectedOk && downloadGeoJSON(selectedOk, selected)}>
                  ⬇ GeoJSON
                </button>
              </div>
            </div>
            <RouteComparison data={compare.result} selected={selected} onSelect={setSelected} />
            {colorByExposure && (
              <div className="mt-3 flex flex-wrap gap-3 text-[11px] text-slate-400">
                Segment susceptibility class:
                {[1, 2, 3, 4, 5].map((c) => (
                  <span key={c} className="flex items-center gap-1">
                    <span className="h-2 w-4 rounded" style={{ background: EXPOSURE_COLORS[c] }} />
                    {["Very low", "Low", "Moderate", "High", "Very high"][c - 1]}
                  </span>
                ))}
              </div>
            )}
            {critical.length > 0 && (
              <p className="mt-3 text-[11px] text-slate-400">
                Critical segments (thick lines): closing each sampled segment and re-routing. Red ≥ 50% extra cost, orange ≥ 20%,
                yellow ≥ 5%, green &lt; 5%; magenta = trip disconnected. Most critical:{" "}
                {(() => {
                  const worst = [...critical].sort((a, b) => (b.extra_cost_pct ?? 1e9) - (a.extra_cost_pct ?? 1e9))[0];
                  return worst.disconnects ? "a segment whose closure disconnects the trip" : `+${worst.extra_cost_pct}% cost (+${worst.extra_distance_m} m)`;
                })()}
              </p>
            )}
          </section>
        )}

        {/* Network analysis */}
        <section className={cardClass}>
          <p className="text-[10px] font-bold tracking-widest text-emerald-400">NETWORK ANALYSIS</p>
          <h3 className="mt-1 text-xl font-bold">Accessibility under the current scenario</h3>
          <p className="mt-1 text-xs text-slate-500">
            Uses the scenario and closures from step 3. Travel times are free-flow estimates from OSM speed limits / road class.
          </p>
          <div className="mt-5 grid gap-6 md:grid-cols-2">
            <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-4">
              <h4 className="text-sm font-semibold">Isochrones from the start point</h4>
              <label className="mt-3 block text-xs text-slate-400">
                Minutes (comma-separated)
                <input value={isoMinutes} onChange={(e) => setIsoMinutes(e.target.value)} className={selectClass} />
              </label>
              <button className={`${secondaryBtn} mt-3`} disabled={!start || analysisLoading !== ""} onClick={runIsochrones}>
                {analysisLoading === "iso" ? "Computing…" : "Compute service areas"}
              </button>
              {isochrones && (
                <table className="mt-3 w-full text-xs">
                  <thead className="text-[10px] uppercase text-slate-500">
                    <tr>
                      <th className="text-left">Minutes</th>
                      <th className="text-left">Area (scenario)</th>
                      {isochrones.normal && <th className="text-left">Area (normal)</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {isochrones.scenario.features.map((f) => {
                      const n = isochrones.normal?.features.find((x) => x.properties.minutes === f.properties.minutes);
                      return (
                        <tr key={f.properties.minutes}>
                          <td>{f.properties.minutes}</td>
                          <td>{f.properties.area_km2} km²</td>
                          {isochrones.normal && <td>{n ? `${n.properties.area_km2} km²` : "–"}</td>}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}
              {isochrones?.normal && <p className="mt-2 text-[10px] text-slate-500">Dashed outlines show normal conditions.</p>}
              {isochrones && (
                <button className="mt-2 text-[11px] text-slate-400 underline" onClick={() => setIsochrones(null)}>
                  Clear isochrones
                </button>
              )}
            </div>

            <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-4">
              <h4 className="text-sm font-semibold">Emergency facility coverage</h4>
              <div className="mt-3 grid grid-cols-2 gap-3">
                <label className="text-xs text-slate-400">
                  Facility
                  <select value={facilityType} onChange={(e) => setFacilityType(e.target.value as "hospital" | "fire_station")} className={selectClass}>
                    <option value="hospital">Hospitals</option>
                    <option value="fire_station">Fire stations</option>
                  </select>
                </label>
                <label className="text-xs text-slate-400">
                  Within (minutes)
                  <select value={accessMinutes} onChange={(e) => setAccessMinutes(Number(e.target.value))} className={selectClass}>
                    {[5, 10, 15, 20].map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <button className={`${secondaryBtn} mt-3`} disabled={analysisLoading !== ""} onClick={runAccessibility}>
                {analysisLoading === "access" ? "Computing (multi-source Dijkstra)…" : "Compute coverage"}
              </button>
              {!scenarioActive && <p className="mt-2 text-[10px] text-slate-500">Tip: pick a flood scenario or add closures to see coverage loss.</p>}
              {access && (
                <dl className="mt-3 grid grid-cols-2 gap-y-1.5 text-xs">
                  <dt className="text-slate-400">Facilities</dt>
                  <dd>{access.facilities}</dd>
                  <dt className="text-slate-400">Network covered (normal)</dt>
                  <dd>{access.normal_coverage_pct}%</dd>
                  <dt className="text-slate-400">Network covered (scenario)</dt>
                  <dd>{access.scenario_coverage_pct}%</dd>
                  <dt className="text-slate-400">Coverage lost</dt>
                  <dd className={access.coverage_loss_pct_points > 0 ? "text-red-400" : ""}>
                    {access.coverage_loss_pct_points} pts ({access.nodes_losing_coverage.toLocaleString()} nodes, red dots)
                  </dd>
                </dl>
              )}
            </div>
          </div>
          {analysisError && <p className="mt-3 text-sm text-red-400">{analysisError}</p>}
        </section>

        {/* Flood model */}
        <section className={cardClass}>
          <p className="text-[10px] font-bold tracking-widest text-red-400">RASTER MULTI-CRITERIA ANALYSIS</p>
          <h3 className="mt-1 text-xl font-bold">Flood susceptibility model</h3>
          <p className="mb-5 mt-1 text-xs text-slate-500">
            Copernicus GLO-30 DEM, ESA WorldCover 2021 and OSM lakes/drains on a 30 m grid in EPSG:32643, reclassified to 1–5 and
            combined with AHP weights. Built by <code>qgis/flood_susceptibility.py</code>.
          </p>
          {floodModel ? (
            <FloodModelPanel report={floodModel} />
          ) : (
            <p className="text-sm text-amber-400">Model report not found — run the flood susceptibility pipeline (see README).</p>
          )}
        </section>

        <BenchmarkPanel start={start} end={end} />

        <footer className="flex flex-col justify-between gap-3 border-t border-slate-800 py-6 text-[10px] text-slate-500 sm:flex-row">
          <span className="font-semibold text-slate-300">GeoRoute</span>
          <span>Data: © OpenStreetMap contributors · Copernicus DEM © DLR/Airbus · ESA WorldCover 2021</span>
        </footer>
      </main>
    </div>
  );
}
