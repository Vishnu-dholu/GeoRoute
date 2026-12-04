from typing import Literal

from pydantic import BaseModel, Field, field_validator

BENGALURU_LAT_MIN = 12.75
BENGALURU_LAT_MAX = 13.20
BENGALURU_LON_MIN = 77.35
BENGALURU_LON_MAX = 77.85

Coord = tuple[float, float]
FloodScenario = Literal["none", "moderate", "severe"]
Algorithm = Literal["dijkstra", "astar"]


def validate_bengaluru_coordinates(v: Coord) -> Coord:
    lat, lon = v
    if not (BENGALURU_LAT_MIN <= lat <= BENGALURU_LAT_MAX and BENGALURU_LON_MIN <= lon <= BENGALURU_LON_MAX):
        raise ValueError(
            f"Coordinates [{lat}, {lon}] are outside the Bengaluru study area bounds "
            f"(lat: [{BENGALURU_LAT_MIN}, {BENGALURU_LAT_MAX}], lon: [{BENGALURU_LON_MIN}, {BENGALURU_LON_MAX}])."
        )
    return v


class CoordinateRequest(BaseModel):
    coordinates: Coord = Field(..., description="Coordinates [latitude, longitude]")

    @field_validator("coordinates")
    @classmethod
    def check_coordinates(cls, v: Coord) -> Coord:
        return validate_bengaluru_coordinates(v)


class NearestNodeResponse(BaseModel):
    node_id: int
    lat: float
    lon: float
    snap_distance_m: float = 0.0
    utm_easting: float = 0.0
    utm_northing: float = 0.0
    metric_crs: str = "EPSG:32643"
    road_name: str | None = None
    edge: tuple[int, int] | None = None


class Weights(BaseModel):
    """Relative importance of each criterion (any scale; normalised to sum 1)."""

    distance: float = Field(1.0, ge=0)
    time: float = Field(0.0, ge=0)
    flood: float = Field(0.0, ge=0)


class Closures(BaseModel):
    points: list[Coord] = Field(default_factory=list, description="Clicked road locations [lat, lon]; the nearest road is closed")
    polygons: list[list[Coord]] = Field(default_factory=list, description="Closure areas as rings of [lat, lon]")
    edges: list[tuple[int, int]] = Field(default_factory=list, description="Legacy (from_node, to_node) pairs")


class ScenarioMixin(BaseModel):
    closures: Closures = Field(default_factory=Closures)
    flood_scenario: FloodScenario = Field("none", description="Close roads whose flood susceptibility exceeds the scenario threshold")


class RouteRequest(ScenarioMixin):
    start: Coord
    end: Coord
    weights: Weights | None = None
    criteria: Literal["distance", "time"] | None = Field(None, description="Shortcut for single-criterion weights")
    algorithm: Algorithm = "astar"

    @field_validator("start", "end")
    @classmethod
    def check_coordinates(cls, v: Coord) -> Coord:
        return validate_bengaluru_coordinates(v)

    def resolved_weights(self) -> dict[str, float]:
        if self.weights is not None:
            return self.weights.model_dump()
        if self.criteria == "time":
            return {"distance": 0.0, "time": 1.0, "flood": 0.0}
        return {"distance": 1.0, "time": 0.0, "flood": 0.0}


class CompareRequest(RouteRequest):
    """Shortest, fastest, flood-safe and the user's custom weights side by side."""


class CriticalityRequest(RouteRequest):
    samples: int = Field(10, ge=2, le=20)


class IsochroneRequest(ScenarioMixin):
    origin: Coord
    minutes: list[int] = Field(default_factory=lambda: [5, 10, 15])
    compare_normal: bool = Field(True, description="Also return the no-closure isochrones for comparison")

    @field_validator("origin")
    @classmethod
    def check_origin(cls, v: Coord) -> Coord:
        return validate_bengaluru_coordinates(v)

    @field_validator("minutes")
    @classmethod
    def check_minutes(cls, v: list[int]) -> list[int]:
        if not v or any(m <= 0 or m > 45 for m in v):
            raise ValueError("minutes must be 1-45")
        return sorted(set(v))


class AccessibilityRequest(ScenarioMixin):
    facility_type: Literal["hospital", "fire_station"] = "hospital"
    minutes: int = Field(10, ge=1, le=45)


class ClosurePreviewRequest(BaseModel):
    closures: Closures = Field(default_factory=Closures)
    flood_scenario: FloodScenario = "none"


class BenchmarkRequest(BaseModel):
    start: Coord
    end: Coord
    criteria: Literal["distance", "time"] = "distance"
    repetitions: int = Field(default=5, ge=1, le=20)

    @field_validator("start", "end")
    @classmethod
    def check_coordinates(cls, v: Coord) -> Coord:
        return validate_bengaluru_coordinates(v)


class BenchmarkAlgorithmResult(BaseModel):
    execution_time_ms: float
    expanded_nodes: int
    settled_nodes: int
    distance_m: float
    travel_time_s: float
    nodes_in_route: int
    objective_cost: float


class BenchmarkComparison(BaseModel):
    execution_time_improvement_percent: float
    expanded_nodes_reduction_percent: float
    speedup: float | None
    optimality_verified: bool


class BenchmarkResponse(BaseModel):
    criteria: Literal["distance", "time"]
    repetitions: int
    start_node: int
    end_node: int
    dijkstra: BenchmarkAlgorithmResult
    astar: BenchmarkAlgorithmResult
    comparison: BenchmarkComparison
