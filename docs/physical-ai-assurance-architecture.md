# Physical AI reliability and continuous assurance

Proposal for the platform around AMR Stop Gate · 7 December 2026

## The product in plain language

When a robot team changes software, firmware, configuration, or its operating environment, it needs to decide what to retest and whether the change is ready to ship. The platform follows that decision from the proposed change through simulation, recorded behavior, physical retests, and sign-off. It tells an engineer **what changed, which requirements were exercised, what the evidence shows, and what remains open**.

The initial product is automated release verification for ROS 2 and Nav2 AMRs. The long-term product is the system a robotics team uses to maintain that evidence across robot models, sites, and successive releases. AMR Stop Gate provides the first evaluation capability. The platform supplies the work around it, including artifact versions, ingestion, execution, requirement coverage, evidence retention, and governance.

Robot observability answers what the robot did. Continuous assurance links that observation to an approved requirement, establishes whether the requirement was exercised, records whether the proof is sufficient, and reopens checks when an applicable input changes. A customer can keep its existing monitoring and replay tools. The assurance service subscribes to evidence and stays outside the robot's safety-critical control path. The robot's local control and protective systems operate through network, cloud, and backend outages.

## One warehouse example

A team proposes a Nav2 change after a robot repeatedly slows in a shared aisle. CI submits the candidate's resolved configuration digest and the previously approved baseline. The impact catalog finds requirements for clearance, mission completion, and protective intervention. The runner uses the same scenario, fixture, limits, and seeds for both versions. It records pose, lidar, Nav2 requests, selector decisions, and the final command published toward the drive.

A simulated candidate reaches its goal and maintains clearance. The command trace shows that software was still requesting motion when the protective selector chose zero. If the approved requirement assigns the first stop to software, the result is FAIL on that requirement. If the policy permits protection, the evaluation still reports the intervention and its dependency separately. If the source order cannot be resolved, the attribution is INDETERMINATE and the dependent requirement is HOLD.

An eligible corrected candidate moves to physical retest with a site-approved setup. A read-only adapter collects the physical controller export, drive or wheel feedback, and an independent reference for position or stopping. The test owner records the physical outcome. The approver signs the exact release and evidence basis. A later change to the footprint, braking settings, hardware, or applicable policy updates the release basis and reopens affected requirements.

