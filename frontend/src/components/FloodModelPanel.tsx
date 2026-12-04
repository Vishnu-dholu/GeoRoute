import type { FloodModelReport } from "../services/routingService";

const FACTOR_LABELS: Record<string, string> = {
  distance_water: "Distance to lakes / drains",
  relative_elevation: "Relative elevation (TPI, 1.5 km)",
  elevation: "Absolute elevation",
  slope: "Slope",
  impervious: "Impervious (built-up) fraction",
};

const CLASS_COLORS: Record<string, string> = {
  "Very Low": "#334155",
  Low: "#fef08a",
  Moderate: "#fbbf24",
  High: "#ea580c",
  "Very High": "#b91c1c",
};

export default function FloodModelPanel({ report }: { report: FloodModelReport }) {
  const v = report.validation;
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div>
        <h4 className="text-sm font-semibold">AHP factor weights</h4>
        <ul className="mt-3 space-y-2 text-xs">
          {Object.entries(report.ahp.weights).map(([k, w]) => (
            <li key={k}>
              <div className="flex justify-between">
                <span>{FACTOR_LABELS[k] ?? k}</span>
                <span className="font-mono">{(w * 100).toFixed(1)}%</span>
              </div>
              <div className="mt-1 h-1.5 rounded bg-slate-800">
                <div className="h-1.5 rounded bg-red-500" style={{ width: `${w * 100}%` }} />
              </div>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-slate-400">
          λmax {report.ahp.lambda_max.toFixed(3)} · CI {report.ahp.consistency_index.toFixed(3)} · CR{" "}
          <span className={report.ahp.consistency_ratio < 0.1 ? "text-green-400" : "text-red-400"}>
            {report.ahp.consistency_ratio.toFixed(3)}
          </span>{" "}
          (consistent if &lt; 0.10)
        </p>
      </div>

      <div>
        <h4 className="text-sm font-semibold">Susceptibility classes (share of study area)</h4>
        <ul className="mt-3 space-y-2 text-xs">
          {Object.entries(report.class_area_percent).map(([name, p]) => (
            <li key={name} className="flex items-center gap-2">
              <span className="h-3 w-3 rounded-sm" style={{ background: CLASS_COLORS[name] }} />
              <span className="flex-1">{name}</span>
              <span className="font-mono">{p.toFixed(1)}%</span>
            </li>
          ))}
        </ul>
        <p className="mt-3 text-[11px] text-slate-400">
          {report.road_exposure.high_risk_road_km_physical.toLocaleString()} of{" "}
          {report.road_exposure.road_km_physical.toLocaleString()} road-km lie in High/Very High cells.
        </p>
      </div>

      <div>
        <h4 className="text-sm font-semibold">Validation</h4>
        <dl className="mt-3 grid grid-cols-2 gap-y-2 text-xs">
          <dt className="text-slate-400">Reference locations</dt>
          <dd className="font-mono">{v.reference_points}</dd>
          <dt className="text-slate-400">In High/Very High (≤{v.radius_m} m)</dt>
          <dd className="font-mono">{(v.hit_rate_high_or_very_high * 100).toFixed(0)}%</dd>
          <dt className="text-slate-400">Random-location baseline</dt>
          <dd className="font-mono">{(v.random_baseline_rate * 100).toFixed(0)}%</dd>
          <dt className="text-slate-400">AUC (vs random)</dt>
          <dd className="font-mono">{v.auc.toFixed(2)}</dd>
        </dl>
        <p className="mt-3 text-[10px] leading-4 text-slate-500">{v.note}</p>
      </div>
    </div>
  );
}
