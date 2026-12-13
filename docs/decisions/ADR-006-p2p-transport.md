# ADR-006: P2P Transport Selection

- **ADR Number:** ADR-006
- **Title:** P2P Transport Selection (QUIC vs. WebRTC DataChannels)
- **Status:** Accepted
- **Date:** 2026-12-13

---

## 1. Context

EdgeFleet requires direct robot-to-robot peer-to-peer (P2P) communication for exchanging state, movement intents, rolling-horizon reservations, conflict negotiations, and task claims ([ROADMAP.md](../../ROADMAP.md) `5.4`, [PRODUCT_SPEC.md](../PRODUCT_SPEC.md) `FR-016`, [ARCHITECTURE.md](../ARCHITECTURE.md) Section 2.D).

In the initial software prototype, agents coordinate inside a deterministic Python simulation over a simulated network fault layer (`ADR-001`, `ADR-004`, `ADR-009`). However, [ROADMAP.md](../../ROADMAP.md) Section 0 and `5.3`–`5.4` require evaluating **QUIC** versus **WebRTC DataChannels** and selecting the target networked transport behind an abstract `P2PTransport` interface so agent logic remains decoupled from the wire protocol and ready for networked deployment in managed warehouse LAN environments.

## 2. Problem Statement

Between **QUIC** and **WebRTC DataChannels**, which transport protocol should EdgeFleet select for its eventual networked robot-to-robot P2P communication layer, and how should the abstraction preserve portability?

## 3. Decision Drivers

- **Python ecosystem support:** Mature, maintainable `asyncio`-compatible Python library support.
- **Managed warehouse LAN suitability:** Direct peer connectivity on local/private subnets without mandatory external signaling/relay servers.
- **Low latency & head-of-line (HoL) avoidance:** Independent message streams or unreliable datagrams so dropped telemetry/state does not stall urgent negotiation messages.
- **Built-in transport security:** Authenticated encryption in transit without ad-hoc custom crypto.
- **Minimal external infrastructure:** Plane A robot coordination must not depend on central servers to stay connected.
- **Testability & modularity:** Clean separation between standardized protocol behaviour, library adapters, and deterministic simulated network testing.

## 4. Alternatives Considered

### Option A: QUIC (IETF RFC 9000 / 9001 / 9002 / 9221)
- **Standardized Protocol Capabilities:**
  - Connection-oriented, multiplexed transport over UDP with **independent streams** eliminating cross-stream head-of-line blocking (RFC 9000).
  - Mandatory **TLS 1.3** authenticated encryption integrated into the handshake (`1-RTT`, optional `0-RTT` session resumption) (RFC 9001).
  - Built-in **loss detection and congestion control** (RFC 9002) and **connection migration** across IP/port changes (useful for roaming warehouse Wi-Fi AMRs) (RFC 9000).
  - Optional **Unreliable Datagram extension** (RFC 9221) enabling low-latency unordered/unretransmitted state heartbeats alongside reliable negotiation streams on one connection.
- **Python Library Capabilities (`aioquic`):**
  - `aioquic` provides a Python implementation conforming to RFC 9000 (QUIC v1), RFC 9369 (QUIC v2), RFC 9001, RFC 9002, and RFC 9221 datagrams, built around a framework-agnostic **"bring your own I/O"** protocol state machine plus a high-level `asyncio` API.
- **Pros for EdgeFleet:** Direct IP/UDP connections over a managed warehouse LAN require **zero STUN/TURN/SDP signaling servers**; `aioquic`'s decoupled state machine is straightforward to unit-test; supports both reliable streams (reservations/task claims) and unreliable congestion-controlled datagrams (high-frequency pose heartbeats).
- **Cons:** Does not include built-in ICE NAT hole-punching for symmetric NATs across the public internet; each peer must know or discover peer IP/port (e.g., via local LAN discovery / static peer registry).

### Option B: WebRTC DataChannels (W3C WebRTC / IETF RFC 8831, 8832, 8445)
- **Standardized Protocol Capabilities:**
  - Layers **SCTP over DTLS over UDP/ICE** to provide bidirectional `RTCDataChannel` pipes with configurable reliability (`ordered`, `maxPacketLifeTime`, `maxRetransmits`) (RFC 8831, RFC 8832).
  - Integrates **ICE** (RFC 8445) with STUN/TURN candidate gathering and **SDP** offer/answer exchange to traverse restrictive NATs and firewalls and connect directly to web browsers.
- **Python Library Capabilities (`aiortc`):**
  - `aiortc` implements ICE, DTLS, SCTP, and SDP in pure Python on `asyncio`, mirroring the W3C `RTCPeerConnection` and `RTCDataChannel` event APIs.
