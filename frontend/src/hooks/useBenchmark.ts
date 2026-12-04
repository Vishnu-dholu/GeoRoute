import { useState } from "react";
import { runAllBenchmarks } from "../services/api";
import type { Coordinate } from "../services/routingService";
import type { BenchmarkResults } from "../types";

export interface UseBenchmarkReturn {
  results: BenchmarkResults | null;
  loading: boolean;
  error: string;
  runBenchmark: (start: Coordinate, end: Coordinate, repetitions: number) => Promise<void>;
}

export function useBenchmark(): UseBenchmarkReturn {
  const [results, setResults] = useState<BenchmarkResults | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const runBenchmark = async (start: Coordinate, end: Coordinate, repetitions: number) => {
    setError("");
    setResults(null);
    setLoading(true);
    try {
      setResults(await runAllBenchmarks(start, end, repetitions));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to connect to GeoRoute backend.");
    } finally {
      setLoading(false);
    }
  };

  return { results, loading, error, runBenchmark };
}
