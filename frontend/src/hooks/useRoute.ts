import { useState } from "react";
import { compareRoutes, type CompareResponse, type RouteRequest } from "../services/routingService";

/** Runs the multi-profile route comparison (shortest / fastest / flood-safe / custom). */
export function useRouteComparison() {
  const [result, setResult] = useState<CompareResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const run = async (req: RouteRequest) => {
    setError("");
    setLoading(true);
    try {
      setResult(await compareRoutes(req));
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Unable to calculate routes.");
    } finally {
      setLoading(false);
    }
  };

  const clear = () => {
    setResult(null);
    setError("");
  };

  return { result, loading, error, run, clear };
}