- **Pros:** Native browser interoperability (`RTCDataChannel`) and standardized NAT/firewall traversal via ICE + STUN/TURN across arbitrary WAN topologies.
- **Cons:** Requires an **out-of-band signaling mechanism** (e.g., WebSocket/HTTPS server exchanging SDP offers/answers and ICE candidates) plus STUN/TURN infrastructure when traversing NATs—introducing central setup complexity and failure dependencies unnecessary on a managed warehouse LAN; heavier protocol stack (`ICE + DTLS + SCTP + SDP`) for Python-to-Python AMR peers.

### Evaluation Matrix

| Criterion | QUIC (`aioquic`) | WebRTC DataChannels (`aiortc`) |
|-----------|------------------|--------------------------------|
| **Python ecosystem** | `aioquic` (RFC 9000/9001/9002/9221/9369, `asyncio`, bring-your-own-I/O) | `aiortc` (W3C API, pure-Python ICE/DTLS/SCTP/SDP on `asyncio`) |
| **Managed warehouse LAN** | Direct UDP peer connections without signaling/ICE servers | Still requires out-of-band SDP/ICE signaling exchange |
| **Network traversal** | Direct IP/routable LAN; connection migration on Wi-Fi roaming | Full NAT/firewall traversal via ICE (RFC 8445) + STUN/TURN |
| **Security** | Mandatory TLS 1.3 (RFC 9001) | Mandatory DTLS (RFC 8831) |
| **Latency & reliability** | Multiplexed streams (no cross-stream HoL) + RFC 9221 datagrams | Configurable SCTP channels (`ordered`, `maxRetransmits`, `maxPacketLifeTime`) |
| **External infrastructure** | Minimal (local peer IP/port discovery only) | Requires signaling channel (+ STUN/TURN outside direct LAN) |
| **Implementation complexity** | Moderate; clean stream/datagram framing | Higher; SDP offer/answer + ICE candidate state machine |

## 5. Decision

Select **QUIC** (targeting IETF RFC 9000 / 9001 / 9002 / 9221, with **`aioquic`** as the Python reference implementation) as EdgeFleet's networked P2P transport protocol, accessed exclusively behind an **abstract `P2PTransport` interface**.

- **Simulation Phase (`Phase 5`):** Robot agents run against an in-process deterministic `SimulatedP2PTransport` implementing `P2PTransport` (`ADR-004`, `ADR-009`).
- **Networked MVP / Adapter Phase:** A `QuicP2PTransport` adapter implementing `P2PTransport` connects agents directly over QUIC without modifying agent coordination logic.

## 6. Detailed Rationale

EdgeFleet targets Python-based autonomous robot agents operating within a **managed warehouse LAN** rather than untrusted browser-to-browser WAN sessions. QUIC delivers TLS 1.3 security, multiplexed reliable streams without head-of-line blocking, optional RFC 9221 unreliable datagrams, and Wi-Fi roaming connection migration **without requiring WebRTC's SDP signaling servers or STUN/TURN infrastructure**. Keeping signaling infrastructure out of Plane A preserves strict decentralization and eliminates an extra failure point. Furthermore, `aioquic`'s separation of protocol state machine from socket I/O aligns cleanly with EdgeFleet's testable architecture.

**When WebRTC DataChannels (`Option B`) would become preferable:**
- If future requirements mandate direct peer-to-peer coordination across untrusted WANs behind symmetric NATs/firewalls without VPNs/overlay routing, or
- If browser-hosted agents in the Next.js client must join the P2P coordination mesh directly via native `RTCDataChannel`.

In either scenario, keeping `P2PTransport` abstract allows adding a `WebRtcP2PTransport` adapter (`aiortc`) without rewriting agent coordination logic.

## 7. Positive Consequences

- Zero central signaling/STUN/TURN infrastructure required on managed warehouse networks.
- Both reliable ordered streams (conflict negotiations, task claims) and low-latency unreliable datagrams (state heartbeats) can share a single TLS-1.3-secured connection.
- Clean migration path from deterministic in-process `SimulatedP2PTransport` to real networked `QuicP2PTransport`.

## 8. Negative Consequences

- Requires local LAN peer discovery/registry (e.g., static peer table, mDNS, or config registry) to resolve peer host/port endpoints and certificates.
- Does not natively traverse symmetric NATs across the public internet without an overlay or TURN-like relay.

## 9. Risks and Mitigations

| Risk | Mitigation |
|------|------------|
| Networked QUIC introduces wall-clock non-determinism during benchmarks | Keep deterministic benchmarking (`ADR-010`) on `SimulatedP2PTransport` (`ADR-004`); use `QuicP2PTransport` for networked integration/hardware validation |
| Mutual TLS / peer certificate management across robots | Define mutual peer identity/certificate provisioning requirements before Phase 14 security hardening (`ARCHITECTURE.md` Section 5.3) |
| Coupling agent code to `aioquic` internals | Enforce `P2PTransport` protocol abstraction (`ROADMAP.md` 5.3); forbid direct `aioquic` imports inside agent decision logic |

