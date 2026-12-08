# CV–JD Matching Algorithms (Heuristic Scoring, M–N Assignment) and Online Search Latency Design for a PoC

Research date: 2026-12-08. Scope: PoC with 2,000–5,000 CVs and 30–50 JDs, structured IR data, precomputed `match_cache` in SQLite, Top-K API, and p50/p95/p99 benchmarks.

Source-quality note: several hits had arXiv IDs from 2026 (2602.x, 2603.x, 2605.x, 2608.x, 2610.x). Those that I fetched (2602.03097, the NAACL 2025 paper) checked out. The ones I saw only as search snippets (2610.35948, 2608.26899, 2605.00428) are marked as such and should be verified before anyone cites them in a deliverable.

## 1. Heuristic scoring approaches for CV–JD matching (1–N ranking, N–1 recommendation)

### Takeaway
An explainable weighted rule score is a reasonable PoC baseline, but it should be compared with at least one standard IR baseline. The usual stack is lexical (BM25) and/or bi-encoder retrieval, then a cross-encoder or LLM re-ranker. Recent person-job retrieval benchmarks find re-ranking the most stable source of improvement. LLM scores agree only weakly with human recruiters, so they cannot serve as ground truth.

### Cited Findings
- Standard two-stage pattern: a fast retriever (lexical search such as Elasticsearch, or a dense bi-encoder) returns about 100 candidates. A cross-encoder then scores each (query, document) pair jointly, which is more accurate but too slow to run over a whole large corpus. Bi-encoders catch synonyms and acronyms that lexical matching misses. — [SBERT Retrieve & Re-Rank docs](https://www.sbert.net/examples/sentence_transformer/applications/retrieve_rerank/README.html)
- PJB (arXiv 2603.17386, March 2026) is a person-job retrieval benchmark that uses full JDs as queries and full resumes as documents: about 300 queries, about 200,000 resumes, more than 2,000 positive judgments, six industry domains, and labels by reasoning type. Its authors report "pronounced domain heterogeneity and reasoning heterogeneity", and they find the re-ranking module the most stable source of improvement. I did not get the exact BM25/dense/rerank numbers. — [PJB, arXiv 2603.17386](https://arxiv.org/abs/2603.17386)
- ConFit v2 (arXiv 2502.12361, Feb 2025) improves resume–job embedding matching. An LLM writes a hypothetical reference resume from each job post and the job embedding is built from it, with runner-up hard-negative mining. ConFit v3 (May 2026, per search snippet) trains Qwen3 LLM re-rankers with RL for person-job fit and reports gains over retrieval systems and general LLM re-rankers. — [ConFit v2, arXiv](https://arxiv.org/html/2502.12361v1); ConFit v3 seen only in a [search listing](https://arxiv.org/html/2605.09760) (unverified)
- JobRec (arXiv 2602.03097) separates candidate *preference* (would apply) from employer *qualification* (would pass screening). It uses a synthetic, expert-refined CS benchmark of **5,000 candidates × 100 jobs**, the same order of magnitude as this PoC, and evaluates with Recall@K and NDCG@K for K = 1, 3, 5. Qualification Recall@5: JobRec 0.767, in-context LLM 0.378, xDeepFM 0.267. A preference-only model reached preference Recall@5 0.827 but only 0.233 on qualification. — [JobRec, arXiv 2602.03097](https://arxiv.org/html/2602.03097v1)
- Human vs. LLM resume rating (NAACL Findings 2025): 736 real resumes, zero-shot GPT-4 compared with human ratings. GPT-4 scores had only a "minor correlation" with human scores. Chain-of-thought prompting improved rating quality. GPT-4 did not show larger group differences than humans. — [ACL Anthology 2025.findings-naacl.270](https://aclanthology.org/2025.findings-naacl.270)
- A broad NLP-for-HR survey treats job–person matching as a core retrieval and recommendation task. — [NLP for HR survey, arXiv 2410.16498](https://arxiv.org/html/2410.16498v1)

### Inferences
- For a PoC on structured IR data (skills, years of experience, seniority, location), a transparent additive score is defensible and explainable: must-have skill coverage as a gate or heavy weight, nice-to-have overlap, a capped or saturating YoE fit, a seniority-band match, and a location/remote match. The PoC should state this explicitly and report per-component contributions so recruiters can audit it.
- The spec should not claim the heuristic is "good" without comparing it against (a) BM25 over the raw text and (b) a bi-encoder cosine score, and ideally (c) a cross-encoder or LLM re-rank of the top 50–100. With 50 JDs × 5,000 CVs, a full cross-encoder pass is 250k pairs. That is cheap enough to precompute offline, which is exactly what `match_cache` exists for.
- N–1 (one CV against many JDs) reuses the same score matrix read by column, so it does not need a separate algorithm. It is a different index or sort order on the same table. JobRec's preference-vs-qualification result suggests N–1 needs candidate-side signals (location preference, desired role) as well as qualification. This is the reciprocal-recommendation view.
- LLM scoring is not a replacement for recruiter labels, given the weak correlation with humans.

### Gaps
- I did not retrieve exact BM25 vs. dense vs. re-rank numbers from PJB. The full results tables are needed.
- I found no peer-reviewed study that directly compares a weighted rule-based skill-overlap score with BM25 or embeddings on a public CV–JD dataset. The PoC would have to measure this itself.

## 2. M–N assignment: metaheuristic vs. exact methods

### Takeaway
At 5,000 × 50 with per-JD openings and a linear objective (sum of match scores), the problem is a transportation/assignment problem that exact polynomial algorithms solve optimally: SciPy `linear_sum_assignment` on an expanded matrix, or OR-Tools min-cost flow with capacities. Stable matching (hospitals/residents) applies if two-sided preferences matter. A GA, SA, or tabu search is justified only for non-linear or side constraints (team composition, diversity quotas, conflicts). Even then, CP-SAT/MIP should be tried first, and any metaheuristic should report its optimality gap against the exact baseline.

### Cited Findings
- SciPy `linear_sum_assignment` (manual v1.18.0) uses a modified Jonker-Volgenant algorithm with no initialization (Crouse 2016). It handles rectangular matrices natively, so with more rows than columns not every row is assigned. `maximize=True` gives maximum-weight matching. Sparse inputs can use `scipy.sparse.csgraph.min_weight_full_bipartite_matching`. The page gives no complexity or runtime figures. — [SciPy docs](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.linear_sum_assignment.html)
- SciPy's implementation moved from Python to C++ in v1.4. Community LAP benchmarks from before that change are out of date. — [berhane/LAP-solvers](https://github.com/berhane/LAP-solvers) (older info; per search summary)
- OR-Tools: min-cost flow handles assignment and "can often return a solution faster than either the MIP or CP-SAT solver", but covers a narrower class of problems. MIP/CP-SAT are recommended for the general case. In the example, the linear assignment solver took about 0.000147 s vs. about 0.000458 s for min-cost flow on 4×4. A team-capacity variant (source→team arcs with capacity 2 to cap tasks per team) was solved by min-cost flow in about 0.00031 s vs. about 0.006 s for MIP. Capacities on arcs express "k openings per JD" directly. — [OR-Tools: Assignment as Min Cost Flow](https://developers.google.com/optimization/flow/assignment_min_cost_flow)
- Stable matching: the `matching` Python library (Wilde et al., JOSS) implements Stable Marriage, Hospital-Resident (capacitated deferred acceptance / Gale-Shapley), Student-Allocation, and Stable Roommates, with integer hospital capacities. Its docs call runtime "negligible", and one report solves 400 applicants × 20 hospitals in under 0.1 s. — [matching on PyPI](https://pypi.org/project/matching/); [JOSS paper](https://joss.theoj.org/papers/10.21105/joss.02169.pdf)
- The Hungarian method is exact and polynomial for the linear assignment problem, and metaheuristic papers report their gap against the Hungarian optimum as (J − J_H)/J_H × 100%. — [arXiv 2610.39018 (search snippet only, unverified)](https://arxiv.org/pdf/2610.39018)
- For the *generalized* assignment problem (NP-hard), CPLEX solved relatively large instances to optimality. A GA gave the best results in the shortest time only on the largest and hardest instances. — [Feltl & Raidl 2004](https://www.ac.tuwien.ac.at/files/pub/raidl-04.pdf) (older, 2004; per search summary)
- Claims that GA "outperforms" Hungarian on job assignment come from unverified, non-peer-reviewed sources and involve *dynamic constraints*, which means a different problem. — [Academia.edu summary](https://www.academia.edu/102022969/Application_of_Genetic_Algorithm_to_The_Job_Assignment_Problem_with_Dynamics_Constraints) (low quality)
- A 2026 preprint proposes a native rectangular Jonker-Volgenant solver that avoids square expansion and reports advantages over SciPy in most cases. — [arXiv 2610.35948](https://arxiv.org/pdf/2610.35948) (search snippet only, unverified preprint)

### Inferences
- Formulation: maximize Σ s_ij·x_ij subject to Σ_j x_ij ≤ 1 per candidate, Σ_i x_ij ≤ cap_j per JD, x ∈ {0,1}. The constraint matrix is totally unimodular, so the LP relaxation and min-cost flow give integral optimal solutions. Expanding each JD into cap_j column copies lets SciPy LSA solve it exactly. With 50 JDs × 10 openings, that is a 5,000×500 matrix (2.5M floats, about 20 MB).
- Runtime estimate (inference, not measured): JV/LSA on 5,000×500 and min-cost flow on about 250k arcs should both finish in roughly sub-second to a few seconds on a laptop. Pruning arcs below a score threshold or outside each JD's Top-200 shrinks the graph further. A GA "for performance" is therefore not justified at this scale. The PoC should benchmark exact solvers as the baseline.
- Use a metaheuristic, or better CP-SAT first, only if the spec adds constraints that break the network structure: diversity or fairness quotas per JD, team composition and skill coverage across hires, a candidate who can take at most one of a set of linked roles, non-additive fit (complementarity), or multi-objective trade-offs. CP-SAT handles many of these exactly at this size. A metaheuristic should then be reported with its gap to the LP/CP-SAT bound.
- Optimal total score is not the only reasonable objective. If both sides have preferences, such as candidate location or role preference (see JobRec), stability (Gale-Shapley HR) is a different and defensible criterion. The PoC should state which objective it optimizes, and could report both total-score and the number of blocking pairs.
- Precision note: the spec's label "Metaheuristic for M–N" should be reworded to "exact min-cost flow / LSA baseline; optional CP-SAT for side constraints; metaheuristic only if justified by measured CP-SAT time-outs".

### Gaps
- I found no published runtime for SciPy LSA or OR-Tools min-cost flow at exactly 5,000×50 (or ×500 expanded). The PoC has to measure it. I found no 2026 benchmark tables either.
- The CP-SAT docs page for assignment with side constraints was not fetched separately. The CP-SAT recommendation above relies on the OR-Tools min-cost-flow page's statement.

## 3. Evaluation of matching quality and fairness

### Takeaway
Use standard ranking metrics (NDCG@K, Recall@K, Precision@K) against recruiter labels, and report agreement statistics. LLM labels are not a substitute because they correlate only weakly with humans. Pair these with ranking-fairness metrics such as Skew@k / MinSkew@k / MaxSkew@k and exposure-based measures.

### Cited Findings
- JobRec evaluates 5,000×100 matching with Recall@K and NDCG@K (K = 1, 3, 5), with separate labels for preference and qualification. — [arXiv 2602.03097](https://arxiv.org/html/2602.03097v1)
- GPT-4 resume ratings show only a minor correlation with human ratings (736 resumes), so evaluation needs human/recruiter labels. — [NAACL Findings 2025](https://aclanthology.org/2025.findings-naacl.270)
- LinkedIn Talent Search (Geyik et al., 2019) defined Skew@k = log(proportion of group in top-k / desired proportion). Negative means under-represented, and 0 means top-k fair. MinSkew@k and MaxSkew@k extend it to multiple groups. — [Geyik et al., arXiv 1905.01989](https://arxiv.org/abs/1905.01989) (2019, older but foundational; per search summary)
- An external audit of LinkedIn Talent Search (arXiv 2511.10752, AAAI) used deviation from group proportions and MinSkew@k, plus temporal exposure analysis. — [arXiv 2511.10752](https://arxiv.org/html/2511.10752v1)
- Singh & Joachims frame fairness in terms of *exposure*, the attention a candidate receives as a decreasing function of rank. DRD@k adds rank discounting within the top-k. nDCG@K alone says nothing about whether effectiveness is uniform across demographic groups. — [Facets of Fairness in Search and Recommendation, arXiv 2008.01194](https://arxiv.org/pdf/2008.01194); [arXiv 2608.26899 (snippet only, unverified)](https://arxiv.org/pdf/2608.26899)
- Multidisciplinary survey of fairness and bias in algorithmic hiring. — [arXiv 2309.13933](https://arxiv.org/pdf/2309.13933)

### Inferences
- Minimal PoC evaluation plan: recruiters label a stratified sample per JD (top-ranked, mid-ranked, and random CVs; graded 0–3). Report NDCG@10/@20, Recall@K for must-hire candidates, and inter-annotator agreement (Cohen's/Krippendorff's κ) as a ceiling. For M–N, report total score vs. the optimum, fill rate per JD, and the share of assignments a recruiter accepts.
- If protected attributes are unavailable (common in PoCs), run counterfactual tests: swap names or genders in CVs and measure score deltas. Report Skew@k on any proxy attributes the client is allowed to use.

### Gaps
- I found no public Vietnamese-language CV–JD benchmark. Label cost and size were not researched.

## 4. Software cache design: precomputed score matrix in SQLite

### Takeaway
250k rows (5,000×50) is tiny. A precomputed score table with composite covering indexes `(jd_id, score DESC, cv_id)` and `(cv_id, score DESC, jd_id)` turns Top-K into an index range scan with no sort. With WAL mode, readers are never blocked by the cron writer. SQLite is a fair proxy for single-node read latency of an indexed lookup. It is not a proxy for multi-node or concurrent-write production behavior or for vector search. Invalidation should be incremental (recompute one row or column when a CV or JD changes), and "cache hit rate" has little meaning when the full matrix is precomputed.

### Cited Findings
- Covering index: when the index contains all queried columns, "SQLite never needs to consult the original table", which halves the binary searches (a constant-factor gain of about 2x). — [SQLite Query Planner](https://www.sqlite.org/queryplanner.html)
- Equality on the first index column plus ORDER BY on the next column makes the ORDER BY "a no-op". SQLite does a single binary search for the range and scans it. Descending order scans bottom-to-top. Without an index, sorting costs about K log K and buffers output in temporary storage. Indexed lookup returning K rows costs about (K+1)·log N. — [SQLite Query Planner](https://www.sqlite.org/queryplanner.html)
- WAL mode: readers don't block writers and writers don't block readers. There is only one writer at a time. Each reader sees a consistent snapshot. The automatic checkpoint runs at 1,000 pages (about 4 MB). Long-running readers can block checkpoints and cause WAL growth. Reads slow as the WAL grows. Read-mostly workloads may be about 1–2% slower than rollback mode. WAL works only on the same host (not over network filesystems). `synchronous=NORMAL` skips fsync on commit, so durability is lost on power failure but the database is not corrupted. — [SQLite WAL docs](https://www.sqlite.org/wal.html)
- A rare WAL-reset corruption bug affects 3.7.0–3.51.2. It is fixed in 3.51.3 and later (backports 3.44.6, 3.50.7) and requires two or more connections writing or checkpointing at the same instant. — [SQLite WAL docs](https://www.sqlite.org/wal.html)

### Inferences
- Schema suggestion: `match_cache(jd_id, cv_id, score, components_json, model_version, computed_at)` with PK `(jd_id, cv_id)` and `WITHOUT ROWID`, plus `INDEX(jd_id, score DESC, cv_id)` and `INDEX(cv_id, score DESC, jd_id)`. Top-K becomes `WHERE jd_id=? ORDER BY score DESC LIMIT K`. Confirm with `EXPLAIN QUERY PLAN` that there is no "USE TEMP B-TREE FOR ORDER BY".
- Expected latency (inference, not measured): a Top-K index scan on a 250k-row table that fits in page cache should take tens of microseconds to well under 1 ms inside the DB. End-to-end HTTP p50/p99 will be dominated by the web framework, JSON serialization, and network, not by SQLite. The benchmark should therefore report DB-only time and end-to-end time separately. Otherwise it is measuring the framework, not the "cache".
- Filters such as location, salary, or must-have pass/fail combined with Top-K can break the index-order trick. Benchmark both filtered and unfiltered queries.
- "5,000 records" is an under-specified benchmark size. Specify the matrix dimensions (CVs × JDs), K values (10, 50, 100), and whether filters apply. Also benchmark a 10× scale (50k CVs) to show the growth curve.
- On-the-fly vs. precomputed: at 250k pairs, a vectorized NumPy scoring pass for a single JD over 5,000 CVs is likely milliseconds. The PoC should benchmark on-the-fly as a baseline so the cache's value is shown, not assumed.
- Invalidation: on CV update, recompute that CV's row (50 scores). On JD update, recompute its column (5,000 scores). On a scoring-weight or model change, bump `model_version` and fully recompute. Event-driven recompute (or a dirty-flag table processed by the cron job) avoids stale results between cron runs. Stale-window length is a better metric than "hit rate". For a fully precomputed matrix, hit rate is 100% by construction unless new CVs arrive between cron runs. Then the meaningful number is the fraction of queries served from stale or missing rows.
- Production proxy: SQLite is fine for read-latency illustration on one node. Postgres (same B-tree index pattern), Redis sorted sets (ZREVRANGE per JD), or pgvector/Qdrant only matter if online embedding retrieval is required. With pure precomputation, a vector DB is unnecessary at this scale. Concurrency, multi-writer, and network effects are not represented by SQLite.

### Gaps
- I found no authoritative published p50/p95/p99 numbers for SQLite Top-K at 250k rows. These must be measured.
- Production-DB comparisons (Postgres vs. Redis vs. Qdrant latency at this scale) were not researched within the budget.

## 5. Latency benchmarking methodology

### Takeaway
Closed-loop tools (fixed users or connections, each waiting for its response) suffer from coordinated omission and understate tail latency. Use open-loop, constant-arrival-rate load (wrk2 `-R`, k6 `constant-arrival-rate` / `ramping-arrival-rate`), measure from the intended send time, record with HdrHistogram, discard warm-up, and collect enough samples per run for a stable p99.

### Cited Findings
- wrk (closed loop) exhibits "a strong Coordinated Omission effect", because each connection waits for a response before sending again and slow periods go under-sampled. wrk2 produces a constant throughput load (`-R`/`--rate`) and "measures response latency from the time the transmission should have occurred". It uses HdrHistograms for lossless recording. Accuracy is about ±1 ms (OS sleep granularity). The calibration period is 10 s, and "runs shorter than 10-20 seconds may not present useful information". In the README's 1.4 s stall example, the corrected p99 was about 200× the uncorrected one. — [wrk2 README (Gil Tene)](https://github.com/giltene/wrk2)
- k6: in the closed model, iteration duration determines the arrival rate, which "is known as coordinated omission". In the open model, iterations start at a fixed rate regardless of response time. The open-model executors are `constant-arrival-rate` and `ramping-arrival-rate`. — [k6 docs: Open and closed models](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/)
- YCSB's coordinated-omission fix ("intended latency") is not the default and is rarely used in academic work. One cited example shows a closed generator reporting p95 of about 1 ms where the true tail was about 250 ms. — [arXiv 2405.11182](https://arxiv.org/pdf/2405.11182) (per search summary)

### Inferences
- Benchmark protocol for the PoC:
  1. Fix the hardware, OS, Python/DB versions, and dataset seed.
  2. Warm up for 30–60 s and discard it.
  3. Run open-loop at several fixed rates (e.g. 50, 200, 500, 1,000 RPS) to get a latency-vs-throughput curve. Report the knee, not a single number.
  4. Each step should run at least 60 s (well above wrk2's 10–20 s minimum).
  5. Record into HdrHistogram and report p50/p95/p99/p99.9/max plus achieved vs. target rate. In k6, also check `dropped_iterations`. Its definition was not confirmed on the fetched page.
  6. Repeat at least 3–5 times and report the spread.
- Sample size (inference, unsourced rule of thumb): p99 is set by the top 1% of samples. To have at least 100 samples in the tail, take at least 10,000 requests per configuration, and at least 100,000 for p99.9. "Top-K over 5,000 records" with a few hundred requests would make p99 noise.
- Tools: wrk2 and k6 (arrival-rate executors) are open-loop. Vegeta's attack mode is rate-based (constant RPS). Locust's default user model is closed-loop, so use it with care or a constant-pacing wait. These tool characterizations are general knowledge and were not verified in this session. Check the vegeta and locust docs before citing.
- For the M–N assignment benchmark, latency percentiles under concurrent load are the wrong framing. It is a batch job. Report solver wall time over N≥10 repeated runs (median and max), scaling across sizes (1k/2k/5k/10k CVs; 30/50/100 JDs; various capacities), and the objective value vs. the exact optimum (gap%) for any heuristic.
- Separate in-process micro-benchmarks (pytest-benchmark or `timeit` for the SQL query alone) from end-to-end HTTP load tests.

### Gaps
- I found no authoritative source giving a formal minimum sample count for a stable p99. The 10k guideline above is an inference.
- The vegeta and locust docs were not fetched, so their open/closed-loop behavior is unverified here.
- The primary Gil Tene "How NOT to Measure Latency" talk was not fetched directly. The wrk2 README is the primary source used.
