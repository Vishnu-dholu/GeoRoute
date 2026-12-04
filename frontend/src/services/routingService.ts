export const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export type Coordinate = [number, number]; // [lat, lon]
export type Criteria = "distance" | "time";
export type Algorithm = "dijkstra" | "astar";
export type FloodScenario = "none" | "moderate" | "severe";
export type ProfileName = "shortest" | "fastest" | "flood_safe" | "custom";

export interface Weights {
  distance: number;
  time: number;
  flood: number;
}

export interface Closures {
  points: Coordinate[];
  polygons: Coordinate[][];
  edges?: [number, number][];
}

export interface ScenarioParams {
  closures: Closures;
  flood_scenario: FloodScenario;
}

export interface RouteRequest extends Partial<ScenarioParams> {
  start: Coordinate;
  end: Coordinate;
  weights?: Weights;
  criteria?: Criteria;
  algorithm: Algorithm;
}

export interface RouteSegment {
  coordinates: Coordinate[];
  exposure: number;
  flood_class: number;
}

export interface FloodMetrics {
  exposure_weighted_m: number;
  mean_exposure: number;
  high_risk_m: number;
  high_risk_pct: number;
  max_class: number;
}

export interface RouteResponse {
  coordinates: Coordinate[];
  distance_m: number;
  travel_time_s: number;
  flood: FloodMetrics;
  segments: RouteSegment[];
  vs_shortest?: {
    distance_pct: number;
    time_pct: number;
    high_risk_m_change: number;
    exposure_pct: number;
  };
  metadata: {
    algorithm: Algorithm;
    weights: Weights;
    start_node: number;
    end_node: number;
    nodes_in_route: number;
    straight_line_m: number;
    detour_index: number | null;
    objective_cost: number;
    start_snap: { lat: number; lon: number; distance_m: number };
    end_snap: { lat: number; lon: number; distance_m: number };
    closed_road_segments?: number;
    flood_scenario?: FloodScenario;
    metric_crs?: string;
  };
}

export interface ScenarioMeta {
  closed_road_segments: number;
  closed_by_click: number;
  closed_by_polygon: number;
  closed_by_node_pair: number;
  flood_scenario: FloodScenario;
  flood_threshold: number | null;
}

export interface CompareResponse {
  routes: Partial<Record<ProfileName, RouteResponse | { error: string }>>;
  scenario: ScenarioMeta;
}

export interface NearestNodeResult {
  node_id: number;
  lat: number;
  lon: number;
  snap_distance_m?: number;
  utm_easting?: number;
  utm_northing?: number;
  metric_crs?: string;
  road_name?: string | null;
}

// Minimal GeoJSON typing (avoids depending on @types/geojson directly)
export interface Feature<P = Record<string, unknown>> {
  type: "Feature";
  geometry: { type: string; coordinates: unknown };
  properties: P;
}
export interface FeatureCollection<P = Record<string, unknown>> {
  type: "FeatureCollection";
  features: Feature<P>[];
}

export interface FloodOverlay {
  bounds: [Coordinate, Coordinate];
  classes: Record<string, string>;
  colors: Record<string, string>;
  image_url: string;
}

export interface FloodModelReport {
  ahp: {
    factors: string[];
    weights: Record<string, number>;
    lambda_max: number;
    consistency_index: number;
    consistency_ratio: number;
  };
  class_area_percent: Record<string, number>;
  road_exposure: {
    edges: number;
    edges_touching_high_or_very_high: number;
    edges_touching_high_pct: number;
    road_km_physical: number;
    high_risk_road_km_physical: number;
  };
  validation: {
    reference_points: number;
    radius_m: number;
    hit_rate_high_or_very_high: number;
    random_baseline_rate: number;
    auc: number;
    note: string;
  };
  data_sources: Record<string, string>;
}

export interface GraphStats {
  nodes: number;
  edges: number;
  crs: string;
  metric_crs: string;
  road_length_km: number;
  directed_edge_length_km: number;
  flood_model_loaded: boolean;
  flood_edges_matched: number;
  facilities: number;
  flood_scenarios: Record<FloodScenario, number | null>;
  bounds: { north: number; south: number; east: number; west: number };
}

export interface IsochroneResponse {
  scenario: FeatureCollection<{ minutes: number; area_km2: number; nodes_reached: number }>;
  normal?: FeatureCollection<{ minutes: number; area_km2: number; nodes_reached: number }>;
  meta: ScenarioMeta;
}

export interface AccessibilityResponse {
  facility_type: string;
  facilities: number;
  minutes: number;
  normal_coverage_pct: number;
  scenario_coverage_pct: number;
  coverage_loss_pct_points: number;
  nodes_losing_coverage: number;
  lost_points: Coordinate[];
  meta: ScenarioMeta;
}

export interface CriticalSegment {
  coordinates: Coordinate[];
  u: number;
  v: number;
  disconnects: boolean;
  extra_cost_pct: number | null;
  extra_distance_m: number | null;
  extra_time_s: number | null;
}

export interface ClosurePreview {
  closed: FeatureCollection<{ u: number; v: number; name: string }>;
  closed_road_segments: number;
  flooded_edges: number;
  flooded_edges_pct: number;
}

async function request<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => null);
    const detail = error?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg).join("; ")
          : `Request to ${path} failed: ${response.status}`
    );
  }
  return response.json() as Promise<T>;
}

export const calculateRoute = (req: RouteRequest) => request<RouteResponse>("/api/route", req);
export const compareRoutes = (req: RouteRequest) => request<CompareResponse>("/api/routes/compare", req);
export const getNearestNode = (coordinates: Coordinate) =>
  request<NearestNodeResult>("/api/nearest_node", { coordinates });
export const previewClosures = (params: ScenarioParams) => request<ClosurePreview>("/api/closures/preview", params);
export const getIsochrones = (origin: Coordinate, minutes: number[], params: ScenarioParams) =>
  request<IsochroneResponse>("/api/isochrones", { origin, minutes, compare_normal: true, ...params });
export const getAccessibility = (facility_type: string, minutes: number, params: ScenarioParams) =>
  request<AccessibilityResponse>("/api/accessibility", { facility_type, minutes, ...params });
export const getCriticality = (req: RouteRequest, samples = 10) =>
  request<{ segments: CriticalSegment[] }>("/api/criticality", { ...req, samples });
export const getGraphStats = () => request<GraphStats>("/api/graph_stats");
export const getFloodModel = () => request<FloodModelReport>("/api/flood_model");
export const getFloodOverlay = () => request<FloodOverlay>("/api/layers/flood_overlay");
export const getLayer = <P = Record<string, unknown>>(name: "flood_grid" | "hotspots" | "facilities") =>
  request<FeatureCollection<P>>(`/api/layers/${name}`);
