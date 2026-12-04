
export type Criteria = "distance" | "time";

export interface AlgorithmResult {
  execution_time_ms: number;
  expanded_nodes: number;
  settled_nodes: number;
  distance_m: number;
  travel_time_s: number;
  nodes_in_route: number;
  objective_cost: number;
}

export interface BenchmarkResult {
  criteria: Criteria;
  repetitions: number;
  start_node: number;
  end_node: number;
  dijkstra: AlgorithmResult;
  astar: AlgorithmResult;
  comparison: {
    execution_time_improvement_percent: number;
    expanded_nodes_reduction_percent: number;
    speedup: number | null;
    optimality_verified: boolean;
  };
}

export interface BenchmarkResults {
  distance: BenchmarkResult;
  time: BenchmarkResult;
}