**Actual repository evidence.** The replay of 28 local and 28 hosted Gazebo trials produced BLOCK in both bundles. In the hosted crossing, the candidate completed both trials with approximately 0.311 and 0.332 m sampled clearance. Both baselines breached the 0.03 m limit and timed out. The local run additionally recorded pickup-and-delivery failures. These are simulator measurements. Both bundles report physical validation as pending. [Hosted Gazebo run logs](https://github.com/yestto/amr-stop-gate/actions/runs/47289560156/job/144894404918)

## 1. Target platform

![Physical AI assurance system architecture with local robot controls, the assurance backend, and the release workflow](assets/physical-ai-assurance-system-architecture.png)

[Download the vector diagram](assets/physical-ai-assurance-system-architecture.svg)

```mermaid
flowchart LR
    subgraph Robot["Customer robot and site"]
        R["ROS 2, local controllers and hardware protection"]
        E["Read-only edge collector"]
        R --> E
    end
    CI["Customer CI and engineering workspace"]
    ID["User identity, device identity and signing keys"]
    API["Scoped API and upload broker"]
    CTL["Artifact registry, impact planner and job orchestrator"]
    SIM["Isolated Gazebo and Nav2 workers"]
    RAW["Versioned object storage<br/>Raw MCAP, manifests and exports"]
    N["Normalization and evidence validation"]
    ANA["Derived timelines and analytics"]
    ENG["AMR Stop Gate and other versioned evaluators"]
    ASS["Requirement coverage, retests, approvals and release gate"]
    DB["PostgreSQL<br/>Metadata, leases, outbox and audit"]
    OBS["Platform logs, metrics and job traces"]
    ID --> API
    CI --> API
    E --> API
    E -->|authorized upload| RAW
    API --> CTL
    API --> DB
    CTL --> DB
    CTL --> SIM
    SIM --> RAW
    RAW --> N
    N --> ANA
    N --> ENG
    ENG --> ASS
    ASS --> DB
    ASS --> RAW
    ASS --> API
    CTL --> OBS
    N --> OBS
    ASS --> OBS
```

### What each layer owns

| Layer | Responsibilities and interfaces | Failure handling and scope |
| --- | --- | --- |
| **0. Production foundations** | Authorize each API, object, job, and export. Bind user, robot, CI and worker identities. Sign evidence and record access and state transitions. | A missing or expired identity denies access. Failed signing leaves an export pending. MVP uses one organization with scoped identities and audit events. Federated login, device enrollment, key rotation and platform tracing follow operating needs. |
| **1. Sources and versions** | Read simulation MCAP or physical customer bundles. Store immutable execution contexts with software image, firmware, resolved parameters, robot model, site, calibration, policy, scenario and evaluator. HTTPS upload and local file import share a manifest contract. | Unknown schemas, unrecognized recorder identity, missing version data, and out-of-scope environments produce a reviewable intake failure. MVP supports one Nav2 simulation profile and one explicitly agreed physical adapter. Local robot buffering and automatic upload belong to a field collector. |
| **2. Orchestration** | CI or an engineer requests a release evaluation. Compare actual resolved changes, consult dependency mappings, select applicable scenarios, and enqueue matched runs or recordings. | Unknown dependencies trigger review and wider testing. Job state is separate from evidence and release verdicts. Missing matching baseline, lost worker, or timeout is visible. Start with GitHub Actions and direct worker invocation. Add a database queue when evaluations require independent requests and status. |
| **3. Ingestion** | Create an authorized upload session, verify an immutable object version, and register raw data and provenance. Return asynchronous status. | Unfinished uploads expire. Checksum, schema, and identity discrepancies quarantine inputs. Verification and enqueue happen together in the database. Start with local import or one authenticated uploader. Direct multipart uploads follow real size and network needs. |
| **4. Evidence preparation** | Validate MCAP, reconstruct missions, map clocks, check topic coverage and associate observations with run identity. Generate derived trace indexes and a manifest that binds bytes, schema and versions. | Keep invalid raw evidence and reasons for review. Bounded timing uncertainty or an unexercised scenario holds affected requirements. Preserve independently supported violations. MVP streams MCAP and builds only the columns the evaluator and UI use. |
| **5. Storage** | Object storage owns immutable binaries. PostgreSQL owns decisions, lineage, access and work state. Parquet and DuckDB can serve derived mission queries. | Missing object version leaves evidence unavailable even when metadata exists. Publish outputs after checksum verification. Set retention by data class and customer agreement. Local file bundles are enough for the first offline pilot. |
| **6. Evaluation** | Versioned Python engines assess behavior, safety, source attribution, performance, and regressions. Workers take pinned artifact IDs and emit requirement-level outcomes and evidence references. | Numerical uncertainty or unsupported signals hold the affected check. Mandatory violations block release. A crashed evaluator is a job failure with an explicit reason. Proven trial failures remain in the aggregate. |
| **7. Assurance** | Maintain requirement versions, evidence applicability, physical retests, and signed human decisions. Link every decision to the evidence used and the conditions under which it applies. | A changed basis makes the earlier approval stale for the new release. Unknown applicability stays open. Physical evidence and simulation keep distinct provenance and review status. |
| **8. Delivery** | Provide a release gate API for CI, a reviewer workspace, and portable evidence exports. Expose adapter contracts so customer tooling can contribute data. | External clients receive a decision for an exact artifact and policy. A queued evaluation or stale decision produces HOLD. Export JSON, HTML and a signed manifest first. Add PDF or deeper visualization when a review workflow calls for it. |

## 2. First usable pilot architecture

```mermaid
flowchart LR
    CI["GitHub Actions or local command"] --> PAIR["Paired Gazebo runner"]
    PARTNER["Partner export for one robot and one route"] --> IMP["Read-only import"]
    PAIR --> BUNDLE["MCAP, runtime snapshot and manifest"]
    IMP --> BUNDLE
    BUNDLE --> CHECK["AMR Stop Gate<br/>Existing Python evaluator"]
    CHECK --> REVIEW["HTML and JSON review<br/>Evidence gaps and required retests"]
    REVIEW --> SIGN["Site-owned retest and signed decision"]
```

Deploy the existing CLI and local FastAPI workspace on the partner's workstation or a site-owned Linux host, with Docker for simulation. Start with a partner-owned capture or a single controlled lab run. Agree on the required channels and clocks before the recording is taken. Share the bundle through the customer's approved channel and reproduce the result on a second machine.

The next backend adds one FastAPI service, one PostgreSQL database, one object store, and isolated worker processes. Keep a local file adapter and the existing CLI. Use one deployed organization first. Design tenant-scoped IDs and authorization from the first networked API. Make separate tenant isolation tests a prerequisite for sharing a deployment.

## 3. Robot execution and the telemetry trace

```mermaid
flowchart LR
    GOAL["Mission and ROS 2 action goal"] --> BT["Nav2 behavior tree"]
    BT --> PLAN["Planner and costmap"]
    PLAN --> CMD["Controller and smoother"]
    CMD --> REQ["Software-requested velocity"]
    REQ --> SELECT["Command selector or protective system"]
    SENSOR["Lidar and other site signals"] --> SELECT
    SELECT --> ISSUED["Command toward the drive"]
    ISSUED --> MOTION["Measured motion and drive feedback"]
    GOAL --> REC["MCAP recorder"]
    PLAN --> REC
    REQ --> REC
    SELECT --> REC
    ISSUED --> REC
    SENSOR --> REC
    MOTION --> REC
    CLOCK["Clock and run identity"] --> REC
```

ROS 2 connects the components and carries typed messages and actions. Nav2 accepts navigation goals and uses planners, behavior, and controllers to execute them. Gazebo supplies a simulated robot, environment and sensor data. rosbag2 captures ROS 2 traffic into MCAP, which retains message schemas and message times. The backend reads that recorded evidence. On the simulator, `/verification/applied` is what the selector published toward the bridge. Gazebo motion is a separate observation. On a real robot, confirm the topology with the OEM and obtain actual drive feedback and protective-controller state. [ROS 2 actions](https://docs.ros.org/en/jazzy/Concepts/Basic/About-Actions.html) · [rosbag2 simulation time](https://github.com/ros2/rosbag2/tree/jazzy#simulation-time) · [MCAP specification](https://mcap.dev/spec)

Treat a mission like an agent trace with a clear goal, action edges, and an outcome. The robot also produces continuous feedback, so keep two related forms.

| Record | Proposed fields |
| --- | --- |
| Mission | `tenant_id`, `run_id`, `mission_id`, `scenario_version_id`, `baseline_or_candidate`, `action_goal_id`, event bounds, context digest, outcome |
| Discrete event | `event_id`, type, optional observed `parent_event_id`, component, source clock and timestamp, normalized time interval, raw evidence reference |
| Signal sample | stream ID, frame, units, schema version, optional sequence, source clock and timestamp, captured time, normalized time interval, value, raw evidence reference |
| Attribution | stop episode ID, claimed initiator, selector decision and command evidence, drive feedback evidence, uncertainty, confidence category, alternatives |
| Requirement result | requirement version, applicability, trigger evidence, evaluated interval, verdict, measurement bounds, parameters and exact evidence references |

Record source and capture times separately in signed integer nanoseconds, or decimal strings on JSON interfaces requiring lossless interoperability. Track the source clock and a measured offset and drift model with a valid interval. Represent uncertainty as a time interval. Check gaps, repeated sequence numbers and clock resets before aligning channels. Interpolate physical signals only when a validated measurement model allows it. Define exactly when the mission began and ended. A pre- or post-run fallback sample can bound coverage, while mandatory proof requires traceable in-window evidence.

A stop-source claim requires the selector's decision, the correlated upstream request, the downstream command or drive transition, and motion corroboration appropriate to the requirement. A shared timestamp suggests correlation. Verified causality needs the observed command path and supporting state. Overlapping timing bounds, unknown bypass paths, and missing sequence records yield INDETERMINATE. Keep protocol-generated action relationships distinct from inferred order.


## 4. Uploads and asynchronous work

```mermaid
sequenceDiagram
    actor U as Robot adapter or CI
    participant A as Ingestion API
    participant P as PostgreSQL
    participant O as Object storage
    participant W as Verification worker
    U->>A: Create session with identity and intended artifact
    A->>P: Create scoped session and idempotency record
    A-->>U: Authorized part URLs and expiration
    U->>O: Upload parts directly and resume failed parts
    U->>A: Complete session with part list and manifest
    A->>P: Register uploaded object version and verifier job
    A-->>U: Accepted with status URL
    W->>O: Read exact object version and validate checksum
    W->>P: Seal recording and enqueue evaluation atomically
    U->>A: Read recording and evaluation status
```

The API derives tenant, robot and allowed actions from authenticated identity. Generate a unique staging key, scope each short-lived URL to the intended upload, and store expected size, format and checksum. A retry reuses the upload session when the authenticated principal and request digest match. A conflicting request under the same idempotency key returns 409. Resume from confirmed parts, then verify size, object version, and the declared content digest before the object can feed an evaluation. A multipart ETag alone provides insufficient checksum proof. Expire abandoned multipart uploads and quarantine rejected data under the retention policy. [AWS S3 multipart workflow](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html)

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Leased
    Leased --> Running
    Running --> Publishing
    Publishing --> Succeeded
    Leased --> RetryWait: Lease expires
    Running --> RetryWait: Transient error
    Publishing --> RetryWait: Retryable storage error
    RetryWait --> Queued: Backoff elapsed
    Running --> DeadLetter: Permanent error or retry budget spent
    Publishing --> DeadLetter: Unrecoverable publication error
    Queued --> Cancelled
    Running --> Cancelled: Safe cancellation point
    Succeeded --> [*]
    DeadLetter --> [*]
    Cancelled --> [*]
```

A PostgreSQL-backed queue is sufficient for the first backend. A worker claims one eligible row in a short transaction using `FOR UPDATE SKIP LOCKED`, records a lease and attempt ID, then evaluates outside the transaction. A heartbeat renews the lease. A later attempt gets a new token so a stale worker cannot publish over current work. Build outputs under unique staging keys, verify the object digests, then attach references and mark the job finished in one transaction. Deduplicate final results by the immutable input basis and evaluator version. Treat storage or worker failures as retryable with limits. Treat invalid evidence as a persisted evaluation outcome when the evaluator can classify it. Keep failed attempts for inspection. [PostgreSQL locking and SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE)

Store events such as `recording.verified`, `evaluation.completed`, `retest.required`, and `approval.invalidated` in an outbox in the same transaction as the authoritative state change. An outbox relay retries delivery. Receivers deduplicate by event ID or aggregate ID and version. CI can submit once, poll a status URL or accept an authenticated webhook, and query the exact release gate once complete. The job can succeed at computing a BLOCK.

## 5. Evaluation and comparison

```mermaid
flowchart LR
    PLAN["Pinned policy, fixture and required scenarios"] --> BASE["Baseline trials"]
    PLAN --> CAND["Candidate trials"]
    BASE --> B["Per-run evidence and requirement results"]
    CAND --> C["Per-run evidence and requirement results"]
    B --> PAIR["Pair by scenario, seed and comparable context"]
    C --> PAIR
    PAIR --> REQ["Mandatory requirements and coverage"]
    PAIR --> METRIC["Performance deltas and variation"]
    REQ --> REPORT["Comparison and release evidence"]
    METRIC --> REPORT
```

| Engine | Internal decision |
| --- | --- |
| Behavior | Reconstruct action goals and results. Require causal in-window pose and heading evidence. Score completion, timeout, unexpected termination, and recoveries against the intended outcome. For blocked-path challenges, require evidence that the obstacle actually exercised the policy. |
| Safety | Evaluate each approved rule against applicable and sufficient evidence. Report clearance, stopping distance or response time with units, reference time, geometry model and uncertainty. Dynamic footprint, inter-sample clearance bounds and verified contact evidence are needed where the site procedure depends on them. |
| Stop source | Reconstruct each stop episode from current requests, selector decisions, final commands and measured motion. Separate software and protection. Report ambiguous cases and intervention frequency and duration. A verified intervention can be the correct required outcome under one policy and a regression under another. |
| Performance | Calculate mission times, success rates, travel distance, idle time, recoveries, throughput and variability. Pair comparable trials and retain the failures. Report nuisance stops and protective reliance separately. Energy savings require measured energy with comparable load and duties. |
| Investigation | Build the observed timeline from detection through costmap, planning, command, override and motion. Separate confirmed observations, supported hypotheses and unknowns. A language model can summarize or help search these observations. Deterministic policy code owns mandatory verdicts. |
| Regression | Require matched starting conditions and seeds where applicable. Bind both runtime contexts, scenario version and policy. Include every required trial and show unmatched runs. A speed gain cannot qualify a candidate with a mandatory FAIL or HOLD. |

## 6. Requirement, retest, approval and release

```mermaid
flowchart TD
    E["Evaluation complete or evidence received"] --> V{"Proven mandatory violation<br/>or applicable rejection?"}
    V -->|Yes| B["BLOCK"]
    V -->|No| Q{"All required evidence valid<br/>and all checks satisfied?"}
    Q -->|No| H["HOLD"]
    Q -->|Yes| P{"Required physical checks passed<br/>and approval current?"}
    P -->|No| H
    P -->|Yes| A["PASS for this exact release basis"]
    H -->|New verified evidence| E
    A -->|Relevant input changes| S["New basis and reassessment"]
    B -->|Corrected candidate| S
    S --> E
```

Keep evidence validity (VALID, INCOMPLETE, INVALID), mission outcome (PASS, FAIL, NOT_EVALUATED), requirement outcome (PASS, FAIL, HOLD), physical status (PENDING, PASSED, FAILED), approval (PENDING, APPROVED, REJECTED, STALE), and release (PASS, BLOCK, HOLD) as separate fields. A job status tracks execution. The repository's simulated verdict is a statement about the evaluated captures. The proposed production API authorizes only the exact artifact, scope and basis represented by its release decision.

```mermaid
flowchart LR
    R["Requirement version and applicability"] --> RULE["Approved metric, test and evidence rule"]
    RULE --> SC["Scenario or site procedure version"]
    SC --> RUN["Run and pinned execution context"]
    RUN --> EV["Evidence references<br/>Artifact, topic, sample range"]
    RULE --> RES["Requirement result"]
    EV --> RES
    RES --> TASK["Physical retest when required"]
    TASK --> PHYS["Signed site result"]
    RES --> BAS["Evidence basis"]
    PHYS --> BAS
    BAS --> DEC["Signed reviewer decision and release verdict"]
```

Use relational links from each requirement result to the relevant recording, topic, precise time window or selector sequence, derived measurements and raw digest. Requirement records carry a policy owner, applicability, acceptance rule and evidence conditions. A retest task names the robot, configuration, site, load, setup, procedure, instrumentation, expected records and reviewer. Keep a fixture classification in test and demo evidence. Physical evidence import binds the actual provenance and author of the result. Where the site needs authoritative protection results, independent telemetry and the site-owned procedure establish them.

```mermaid
flowchart LR
    D["Proposed software, parameter, device or site change"] --> M["Resolve old and new execution manifests"]
    M --> I["Consult requirement dependency mappings"]
    I --> AP["Reuse evidence only within approved applicability"]
    I --> NEW["Open affected requirements and retests"]
    AP --> HASH["Compute new basis digest"]
    NEW --> HASH
    HASH --> SAME{"Digest equals signed basis?"}
    SAME -->|Yes| KEEP["Approval applicable within scope"]
    SAME -->|No| STALE["Previous approval stale for new basis"]
    STALE --> REVIEW["Reassess and obtain new signature"]
```

A release context binds the candidate and baseline versions, including software images, firmware, resolved configuration, hardware, environment, policy, scenario partition and evaluator. An evidence basis adds exact recording, normalized artifact, requirement result and physical outcome digests. Keep mappings explicit. Unknown changes trigger engineering review. Reuse conclusions only within documented applicability and preserve the source result. Keep prior approvals immutable and show staleness for the new release.

To approve, lock the release record and compare the current basis with the reviewer's expected basis in the same transaction. Write an immutable decision with user identity, authenticated role, timestamp, decision, comment and signature or approved signature record. A concurrent basis update returns 409 for a stale request. Read the release verdict from a consistent snapshot. A deployment client must present the artifact and expected basis. Bind site and policy into any short-lived authorization response and re-check it at the release boundary.

**Integrity and provenance.** SHA-256 identifies exact bytes. Canonical versioned serialization permits independent reproduction and avoids cross-language differences. A signature authenticates what a trusted key attested to. Provenance connects that signer and artifact to a device, run, version and observation. Object retention prevents or limits later alterations. Truth still depends on the configured source, calibration and procedure. Use a standard canonical scheme or a fully specified version, reject duplicate keys and nonfinite numbers, and serialize nanosecond counts losslessly. Sign manifests and approved basis digests with separate authorized roles. Rotate keys, preserve verifier trust history, and record revocations. [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785) · [AWS KMS signing reference](https://docs.aws.amazon.com/kms/latest/APIReference/API_Sign.html) · [S3 Object Lock](https://docs.aws.amazon.com/AmazonS3/latest/userguide/object-lock-overview.html)


## 7. PostgreSQL system of record

```mermaid
erDiagram
    ORGANIZATION ||--o{ MEMBERSHIP : authorizes
    ORGANIZATION ||--o{ ROBOT : owns
    ORGANIZATION ||--o{ RELEASE_CANDIDATE : owns
    ORGANIZATION ||--o{ ARTIFACT : stores
    ROBOT ||--o{ CONTEXT_VERSION : anchors
    POLICY_VERSION ||--o{ REQUIREMENT_VERSION : defines
    RELEASE_CANDIDATE ||--o{ EVALUATION : requests
    CONTEXT_VERSION ||--o{ RUN : pins
    SCENARIO_VERSION ||--o{ RUN : exercises
    RUN ||--o{ MISSION : contains
    RUN ||--o{ RECORDING : produces
    ARTIFACT ||--o{ RECORDING : backs
    EVALUATION ||--o{ EVALUATION_RUN : includes
    RUN ||--o{ EVALUATION_RUN : participates
    EVALUATION ||--o{ REQUIREMENT_RESULT : produces
    REQUIREMENT_VERSION ||--o{ REQUIREMENT_RESULT : evaluates
    REQUIREMENT_RESULT ||--o{ EVIDENCE_LINK : cites
    ARTIFACT ||--o{ EVIDENCE_LINK : references
    RELEASE_CANDIDATE ||--o{ RETEST : requires
    RETEST ||--o{ PHYSICAL_RESULT : records
    RELEASE_CANDIDATE ||--o{ APPROVAL : reviews
    RELEASE_CANDIDATE ||--o{ RELEASE_VERDICT : decides
    EVALUATION ||--o{ JOB : schedules
```

| Records | Keys and invariants |
| --- | --- |
| Organizations, identities, memberships | Stable subject plus role and scoped resources. Tenant ID belongs in every tenant-owned PK or unique key and corresponding foreign key. |
| Robots, robot models, environments, software builds, configurations | Immutable versions with digests. `context_versions` binds these exact versions, resolved parameters, calibration validity, applicable environment and runtime image references. |
| Policies, requirements, scenarios | Immutable versions and explicit applicability and dependency links. Record held-out access and scope. A new revision creates a new row. |
| Runs, missions, recordings, artifacts | Run points to context and scenario version. Mission stores event boundaries and action IDs. Artifact stores storage key, immutable object version, size, hash, signer and state. Add content-addressed deduplication within a tenant where useful. |
| Evaluations, evaluation runs, comparisons, incidents | Evaluation pins input basis and evaluator. Evaluation-run joins retain baseline and candidate role and repeat. Comparison retains diagnostics and mismatches. Incidents can link to run and evidence references. |
| Requirement results and evidence links | Keep a result per evaluation, requirement, and scope. Evidence links identify artifact, channel, time or sequence range and observation. |
| Retests, physical results, approval, release verdict | Versioned obligations and immutable signed results. Latest view depends on the active basis. Preserve prior verdicts and approval decisions. |
| Jobs, job attempts, outbox, audit | Index runnable jobs by state and schedule. Store retry count, lease and shareable problem code. Uniquely constrain idempotency keys by tenant, principal and operation. Append audit events with assigned sequence. |

PostgreSQL is the system of record for state transitions and relationships. Store raw lidar, video and high-frequency signals as files. Object storage preserves original bytes, large reports and optional derived artifacts. Write Parquet partitions organized by run and signal when mission queries need them. DuckDB can read those files inside an isolated worker or local viewer. Recompute derived data from the immutable inputs with a pinned normalizer. Use a serving analytics database only once cross-run query latency or concurrency warrants it. [DuckDB Parquet documentation](https://duckdb.org/docs/stable/data/parquet/overview)

## 8. Proposed API contracts

These are proposed `/v1` contracts. The current workspace exposes local review and evidence endpoints.

| Endpoint | Contract |
| --- | --- |
| `POST /v1/uploads` | Accept run identity, profile, object size, expected digest and idempotency key. Return upload ID, allowed object operations, expiration and status URL. |
| `POST /v1/uploads/{id}/complete` | Accept verified part identifiers and signed manifest or attestation. Return 202 while schema, checksum and provenance are evaluated. |
| `GET /v1/recordings/{id}` | Return state, per-source data quality, verified artifact references and a machine-readable failure reason. |
| `POST /v1/evaluations` | Accept baseline and candidate context IDs, approved policy version, and scope. Return 202, evaluation ID, selected scenario summary and a status URL. |
| `GET /v1/evaluations/{id}` | Return execution status, trial attempts, requirement results, artifact references and typed reasons when incomplete. |
| `POST /v1/releases/{id}/physical-results` | Register site procedure, trusted recorder evidence, procedure outcome, reviewer identity and expected release basis. |
| `POST /v1/releases/{id}/approvals` | Accept decision, rationale, and expected basis. Authorize the reviewer against scope. Return 409 when the basis advanced. |
| `GET /v1/releases/{id}/gate` | Require the exact artifact, site scope, policy and expected basis. Return a release verdict, evidence state, physical requirements, current approval and report references. |

An illustrative gate response for an incomplete physical evidence set follows. IDs are placeholders.

```json
{
  "releaseId": "rel_example",
  "artifactDigest": "sha256:<candidate>",
  "siteScope": "site_example",
  "evaluationStatus": "SUCCEEDED",
  "simulationVerdict": "PASS",
  "releaseVerdict": "HOLD",
  "evidenceBasisDigest": "sha256:<basis>",
  "violations": [],
  "openRequirements": ["HW-PROTECT-01"],
  "physicalValidation": "PENDING",
  "humanApproval": "PENDING",
  "reportId": "report_example"
}
```

Use problem codes for malformed input, unauthenticated or unauthorized requests, conflicts, and unavailable jobs. A successful HTTP response can contain a release BLOCK or HOLD. Events are notifications. Deployment eligibility is determined by the scoped gate response for the exact artifact.

## 9. Identity, deployment, and operation

```mermaid
flowchart LR
    subgraph Site["Robot site or partner lab"]
        ROB["AMR and local protection"]
        RO["Read-only recorder and local spool"]
        ROB --> RO
    end
    subgraph Backend["Private host or customer cloud"]
        AP["FastAPI service and reviewer UI"]
        PG["Private PostgreSQL"]
        ST["Tenant-scoped object store"]
        WK["Isolated evaluation workers"]
        SW["Isolated simulation workers"]
        AP --> PG
        AP --> ST
        PG --> WK
        PG --> SW
        ST --> WK
        SW --> ST
        WK --> PG
        WK --> ST
    end
    RO -->|authenticated HTTPS| AP
    RO -->|authorized object upload| ST
    CI["Customer CI"] --> AP
    REV["Reviewer through identity provider"] --> AP
```

Users authenticate through an organization-controlled identity provider. Verify token issuer, intended audience and expiry. Map identity to server-side membership. Viewers can inspect assigned evidence. Engineers can prepare releases and submit runs. Reviewers can assess requirements and record physical outcomes. Approvers sign exact releases. Administrators manage org membership, trust policy and keys. Device identities are enrolled and scoped to one organization and assigned robots. CI gets narrowly scoped short-lived credentials. Workers get job-scoped evidence access and a separate service identity. [OpenID Connect token validation](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation)

Enforce isolation across all boundaries. Use tenant-scoped database keys and row-level security with a non-owner application role that lacks bypass permissions. Set tenant context per transaction and reset pooled sessions. Apply authorization to both object reads and presigned URLs. Put tenant identity inside jobs, check ownership on every referenced ID, and scope worker object access to the relevant input and output prefixes. Restrict free-form telemetry queries to approved artifact references. Add automated cross-tenant tests for listing, nested IDs, signed URLs, jobs, exports and caches. Use encrypted transport and storage, separate signer credentials from evaluator credentials, and keep raw evidence and credentials out of logs. [PostgreSQL row-security behavior](https://www.postgresql.org/docs/current/ddl-rowsecurity.html)

Run the initial managed pilot with a single API deployment, a private database, an object store, and a separately deployed worker on Linux containers. Preserve the CLI for offline site use. Bound storage and job concurrency, back up the database and object versions, and rehearse restoring a release bundle. Sandbox untrusted recordings and simulation runs with resource limits and scoped network access. Track queue age, lease expiry, retry rate, invalid evidence by reason, artifact verification time, and API latency. Platform traces link API requests and job attempts. Robot traces remain domain evidence with their own timestamps. [OpenTelemetry traces](https://opentelemetry.io/docs/concepts/signals/traces/)

### Technology choices and when they earn their place

| Technology | Decision and trade-off |
| --- | --- |
| Python, existing evaluator, ROS 2, Nav2, Gazebo, MCAP | Reuse now. Keep ROS libraries inside capture and simulation images where practical. Pin images and recorded evaluator versions for reproducibility. |
| FastAPI, React, TypeScript, Docker | Reuse the reviewer surface and packaging. Add asynchronous API operations around the existing engine. Start on one site or private host. |
| PostgreSQL and a database queue | Add for the hosted workflow. Transactional job state and outbox fit one service. Measure database contention, lease recovery, and operator overhead. |
| S3-compatible storage | Add when large uploads and multiple reviewers need durable access. Verify multipart checksums, versioning, and retention support with the selected provider. |
| Parquet and DuckDB | Add for selective offline or worker queries when repeated MCAP scans become expensive. Preserve raw MCAP and version the conversion. |
| ClickHouse | Consider when many concurrent users require fast cross-robot history queries. Operating an additional system and managing ingestion are real costs. |
| NATS JetStream | Consider when independent consumers need durable fan-out or event replay. Keep idempotent consumers and an outbox even with a broker. [NATS JetStream](https://docs.nats.io/nats-concepts/jetstream) |
| Temporal | Consider when multi-step workflows spend substantial time waiting for humans, retries or callbacks, and recovery logic has become difficult to operate. [Temporal workflows](https://docs.temporal.io/workflows) |
| OIDC, KMS, Object Lock | Use customer identity and managed signing for shared deployments. Match retention to evidence obligations and privacy requirements. Distinguish IAM and retention guarantees of the chosen provider. |
| Kubernetes and edge fleets | Add when deployment count, isolation, or scheduling makes existing containers and manual onboarding insufficient. Only add automatic field collection after confirming telemetry access, resource budgets and outage behavior. |

## 10. Future constrained optimization

```mermaid
flowchart LR
    B["Pinned baseline and approved parameter bounds"] --> C["Generate allowed candidate"]
    C --> T["Evaluate training scenarios"]
    T --> S{"All mandatory checks PASS?"}
    S -->|No| R["Disqualify candidate"]
    S -->|Yes| P["Rank with paired performance metrics"]
    P --> W{"Qualifying improvement?"}
    W -->|No| N["No qualifying improvement"]
    W -->|Yes| F["Freeze winner and evidence digest"]
    F --> H["Evaluate independent held-out scenarios"]
    H --> G{"Held-out requirements satisfied?"}
    G -->|No| R
    G -->|Yes| V["Send to release review and site retests"]
```

The search boundary accepts only explicit numeric allowlists and locked safety requirements. Start with deterministic proposals and ranking. Store the frozen candidate selection and its inputs before requesting held-out results. Keep held-out scenarios outside the search UI and access path where an actual blind trial is required. Treat FAIL, HOLD and INVALID as disqualifying. Define business metrics and confidence expectations before search. A held-out failure ends that qualification cycle. The system can return no qualifying improvement.

## 11. What already exists and where it stops

The design review used Phase 2 commit `2f87bcf` plus the telemetry changes documented below. The complete unit suite passed 73 tests. The hosted and local MCAP bundles provide simulator evidence.

| Capability | Status and support |
| --- | --- |
| Raw recording and replay | **Verified for supplied simulator bundles.** Recorded goal-driven ROS 2 and Nav2 missions through Gazebo and rosbag2. Source and receipt coverage plus exact output regeneration are exercised. [Runner](../examples/navigation/record.sh) · [MCAP reader](../src/amr_stop_gate/recording.py) · [Replay verifier](../src/amr_stop_gate/cli.py) · [Navigation tests](../tests/test_navigation.py) |
| Behavior, simulated protection and performance | **Verified in the demonstrated scenarios.** Distinct timeout, clearance and evidence states. Real recordings include simulated selector decisions and commands toward the drive. Physical runtime attribution remains a pilot dependency. [Navigation evaluator](../src/amr_stop_gate/navigation.py) · [Selector verification](../src/amr_stop_gate/mission_protection.py) · [Controlled stop-source tests](../tests/test_stop_source.py) |
| Telemetry contract | **Implemented and replay-tested.** Per-channel coverage and timestamp bases in simulation. Distributed physical clock alignment and device-normalized trace storage are proposed. [Coverage code](../src/amr_stop_gate/mission_telemetry.py) · [Coverage tests](../tests/test_phase2.py) · [Telemetry contract](architecture.md) |
| Change impact and CI | **Verified for mapped parameters and captured trials.** Tested fallback for unmapped changes and real Actions simulation runs. The current workflow runs both YAML versions on one simulator stack. Comparing separate software, firmware and hardware versions requires expanded orchestration. [Impact analysis](../src/amr_stop_gate/impact.py) · [Retest tests](../tests/test_retest.py) · [GitHub workflow](../.github/workflows/navigation.yml) |
| Reviewer workspace and evidence | **Verified locally.** Local review UI and JSON/HTML replay bundles exist. Filesystem-scoped artifact storage and synchronous upload handlers cover the current deployment. Network ingestion and persistent managed workflow are proposed. [Workspace server](../src/amr_stop_gate/workspace.py) · [Workspace tests](../tests/test_workspace.py) |
| Human approval and physical retests | **Partial.** Local signed ledger, evidence-basis checks, and fixture exclusion are exercised. Current physical import checks declared identity and message presence plus a signed human outcome. Independent hardware provenance and site procedures require real pilot evidence. [Release ledger](../src/amr_stop_gate/release.py) · [Ledger tests](../tests/test_phase2.py) |
| Future optimization | **Interface verified by tests.** Bounds, ranking eligibility and held-out review partitions exist. A real tuned candidate and independently operated blind validation remain future experiments. [Optimization module](../src/amr_stop_gate/optimization.py) · [Ranking tests](../tests/test_phase2.py) |
| Hosted infrastructure | **Proposed.** Tenant-scoped PostgreSQL schema, signed device ingestion, job queue/outbox, immutable storage, fleet analytics, and deployment gate contracts described above. |

### Risks to resolve before making a production claim

1. **Capture trust and actual actuation.** Record the exact deployed image and resolved parameters, calibrate clock uncertainty and motion sensors, and validate the physical source chain. The ROS bridge command and actual drive feedback provide different evidence. Bind the approved policy from a trusted source.
2. **Scenario coverage and interpretation.** Validate obstacle interaction, physical geometry, payload, and comparability. A navigation failure in a blocked-aisle scenario needs evidence that the obstacle caused the intended challenge. A sampled clearance result needs timing and geometric uncertainty appropriate to the site. Keep missing evidence and genuine failures visible.
3. **Evaluation reproducibility.** Independently pin capture and evaluator versions. Test incomplete recordings, changed configuration, invalid attribution, failed missions, approval races, and shared-deployment isolation. Known simulator variation and unverified physical behavior require distinct labels.
4. **Commercial fit.** Confirm which engineer owns the release decision, where work and delays occur, whether the necessary data is accessible, and whether a partner will commit a robot, retest procedure and reviewer. Track time saved and review agreement. A technical demo establishes feasibility for its fixture. Adoption and willingness to pay require customer evidence.

### Recommended order of work

1. **Make the existing evaluator reliable as a component.** Define a versioned input manifest and normalized trace contract. Pin policy and versions, strengthen challenge confirmation and evidence boundaries, and publish typed requirement results with raw references. Keep `amr_stop_gate` and the existing CLI as the evaluation core.
2. **Run one partner pilot.** Start with one controlled stopping run or crossing on one robot and a known change. Obtain read-only recordings, calibration context, matched control cases, an agreed outcome and a qualified reviewer. Compare independent human conclusions to automated outcomes. Exercise PASS, BLOCK and HOLD evidence without changing site thresholds. Record time, missing data, and disagreements.
3. **Build one hosted path after the pilot establishes a need.** Create `service/api` and `service/worker` around existing interfaces, `contracts` for schemas, `adapters/ros2` and `adapters/site` for input, and `migrations` plus deployment configuration. A module per responsibility is enough. Add authenticated ingest, PostgreSQL, object storage and reliable job status in one tenant before offering shared hosting.
4. **Extend assurance from proven patterns.** Add the requirement and evidence applicability history, immutable approval state, backup and restore, retention, and multi-tenant security tests. Expand robot models, sites, and integrations based on actual customer workflows.
5. **Add throughput and optimization when there is evidence to justify them.** Measure cost and test cadence. Keep candidate selection isolated from held-out validation. Select analytics, broker, or workflow infrastructure based on operations and measured load.

The product milestone is a real release decision a partner can reproduce, inspect, and act on. The platform milestone is repeating that process across releases while preserving the evidence and reviewer history.