## 10. Implementation Implications

- Do **not** implement `aioquic` or `aiortc` yet (`ROADMAP.md` 5.3–5.5).
- Define `P2PTransport` abstract interface (`send`, `broadcast`, `receive`, `discover_peers`) independent of QUIC wire primitives.
- Implement `SimulatedP2PTransport` first for deterministic Phase 5–12 verification, followed by `QuicP2PTransport` adapter when networked execution is enabled.

## 11. Verification Strategy

- Contract tests verifying both `SimulatedP2PTransport` and any future `QuicP2PTransport` satisfy identical `P2PTransport` delivery, ordering, and error semantics.

## 12. References

- IETF RFC 9000 — *QUIC: A UDP-Based Multiplexed and Secure Transport* (<https://datatracker.ietf.org/doc/html/rfc9000>)
- IETF RFC 9001 — *Using TLS to Secure QUIC* (<https://datatracker.ietf.org/doc/html/rfc9001>)
- IETF RFC 9002 — *QUIC Loss Detection and Congestion Control* (<https://datatracker.ietf.org/doc/html/rfc9002>)
- IETF RFC 9221 — *An Unreliable Datagram Extension to QUIC* (<https://datatracker.ietf.org/doc/html/rfc9221>)
- `aioquic` Official Documentation (<https://aioquic.readthedocs.io/>)
- IETF RFC 8831 — *WebRTC Data Channels* & RFC 8832 — *WebRTC Data Channel Establishment Protocol (DCEP)*
- IETF RFC 8445 — *Interactive Connectivity Establishment (ICE)*
- W3C WebRTC Specification & `aiortc` Official Documentation (<https://aiortc.readthedocs.io/>)
- [ROADMAP.md](../../ROADMAP.md) — Section 0 & Items 5.3, 5.4

## 13. Related ADRs

- [ADR-004](ADR-004-simulation-time-and-scheduling.md) (Simulation Time and Tick Scheduling)
- [ADR-007](ADR-007-message-serialization.md) (Message Serialization)
- [ADR-009](ADR-009-simulation-process-topology.md) (Simulation Process Topology)

---

## 14. Audit Amendment (2026-12-13) — Technical Precision Clarifications

The accepted decision (**QUIC via `aioquic` behind abstract `P2PTransport` for managed warehouse LANs**) is **retained**. This amendment records four technical clarifications to prevent overstating protocol capabilities:

- **A. QUIC Peer Discovery Is Application-Layer Responsibility:** Neither IETF RFC 9000–9002/9221 nor `aioquic` provides automatic robot discovery or peer IP/port distribution. Peer endpoint discovery (e.g., static peer registry, mDNS, or LAN discovery adapter) remains an explicit application-layer component implemented under Roadmap item `5.6`.
- **B. QUIC TLS 1.3 Does Not Automatically Establish Robot Identity or Authorization:** While RFC 9001 mandates TLS 1.3 transport encryption and certificate exchange primitives, TLS alone does not define EdgeFleet's robot identity mapping or authorization policy. Networked deployment must explicitly specify: (1) certificate provisioning, (2) peer identity verification (mapping certificate SAN/CN to `robot_id`), (3) trust-store configuration, and (4) peer authorization rules. Concrete security design remains scheduled for the dedicated security milestone (`ROADMAP.md` `14.1`–`14.2`).
- **C. WebRTC Infrastructure Nuance (STUN / TURN / Signaling):** WebRTC DataChannels (RFC 8831, RFC 8445 ICE, `aiortc`) do **not** necessarily require TURN relay servers in every deployment. Specifically: (1) out-of-band **application signaling** (SDP offer/answer and ICE candidate exchange) is required to establish peer sessions; (2) **ICE connectivity checks** test host, server-reflexive, and relay candidate pairs; (3) **STUN** supplies server-reflexive candidates across non-symmetric NATs; and (4) **TURN** relay servers are required only when direct or STUN-assisted UDP paths fail (e.g., symmetric NATs or strict firewall policies). Thus STUN/TURN infrastructure depends on network topology, whereas application signaling is required across WebRTC deployments.
- **D. QUIC Stream vs. Datagram Delivery Semantics:** Under RFC 9000, byte delivery **within a single QUIC stream** is reliable and strictly ordered; **independent delivery** holds **across different QUIC streams** (preventing cross-stream head-of-line blocking); and **unreliable, unordered** (congestion-controlled) delivery requires explicit **RFC 9221 `DATAGRAM` frames**. Not all QUIC messages are automatically unordered or unreliable—each message class must explicitly select reliable streams vs. unreliable datagrams.
