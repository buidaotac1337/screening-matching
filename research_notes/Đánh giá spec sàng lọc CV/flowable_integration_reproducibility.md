# Flowable integration, LLM reproducibility/version pinning, and hash-based cache invalidation (state as of Dec 2026)

## Q1. Flowable integration patterns for an external LLM/ML screening service (and current Flowable versions / AI features)

### Takeaway
Flowable's **External Worker Task** (pull model: acquire/lock by topic, then complete, fail with retries, or throw a BPMN error) fits long-running batch CV extraction best. The engine never blocks on the LLM, and the Python service polls jobs over REST. The **HTTP Task** (async, with `requestTimeout`, `failStatusCodes`/`handleStatusCodes` and `failedJobRetryTimeCycle`) fits short, synchronous online search/match calls. The **Event Registry** (Kafka/RabbitMQ/JMS channels) fits decoupled event-driven designs such as "CV uploaded" and "extraction done". The open-source engine line is now **Flowable 8.0.0 (Spring Boot 4, Feb 2026)**. 7.2.0 was the last Spring Boot 3 line. The spec's "Flowable 7.x / Spring Boot 3" assumption may already be out of date. Flowable's agentic AI features are in the commercial **Flowable 2026.1** platform (Work/Design/Hub). I found no evidence that they are in the OSS engine.

