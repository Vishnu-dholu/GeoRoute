
import type { BenchmarkResult, BenchmarkResults, Criteria } from "../types";
import type { Coordinate } from "./routingService";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export interface BenchmarkParams {
  start: Coordinate;
  end: Coordinate;
  criteria: Criteria;
  repetitions: number;
}

export async function runBenchmark(
  params: BenchmarkParams
): Promise<BenchmarkResult> {
  const response = await fetch(`${API_URL}/api/benchmark`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(params),
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error(
      typeof data.detail === "string"
        ? data.detail
        : `Benchmark failed for ${params.criteria}.`
    );
  }

  return data as BenchmarkResult;
}

export async function runAllBenchmarks(
  start: Coordinate,
  end: Coordinate,
  repetitions: number
): Promise<BenchmarkResults> {
  const [distance, time] = await Promise.all([
    runBenchmark({ start, end, criteria: "distance", repetitions }),
    runBenchmark({ start, end, criteria: "time", repetitions }),
  ]);

  return { distance, time };
}
