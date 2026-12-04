import { useState } from "react";
import BenchmarkSection from "./BenchmarkSection";
import { useBenchmark } from "../hooks/useBenchmark";
import type { Coordinate } from "../services/routingService";

const format = (value: number) => value.toLocaleString("en-IN", { maximumFractionDigits: 2 });

/**
 * Appendix: Dijkstra vs A* performance on the same OD pair.
 * Kept as supporting evidence for the routing engine, not the project's focus.
 */
export default function BenchmarkPanel({ start, end }: { start: Coordinate | null; end: Coordinate | null }) {
  const [open, setOpen] = useState(false);
  const [repetitions, setRepetitions] = useState(5);
  const { results, loading, error, runBenchmark } = useBenchmark();

  return (
    <section className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 sm:p-6">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center justify-between text-left">
        <div>
          <p className="text-[10px] font-bold tracking-widest text-slate-500">APPENDIX</p>
          <h3 className="mt-1 text-lg font-bold">Routing engine performance: Dijkstra vs A*</h3>
          <p className="mt-1 text-xs text-slate-500">
            Verifies that A* returns the same optimal route as Dijkstra while exploring fewer nodes.
          </p>
        </div>
        <span className="text-slate-400">{open ? "▲" : "▼"}</span>
      </button>

      {open && (
        <div className="mt-6 space-y-6">
          <div className="flex flex-wrap items-end gap-4">
            <label className="text-xs text-slate-400">
              Repetitions
              <select
                value={repetitions}
                onChange={(e) => setRepetitions(Number(e.target.value))}
                className="mt-2 block rounded-lg border border-slate-700 bg-slate-800 px-3 py-2 text-sm text-white"
              >
                {[1, 5, 10, 20].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <button
              disabled={loading || !start || !end}
              onClick={() => start && end && runBenchmark(start, end, repetitions)}
              className="h-10 rounded-lg bg-slate-700 px-5 text-sm font-semibold text-white transition hover:bg-slate-600 disabled:opacity-50"
            >
              {loading ? "Running…" : "Run benchmark for current start/destination"}
            </button>
          </div>
          {error && <p className="text-sm text-red-400">{error}</p>}
          {results && (
            <>
              <BenchmarkSection title="Shortest distance" result={results.distance} format={format} />
              <BenchmarkSection title="Fastest travel time" result={results.time} format={format} />
            </>
          )}
        </div>
      )}
    </section>
  );
}