### Cited Findings
**External Worker Task (pull pattern)**
- Configure it as a service task with `flowable:type="external-worker"` and a `flowable:topic` (an EL expression is allowed). Workers acquire jobs with `createExternalWorkerJobAcquireBuilder().topic("orderService", Duration.ofMinutes(30)).acquireAndLock(5, "orderWorker-1")`: a 30-minute lock, at most 5 jobs, and the worker ID as owner — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- If the task is `exclusive`, acquiring the job locks the process instance. Only the acquiring worker can `complete()` or throw `.bpmnError("...")`. After completion, the process continues asynchronously in a new transaction — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- Technical failures go through `createExternalWorkerJobFailureBuilder(...).retries(4).retryTimeout(Duration.ofHours(1)).fail()`. If retries are not set, the count drops by 1 each time. At 0 the job moves to the **dead-letter job table** — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- REST "Acquire and Execute" API: `POST /acquire/jobs` takes a topic and a lock duration (example `PT10M`). The per-job operations are `/acquire/jobs/{jobId}/complete`, `/fail`, `/bpmnError` and `/cmmnTerminate` — [apis.io: Flowable Acquire and Execute API](https://apis.io/apis/flowable/flowable-acquire-and-execute-api/) (aggregator, not official docs)
- The REST base path defaults to `/external-job-api`, and the client can change it with `flowable.external.worker.rest.context-path`. `flowable.external.worker.concurrency` sets the number of polling/executing threads. The `@FlowableWorker(topic="...")` annotation is in `org.flowable.client.spring:flowable-external-worker-spring-boot-starter`, latest seen 2.0.0 — [Maven Central starter](https://central.sonatype.com/artifact/org.flowable.client.spring/flowable-external-worker-spring-boot-starter). Official client libraries also exist for Python ([PyPI flowable-external-worker-client](https://pypi.org/project/flowable-external-worker-client)), Go ([pkg.go.dev](https://pkg.go.dev/github.com/flowable/flowable-external-client-golang)) and .NET ([NuGet](https://www.nuget.org/packages/Flowable.ExternalWorkerClient))
- External worker jobs can be restricted to candidate users/groups, and the external system must pass user/group info when querying and acquiring jobs — [Flowable docs: external worker task (CMMN)](https://documentation.flowable.com/latest/model/cmmn/reference/external-worker-task)
- One forum user found that the `/external-job-api` endpoints are exposed by the `flowable-rest` app and was unsure whether the UI image includes them — [Flowable forum](https://forum.flowable.org/t/external-worker-task-via-rest-api-in-flowable-ui-app/7097)
- Flowable 8.0.0 fixed the unlocking of exclusive jobs when an external worker unacquires its jobs — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases)

**HTTP Task (push pattern, synchronous)**
- `requestTimeout` is in milliseconds, and the **default 0 means no timeout**. Connection timeouts are configured in the HTTP client config — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- `failStatusCodes` (e.g. `400, 5XX`) throws a `FlowableException`, so the async job is retried. `handleStatusCodes` throws a `BpmnError` with code `HTTP<status>`, which an error boundary event can catch, and it overrides `failStatusCodes`. `ignoreException` stores the error in `<taskId>ErrorMessage`. `saveResponseVariableAsJson` and `resultVariablePrefix` control how the response is stored. `parallelInSameTransaction` runs the HTTP call on a separate thread so parallel branches can run concurrently — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- The documented example combines `flowable:async="true"` with `<flowable:failedJobRetryTimeCycle>R3/PT5S</flowable:failedJobRetryTimeCycle>` (ISO-8601 repeat: 3 retries, 5 s apart) — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)
- Flowable 7.2.0 added **secure HTTP headers**, which are masked in logs and variables, so the API keys for the LLM service do not leak into process variables — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases)

**Timers / async executor**
- Timers fire only when the async executor is enabled, and the async executor is **disabled by default** in the plain engine config — [Flowable OSS BPMN Constructs](https://www.flowable.com/open-source/docs/bpmn/ch07b-BPMN-Constructs)

**Event Registry (Kafka / RabbitMQ / JMS)**
- The internal, Kafka, RabbitMQ and JMS channel implementations are available in Flowable Open Source. Inbound channels receive events and outbound channels send them — [Flowable Event Registry intro](https://flowable.com/open-source/docs/eventregistry/ch06-EventRegistry-Introduction)
- An inbound channel's event-key detection decides which event definition a message maps to. Correlation parameters can match an incoming event to a specific process instance, for example to trigger a boundary event. A Send Event Task can publish to JMS/Kafka/RabbitMQ — [Flowable blog: business processing from Kafka events](https://www.flowable.com/blog/flowable-business-processing-from-kafka-events/); [Flowable docs: inbound channel](https://documentation.flowable.com/latest/model/event-channel/reference/inbound-channel)
- With Kafka, non-blocking retry and dead-letter behaviour needs extra topics plus the matching channels — [Flowable docs: inbound Kafka channel](https://documentation.flowable.com/latest/reactmodel/event-channel/reference/inbound-channel-kafka)
- Flowable 8.0.0 added event-registry hook points for payload types, and business-status changes on cases/processes now dispatch events — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases)

**Versions (OSS engine)**
- **Flowable 8.0.0** (27 Feb 2026): Spring Framework 7 + Spring Boot 4, Jackson 3 by default (Jackson 2 still available), and **"There is no support for Spring Boot 3 anymore."** — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases); date per [mvnrepository](https://badges.mvnrepository.com/artifact/org.flowable/flowable-app-engine-api/8.0.0/changes)
- **Flowable 7.2.0** (21 Aug 2025): Spring Boot 3.5.4, announced as the last release before 8 — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases); [Flowable forum 7.2.0 release](https://forum.flowable.org/t/flowable-7-2-0-release/12404)
- 7.2.0 does not work on Spring Boot 4 (event-registry auto-config bean-name error) — [Flowable forum](https://forum.flowable.org/t/spring-boot-4-compatible-flowable-8-release-date-existing-flowable-7-2-0-not-working-with-spring-boot-4/12478)
- The engine release notes for 7.2.0 and 8.0.0 mention no AI/agent or OpenTelemetry features — [flowable-engine releases](https://github.com/flowable/flowable-engine/releases)

**Flowable AI features (commercial platform)**
- **Flowable 2026.1** ("Agentic AI, fully orchestrated", blog dated **16 July 2026**) includes:
  - agents as participants in cases and processes, with "agent operations" that have typed inputs and outputs;
  - layered **guardrails** (deterministic checks through LLM policy judges), whose violations the process can handle;
  - **evaluators** that score agent output on each run;
  - an Agent Operations dashboard showing invocations, token usage and cost, duration, tool calls and guardrail violations, broken down per agent and per LLM;
  - **MCP** client support (an MCP tool can run as a service task) and Flowable acting as an MCP server;
  - **document agents** for classification and metadata extraction;
  - open LLM-provider support, including self-hosted/private models, switchable at runtime.

  — [Flowable blog 2026.1](https://www.flowable.com/blog/releases/2026-1)
- **Conflicting date:** one search snippet attributed a 7 January 2026 date to the Flowable blog listing, while the fetched 2026.1 post is dated 16 July 2026 and an Aplyca guide also says 16 July 2026 — [Flowable blog 2026.1](https://www.flowable.com/blog/releases/2026-1); [Aplyca](https://www.aplyca.com/en/blog/flowable-open-source-ai-agents)
- AI-assisted form prefill: document agents propose task-form values from uploaded files, and the user accepts or rejects them — [Flowable 2026.1 What's New: AI form prefill](https://release.flowable.com/2026.1/features/ai-form-prefill/)
- Point releases 2026.1.2 to 2026.1.4 fixed smaller issues, e.g. a 64-character limit on agent tool names, fixed by hashing — [Flowable 2026.1.x release notes](https://documentation.flowable.com/latest/admin/release-notes/2026.1.0-release)

### Inferences
- **Recommended mapping for the screening PoC:**
  - **Batch CV extraction** (minutes per CV on a local llama.cpp/vLLM): use an **External Worker Task** on topic `cv-extraction`. Run a Python worker via `flowable-external-worker-client` with lockDuration > p99 extraction time (e.g. PT10M–PT30M). The worker calls `fail()` with `retries`/`retryTimeout` for infrastructure errors (GPU OOM, timeout) and `bpmnError("EXTRACTION_INVALID")` for business errors (GBNF parse failure after N attempts, unreadable CV). The BPMN routes those to a recruiter user task. This keeps GPU concurrency under the worker's control (`concurrency` = number of GPU slots), not the engine's.
  - **Online search/match** (sub-second, served from the precomputed match cache): use an **async HTTP Task** with an explicit `requestTimeout` (never the default 0), `failStatusCodes="5XX"` plus `failedJobRetryTimeCycle`, and `handleStatusCodes="404,409,422"` mapped to error boundary events.
  - **"New CV uploaded" / "JD changed" triggers**: use **Event Registry** inbound channels, or keep an external cron. Inside Flowable, a timer start event (async executor must be on) can replace cron, which puts schedule visibility in the process engine.
- **Idempotency:** with at-least-once delivery (lock expiry → re-acquire, async retry, Kafka redelivery), every call to the screening service must be idempotent. Use an idempotency key such as `processInstanceId + activityId + cv content_hash + manifest_hash`, and have the service return the cached result for a repeated key. Flowable does not dedupe for you. An external worker whose lock expires mid-run can see its job re-acquired by another worker, and its own `complete()` will then be rejected.
- **Human-in-the-loop:** model recruiter review as a **user task** after extraction/matching. Store `run_id`, `manifest_hash` and the score as process variables so the reviewer's decision is linked to the exact model/prompt version (needed for audit and for later evaluation datasets).
- **Payload contract from Flowable:** pass references (CV document ID / object-store URI, `content_hash`, JD ID, tenant), not raw CV text, in process variables. This keeps the engine DB small and avoids PII in ACT_RU_VARIABLE / history tables.
- Because the existing BPMN system's version is unknown, the integration checklist should ask "Flowable OSS 7.x (Boot 3) vs 8.x (Boot 4) vs commercial 2026.x", since that decides whether native agent/AI tasks exist at all and which client starter/Jackson versions apply.

### Gaps
- I did not fetch the official REST reference for the external-job API, so the exact paths (`/external-job-api/acquire/jobs` vs `/flowable-rest/external-job-api/...`) and JSON fields are confirmed only via an aggregator (apis.io) and the client README excerpt.
- I could not confirm whether any of the 2026.1 agent/AI features are in the open-source engine. The blog does not state licensing.
- Java baseline for Flowable 8.0 (likely 17+, per Spring Boot 4) was not stated in the sources read.
- I found no Flowable-native OpenTelemetry integration in the OSS release notes.

## Q2. Is LLM inference reproducible with a fixed seed and temperature 0 in llama.cpp and vLLM? What should be pinned?

### Takeaway
No, not by default. Temperature 0 and a fixed seed make *sampling* deterministic, but the *logits* change with batch size, KV-cache/prompt-cache state, GPU offload, backend (CUDA/Vulkan/CPU), speculative decoding and hardware. The root cause is the lack of **batch invariance** in kernels (Thinking Machines, Sept 2025). vLLM now has a beta `VLLM_BATCH_INVARIANT=1` mode. I found no equivalent flag for llama.cpp, so reproducibility there depends on pinning batch/ubatch, offload, backend, hardware and cache settings. The spec's manifest should be extended accordingly, and "re-run gives identical IR" should be a tested property, not an assumption.

### Cited Findings
- **Thinking Machines, "Defeating Nondeterminism in LLM Inference"** (Horace He, 10 Sep 2025):
  - The "concurrency + floating point" explanation is incomplete. Typical forward passes are run-to-run deterministic, but most kernels lack **batch invariance**, so server load → batch size → numerics.
  - RMSNorm, matmul and attention must all be made batch-invariant.
  - Qwen3-235B-A22B-Instruct-2507 at temperature 0 produced **80 unique outputs in 1000 completions**. With batch-invariant kernels, all 1000 were identical.
  - Cost on Qwen3-8B (1000 requests): default vLLM 26 s, unoptimized deterministic 55 s, improved attention kernel 42 s.
  - The kernels are released as `batch-invariant-ops`.

  — [Thinking Machines blog](https://thinkingmachines.ai/blog/defeating-nondeterminism-in-llm-inference/)
- **vLLM batch invariance** is enabled with `VLLM_BATCH_INVARIANT=1` (for `vllm serve` and the offline API). It makes output "deterministic and independent of the batch size or the order of requests in a batch".
  - Mechanism: deterministic kernels, with some optimizations disabled (e.g. custom all-reduce under tensor parallelism).
  - It is **beta** (tracked in issue #27433), may reduce performance, and is validated on Llama 3, Qwen2.5/Qwen3, GPT-OSS, DeepSeek, Mistral, Gemma 2, etc.
  - Hardware (latest docs): NVIDIA compute capability ≥ 8.0, AMD MI (gfx90a/942/950), Intel XPU with Triton.
  - Limitation: TP all-reduces whose size is not a multiple of 16 bytes are not covered.
  - The page does not claim cross-hardware bitwise identity.

  — [vLLM docs: batch invariance (latest)](https://docs.vllm.ai/en/latest/features/batch_invariance/)
- Hardware requirements changed between versions: the v0.14.1 docs required NVIDIA CC ≥ 9.0 (Hopper), while later docs say ≥ 8.0. Pin the vLLM version — [vLLM v0.14.1 docs](https://docs.vllm.ai/en/v0.14.1/features/batch_invariance/) vs [latest](https://docs.vllm.ai/en/latest/features/batch_invariance/)
- SGLang identifies varying batch size as the main source of nondeterminism and offers a deterministic-inference mode — [SGLang docs: deterministic inference](https://docs.sglang.io/docs/advanced_features/deterministic_inference)
- **llama.cpp** (findings below are from search snippets; I did not open the threads):
  - Changing batch size changes output, due to rounding — [llama.cpp issue #249](https://github.com/ggml-org/llama.cpp/issues/249)
  - `--n-gpu-layers` changes output even with the same seed. A maintainer says identical results with and without offload are currently not possible, and different GPUs can also differ — [llama.cpp discussion #4020](https://github.com/ggml-org/llama.cpp/discussions/4020)
  - On the server, KV/prompt-cache reuse made the first response differ from later ones, and a fix proposed forcing full re-evaluation when a seed is set. CUDA Flash Attention varies with batch size — [llama.cpp issue #2838](https://github.com/ggml-org/llama.cpp/issues/2838)
  - Output differs across OSes with the same seed — [llama.cpp discussion #2100](https://github.com/ggml-org/llama.cpp/discussions/2100)
  - A Vulkan build with `n_batch=2048` gave different results for identical prompt and seed — [llama.cpp issue #19981](https://github.com/ggml-org/llama.cpp/issues/19981)
  - Speculative decoding on CUDA diverges from the non-speculative greedy baseline, though each rerun is byte-identical — [llama.cpp issue #27407](https://github.com/ggml-org/llama.cpp/issues/27407)
  - MTP (multi-token prediction) kept state between requests, so one request's output depended on the previous request — [llama.cpp issue #26425](https://github.com/ggml-org/llama.cpp/issues/26425)
  - Logits depend on where ubatch boundaries fall, and token-by-token decode differs from batch prefill — [drama_llama issue #126](https://github.com/mdegans/drama_llama/issues/126)
- Temperature 0 makes token selection a pure function of the logits but says nothing about whether the logits are reproducible. Near-tied tokens can flip argmax — [DEV Community explainer](https://dev.to/ji_ai/why-temperature0-still-gives-different-answers-batch-invariance-49h) (secondary source, consistent with Thinking Machines)
- OpenTelemetry GenAI conventions include `gen_ai.prompt.name` and `gen_ai.prompt.version` (conditionally required when a named prompt template is used), plus `gen_ai.request.seed`, `temperature`, `top_p` and `top_k`. These map directly onto the spec's `prompt_version` and the sampling params — [OTel semantic-conventions-genai: client-inference](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/client-inference.md)

### Inferences
- **Fields to add to `configs/manifest.json`** beyond run_id / engine / model_id / model_sha256 / prompt_version / gbnf_sha256 / dataset_seed:
  - **Engine:** exact engine version plus commit (llama.cpp build number *and* git SHA, or vLLM wheel version) and backend (CUDA/Vulkan/Metal/CPU). Add CUDA/driver versions, GPU model and compute capability.
  - **Runtime knobs that change numerics:**
    - llama.cpp: `n_ctx`, `n_batch`, `n_ubatch`, `n_gpu_layers`, `flash_attn`, `cache_prompt`/KV reuse, `n_parallel`/slots, speculative/MTP on/off, threads.
    - vLLM: `VLLM_BATCH_INVARIANT`, tensor-parallel size, `max_num_seqs`, attention backend, prefix caching, dtype/kv-cache dtype.
  - **Model artefacts:** quantization type (e.g. Q4_K_M vs Q8_0, AWQ/GPTQ), the GGUF file hash (already covered by model_sha256), **tokenizer hash**, and **chat template hash**. GGUF embeds a template, but server flags such as `--chat-template`/`--jinja` can override it.
  - **Sampling:** temperature, top_p, top_k, min_p, repeat_penalty, seed, max_tokens and stop sequences, logged as a full sampling-param block, not only the seed.
  - **Pipeline artefacts beyond the LLM:**
    - IR JSON **schema version** (and its hash);
    - **normalization dictionary/taxonomy version** (skill synonyms, title mapping);
    - **embedding model ID + hash** if embeddings are used for retrieval;
    - **scoring weights/config hash**;
    - **matching-code git SHA**;
    - PDF/DOCX parser version (text extraction affects the input bytes the LLM sees).
- **Determinism policy for the spec:**
  - Run extraction with batch size 1 per slot, or with vLLM batch-invariant mode.
  - Disable speculative decoding/MTP, and turn off prompt-cache reuse for audited runs.
  - Pin hardware class.
  - Add a **golden-set regression test**: re-extract N CVs and require byte-identical IR, or else a defined tolerance such as identical normalized fields.
  - If byte-identical output cannot be guaranteed, the IR (not the raw LLM text) must be the system of record, and re-runs must never silently overwrite an approved IR without a new `run_id`.
- GBNF grammar constraints narrow the output space but do not remove logit nondeterminism. Two runs can still produce different *valid* JSON values for the same field.

### Gaps
- I found no official llama.cpp documentation of a "deterministic mode" or a batch-invariant flag as of Dec 2026. The findings above come from issues/discussions, read as search snippets, not full threads.
- I did not verify whether vLLM batch-invariant mode is compatible with guided/structured decoding (xgrammar/outlines), which a JSON-schema extraction would use.
- I have no quantitative data on how often near-tie flips change *extracted fields* (as opposed to free text) in CV extraction.

## Q3. Hash-based incremental recompute: cache keys and dependency graphs

### Takeaway
The spec's "detect hash mismatch and re-run affected parts" should be implemented as a **stage DAG with per-stage cache keys**, the way DVC/build systems do it. Each stage's key = hash(its own input content hashes + the hashes of only the config/params it depends on + code version). Then a change to scoring weights invalidates only `match_cache`, while a prompt/GBNF/model change invalidates `extracted_ir` and everything downstream.

### Cited Findings
- DVC records "the unique signature of each stage run" in `.dvc/cache/runs`. A run whose signature has been seen before can be restored from cache instead of recomputed. The run cache is on by default — [DVC docs: run cache](https://doc.dvc.org/user-guide/pipelines/run-cache)
- `dvc repro` checks stages with the same logic as `dvc status` (changed deps/outs) and updates hashes in `dvc.lock`. Stages with no dependencies or outputs always count as changed. `--downstream` re-runs only the targets and their descendants, and `--force-downstream` forces all descendants of a changed stage. `--no-run-cache` exists for **non-deterministic commands** — [DVC docs: repro](https://doc.dvc.org/command-reference/repro)
- OTel `gen_ai.prompt.version` / `gen_ai.prompt.name` give a standard place to record the prompt version per call, which keeps traces joinable to cache keys — [OTel client-inference](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/client-inference.md)

### Inferences
- **Proposed key scheme** (all SHA-256 over canonical JSON / raw bytes):
  - `text_key = H(raw_cv_content_hash, parser_version)` → extracted text
  - `extract_key = H(text_key, model_sha256, tokenizer/chat_template_hash, prompt_sha256 (not just a version label), gbnf_sha256, ir_schema_version, sampling_params, engine_version+runtime knobs)` → `extracted_ir`
  - `norm_key = H(extract_key, normalization_dict_hash, normalizer_code_sha)` → normalized IR
  - `jd_key` → the same chain for JDs
  - `match_key = H(norm_key(cv), norm_key(jd), scoring_weights_hash, matcher_code_sha, embedding_model_hash)` → `match_cache`
- **Store `prompt_sha256`, not only the human `prompt_version`.** A version label can be forgotten when a prompt is edited. Content hashing catches every edit.
- Store each key as a column next to the row (`extracted_ir.extract_key`, `match_cache.match_key`). Invalidation then becomes a set-difference query: "rows whose stored key ≠ key computed from the current manifest". The cron recomputes only those rows. This replaces the spec's vague "detects hash mismatch".
- **Avoid a single monolithic `manifest_hash` as the cache key.** It would invalidate extraction when only scoring weights change, which is exactly what the spec wants to avoid. Keep per-stage sub-manifests.
- Because LLM extraction is non-deterministic (Q2), treat it like DVC's `--no-run-cache` case in reverse:
  - Cache hits on `extract_key` must **reuse** the stored IR, never re-generate it.
  - A forced re-extract must create a new `run_id`/version row and keep the old one, so the recruiter decisions made on the old IR stay auditable.
- **Cron vs event-driven:** with per-row keys, the cron can be a cheap "find stale rows" scan, plus event triggers (new CV / new JD / config change) via Flowable event registry or a queue. A config change then triggers a targeted backfill rather than waiting for the next cron tick.

### Gaps
- I did not fetch DVC's `dvc.yaml`/`dvc.lock` reference, which documents granular `params` key tracking (only the listed param keys affect a stage), nor Bazel/Nix content-addressable cache docs. The per-key-params claim is therefore not directly cited here.
- I found no published standard specifically for LLM-pipeline cache-key design. The scheme above is an inference.

## Q4. Recommended telemetry.jsonl fields per request (aligned to OpenTelemetry GenAI conventions)

### Takeaway
Model the `telemetry.jsonl` records on the **OpenTelemetry GenAI client-inference span**: `gen_ai.operation.name`, `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.request.seed`/temperature/top_p/top_k/max_tokens, `gen_ai.prompt.name`/`version`, `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens`/`output_tokens`, `error.type`, `server.address`. Then add project-specific reproducibility and lineage fields. The GenAI conventions are still "Development" status (not stable), so pin the semconv version you emit.

### Cited Findings
- **Required attributes:** `gen_ai.operation.name`, `gen_ai.provider.name`.
- **Conditionally required:** `error.type` (on error), `gen_ai.conversation.id`, `gen_ai.output.type` (when an output format is requested), `gen_ai.prompt.name`, `gen_ai.prompt.version`, `gen_ai.request.model`, `gen_ai.request.seed` (if a seed is sent), `gen_ai.request.top_k`, `gen_ai.request.stream`, `server.port`.
- **Recommended:**
  - request: `gen_ai.request.temperature`, `top_p`, `max_tokens`, `frequency_penalty`, `presence_penalty`, `stop_sequences`;
  - response: `gen_ai.response.id`, `response.model`, `response.finish_reasons`;
  - tokens: `gen_ai.usage.input_tokens`, `output_tokens`, `cache_read.input_tokens`, `cache_write.input_tokens`, `reasoning.output_tokens`;
  - `server.address`.
- **Opt-in (sensitive):** `gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`, `gen_ai.prompt.variables`, plus `*_ref` variants that point to externally stored content.

  — [OTel semantic-conventions-genai: client-inference](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/client-inference.md)
- Span name is `{gen_ai.operation.name} {gen_ai.request.model}` and kind is `CLIENT`. All `gen_ai.*` attributes are **Development** status, while `error.type`, `server.address` and `server.port` are Stable — [OTel client-inference](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/client-inference.md)
- Metrics in the current repo are `gen_ai.client.inference.duration` (histogram, s), `gen_ai.client.inference.time_to_first_chunk`, `time_per_output_chunk`, and token metrics `gen_ai.client.inference.usage.input_tokens`/`output_tokens`. The older names (`gen_ai.client.token.usage`, `gen_ai.client.operation.duration`) do not appear in this document — [OTel client-inference](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/client-inference.md)
- **Older info:** GenAI attributes have moved out of the main semconv registry into the separate `semantic-conventions-genai` repository. Instrumentations on v1.36.0 or earlier SHOULD NOT change the conventions they emit by default, and `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` opts into the newer ones — [OTel GenAI attribute registry](https://opentelemetry.io/docs/specs/semconv/registry/attributes/gen-ai/); [semantic-conventions-genai repo](https://github.com/open-telemetry/semantic-conventions-genai); [Datadog OTel instrumentation](https://docs.datadoghq.com/llm_observability/instrumentation/otel_instrumentation/?tab=python)
- Agent/framework span conventions extend and override the inference span conventions — [OTel GenAI agent spans](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-agent-spans/)
- Flowable 2026.1's Agent Operations dashboard tracks invocations, token usage/cost, duration, tool calls and guardrail violations per agent and per LLM. These are the same dimensions worth logging in a self-built telemetry file — [Flowable blog 2026.1](https://www.flowable.com/blog/releases/2026-1)

### Inferences
- **Suggested `telemetry.jsonl` record (one line per LLM call):**
  - **Correlation:** `ts_start`, `ts_end`, `trace_id`, `span_id`, `run_id`, `stage` (extract|normalize|match), `flowable.process_instance_id`, `flowable.activity_id`/`job_id`, `idempotency_key`, `attempt` (retry count)
  - **Input lineage:** `doc_type` (cv|jd), `doc_id`, `content_hash`, `parser_version`, `stage_cache_key`, `cache_hit` (bool)
  - **OTel GenAI:** `gen_ai.operation.name` (`chat`/`text_completion`), `gen_ai.provider.name` (e.g. `llama.cpp`/`vllm`, a custom value), `gen_ai.request.model`, `gen_ai.response.model`, `gen_ai.prompt.name`, `gen_ai.prompt.version`, `gen_ai.request.seed`/`temperature`/`top_p`/`top_k`/`max_tokens`, `gen_ai.output.type` (`json`), `gen_ai.response.finish_reasons`, `gen_ai.usage.input_tokens`/`output_tokens`/`cache_read.input_tokens`, `server.address`, `error.type`
  - **Reproducibility:** `model_sha256`, `prompt_sha256`, `gbnf_sha256`, `ir_schema_version`, `chat_template_sha256`, `engine` + `engine_version` + `engine_commit`, `backend`, `gpu_model`, `driver/cuda`, `n_batch`/`n_ubatch`/`n_gpu_layers`/`flash_attn`/`batch_invariant`, `manifest_sha256`
  - **Output:** `output_sha256` (hash of the raw LLM output, to detect drift across re-runs without storing PII), `grammar_valid` (bool), `schema_valid` (bool), `retries_for_validation`, `latency_ms`, `ttft_ms`, `tokens_per_s`
  - **Privacy:** do **not** log CV text or messages by default, following OTel's opt-in for `gen_ai.input/output.messages`. Use `*_ref` pointers to an access-controlled store if needed.
- Emitting real OTel spans (OTLP) in addition to JSONL lets the same data flow into Langfuse/MLflow/Datadog-style backends later without schema changes. The JSONL is a local exporter.

### Gaps
- I did not fetch MLflow Tracing or Langfuse docs in this pass, so their specific field names and OTel compatibility are not cited here.
- The OTel GenAI conventions are still in Development, so attribute names may change again. Re-verify before freezing the schema.
