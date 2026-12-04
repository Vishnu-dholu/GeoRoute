import type { CompareResponse, ProfileName, RouteResponse } from "../services/routingService";
import { PROFILE_META } from "../mapStyles";

const km = (m: number) => (m / 1000).toFixed(2);
const mins = (s: number) => (s / 60).toFixed(1);
const pct = (v: number | undefined) => (v === undefined ? "" : `${v > 0 ? "+" : ""}${v}%`);

interface Props {
  data: CompareResponse;
  selected: ProfileName;
  onSelect: (p: ProfileName) => void;
}

export default function RouteComparison({ data, selected, onSelect }: Props) {
  const entries = (Object.keys(PROFILE_META) as ProfileName[])
    .filter((p) => data.routes[p])
    .map((p) => [p, data.routes[p]!] as const);

  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-left text-xs">
        <thead className="text-[10px] uppercase tracking-wider text-slate-500">
          <tr>
            <th className="py-2">Profile</th>
            <th>Distance</th>
            <th>Time</th>
            <th>High-risk road</th>
            <th>Mean suscept.</th>
            <th>Detour index</th>
            <th>vs shortest</th>
          </tr>
        </thead>
        <tbody>
          {entries.map(([p, r]) => {
            if ("error" in r) {
              return (
                <tr key={p} className="border-t border-slate-800">
                  <td className="py-2 font-semibold">{PROFILE_META[p].label}</td>
                  <td colSpan={6} className="text-red-400">{r.error}</td>
                </tr>
              );
            }
            const route = r as RouteResponse;
            const active = p === selected;
            return (
              <tr
                key={p}
                onClick={() => onSelect(p)}
                className={`cursor-pointer border-t border-slate-800 transition hover:bg-slate-800/60 ${active ? "bg-slate-800" : ""}`}
              >
                <td className="py-2">
                  <span className="mr-2 inline-block h-2.5 w-2.5 rounded-full" style={{ background: PROFILE_META[p].color }} />
                  <span className="font-semibold">{PROFILE_META[p].label}</span>
                </td>
                <td>{km(route.distance_m)} km</td>
                <td>{mins(route.travel_time_s)} min</td>
                <td className={route.flood.high_risk_m > 0 ? "text-orange-300" : "text-green-400"}>
                  {Math.round(route.flood.high_risk_m)} m ({route.flood.high_risk_pct}%)
                </td>
                <td>{route.flood.mean_exposure.toFixed(2)}</td>
                <td>{route.metadata.detour_index ?? "–"}</td>
                <td className="text-[11px] text-slate-400">
                  {route.vs_shortest && p !== "shortest"
                    ? `${pct(route.vs_shortest.distance_pct)} dist · ${pct(route.vs_shortest.time_pct)} time · ${pct(route.vs_shortest.exposure_pct)} exposure`
                    : "baseline"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-2 text-[10px] text-slate-500">
        High-risk road = metres inside High/Very High flood-susceptibility cells. Detour index = route length ÷ straight-line
        distance (EPSG:32643). Click a row to highlight it; enable "colour by exposure" to see where the risk is.
      </p>
    </div>
  );
}
