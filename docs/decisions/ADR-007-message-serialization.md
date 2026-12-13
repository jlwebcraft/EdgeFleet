# ADR-007: Message Serialization

- **ADR Number:** ADR-007
- **Title:** Message Serialization
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet agents exchange peer-to-peer coordination payloads (state snapshots, movement intents, reservations, negotiations, task announcements/claims, and heartbeats) as well as outward MQTT monitoring telemetry ([ROADMAP.md](../../ROADMAP.md) `5.1`, `5.2`, `10.6`; [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-017`–`FR-019`). The selected serialization format must support strict schema validation, explicit versioning, and easy debugging during Python simulation and dashboard integration.

## 2. Problem Statement

Which message serialization format should EdgeFleet use for P2P and telemetry payloads in the MVP, and what mandatory envelope validation requirements must every serialized message enforce?

## 3. Decision Drivers

- **Python compatibility & validation:** Seamless integration with typed Python models and strict runtime schema validation.
- **Debuggability:** Human-readable logs, replay traces, and MQTT inspection during hackathon development and evaluation.
- **Versioning & schema evolution:** Explicit schema version checks to reject incompatible or malformed packets cleanly.
- **Low maintenance overhead:** No mandatory external code-generation compiler step (`protoc`) for rapid MVP iteration.
- **Portability:** Encapsulated behind a codec abstraction so binary formats remain swappable if payload throughput becomes a bottleneck.

## 4. Alternatives Considered

### Option A: JSON (UTF-8) with Typed Schema Validation
- **Summary:** Standard UTF-8 JSON payloads validated via typed Python schemas (e.g., Pydantic / dataclasses).
- **Pros:** Native Python standard-library support (`json`), zero code-generation toolchain, directly human-readable in logs, unit tests, and MQTT telemetry, native Next.js/TypeScript compatibility, straightforward optional field evolution.
- **Cons:** Larger wire payload size and higher parse CPU overhead than binary formats at high message rates (`25+` robots at high tick frequencies).

### Option B: Protocol Buffers (Protobuf)
- **Summary:** Binary schema-first serialization compiled via `.proto` definitions.
- **Pros:** Compact wire size, fast binary parsing, strong backward/forward field tagging.
- **Cons:** Adds `.proto` build/codegen toolchain complexity across Python and TypeScript, non-human-readable raw payloads in debug traces/MQTT inspectors, overkill for MVP simulation scale.

### Option C: MessagePack
- **Summary:** Schema-less binary JSON-equivalent encoding.
- **Pros:** Smaller and faster than JSON without a `.proto` compiler.
- **Cons:** Requires external dependency for encoding/decoding, non-human-readable in logs/MQTT debuggers, offers no built-in schema validation on its own.

## 5. Decision

Select **UTF-8 JSON** with strict typed runtime validation as EdgeFleet's serialization format for the MVP, encapsulated behind an abstract `MessageCodec` interface (`encode(msg) -> bytes`, `decode(raw) -> MessageEnvelope`).

Every inter-agent P2P message envelope **must** enforce the following structural requirements (exact field names and Python schema classes will be defined in Phase `5.1`–`5.2`):
1. **Schema Version:** Explicit semantic/integer protocol schema version validated on receipt (incompatible versions rejected).
2. **Message Identity:** Globally or sender-unique message identifier for deduplication and tracing.
3. **Sender Identity:** Explicit originating `robot_id` matched against transport peer identity where applicable.
4. **Logical Timestamp:** Originating simulation tick (`sim_tick`, `ADR-004`) for deterministic freshness evaluation.
5. **Sequence Number:** Monotonically increasing per-sender sequence counter for duplicate and out-of-order rejection.
6. **Expiry:** Explicit `expires_at_tick` / TTL bound so stale messages are discarded safely.
7. **Message Type:** Discriminated message category (`state`, `intent`, `reservation`, `negotiation`, `task_claim`, `heartbeat`, `ack`, etc.).
8. **Payload Validation:** Strict runtime type, range, and invariant checks (rejecting `NaN`/negative bounds/unknown enum values before touching agent state).

## 6. Detailed Rationale

For a Python-first simulation and FastAPI/Next.js observability stack, JSON minimizes toolchain friction while maximizing transparency when debugging multi-agent deadlocks, P2P fault injection, and MQTT telemetry streams. With `3–25+` simulated robots exchanging compact rolling-horizon summaries (`ADR-005`), JSON payload sizes remain small (hundreds of bytes per message). Isolating serialization behind `MessageCodec` allows swapping in **MessagePack** or **Protobuf** (`Options B/C`) cleanly if future large-scale (`50+` robots) or low-bandwidth RF link benchmarks reveal serialization bottlenecks.

## 7. Positive Consequences

- Zero extra build/codegen pipeline (`protoc` not required).
- Human-readable P2P traces, benchmark logs, and MQTT payloads accelerate debugging.
- Native alignment with FastAPI REST endpoints and Next.js TypeScript clients.

## 8. Negative Consequences

- Slightly higher memory/CPU cost and byte size per P2P packet than binary encodings.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Untyped dict handling leads to malformed-payload crashes | Enforce typed schema validation (`decode` validates strictly and raises/drops malformed envelopes safely, `FR-019`) |
| Payload size grows large with `25+` robots | Keep reservation windows bounded (`ADR-005`) and isolate encoding behind `MessageCodec` for easy binary migration if profiling warrants it |

## 10. Implementation Implications

- Do **not** define final message payload schemas in this ADR (`ROADMAP.md` 5.1–5.2).
- Phase 5 must define `MessageCodec` and typed envelope validation rejecting invalid schema versions, expired TTLs, duplicate message IDs, and out-of-order sequences (`FR-017`–`FR-019`).

## 11. Verification Strategy

- Unit tests verifying round-trip encode/decode fidelity, rejection of malformed JSON, unknown schema versions, negative coordinates, expired TTLs, and out-of-order sequence numbers.

## 12. References

- [ROADMAP.md](../../ROADMAP.md) — Items 5.1, 5.2, 10.6
- [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) — `FR-017`, `FR-018`, `FR-019`, `NFR-010`
- [ARCHITECTURE.md](../ARCHITECTURE.md) — Sections 5.3, 5.5, 6.2

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-005](ADR-005-reservation-strategy.md) (Superseded Reservation Strategy)
- [ADR-011](ADR-011-vertex-and-edge-reservation-semantics.md) (Vertex and Edge Reservation Semantics)
- [ADR-006](ADR-006-p2p-transport.md) (P2P Transport Selection)
