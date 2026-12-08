# Skill Normalization, Taxonomies, and Synthetic CV/JD Data for a CV–JD Matching PoC (state as of Dec 2026)

Scope note: research done 2026-12-08 with ~20 search/fetch calls. Items marked [OLDER] predate 2025. Items marked [UNVERIFIED] come from search snippets only, not the primary page.

## Q1. Which skill taxonomies can be used for normalization (license, size, format, update cadence, Vietnamese coverage, IT fit)?

### Takeaway
None of the open taxonomies cover Vietnamese, and none track IT frameworks and tools at the level of "ReactJS vs React" or "K8s". ESCO (multilingual, free, ~14k skills) and O*NET Technology Skills (CC BY 4.0, software/product names) are the realistic open anchors. Lightcast has the best tech coverage, but the free tier is not for production. For a Vietnam IT PoC, the pragmatic canonical layer is a small curated in-house IT skill list (a few hundred to a few thousand entries), with optional cross-links to ESCO/O*NET IDs and an alias table that includes Vietnamese surface forms.

### Cited Findings
**ESCO (EU Commission)**
- Latest release found is ESCO v1.2.1, published December 2025 as a minor update. It covers translation and quality fixes, green-skill link revisions, new alternative labels, and removal of duplicate labels across the 28 languages. It does not change the number of concepts. — [EC newsroom / ESCO portal search results](https://ec.europa.eu/newsroom/empl/items/itemType/1615); [ESCO portal](https://esco.ec.europa.eu/de/node/560) [UNVERIFIED snippet]
- I found no v1.3 release. The Commission is revamping the skills pillar: a workshop on the "Revised Structure of the ESCO Skills Pillar" was held in July 2025 and refers to "the journey towards the new ESCO major version". A structural change is therefore pending, and IDs or hierarchy may shift. — [EC newsroom](https://ec.europa.eu/newsroom/empl/items/itemType/1616) [UNVERIFIED snippet]
- Download formats: CSV, JSON-LD, ODS, RDF, TTL, XML. There is a CSV-only "delta" file between versions. The REST API defaults to v1.2, and other versions can be selected with `selectedVersion`. — [ESCO portal download/API pages](https://esco.ec.europa.eu/de/node/560) [UNVERIFIED snippet]
- Languages: 24 official EU languages plus Norwegian, Icelandic, Ukrainian and Arabic, 28 in total. **Vietnamese is not included.** — [ESCO portal](https://esco.ec.europa.eu/de/node/560); [v1.2 launch deck](https://esco.ec.europa.eu/system/files/2024-05/V1.2%20Launch%20-%20ESCO%20SEC%20combined%20-%20final%20clean.pdf)
- Size: ESCO v1.1.0 has 13,981 unique skills, each with a description ([Skill-XL paper](https://arxiv.org/html/2505.24640v1)). v1.1.1 has 3,007 occupations and 13,896 skills ([ESCO/EQF linking paper, Dec 2025](https://arxiv.org/html/2512.03195v1)).
- Digital subset: v1.1.1 has more than 1,200 skill/knowledge concepts labelled as digital competences. The v1.2.1 notes mention no new digital-skills changes. — [ESCO portal search result](https://esco.ec.europa.eu/sk/node/414) [UNVERIFIED snippet]
- ESCO was built for Europe and "may miss occupations, local idioms, and qualifications common in low- and middle-income countries". In skill linking, adding ESCO *alternative* labels to the index introduced noise, and preferred labels alone worked best. — [arXiv 2512.03195](https://arxiv.org/html/2512.03195v1)

**O\*NET (US DOL)**
- O\*NET 30.x database content is licensed under **CC BY 4.0**. The license covers the downloadable files, and attribution must include the version number (e.g. "O\*NET 30.3 Database"). — [O\*NET license page](https://www.onetcenter.org/license_db.html); [30.3 database page](https://www.onetcenter.org/database.html)
- A 31.0 release exists, with 208 occupations updated. I did not verify whether its license or the Technology Skills file changed. — [O\*NET database page](https://onetcenter.org/database.html)
- In 30.3, technology content appears as "Software Skills", with 31,821 rows. It contains software examples, including "hot" and in-demand technologies, linked to O\*NET-SOC occupations. The 30.3 release added 50+ software linkages identified from employer job postings. The "Tools Used" file is no longer updated. — [O\*NET 30.3 release notes](https://www.onetcenter.org/dictionary/30.3/text/appendix_updates.html) [UNVERIFIED snippet]
- English only (inferred; no multilingual release was found).

**Lightcast Open Skills**
- Size is quoted inconsistently across Lightcast pages: 33,000+, 34,000+ and 35,000+ skills. The taxonomy is updated frequently. — [Lightcast Open Skills](https://lightcast.io/open-skills); [Lightcast FAQ](https://lightcast.io/open-skills/faqs)
- License: free for individual and not-for-profit use with attribution. **For-profit or production use needs a commercial license.** The free API tier (scope `lightcast_open_free`) allows about 50 skill-extraction calls per month and is meant for testing. Auth is an OAuth bearer token valid for 1 hour. — [Lightcast API access](https://docs.lightcast.io/lightcast-api/docs/api-access); [Free API features](https://docs.lightcast.io/lightcast-api/docs/free-api-features)
- I found no statement of Vietnamese label coverage.

**Stack Overflow / Stack Exchange tags**
- Data dump content is CC BY-SA, with the version depending on contribution date: 2.5 or 3.0 for older content, 4.0 after 2018-05-01. — [Academic Torrents listing, 2025-12-31 dump](https://academictorrents.com/details/0d1d597fa7809f0e85f127b5eb3088219ddbad39)
- In 2024 Stack Exchange changed the dump terms to exclude commercial use and LLM training. Critics say this conflicts with CC BY-SA. The 2025-06-30 dump reportedly contained watermark (bogus) entries. The 2025-12-31 dump is on the Internet Archive. — [Archive Team wiki](https://wiki.archiveteam.org/index.php/Stack_Exchange); [DevClass](https://www.devclass.com/development/2024/07/30/stack-exchange-restricts-access-to-dump-of-user-contributed-data-critics-complain-this-contradicts-license/1625192); [archive.org](https://archive.org/details/stackexchange_20251231)

**Vietnamese-market-specific resources**
- **VietJobs (LREC 2026):** open corpus of 48,092 Vietnamese job ads (15M+ words) from all 34 provinces and municipalities, with a skills field. It contains job postings only, no CVs. — [ACL Anthology 2026.lrec-1.501](https://aclanthology.org/2026.lrec-1.501/)
- An LLM agent for the Vietnamese IT job market crawls job portals and maps requirement text to an IT skill library using embedding similarity. Its data is proprietary. — [arXiv 2511.14767](https://arxiv.org/html/2511.14767v1)
- Tran et al. (HUST) frame skill detection in Vietnamese job listings and resumes as a ranking problem rather than NER, and report that it beats NER when labelled data is scarce. [OLDER, 2022] — [arXiv 2210.14607](https://arxiv.org/pdf/2210.14607)

### Inferences
- ESCO/O\*NET concepts are too coarse for IT. ESCO skills are phrased as competences (e.g. "use JavaScript frameworks") rather than products. The Dec 2025 paper's example of linking "Java" to a generic "computer programming" skill shows the granularity mismatch. A matcher that must tell React from Angular, or K8s from Docker Swarm, needs a finer product-level list. O\*NET Software Skills or Stack Overflow tags are closer to that level.
- Stack Overflow tags plus tag synonyms are the best open source for IT aliases (e.g. reactjs → react). The licensing is murky after 2024, though: CC BY-SA share-alike, plus the disputed restrictions. A PoC can use them as a *reference* to hand-curate a small alias table and avoid redistributing the dump.
- Lightcast's free tier cannot support a 2,000–5,000 CV batch (50 calls per month), and production use requires a commercial license. The spec should not depend on it.
- Because no taxonomy has Vietnamese labels, Vietnamese surface forms (e.g. "lập trình viên", "kiểm thử", "quản lý dự án") must go into an in-house alias table. Embedding-based linking with a multilingual model can bridge Vietnamese mentions to English canonical labels.
- The ESCO skills-pillar revamp toward a new major version is a reason to store the taxonomy version (e.g. `esco_v1.2.1`) in `manifest_version` and keep canonical IDs in-house, with ESCO URIs as optional cross-references.

### Gaps
- I did not fetch ESCO's license or reuse terms; I believe it is free under the EU Commission reuse policy, but this is unverified here. Exact API endpoints and rate limits were also not checked.
- Whether O\*NET 31.0 changed the Software Skills/Technology Skills file.
- Lightcast's current exact skill count and any Vietnamese labels.
- No public Vietnamese IT skill taxonomy or alias list was found.

## Q2. Normalization techniques, and whether normalization belongs inside SLM output or in a separate deterministic step

### Takeaway
The literature is consistent: direct LLM generation of taxonomy labels is unreliable (roughly 22–41% accuracy@1 on ESCO linking). Retrieve-then-rerank or bi-encoder linking is far cheaper and about as accurate. The PoC should have the SLM extract **surface forms** (constrained only by a JSON schema). A separate deterministic stage should then normalize: Unicode NFC → lowercase/punctuation rules → exact alias dictionary → embedding nearest-neighbour fallback with a threshold → "unmapped" bucket. Constraining the SLM to a large skill enum in GBNF is a poor fit.

### Cited Findings
- **Direct LLM linking performs poorly.** In a Dec 2025 study, GPT-4 and Gemini were judged unusable for direct ESCO linking. Gemini 1.5 Pro scored 0.22 (one-shot) and 0.25 (five-shot) on skill NER, and UniversalNER scored 0.33. — [arXiv 2512.03195](https://arxiv.org/html/2512.03195v1)
- **Entity linking beats whole-sentence linking for skills.** NER first, then embedding match of each mention, reached Acc@1 0.3969 versus 0.2211 for sentence linking. The models were all-mpnet-base-v2 and all-MiniLM-L6-v2, plus fine-tuned variants. The best NER (RoBERTa-base) reached strict F1 54.3. The study used English data only. — [arXiv 2512.03195](https://arxiv.org/html/2512.03195v1)
- **LELA (early 2026)**, an LLM-based entity-linking approach, reports on the ESCO skill-linking benchmark about 40.75% accuracy for an LLM-SFT baseline and about 35.7% for dense retrieval without LLM selection. — [arXiv 2601.05192](https://arxiv.org/pdf/2601.05192) [UNVERIFIED table snippet; headline result may differ]
- **Skill-XL / ConTeXT-match (TechWolf, May 2025).** A 109M-parameter bi-encoder reaches test F1 0.407 and matches or beats an LLM pipeline (IReRa: LLaMA-2-13B + retriever + GPT-4 reranking) on most SkillSpan-ESCO metrics. Cost on 136 sentences: 19 s and $0.00053 versus about 14 min 44 s and $4.06 for IReRa. The GPT-4 reranking sometimes proposed skills with no lexical anchor in the text, while the bi-encoder sometimes under-extracted. Inter-annotator F1 was only 0.4395, so even humans disagree heavily on exhaustive skill labelling. Skill-XL has 111 job ads and 8,471 labels against ESCO v1.1.0. — [arXiv 2505.24640](https://arxiv.org/html/2505.24640v1); dataset [HF TechWolf/Skill-XL](https://huggingface.co/datasets/TechWolf/Skill-XL); model [HF TechWolf/ConTeXT-Skill-Extraction-base](https://huggingface.co/TechWolf/ConTeXT-Skill-Extraction-base)
- **Turkish skill extraction (early 2026).** LLMs used for both identification and ESCO linking reached an end-to-end score of 0.56 with Claude Sonnet 3.7, the best configuration. This is a useful reference point for a non-English, non-ESCO language. — [arXiv 2601.22885](https://arxiv.org/html/2601.22885)
- **JobBERT family (TechWolf).** JobBERT-v2 is English-only job-title normalization. JobBERT-v3 is multilingual, covering **English, German, Spanish and Chinese (no Vietnamese)**. It is built on paraphrase-multilingual-mpnet-base-v2 and trained on 21M+ job titles. These models target job titles, not skills. — [arXiv 2507.21609](https://arxiv.org/pdf/2507.21609); [HF JobBERT-v2 ONNX](https://huggingface.co/onnx-community/JobBERT-v2-ONNX)
- **SkillSpan (NAACL 2022)** has 14.5K sentences and 12.5K+ spans of skill and knowledge components in English job postings, in BIO format. Domain-adapted models significantly outperform non-adapted ones. [OLDER] — [ACL Anthology 2022.naacl-main.366](https://aclanthology.org/2022.naacl-main.366); [arXiv 2204.12811](https://arxiv.org/abs/2204.12811)
- Earlier baselines: an ESCO entity-linking study comparing BLINK and GENRE [OLDER, 2024] — [arXiv 2401.17979](https://arxiv.org/pdf/2401.17979v1.pdf); zero-shot LLM ESCO matching [OLDER, 2023] — [arXiv 2307.03539](https://arxiv.org/pdf/2307.03539); extreme multi-label skill extraction trained on LLM-generated data [OLDER, 2023] — [arXiv 2307.10778](https://arxiv.org/pdf/2307.10778).
- **Vietnamese embeddings.** VN-MTEB (Findings of EACL 2026) is a Vietnamese embedding benchmark with 41 datasets across 6 tasks, including retrieval. It is the right place to choose between bge-m3, multilingual-e5 and others for Vietnamese. ViRanker, a Vietnamese cross-encoder reranker built on the BGE-M3 encoder, outperforms existing rerankers on MMARCO-VI. — [arXiv 2507.21500](https://arxiv.org/html/2507.21500v1); [arXiv 2509.09131](https://web3.arxiv.org/pdf/2509.09131) [UNVERIFIED snippets; no per-model numbers retrieved]
- **Unicode issues for Vietnamese.** NFC and NFD encode the same accented letters differently, so string matching fails on mixed input. pdfplumber has a Unicode normalization option for extraction. Legacy TCVN3/VNI "ABC fonts" produce wrong characters when extracted, and these need byte-to-Unicode remapping rather than normalization. — [Wikipedia: Vietnamese language and computers](https://en.wikipedia.org/wiki/Vietnamese_language_and_computers); [pdfplumber issue 905](https://github.com/jsvine/pdfplumber/issues/905); [VietUnicode converter](https://vietunicode.sourceforge.net/howto/unicodeconversion.html); [Apache OOo bug 74686](https://bz.apache.org/ooo/show_bug.cgi?id=74686)

### Inferences
- **Separate deterministic normalization is preferable to a GBNF enum.**
  - A skill enum of thousands of entries makes the grammar large and slows sampling. It also forces the SLM to pick the nearest enum value even when the skill is absent or novel, which silently mislabels new frameworks.
  - Every taxonomy update would require regenerating the grammar and invalidating `match_cache`.
  - The evidence above shows LLM direct-to-taxonomy output is the weakest approach.
  - A separate stage can be versioned on its own: store `alias_table_version` and `taxonomy_version` in `manifest_version`. It can also be unit-tested with the synthetic synonym injections, and it is reproducible.
  - A GBNF enum is reasonable only for small closed sets: seniority level, degree level, language-proficiency level, employment type.
- Recommended pipeline:
  1. Unicode NFC plus legacy-font repair at ingest.
  2. SLM extracts `skills_raw: [string]` with optional evidence spans or years.
  3. Rule normalizer: casefold, strip ".js"/"JS" suffix variants, version numbers ("Python 3.11" → python, keep the version as an attribute), punctuation (C#, C++, .NET need care).
  4. Exact alias lookup.
  5. Embedding kNN (bge-m3 or multilingual-e5 over canonical labels plus aliases) with a calibrated cosine threshold.
  6. Unmatched mentions are logged for curation, never dropped.
- Store both `raw` and `canonical_id` in `extracted_ir`. Matching uses canonical IDs. Evaluation can then attribute errors to extraction versus normalization.
- Following the "alt labels add noise" finding, index curated aliases rather than all ESCO altLabels.

### Gaps
- I found no published benchmark of GBNF/llama.cpp grammar latency as a function of enum size, so the grammar-size argument is engineering inference.
- No direct bge-m3 versus multilingual-e5 numbers on Vietnamese skill or job text were retrieved.
- SkillNER (the open-source rule-based extractor) was not covered by the searches and was not verified.

## Q3. Synthetic CV/JD generation: approaches, datasets, noise injection, ground truth, risks

### Takeaway
Published synthetic resume benchmarks (ResumeBench, RJDB, JobResQA, TalentCLEF 2026's synthetic résumés) all pair generation with a known ground truth. The most defensible PoC design is **structured-profile-first**: sample a ground-truth profile (skills with canonical IDs, years, titles, education) with a seed, then render it to text via templates and/or an LLM, then apply a parametrized noise layer. That gives exact extraction labels and controllable difficulty. Pure LLM-written CVs tend to be clean and homogeneous. No public Vietnamese CV corpus was found.

### Cited Findings
- **ResumeBench (EMNLP 2025).** 2,500 synthetic resumes from 50 templates across 30 career fields and 5 languages, built with a human-in-the-loop pipeline "prioritizing realism, diversity, and privacy compliance" and validated against real resumes. 24 LLMs were evaluated. GPT-4o struggles with cross-lingual structural alignment, smaller models scale inconsistently, and code LLMs underperform. **JSON output improves schema compliance but does not resolve semantic ambiguities.** — [ACL Anthology 2025.emnlp-main.1626](https://aclanthology.org/2025.emnlp-main.1626)
- **RJDB.** More than 50,000 GPT-4-generated triples, each a JD with a matched resume, used for resume–job matching and skill extraction. [OLDER, late 2023] — [arXiv 2311.06383](https://arxiv.org/pdf/2311.06383v1.pdf)
- **JobResQA (Jan 2026).** 105 synthetic résumé–JD pairs with 581 recruiter-style QA items in 5 languages, with an LLM-as-judge baseline. — [arXiv 2601.23183](https://arxiv.org/html/2601.23183)
- **Afzal et al. (RANLP 2025 / TUM).** RAG versus NER for candidate profile summarization and matching, using synthetic tech-job resumes generated with Mixtral-8x22B. — [ACL Anthology 2025.ranlp-1.3](https://aclanthology.org/2025.ranlp-1.3); [TUM publication](https://www.cs.cit.tum.de/sebis/publications/2025/af25c)
- **Layout-aware resume parsing (Oct 2025).** States that no public resume dataset for parsing evaluation exists. The authors built their own: a 2,994-resume synthetic set and a 13,100-resume private set. — [arXiv 2510.09722](https://arxiv.org/pdf/2510.09722)
- **ResumeAtlas.** 13,389 real resumes in 43 classes (classification labels only, no extraction ground truth), on Hugging Face under MIT. The LiveCareer/Kaggle set of about 2,400 resumes in 21 categories is a separate, older dataset. [OLDER, 2024] — [arXiv 2406.18125](https://arxiv.org/html/2406.18125v2); [HF ahmedheakl/resume-atlas](https://huggingface.co/datasets/ahmedheakl/resume-atlas/tree/main)
- **CareerCorpus** (annotated resumes) on Mendeley Data. — [Mendeley Data](https://data.mendeley.com/datasets/wzzwn37gmd/1) [not inspected]
- **Vietnamese:** no public Vietnamese resume corpus with matching labels was found. The nearest resources are VietJobs (job ads only) and HUST's skill-detection datasets. — [ACL 2026.lrec-1.501](https://aclanthology.org/2026.lrec-1.501/); [arXiv 2210.14607](https://arxiv.org/pdf/2210.14607)
- A survey of Vietnamese document analysis and recognition covers OCR and layout challenges relevant to PDF-to-text artefacts. — [arXiv 2506.05061](https://arxiv.org/html/2506.05061v1) [not inspected in detail]

### Inferences
- **What the spec likely lacks:**
  - An explicit ground-truth table, e.g. `gt_cv_profile` (canonical skills, years per skill, seniority, titles, education, languages) and `gt_jd_requirements` (must-have/nice-to-have skills, min years), stored separately from `raw_cvs`.
  - A per-CV `noise_manifest` listing which perturbations were applied, with parameters, so that per-noise-type error rates can be computed.
  - Pair-level relevance labels (see Q4).
- **Noise injection should be parametric and seeded.** Each type gets a probability, and each CV records what it received:
  1. Synonyms and aliases (React/ReactJS/React.js, K8s/Kubernetes, Postgres/PostgreSQL, JS/JavaScript, "NodeJS").
  2. Vietnamese/English code-switching (Vietnamese section headers such as "Kinh nghiệm làm việc", "Kỹ năng", "Học vấn" with English skill names, which is typical of IT CVs in Vietnam).
  3. Diacritic issues: missing diacritics ("Ky nang"), NFD versus NFC, TCVN3-style mojibake.
  4. PDF-to-text artefacts: two-column interleaving, broken line wraps and hyphenation, header/footer repetition, bullet glyphs (•, ▪, ), tables flattened, page numbers.
  5. Missing fields: no dates, no email, "present"/"hiện tại".
  6. Date format variety (MM/YYYY, "T3/2021", "03.2021 – nay").
  7. Skills only in project descriptions rather than a skills section.
  8. Distractors: skills mentioned negatively ("not familiar with"), "learning", or from a course rather than work.
  9. Typos.
  10. Length variety.
- **Render path for realism:** generate the profile, fill an HTML/DOCX template (TopCV-like and ITviec-like layouts), convert to PDF, then extract text with the *same* extractor used in production. This produces genuine PDF-to-text artefacts instead of simulated ones.
- **Risks of LLM-generated CVs:**
  - They are too fluent and too well-sectioned, with skills neatly listed, so they inflate extraction accuracy.
  - They are homogeneous, because the same model writes them all.
  - If the same model family generates and extracts, it may share the same blind spots and "agree" with itself.
  - Mitigations: use a different model for generation than for extraction, mix template and LLM rendering, and hand-annotate a small real or anonymized Vietnamese CV set (e.g. 50–100) as a distribution-shift check.
- ResumeBench's finding that JSON/schema constraints fix format but not semantics directly supports measuring *semantic* extraction accuracy (per-field F1 against ground truth), not just GBNF parse success.

### Gaps
- Detailed ResumeBench methodology (rendering format, label schema, metrics, dataset license) was not retrieved; only the abstract page was read.
- No published study was found that quantifies the synthetic-versus-real gap for resume extraction.
- No public data on TopCV or ITviec CV format distributions.

## Q4. Ground truth and metrics for matching evaluation; public CV–JD benchmarks

### Takeaway
Graded relevance with NDCG@K (plus recall@K and MAP) is the norm. Public graded CV–JD benchmarks are rare and English/Spanish/Chinese only. TalentCLEF 2026 Task A (ranking résumés for a vacancy, partly synthetic, EN/ES) is the closest public analogue. A synthetic PoC can derive graded labels analytically from the ground-truth profiles. It should still validate a subset with human or LLM-judge labels, since even the existing graded benchmark has label-quality issues.

### Cited Findings
- **TalentCLEF 2026 Task A** ranks candidate résumés for a job vacancy, reformulated to assess fit against explicit and implicit requirements. Languages are English and Spanish. Settings: monolingual, cross-lingual (EN vacancy, ES résumés), and a bias setting. The overview table lists 10 EN + 10 ES dev queries (472 corpus items each) and 40 test queries (476 each). A separate preview cites 100 JDs and 300 **synthetic** résumés; this conflicts with the overview. No training data was provided. Evaluation ran on Codabench. The corpus is on Zenodo. — [TalentCLEF 2026 overview, arXiv 2606.31692](https://arxiv.org/pdf/2606.31692); [Zenodo corpus](https://zenodo.org/records/17625332); [TalentCLEF docs](https://talentclef.github.io/talentclef/docs) [UNVERIFIED snippets; sizes conflict]
- TalentCLEF 2025 used MAP as its official metric. In TalentCLEF 2026 Task B (job title → skills), graded NDCG is primary: the best system reached NDCG(graded) 0.8068 and MAP(binary) 0.4197. — [TalentCLEF 2025 overview](https://arxiv.org/pdf/2507.13275); [CEUR Vol-4283 paper](https://ceur-ws.org/Vol-4283/paper475.pdf) [UNVERIFIED snippet]
- **Graded resume–job benchmark (Research Square preprint)** claims to be the only public resume–job benchmark with graded fit labels. Across 294 jobs, zero-shot sentence embeddings scored NDCG@10 0.739 versus 0.706 for TF-IDF. The authors found that the Good versus Potential Fit label is largely determined by the job, and within a job it tracks the resume more than the actual match. They recommend unseen-resume splits and release code, splits and labels. — [Research Square rs-11697563](https://www.researchsquare.com/article/rs-11697563) [preprint, not peer reviewed; abstract only]
- **PJB v1.0 (Mar 2026)** is a Chinese person–job retrieval benchmark with about 300 queries and about 200,000 resumes. The released qrels contain only rel=1 positives, so it is binary, not graded. — [arXiv 2603.17386](https://arxiv.org/html/2603.17386v1)
- **CareerBERT** matches resumes to ESCO occupations in a shared embedding space, for generic job recommendation. — [arXiv 2503.02056](https://arxiv.org/pdf/2503.02056)

### Inferences
- **Proposed PoC labelling:**
  - For each (CV, JD) pair, compute an analytic grade from ground truth: 3 = all must-haves met with enough years and matching seniority; 2 = all must-haves but below the years or seniority bar, or most must-haves plus nice-to-haves; 1 = partial must-have coverage; 0 = off-domain.
  - Plant controlled hard negatives per JD: same title but a missing key skill, the right skills at the wrong seniority, skills present only as synonyms or in Vietnamese, and keyword-stuffed CVs.
  - With 30–50 JDs and 2,000–5,000 CVs, report NDCG@10/@20, Recall@50/@100 (the screening use case cares about not losing good candidates), MAP, and per-noise-type breakdowns.
  - Separately, report extraction metrics: per-field precision/recall/F1 for skills (canonical ID level) and exact match for years and dates.
- Report the matching score twice: on ground-truth IR (an oracle extraction) and on extracted IR. The gap isolates how much matching quality is lost to extraction and normalization errors. This is cheap with the existing `extracted_ir` and `match_cache` tables.
- The Research Square label-leakage finding implies the split should keep the CVs used for tuning weights or thresholds separate from those used for evaluation.
- Validate 100–200 pairs with a human or a strong LLM judge to check that the analytic grade matches perceived fit.

### Gaps
- The TalentCLEF 2026 Task A official metric and exact corpus size need confirmation from the overview paper.
- No Vietnamese CV–JD matching benchmark exists, as far as these searches found.

## Q5. Is 300–1,500 tokens realistic for CVs after PDF-to-text?

### Takeaway
Mostly yes for the median. Typical CVs are about 200–500 words, which is very roughly 300–700 English tokens. But the upper bound is too low for senior and project-heavy IT CVs and for Vietnamese text, which tokenizes less efficiently in many tokenizers (unverified here). Extraction artefacts add more. The PoC should include a tail up to about 3,000–4,000 tokens and measure token counts with the actual SLM tokenizer.

### Cited Findings
- From about 420K resumes on the Kickresume platform (2025), the median length is 365 words, and nearly 7 in 10 resumes have 200–500 words. An earlier analysis of successful resumes had a median of 443 words. This is a platform sample, not a research dataset. — [Kickresume resume statistics](https://www.kickresume.com/en/press/resume-statistics-structure/)
- An LLM resume-screening study notes that some resumes exceeded LLaMA2's 4,096-token limit and needed larger-context models, while saying such models are "well-suited to handle the length of most resumes". [OLDER, 2024] — [arXiv 2401.08315](https://arxiv.org/pdf/2401.08315)
- A resume pre-training study reports an average of about 1.95 pages and about 89 text segments per resume. — [arXiv 2404.13067](https://arxiv.org/pdf/2404.13067)
- No source was found that reports resume length in tokens for a parsing dataset.

### Inferences
- Rough conversion at about 1.3 tokens per English word (an estimate, not sourced): the 365-word median is about 475 tokens, and 500 words is about 650 tokens. A 2-page IT CV with project lists (600–1,000 words) lands around 800–1,300 tokens. Senior CVs with many projects can exceed 1,500.
- Recommend a long-tailed length distribution (e.g. log-normal with median about 600 tokens and about 5–10% above 1,500, capped near 4,000) rather than uniform 300–1,500. This tests context and latency limits, including the KV-cache and timeout behaviour of the SLM.
- Vietnamese diacritics and multi-byte UTF-8 often raise tokens per word for BPE tokenizers not trained heavily on Vietnamese. Token budgets for VI CVs should be measured with the chosen SLM's tokenizer before fixing limits.

### Gaps
- No sourced token statistics for Vietnamese CVs, nor for tokens-per-word ratios of Vietnamese in common SLM tokenizers (Qwen, Llama, Gemma).
- No data on how much PDF-to-text extraction inflates token counts (headers, footers, duplicated text).
