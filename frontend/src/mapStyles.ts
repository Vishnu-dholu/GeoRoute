import type { CriticalSegment, ProfileName } from "./services/routingService";

/** Shared map colours (kept out of component files for React fast refresh). */
export const EXPOSURE_COLORS: Record<number, string> = {
  0: "#22c55e",
  1: "#22c55e",
  2: "#a3e635",
  3: "#facc15",
  4: "#f97316",
  5: "#dc2626",
};

export const GRID_BREAKS: [number, string][] = [
  [50, "#7f1d1d"],
  [30, "#b91c1c"],
  [15, "#ea580c"],
  [5, "#fbbf24"],
  [0.01, "#fef08a"],
  [0, "#1e293b"],
];

export function gridColor(pct: number) {
  for (const [limit, color] of GRID_BREAKS) if (pct >= limit) return color;
  return "#1e293b";
}

export function criticalColor(s: CriticalSegment) {
  if (s.disconnects) return "#e11d48";
  const v = s.extra_cost_pct ?? 0;
  if (v >= 50) return "#dc2626";
  if (v >= 20) return "#f97316";
  if (v >= 5) return "#facc15";
  return "#22c55e";
}


export const PROFILE_META: Record<ProfileName, { label: string; color: string }> = {
  shortest: { label: "Shortest", color: "#2563eb" },
  fastest: { label: "Fastest", color: "#10b981" },
  flood_safe: { label: "Flood-safe", color: "#9333ea" },
  custom: { label: "Custom weights", color: "#f59e0b" },
};
