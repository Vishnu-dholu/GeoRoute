import type { Weights } from "../services/routingService";

interface WeightSlidersProps {
  weights: Weights;
  onChange: (w: Weights) => void;
  floodEnabled: boolean;
}

const ROWS: { key: keyof Weights; label: string; hint: string; color: string }[] = [
  { key: "distance", label: "Distance", hint: "road length (m)", color: "accent-blue-500" },
  { key: "time", label: "Travel time", hint: "free-flow time from OSM speeds", color: "accent-emerald-500" },
  { key: "flood", label: "Flood exposure", hint: "susceptibility-weighted metres", color: "accent-red-500" },
];

export default function WeightSliders({ weights, onChange, floodEnabled }: WeightSlidersProps) {
  const total = weights.distance + weights.time + weights.flood || 1;
  return (
    <div className="space-y-3">
      {ROWS.map((r) => {
        const disabled = r.key === "flood" && !floodEnabled;
        return (
          <label key={r.key} className={`block text-xs ${disabled ? "opacity-40" : ""}`}>
            <div className="flex items-baseline justify-between">
              <span className="font-semibold text-slate-200">{r.label}</span>
              <span className="font-mono text-slate-400">
                {Math.round((weights[r.key] / total) * 100)}%
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={100}
              step={5}
              disabled={disabled}
              value={weights[r.key]}
              onChange={(e) => onChange({ ...weights, [r.key]: Number(e.target.value) })}
              className={`mt-1 w-full ${r.color}`}
            />
            <span className="text-[10px] text-slate-500">{r.hint}</span>
          </label>
        );
      })}
      <p className="text-[10px] leading-4 text-slate-500">
        Edge cost = Σ wᵢ · criterionᵢ / network mean. Weights are normalised to 100%.
      </p>
    </div>
  );
}
