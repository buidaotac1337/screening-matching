# SLM structured extraction for CV/JD parsing: grammar-constrained decoding and KV/prefix caching (state as of Dec 2026)

Scope: assess the spec's offline ingestion layer ("SLM + GBNF + KV-Cache", Qwen2.5-3B-Instruct-Q4_K_M.gguf on llama.cpp or vLLM) and its benchmark metrics (TTFT, TPOT, CV/min, KV-cache hit rate, cached/uncached input tokens, output tokens per 1,000 CVs, schema validity rate).

Research budget note: about 18 tool calls. Several items (realistic tok/s numbers, per-model Vietnamese scores, vLLM GGUF maturity) were not verified in this session and are listed under Gaps. Do not cite them as facts.

---

## 1. llama.cpp GBNF / json_schema vs vLLM structured outputs: maturity, overhead, pitfalls, recommended usage

### Takeaway
Both engines enforce JSON Schema natively. llama.cpp converts the schema to GBNF, or to LLGuidance if built with it. vLLM uses `structured_outputs` / `response_format` with an `auto` backend chosen among xgrammar, guidance (llguidance) and outlines. llama.cpp's built-in converter silently drops unsupported schema keywords, and its backtracking grammar engine is the slowest of the options. Keep the schema flat and simple, validate the generated grammar, and prefer the LLGuidance build if grammar overhead shows up in TPOT.

