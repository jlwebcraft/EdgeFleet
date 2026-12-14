# EdgeFleet Warehouse Map JSON Format (`schema_version: 1`)

This document specifies the external JSON warehouse-map format and loader API implemented in [edgefleet.maps](../src/edgefleet/maps.py) for **Roadmap item 2.3**.

---

## 1. Format Overview

- **Encoding & Syntax:** Strict UTF-8 JSON parsed with Python's standard-library `json` module (no YAML or external parser dependencies).
- **Schema Version:** `schema_version = 1` (`SUPPORTED_MAP_SCHEMA_VERSION = 1`).
- **Strictness:** Duplicate JSON object keys, non-finite JSON numeric constants (`NaN`, `Infinity`, `-Infinity`), missing required fields, and unknown extra fields are rejected explicitly.
- **No Duplicate Derived State:** Cells specify `kind` (`"traversable"` or `"obstacle"`) only; `Cell.is_traversable` is computed by the domain model and must not appear as an extra JSON property.

---

## 2. Coordinate & Indexing Conventions (ADR-002, ADR-003)

- **Top-left origin:** `(0, 0)`.
- **Axes:** `x` increases East/right (`0 <= x < width`); `y` increases South/down (`0 <= y < height`).
- **Matrix indexing:** `WarehouseMap` normalizes `cells` into row-major `(y, x)` order matching `grid[row][col] == grid[y][x]`.
- **Single-cell occupancy:** Obstacles and stations occupy one discrete `1x1` cell (`GridCoord(x, y)`).

---

## 3. Document Schema (`schema_version: 1`)

### Required Top-Level Fields

| Field | Type | Constraints / Semantics |
|---|---|---|
| `schema_version` | `int` | Must equal `1` (strict integer, booleans rejected) |
| `map_id` | `string` | Non-empty, printable, whitespace-free identifier (`MapId`) |
| `width` | `int` | Grid width (`>= 1`) |
| `height` | `int` | Grid height (`>= 1`) |
| `cells` | `array[Cell]` | Complete non-duplicate coverage of all `width * height` grid coordinates |
| `static_obstacles` | `array[StaticObstacle]` | Every static obstacle definition (may be `[]` when empty) |
| `pickup_stations` | `array[Station]` | Pickup station definitions with `station_type = "pickup"` (may be `[]`) |
| `drop_off_stations` | `array[Station]` | Drop-off station definitions with `station_type = "dropoff"` (may be `[]`) |

### Nested Entity Shapes

- **`Cell`:** `{"coord": {"x": <int >= 0>, "y": <int >= 0>}, "kind": "traversable" | "obstacle"}`
- **`StaticObstacle`:** `{"obstacle_id": <ObstacleId>, "position": {"x": <int>, "y": <int>}, "label": <optional non-blank string>}` (`"kind": "static"` optional)
- **`Station`:** `{"station_id": <StationId>, "position": {"x": <int>, "y": <int>}, "station_type": "pickup" | "dropoff", "label": <optional non-blank string>}`

### Cross-Entity Consistency Rules (`WarehouseMap`)

1. All coordinates in `cells`, `static_obstacles`, `pickup_stations`, and `drop_off_stations` must satisfy `0 <= x < width` and `0 <= y < height`.
2. `cells` must contain exact `width * height` coverage with zero duplicate coordinates.
3. `static_obstacles` must have unique `obstacle_id` values, distinct positions, and a **1:1 match** with `kind == "obstacle"` cells (preventing contradictory traversability or implicit obstacles).
4. `pickup_stations` and `drop_off_stations` must have globally unique `station_id` values, distinct positions, matching `station_type`, and must occupy `"traversable"` cells only.

---

## 4. Complete Example Map (`examples/maps/warehouse_5x4.json`)

Committed example map at [examples/maps/warehouse_5x4.json](../examples/maps/warehouse_5x4.json) (`5 x 4` non-square layout with two central obstacles, two pickup stations, and two drop-off stations):

```json
{
  "schema_version": 1,
  "map_id": "demo-warehouse-5x4",
  "width": 5,
  "height": 4,
  "cells": [
    {"coord": {"x": 0, "y": 0}, "kind": "traversable"},
    {"coord": {"x": 1, "y": 0}, "kind": "traversable"},
    {"coord": {"x": 2, "y": 0}, "kind": "traversable"},
    {"coord": {"x": 3, "y": 0}, "kind": "traversable"},
    {"coord": {"x": 4, "y": 0}, "kind": "traversable"},
    {"coord": {"x": 0, "y": 1}, "kind": "traversable"},
    {"coord": {"x": 1, "y": 1}, "kind": "traversable"},
    {"coord": {"x": 2, "y": 1}, "kind": "obstacle"},
    {"coord": {"x": 3, "y": 1}, "kind": "traversable"},
    {"coord": {"x": 4, "y": 1}, "kind": "traversable"},
    {"coord": {"x": 0, "y": 2}, "kind": "traversable"},
    {"coord": {"x": 1, "y": 2}, "kind": "traversable"},
    {"coord": {"x": 2, "y": 2}, "kind": "obstacle"},
    {"coord": {"x": 3, "y": 2}, "kind": "traversable"},
    {"coord": {"x": 4, "y": 2}, "kind": "traversable"},
    {"coord": {"x": 0, "y": 3}, "kind": "traversable"},
    {"coord": {"x": 1, "y": 3}, "kind": "traversable"},
    {"coord": {"x": 2, "y": 3}, "kind": "traversable"},
    {"coord": {"x": 3, "y": 3}, "kind": "traversable"},
    {"coord": {"x": 4, "y": 3}, "kind": "traversable"}
  ],
  "static_obstacles": [
    {"obstacle_id": "obs-rack-1", "position": {"x": 2, "y": 1}, "label": "center-rack-north"},
    {"obstacle_id": "obs-rack-2", "position": {"x": 2, "y": 2}, "label": "center-rack-south"}
  ],
  "pickup_stations": [
    {"station_id": "pickup-nw", "position": {"x": 0, "y": 0}, "station_type": "pickup", "label": "inbound-west"},
    {"station_id": "pickup-sw", "position": {"x": 0, "y": 3}, "station_type": "pickup", "label": "inbound-south"}
  ],
  "drop_off_stations": [
    {"station_id": "dropoff-ne", "position": {"x": 4, "y": 0}, "station_type": "dropoff", "label": "outbound-north"},
    {"station_id": "dropoff-se", "position": {"x": 4, "y": 3}, "station_type": "dropoff", "label": "outbound-south"}
  ]
}
```

---

## 5. Loading API & Error Hierarchy

```python
from pathlib import Path
from edgefleet.maps import load_map_from_file, load_map_from_json

warehouse = load_map_from_file(Path("examples/maps/warehouse_5x4.json"))
```

All failures either succeed completely (returning a validated, immutable `WarehouseMap`) or raise a contextual `MapLoadError`:

- `MapFileError`: File missing, path is not a regular file, OS read error, or invalid UTF-8 bytes.
- `MapParseError`: Non-string input, malformed JSON, non-object JSON root, duplicate JSON object keys, or non-finite constants (`NaN`/`Infinity`).
- `MapSchemaError`: Missing required top-level document keys, non-integer `schema_version`, or unsupported `schema_version != 1`.
- `MapValidationError`: Any `WarehouseMap` Pydantic field, type, bounds, or cross-entity invariant violation (with field locations formatted cleanly).

Future incompatible schema changes will increment `SUPPORTED_MAP_SCHEMA_VERSION` rather than silently coercing mismatched documents.
