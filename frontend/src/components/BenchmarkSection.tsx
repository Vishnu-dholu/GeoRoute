
import type { BenchmarkResult } from "../types";
import StatCard from "./StatCard";
import ComparisonCard from "./ComparisonCard";

const cardClass = "rounded-xl border border-slate-800 bg-slate-900 p-5 sm:p-6";

interface BenchmarkSectionProps {
  title: string;
  result: BenchmarkResult;
  format: (value: number) => string;
}

export default function BenchmarkSection({
  title,
  result,
  format,
}: BenchmarkSectionProps) {
  const rows: [string, string, string][] = [
    ["Execution Time", `${format(result.dijkstra.execution_time_ms)} ms`, `${format(result.astar.execution_time_ms)} ms`],
    ["Expanded Nodes", format(result.dijkstra.expanded_nodes), format(result.astar.expanded_nodes)],
    ["Settled Nodes", format(result.dijkstra.settled_nodes), format(result.astar.settled_nodes)],
    ["Route Distance", `${format(result.dijkstra.distance_m)} m`, `${format(result.astar.distance_m)} m`],
    ["Travel Time", `${format(result.dijkstra.travel_time_s)} s`, `${format(result.astar.travel_time_s)} s`],
    ["Nodes in Route", format(result.dijkstra.nodes_in_route), format(result.astar.nodes_in_route)],
    ["Objective Cost", format(result.dijkstra.objective_cost), format(result.astar.objective_cost)],
  ];

  return (
    <section className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-[10px] font-bold tracking-widest text-blue-400">
            BENCHMARK RESULTS
          </p>
          <h3 className="mt-1 text-2xl font-bold">{title}</h3>
          <p className="mt-1 text-xs text-slate-500">
            {result.repetitions} repetitions per algorithm
          </p>
        </div>

        <span
          className={`rounded-lg border px-3 py-2 text-xs ${
            result.comparison.optimality_verified
              ? "border-green-900 bg-green-950/50 text-green-400"
              : "border-red-900 bg-red-950/50 text-red-400"
          }`}
        >
          {result.comparison.optimality_verified
            ? "✓ Optimality Verified"
            : "! Optimality Mismatch"}
        </span>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          title="Execution Speedup"
          value={result.comparison.speedup !== null ? `${format(result.comparison.speedup)}×` : "N/A"}
          detail="Dijkstra / A*"
          icon="⚡"
        />
        <StatCard
          title="Execution Improvement"
          value={`${format(result.comparison.execution_time_improvement_percent)}%`}
          detail="Execution time reduction"
          icon="◷"
        />
        <StatCard
          title="Node Reduction"
          value={`${format(result.comparison.expanded_nodes_reduction_percent)}%`}
          detail="Fewer expanded nodes"
          icon="◎"
        />
        <StatCard
          title="Route Distance"
          value={`${format(result.dijkstra.distance_m / 1000)} km`}
          detail="Calculated route distance"
          icon="↗"
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <ComparisonCard
          title="Execution Time"
          subtitle="Median execution time across repetitions"
          unit="MILLISECONDS"
          firstValue={result.dijkstra.execution_time_ms}
          secondValue={result.astar.execution_time_ms}
          format={format}
        />
        <ComparisonCard
          title="Expanded Nodes"
          subtitle="Nodes explored during graph traversal"
          unit="NODES"
          firstValue={result.dijkstra.expanded_nodes}
          secondValue={result.astar.expanded_nodes}
          format={format}
        />
      </div>

      <section className={cardClass}>
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-semibold">Detailed Algorithm Comparison</h3>
            <p className="mt-1 text-xs text-slate-500">
              Dijkstra versus A* performance metrics.
            </p>
          </div>
          <span className="text-[10px] tracking-widest text-slate-500">
            {result.repetitions} REPETITIONS
          </span>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[480px] text-left text-xs">
            <thead className="text-[10px] uppercase tracking-wider text-slate-500">
              <tr className="border-b border-slate-700">
                <th className="px-4 py-4">Metric</th>
                <th className="px-4 py-4">Dijkstra</th>
                <th className="px-4 py-4">A*</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(([label, dijkstra, astar]) => (
                <tr
                  key={label}
                  className="border-b border-slate-800 last:border-0 hover:bg-slate-800/30"
                >
                  <td className="px-4 py-4 text-slate-400">{label}</td>
                  <td className="px-4 py-4 tabular-nums">{dijkstra}</td>
                  <td className="px-4 py-4 font-semibold text-purple-300 tabular-nums">
                    {astar}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </section>
  );
}