### Cited Findings
**llama.cpp**
- Request fields are `json_schema` and `grammar` (default: none). The CLI equivalents are `-j/--json-schema`, `-jf/--json-schema-file`, `--grammar`, `--grammar-file`. — [llama.cpp server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- llama-server accepts the schema through the `json_schema` or `response_format` body fields. The schema only constrains output and is not injected into the prompt, so the prompt must still describe the structure (tool calling is the exception). — [llama.cpp grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- Unsupported JSON-Schema features are ignored without warning. The docs recommend running the Python converter to surface warnings and testing with `llama-gbnf-validator`. Unsupported: `patternProperties`, `prefixItems` (broken; `items` works), `uniqueItems`, `contains`/`minContains`, `$anchor`, `not`, `if/then/else`, `dependentSchemas`. `properties` cannot be mixed with `anyOf`/`oneOf` in the same type. Nested `$ref`s are broken, and remote `$ref`s are unsupported in C++. `minimum`/`maximum` work only for `integer`, not `number`. `pattern` must start with `^` and end with `$`. There is no `uri`/`email` format. — [grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- `additionalProperties` defaults to `false`. Setting it `true` may produce keys containing unescaped newlines. `minLength`/`maxLength` become repetition bounds such as `char{1,100}`. — [grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- Whitespace in generated grammars is capped: `space` is nothing, one space, or a newline followed by `[ \t]{0,20}`. This limits but does not eliminate whitespace tokens. — [grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- Performance gotcha: writing an optional `x?` repeated N times can make sampling extremely slow. Use `x{0,N}` instead (see issue #4218). — [grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- Token-boundary rules: token rules match only at token starts, tokens used by token rules are excluded from character rules, and token strings must tokenize to exactly one token. — [grammars/README](https://raw.githubusercontent.com/ggml-org/llama.cpp/HEAD/grammars/README.md)
- Anecdotal reports of large grammar slowdowns, such as Llama 3 under grammar in KoboldCpp, and a resampling fix giving about 2x faster inference with Phi-2. Both are user reports, not benchmarks. — [HF discussion](https://huggingface.co/meta-llama/Meta-Llama-3-8B/discussions/110); [ochafik gist](https://gist.github.com/ochafik/56733ecd349874fd66cedcfdfa619e9c)
- LLGuidance was merged into llama.cpp in build b4613 and is enabled with cmake `-DLLAMA_LLGUIDANCE=ON`. The llguidance authors describe llama.cpp's native grammar engine as "significantly slower" because it uses a backtracking parser without a lexer. — [llguidance repo](https://github.com/guidance-ai/llguidance)

**vLLM**
- Backends are xgrammar, guidance (llguidance) and outlines. The default is `auto`, which picks per request, and can be overridden with `--structured-outputs-config.backend`. lm-format-enforcer was removed in v0.35.0. — [vLLM structured outputs docs](https://docs.vllm.ai/en/latest/features/structured_outputs.html)
- Recommended API: `response_format={"type":"json_schema","json_schema":{name, schema}}`, or `extra_body={"structured_outputs":{"json": schema}}`. Offline use takes `StructuredOutputsParams(json=...)`. The old `guided_json` / `guided_decoding_backend` fields were removed in v0.12.0, and `guided_whitespace_pattern` became `whitespace_pattern`. Backends use Rust-style regex, so existing patterns need re-validation. — [vLLM structured outputs docs](https://docs.vllm.ai/en/latest/features/structured_outputs.html)
- With reasoning models, run with `--reasoning-parser`. Constraints activate after the reasoning-end marker. For some models (Qwen3 Coder, v0.11.2+), structured outputs inside reasoning need `--structured-outputs-config.enable_in_reasoning=True`. — [vLLM structured outputs docs](https://docs.vllm.ai/en/latest/features/structured_outputs.html)
- An xgrammar slowdown was traced to how its analyzer handled a whitespace rule, so the "grammar is CPU-bound" issue also occurs in vLLM. — [vLLM forum: Grammar CPU bound performance](https://discuss.vllm.ai/t/grammar-cpu-bound-performance/372)

**Backend speed (vendor claims)**
- llguidance: about 50 μs CPU per token mask for a 128k tokenizer, with negligible startup. Its JSONSchemaBench average is under 50 μs, with under 1% of masks above 1 ms and none above 30 ms. XGrammar precomputation "can take seconds or minutes", and masks reach tens to hundreds of ms when precomputation does not fit. Outlines precomputes masks for all states, which costs startup time and memory. llguidance is integrated in vLLM (v0.8.2, Mar 2025), SGLang (v0.4.4) and llama.cpp (b4613), and powers OpenAI Structured Outputs. — [llguidance repo](https://github.com/guidance-ai/llguidance). These claims come from the llguidance authors, not an independent source.
- JSONSchemaBench (10K real-world schemas; frameworks Guidance, Outlines, llama.cpp, XGrammar, OpenAI, Gemini; ICML 2025): the best framework supports about twice as many schemas as the worst. Constrained decoding can speed generation by up to about 50% versus unconstrained, and improves downstream tasks by up to 4%. — [arXiv 2501.10868](https://arxiv.org/abs/2501.10868); [ICML 2025](https://icml.cc/virtual/2025/51849)

### Inferences
- "Schema validity rate (JSON parses without retry)" is close to meaningless under grammar enforcement. It will be about 100% by construction, except for (a) truncation at `max_tokens` and (b) schema keywords silently dropped by llama.cpp's converter, which yield JSON that parses but is semantically invalid. Replace it with: truncation rate (finish_reason == "length"), JSON-Schema validation pass rate checked by a real validator (jsonschema/Pydantic) after generation, and field-level accuracy/F1 against gold labels.
- Because llama.cpp drops unsupported keywords silently, the spec should pin the schema to a supported subset: flat objects, `enum`, `integer` bounds, no `anyOf` mixed with `properties`, no nested `$ref`. Add a CI step that converts the schema and runs `llama-gbnf-validator`.
- Benchmark arm (2) bundles three changes: structural input, GBNF, and KV-cache. Without ablations, the benchmark cannot attribute gains. Split into: (a) grammar on/off with identical prompt, (b) prefix cache on/off with identical prompt, (c) prompt format verbose vs compact.
- Report grammar overhead explicitly as the TPOT delta, constrained minus unconstrained, at the same prompt. On llama.cpp, also test the LLGuidance build.

### Gaps
- No independent, current (late-2026) numbers comparing llama.cpp native GBNF versus llguidance versus xgrammar on the same small model. The MaskBench numbers in the JSONSchemaBench repo were not retrieved.
- No documented recursion limits were found for llama.cpp grammars. The README does not cover recursion.
- Whether vLLM still exposes a `disable-any-whitespace` style option, or only `whitespace_pattern`, was not confirmed. The docs page fetched mentions only `whitespace_pattern`.

---

## 2. Does constrained decoding hurt extraction/reasoning quality for small models? Mitigations

### Takeaway
The evidence is mixed and depends on methodology. "Let Me Speak Freely?" (EMNLP 2024 Industry) reported degradation under strict format constraints. A detailed rebuttal from dottxt found prompt and parsing flaws, and with corrected prompts showed structured generation matching or beating free text on Llama-3-8B. JSONSchemaBench reports small gains. For extraction (not multi-step reasoning), constraint-induced harm is less of a concern than prompt and schema design. The strongest small-model resume-parsing evidence uses fine-tuned SLMs plus grounding/pointers, not constrained decoding.

### Cited Findings
- Tam et al., "Let Me Speak Freely?" (arXiv 2408.02442, Aug 2024; EMNLP 2024 Industry): reports a significant decline in reasoning under format restrictions, with stricter constraints degrading more. JSON-mode performed worst in most reasoning cases. Answers were extracted with an LLM parser. — [arXiv 2408.02442](https://arxiv.org/abs/2408.02442v2); [ACL Anthology](https://aclanthology.org/2024.emnlp-industry.91)
- dottxt rebuttal ("Say What You Mean", undated, post-2024) found these flaws: the NL and JSON conditions used different prompts; the JSON prompt never specified JSON or a schema; JSON-mode was conflated with structured generation; and the one-shot example did not match the task. The "perfect" claude-3-haiku parser scored 0.57 on Last Letter versus 0.61 for a hand-written regex. With Llama-3-8B-Instruct, unstructured vs structured accuracy was GSM8K 0.77 vs 0.78, Last Letter 0.73 vs 0.77, and Shuffled Objects 0.41 vs 0.44. — [dottxt blog](https://blog.dottxt.ai/say-what-you-mean.html)
- dottxt's recommendations: identical prompts across conditions; the model's chat template; a one-shot example matching the target structure and input size; the schema stated explicitly in the prompt; and a **reasoning field placed before the answer field**. — [dottxt blog](https://blog.dottxt.ai/say-what-you-mean.html)
- JSONSchemaBench: constrained decoding consistently improved downstream tasks by up to 4%, even on GSM8K. — [arXiv 2501.10868](https://arxiv.org/abs/2501.10868)
- Resume-specific counter-evidence: the layout-aware resume pipeline paper (arXiv 2510.09722, Oct 2025, preprint) deliberately did not use JSON-constrained decoding, saying it "often compromise[s]" parsing ability. It used prompt-only JSON plus find("{")/rfind("}") extraction. — [arXiv 2510.09722](https://arxiv.org/html/2510.09722v1)

### Inferences
- For CV extraction, the main risks are hallucinated or paraphrased values and omissions, not reasoning collapse. Grammar guarantees syntax, not faithfulness. The spec needs a grounding check: every extracted string (company, title, skill, school) must appear in, or be fuzzy-matched to, the source text, and the rate of ungrounded values should be reported.
- Mitigations to put in the spec: (1) put the schema in the prompt as well as the grammar, since llama.cpp does not inject it; (2) order fields so evidence comes before derived judgements (e.g., `raw_dates` before `total_years_experience`), or compute derived fields in code; (3) keep the schema minimal, because each optional or array field increases grammar states and output tokens; (4) for Qwen3/3.5 models, disable thinking for extraction rather than mixing thinking with grammar.
- An "allow a reasoning field" mitigation matters for derived judgements like seniority or skill-level inference. It matters little for copy-out extraction, and it inflates output tokens, which the spec counts.

### Gaps
- No peer-reviewed 2025–2026 follow-up specifically measuring constrained vs unconstrained **extraction** accuracy on small (≤4B) models was found in this session.
- No study of constrained decoding on Vietnamese text (diacritics and token-boundary effects) was found.

---

## 3. Prefix caching mechanics, measuring "KV-cache hit rate", prompt layout, and whether the metric is meaningful

### Takeaway
Both engines reuse the KV of a shared token prefix automatically: llama.cpp per slot via `cache_prompt` (default on), vLLM across all requests via block hashing (default on in V1). The hit rate is bounded by static_prefix / (static_prefix + CV_tokens), so it is determined by prompt layout, not system quality. With a 500-token static prefix and a 1,000-token CV it can never exceed about 33%. Report absolute uncached prefill tokens and prefill time per CV instead, and keep hit rate only as a sanity check that caching works.

### Cited Findings
**llama.cpp**
- `--cache-prompt` and the request field `cache_prompt` default to enabled: "Re-use KV cache from a previous request if possible." The README warns this "can cause nondeterministic results", because logits are not bit-identical across batch sizes (prompt processing vs generation). — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- `--cache-reuse N` / request `n_cache_reuse` (default 0, disabled) sets the minimum chunk size for reusing non-prefix cache chunks via KV shifting. — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- Slots and batching: `-np/--parallel N` (default -1 = auto); `-cb/--cont-batching` (default on); `-kvu/--kv-unified` (a single KV buffer shared by all sequences, default on when slot count is auto); `--slot-save-path` saves a slot's KV to disk; `-cram/--cache-ram N` (default 8192 MiB) is a prompt-cache size, with `--cache-idle-slots` requiring cache-ram; `--ctx-checkpoints` (default 32 per slot). — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- Measurement: the response `timings` object has `cache_n` (prompt tokens served from cache) and `prompt_n` (prompt tokens actually processed). Both default to -1 in the result struct. Server tests assert `timings.prompt_n`. — [llama.cpp server-context.cpp (mirror)](https://huggingface.co/OpenTransformer/llama.cpp-prismml/blob/main/tools/server/server-context.cpp); [Debian test_completion.py](https://sources.debian.org/src/llama.cpp/8064%2Bdfsg-2/tools/server/tests/unit/test_completion.py). The README also documents `tokens_cached`/`tokens_evaluated` and a streaming `prompt_progress` with `total`, `cache`, `processed`, `time_ms` (request `return_progress`). — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- `/metrics` (Prometheus) is off by default and enabled with `--metrics`. — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)

**vLLM**
- Automatic prefix caching: each KV block's hash chains the parent block hash, the block's tokens, and extra keys (LoRA ID, multimodal hash, cache salt). **Only full blocks are cached**: a request matching 2 of 4 tokens in its third block hits only the first two blocks. Eviction is LRU. The default hash is `sha256` since v0.11 (`--prefix-caching-hash-algo`). — [vLLM prefix caching design](https://docs.vllm.ai/en/latest/design/prefix_caching.html)
- Prefix caching has "zero overhead" in V1 and is "on by default". — [vLLM metrics design](https://docs.vllm.ai/en/latest/design/metrics.html)
- Metrics: `vllm:prefix_cache_queries` and `vllm:prefix_cache_hits` are counters, described as counted in tokens. Hit rate = `rate(hits)/rate(queries)`. The logging section describes a block-based hit rate over the last 1k block queries, so the unit differs between the two and should be verified on your version. — [vLLM metrics design](https://docs.vllm.ai/en/latest/design/metrics.html)

### Inferences
- **Recommended prompt layout:** [system instructions] → [schema description] → [few-shot example(s)] → [CV text] → [assistant turn start]. Everything before the CV must be byte-identical across requests: no timestamps, request IDs or per-CV variables in the system prompt, and a fixed chat template. In vLLM only whole blocks are reused, so the shared prefix effectively rounds down to a multiple of the block size.
- **The hit rate is dominated by CV length.** If P = static prefix tokens and C = CV tokens, the maximum hit rate is P/(P+C). Raising it by lengthening the few-shot prefix "improves" the metric while increasing attention cost per decoded token. Recommended replacements: `input_tokens_uncached_per_CV` (= Σprompt_n / N on llama.cpp), prefill ms per CV, and TTFT with cache on vs off at the same prompt. Keep hit rate as a correctness check: it should approach P/(P+C) after the first request.
- llama.cpp computation: hit_rate = Σcache_n / Σ(cache_n + prompt_n) over all requests. In vLLM, use the delta of `vllm:prefix_cache_hits` / `vllm:prefix_cache_queries` over the run window, scraped before and after.
- llama.cpp with `--parallel N`: the first request on each slot pays the full prefix, unless `--cache-ram` or a unified KV lets slots share. Expect N cold misses per run, so warm up before measuring. `--slot-save-path` plus slot restore can persist a precomputed system-prefix KV across server restarts. That fits an "offline ingestion" job but is a niche optimization.
- Because `cache_prompt` can change outputs (nondeterminism), fix temperature = 0 when comparing cached vs uncached arms, and report extraction-accuracy deltas, not just speed.
- **Hybrid-attention models.** Newer candidates like Qwen3.5 small use Gated DeltaNet linear attention (see §5). Their reusable state is a recurrent state rather than per-token KV, and prefix reuse depends on engine support (llama.cpp's `--ctx-checkpoints` exists for such cases). Verify that prefix caching actually reports hits for the chosen model and engine before committing to the "KV-cache" claim.

### Gaps
- Exact per-request vLLM field for cached tokens (e.g., `usage.prompt_tokens_details.cached_tokens` and whether it needs a flag such as `--enable-prompt-tokens-details`) was not verified in this session.
- vLLM's default KV block size for the current release was not confirmed (the doc example uses 4).
- llama.cpp `/metrics` metric names were not retrieved.

---

## 4. TTFT/TPOT definitions, measuring tools, realistic numbers for 3B Q4

### Takeaway
Use vLLM's definitions: TTFT = time to the first output token; TPOT = (e2e − TTFT)/(output_tokens − 1); inter-token latency (ITL) is a different quantity. For an offline batch-ingestion job, the decisive metrics are throughput (CVs/min at a given concurrency) and total tokens per CV. TTFT/TPOT are secondary, interactive-serving metrics. No sourced realistic numbers for 3B Q4 on consumer hardware were obtained.

### Cited Findings
- vLLM Prometheus: `vllm:time_to_first_token_seconds`; `vllm:request_time_per_output_token_seconds` = (e2e − TTFT)/(output tokens − 1), recorded as 0 for ≤1 output token; `vllm:inter_token_latency_seconds` (gap between streamed outputs, ≠ TPOT when outputs batch multiple tokens); `vllm:e2e_request_latency_seconds`; `vllm:prompt_tokens_total`, `vllm:generation_tokens_total`, `vllm:request_prompt_tokens`, `vllm:request_generation_tokens`. — [vLLM metrics design](https://docs.vllm.ai/en/latest/design/metrics.html)
- llama.cpp responses carry a `timings` object (prompt and predicted speeds, e.g. `predicted_per_second`). `timings_per_token` adds per-token speed info. — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- llama.cpp ships `scripts/server-bench.py`, a load-testing script for llama-server. — [Debian source server-bench.py](https://sources.debian.org/src/llama.cpp/6641%2Bdfsg-1/scripts/server-bench.py)
- Reference throughput from an industrial resume pipeline: 240–300 resumes/min (4–5 QPS), 1.54 s mean latency per resume, with a fine-tuned Qwen3-0.6B, three parallel sub-prompts, and pointer outputs. Serving hardware was not disclosed. — [arXiv 2510.09722](https://arxiv.org/html/2510.09722v1)

### Inferences
- In extraction, output tokens dominate latency. A full CV JSON is often hundreds of tokens, decoded serially at TPOT each, while prefill of 300–1,500 tokens is parallel and fast on GPU. Reducing output tokens matters more than prefix caching on GPU: use short keys, omit empty fields, and use line-index pointers instead of copying long text, as 2510.09722 does. On CPU-only, prefill is slow, so prefix caching matters more there.
- Report TTFT at p50/p95 and throughput at fixed concurrency levels (1, 4, 8, 16), with temperature 0 and the same max_tokens. Always state hardware, engine version and build flags (CUDA/Metal/CPU, LLGuidance on/off).
- "Software cache online search" (arm 3) measures a different thing (lookup latency) and should not share a table with model-inference latency unless the unit of work (one CV processed end-to-end) is the same.

### Gaps
- No sourced numbers for Qwen2.5-3B Q4_K_M (or Qwen3/3.5 4B) prefill/decode tok/s on a specific consumer GPU (e.g., RTX 3060/4060/4090) or CPU. Run `llama-bench` (pp512/tg128) on the target hardware rather than relying on published numbers.
- Current status and CLI of vLLM `benchmark_serving` (now `vllm bench serve`?), guidellm and NVIDIA genai-perf were not verified in this session.

---

## 5. Is Qwen2.5-3B still the right pick in late 2026? Newer SLMs, Vietnamese support, resume-parsing benchmarks

### Takeaway
No. Qwen2.5-3B (2024) is two generations old. Qwen3 (2025) and the Qwen3.5 small series (0.8B/2B/4B/9B, Apache-2.0, released ~Feb–Mar 2026) supersede it. Qwen3.5 claims 201 languages and has much stronger multilingual scores, but it has thinking on by default and a hybrid linear-attention architecture that affects caching and engine support. The best resume-parsing evidence comes from task-specific fine-tuning: a Qwen3-0.6B SFT beat zero-shot Qwen3-4B and matched frontier models. That suggests the spec should plan a small fine-tune on labelled CVs rather than rely on prompting a 3B model.

### Cited Findings
**Newer models**
- Qwen3.5 small: dense 0.8B, 2B, 4B and 9B, open-weight Apache-2.0, released Mar 2, 2026 (per press), with base versions. — [VentureBeat](https://venturebeat.com/technology/alibabas-small-open-source-qwen3-5-9b-beats-openais-gpt-oss-120b-and-can-run); [Artificial Analysis (Mar 5, 2026)](https://artificialanalysis.ai/de/articles/qwen3-5-small-models). The HF card citation says "February 2026". — [Qwen/Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B)
- Qwen3.5-4B: hybrid Gated DeltaNet (linear attention) plus Gated Attention, with a vision encoder; 32 layers; 262,144 native context; claims "201 languages and dialects" (Vietnamese not explicitly named on the card). Thinking is **on by default** and is disabled via `chat_template_kwargs: {"enable_thinking": false}`; `/think` and `/nothink` soft switches are not supported. vLLM/SGLang required main/nightly builds at card time. Instruct (non-thinking) sampling: temp 0.7, top_p 0.8, top_k 20, presence_penalty 1.5. — [Qwen/Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B)
- Qwen3.5-4B / 9B multilingual: MMMLU 76.1 / 81.2; MMLU-ProX (29 languages) 71.5 / 76.3; INCLUDE 71.0 / 75.6; WMT24++ (55 languages) 66.6 / 72.6. — [Qwen/Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B)
- In 4-bit, Qwen3.5-9B needs about 6 GB and 4B about 3 GB; 2B/0.8B are under 2 GB. Artificial Analysis notes high token usage and high hallucination rates for the 4B/9B. — [Artificial Analysis](https://artificialanalysis.ai/de/articles/qwen3-5-small-models)

**Vietnamese**
- VMLU (ACL 2025) is the main Vietnamese LLM benchmark toolkit (general knowledge, reading comprehension, reasoning). Its paper evaluated Llama-3, Qwen2.5 and GPT-4, not Qwen3 or Gemma 3. — [ACL 2025 VMLU](https://aclanthology.org/2025.acl-long.563)
- Recent Vietnamese SLM work builds on Qwen3 backbones: Qwen3-4B for legal reasoning, and Qwen3-1.7B for elementary math (arXiv 2604.17794, 2026), which reports a gap between latent knowledge and output formatting. — [arXiv 2604.17794](https://arxiv.org/abs/2604.17794)

**Resume parsing benchmarks and small-model accuracy**
- Layout-aware resume IE (arXiv 2510.09722, Alibaba, Oct 2025, preprint). Field-averaged accuracy on RealResume (mixed EN/ZH, 100-CV test): Qwen3-4B zero-shot in pipeline 0.861 (F1 0.869, 6.85 s); Qwen3-14B 0.914; Qwen3-0.6B base 0.589; **Qwen3-0.6B-SFT 0.961 (F1 0.964, 1.54 s)**; Claude-4 in pipeline 0.948 (4.62 s); naive Claude-4 on raw OCR text 0.896. The pipeline's components: layout-aware segmentation (YOLOv10, ~500 annotated CVs) → indexed lines → 3 parallel sub-prompts (basic info, experience, education) → **index-range pointers instead of verbatim text** → grounded re-extraction and post-processing. SFT used 15,500 resumes / 59,500 instruction samples. Caveats: on SynthResume the 0.6B-SFT (F1 0.917) trails the GPT-4o/Claude pipelines (~0.95); the paper's "40-point gain" claim is inconsistent with its own table. — [arXiv 2510.09722](https://arxiv.org/html/2510.09722v1)
- ResumeBench (EMNLP 2025): 2,500 synthetic resumes, 50 templates, 30 career fields, 5 languages. Its authors conclude that domain-specific optimization is needed. — [ACL Anthology 2025.emnlp-main.1626](https://aclanthology.org/2025.emnlp-main.1626)
- Phi-3-mini fine-tuned for resume structured extraction (SBC ENIAC), with a focus on efficiency and privacy. — [SBC ENIAC paper](https://sol.sbc.org.br/index.php/eniac/article/download/38797/38570)

### Inferences
- Pin a newer model and run a bake-off rather than fixing on Qwen2.5-3B: Qwen3-4B-Instruct (non-thinking) vs Qwen3.5-4B (thinking off) vs Qwen3.5-2B, with Qwen2.5-3B as the baseline. Score them on a labelled set of ~100–300 real VN+EN CVs using field-level F1.
- Qwen3.5's hybrid architecture and vision encoder carry engine risk: GGUF/llama.cpp support maturity, prefix caching with recurrent state, and grammar plus thinking interplay. Qwen3 (pure attention) is the lower-risk choice if the "KV-cache" design is central.
- The 2510.09722 results suggest two architectural changes with more impact than GBNF: (1) task decomposition into parallel sub-schemas, which also share a common prefix for caching; (2) pointer/line-index outputs, which cut output tokens and stop hallucinated text. A small SFT on a few thousand labelled CVs gave a larger accuracy gain (0.589 → 0.961) than any decoding trick.
- For Vietnamese, add a Vietnamese CV slice to the evaluation set and report it separately: diacritic preservation, name and date normalisation, and VN job titles.

### Gaps
- Not verified this session, so do not cite without checking model cards: language lists and Vietnamese support for Qwen2.5 and Qwen3 (believed to be 29+ and 119 languages respectively), Gemma 3/3n (believed 140+ languages), Phi-4-mini, Llama 3.2 3B (officially 8 languages, Vietnamese believed not among them), SmolLM3 (believed to cover only a few European languages).
- No VMLU leaderboard numbers for Qwen3, Qwen3.5 or Gemma 3 small models were retrieved.
- No public Vietnamese resume-parsing dataset was found. ResumeBench's 5 languages were not identified. ResumeAtlas (believed to be a classification dataset rather than field-level extraction) was not checked.
- Newer late-2026 small models beyond Qwen3.5 (e.g., any Gemma 4, Phi-5 or Llama successors) were not surveyed.

---

## 6. Batching/throughput and quantization effects

### Takeaway
Continuous batching is on by default in both engines. In llama.cpp, throughput scales with `--parallel` slots that share a unified KV buffer, but context is divided among slots. For an offline job, measure CVs/min at several concurrency levels instead of single-request TTFT. No sourced, extraction-specific evidence on Q4_K_M accuracy loss was found, so measure it on the labelled set.

### Cited Findings
- llama.cpp: `-cb/--cont-batching` is on by default; `-np/--parallel` (auto by default) sets server slots; `--kv-unified` shares one KV buffer across sequences (default when slots are auto); `--kv-unified-per-slot N` sizes the pool as n_parallel×N when `-c` is unset. — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- llama.cpp `cache_prompt` nondeterminism comes from batch-size-dependent logits, so concurrency level can change outputs slightly. — [server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- vLLM: prefix caching is on by default in V1 with "zero overhead". Shared prefixes are deduplicated across concurrent requests via block hashes. — [vLLM metrics design](https://docs.vllm.ai/en/latest/design/metrics.html); [vLLM prefix caching](https://docs.vllm.ai/en/latest/design/prefix_caching.html)
- Grammar mask computation is CPU work per token per sequence. llguidance ~50 μs/token; xgrammar can spike to tens or hundreds of ms when precomputation misses (vendor claims). At high batch sizes, the CPU grammar cost can become the bottleneck. — [llguidance repo](https://github.com/guidance-ai/llguidance); [vLLM forum](https://discuss.vllm.ai/t/grammar-cpu-bound-performance/372)

### Inferences
- The spec offers "llama.cpp (or vLLM)" with a GGUF file. vLLM's GGUF path is, to my knowledge, less optimized than its native AWQ/GPTQ/FP8 paths (not verified this session). If vLLM is chosen for throughput, use a native quant format rather than Q4_K_M.gguf. If llama.cpp is chosen, set `-np` explicitly (e.g., 4–8) and size `-c` = slots × (prefix + max CV + max output).
- Keep the schema-bound grammar identical across requests so backends can cache compiled grammars. xgrammar/outlines compile per schema; llguidance has negligible startup.
- Quantization: evaluate Q4_K_M vs Q8_0 vs FP16 on the same labelled CV set (field F1, Vietnamese diacritic fidelity) before fixing Q4_K_M. For a 3–4B model the memory saving is small (a few GB), so Q8 is often affordable on a consumer GPU.

### Gaps
- No sourced study quantifying Q4_K_M accuracy loss on structured extraction (or on Vietnamese) for 3–4B models was found.
- vLLM GGUF support status in late 2026 was not verified.
- No sourced llama.cpp throughput-vs-slots curves for 3B models were retrieved.
