# Campaign Creation & Enrichment Architecture Redesign -- Research Document
# Started: 2026-04-29

## Research Question

How can we redesign the clay-enrichment pipeline to:

1. **Campaign creation flow** -- Add a "Next" step after campaign name + target description that triggers AI research into the campaign's ideal cold-email style. Show a draft email back to the user; allow feedback / regenerate / approve loop. The approved style becomes part of the campaign's persistent context for downstream email generation.

2. **Discovery layer** -- Replace the current "Gemini-generated search queries -> Brave/SearXNG -> parse results" pipeline with a single Gemini grounded-search call (or Deep Research) that takes campaign context and returns a list of candidate companies directly.

3. **Enrichment layer** -- Simplify the current two-step grounded research + structuring pipeline. The premise: Gemini's web-search tool is now strong enough to produce high-quality enrichment in a single call.

4. **Whole-stack** -- Identify other places where Gemini's grounded search / agentic capabilities can collapse multi-stage workers.

Constraints:
- Cost is not a constraint. High data accuracy beats cheap requests.
- Currently using Gemini 2.5 family (per memory + config).
- Output is downstream cold-email generation -- accuracy, freshness, and personalisation are what matter.

## Summary & Recommendations

### Research Scope
Investigated how to redesign the clay-enrichment 7-stage pipeline to (a) add a campaign-creation Next-button flow with AI-drafted cold-email style + human approval loop, (b) replace the SearXNG/Brave + Gemini-parser discovery chain with continuous Gemini grounded discovery, (c) collapse the multi-call enrichment / person-research / scoring stages, and (d) replace the email permutator with a higher-accuracy free-tier strategy. Compared three architecture candidates (A1 minimal, A2 Deep-Research everywhere, A3 hybrid). Pivoted to A1 per user direction. Designed a multi-strategy discovery rotation (F15) and a pattern-first email pipeline (F14).

### Key Conclusions

1. **Drop SearXNG, Brave, Decodo, scrape fallbacks, stale-refresh, email permutator, Deep Research.** All are made obsolete by Gemini 3 Pro grounded structured calls (single-call combined-tools support per F3/R7). The supporting code in `src/search/`, `src/people/contact_finder.py`, `src/people/email_permutation.py`, `src/people/helpers.verify_email_waterfall`, the SearXNG/Brave selection in `main.py`, and the `enrichment_stale_days` logic in `enrichment/worker.py` all retire.

2. **Each pipeline stage collapses to a single Gemini 3 Pro grounded structured call.** On Gemini 3, `google_search + url_context + responseJsonSchema` work in one `generateContent` request. The current two-step "research then structure" pattern in enrichment becomes one call. The two-step "person research then scoring" pattern becomes two single-call workers (kept separate per user direction). Discovery becomes one call per cycle per campaign per strategy.

3. **Continuous discovery uses 13-strategy rotation, not a single query.** Three tiers: intent signals (hiring, funding, leadership change, product launch, market expansion, regulatory), breadth axes (geography, sub-niche, certification, adjacency walking), long-tail (trade shows, awards, media lists). Each cycle picks one strategy by `campaigns.discovery_strategy_index % 13`. Tier 1 strategies refresh themselves naturally because new events occur daily/weekly; Tier 2 forces breadth coverage; Tier 3 surfaces the long tail. Adjacency walking (S10) creates a virtuous loop: enriched winners become seeds for the next adjacency cycle.

4. **Email pipeline is pattern-first, deterministic, no permutator.** Per company, one Hunter Domain Search call (free tier, 50 credits/month, cached forever in `companies.email_pattern`). Per contact, Gemini grounded "find published email" (catches the openly-published cases at ~$0.001 each). Else, deterministically construct from cached pattern + name + domain. Always SMTP verify the resulting address, regardless of source. One probe per contact, no waterfall. Contacts that can't be resolved drop out of outreach. Accuracy over coverage.

5. **Campaign creation Next button is fully synchronous Gemini 3.** Form has three inputs: name, target description, optional sample emails. Pressing Next triggers one Gemini 3 Pro grounded structured call that researches the ICP and the kind of cold email that resonates, then returns `{icp_brief, voice_profile, banned_phrases, sample_subject, sample_body}`. User reviews the sample. "Regenerate with feedback" runs a second Gemini call with the prior draft + user feedback as system context. Iterate until approve. On approve, all five fields persist on the `campaigns` row. No Deep Research, no async polling.

6. **Phase 2 enhancements (after base redesign ships):** Self-refining ICP via reply-feedback loop (refine `icp_brief` periodically based on which `outreach_status` rows produced positive replies). Cross-campaign cross-pollination (auto-link companies discovered for one campaign into other campaigns whose ICP also matches). Both require live outreach data flowing, so they layer on top of the base redesign.

7. **All prompts are strict and tier-defended (per F16).** The key cache can downshift the model under quota pressure -- Gemini 3 Pro is a *preference*, not a guarantee. Every prompt file follows the hardened template: explicit in-prompt JSON schema, field-by-field rules, type-appropriate empty values (`""`, `[]`, `0`, `false`), hard "Output ONLY JSON" rules, good/bad output examples, anti-fabrication rules. Weak-model output must match strong-model output structurally. Workers parse responses through a tolerant JSON extractor; parse failures trigger one retry with the malformed output appended as context. Tier-aware code paths split the single-call combined-tools path into the legacy two-step (grounded research -> non-grounded structuring) when the pool reports a Gemini 2.5 fallback served the request -- the output schema is invariant.

### Recommended Approach -- A1 LOCKED with F14 + F15 enhancements
**Architecture:** Continuous async-loop pipeline of single-call Gemini 3 Pro grounded structured workers. SearXNG/Brave/Decodo retired. No Deep Research anywhere. Email pipeline is pattern-first via Hunter free tier + Gemini grounded + SMTP verify. Discovery uses 13-strategy rotation. Campaign creation has a synchronous Next-button flow that drafts and human-approves the per-campaign cold-email style.

**Rationale:**
- Cost is bounded (~$0.05/company/cycle Gemini cost; free Hunter tier handles 50 unique companies/month patterns; SMTP verify is free).
- Latency stays in current shape -- 5-min cycles, sub-second per call. No 20-min Deep Research blocking anything.
- Accuracy gains come from Gemini 3's combined-tool single-call (eliminates round-trip parse failures), pattern-first emails (eliminates SMTP-probe waste), and 13-strategy rotation (eliminates discovery saturation).
- All workers stay continuous loops; failure isolation preserved by keeping person_research and scoring as separate workers.
- Implementation is incremental: each stage can be migrated independently behind a config flag, with rollback to current behavior if needed.

**Key risks:**
- Hunter free tier could be exhausted faster than expected if many new domains land in a short window. Mitigation: open-source `email-pattern-finder` (R14) as the unpaid fallback. Monitor `companies.email_pattern_source` distribution.
- Gemini grounded search may saturate per-strategy in a heavily-targeted ICP (e.g., "EU streetwear DTC under 100 employees" is a small universe). The 13-strategy rotation mitigates by tapping different distributions; long-tail strategies catch the residue. Adjacency walking exploits early winners.
- Multi-tenant rate limits (Tier 1 paid = 150-300 RPM, F12) are far above the pipeline's burst rate, but Deep-Research-free design means we avoid the 60-min interaction lifecycle entirely.
- Coverage trade-off on emails: contacts at companies where neither Hunter pattern detection nor Gemini grounded surfacing works will be dropped from outreach. User has explicitly accepted this.

### Next Steps
1. Run `/discuss campaign_creation_redesign` (or equivalent planning step) with `@research/campaign_creation_redesign.md` to design the migration sequence -- which stage migrates first, schema migrations, config-flag rollouts, deprecation order for SearXNG/Brave/Decodo/permutator code.
2. Schema migrations to draft and review:
   - `ALTER TABLE campaigns ADD COLUMN email_style_profile TEXT NOT NULL DEFAULT '', ADD COLUMN sample_email_subject TEXT, ADD COLUMN sample_email_body TEXT, ADD COLUMN icp_brief TEXT NOT NULL DEFAULT '', ADD COLUMN banned_phrases JSONB NOT NULL DEFAULT '[]'::jsonb, ADD COLUMN discovery_strategy_index INTEGER NOT NULL DEFAULT 0;`
   - `ALTER TABLE companies ADD COLUMN email_pattern TEXT, ADD COLUMN email_pattern_source TEXT;`
3. New code modules to create:
   - `src/people/pattern_lookup.py` -- Hunter Domain Search wrapper with Postgres-backed cache.
   - `src/people/published_email_finder.py` -- Gemini grounded "find published email" call.
   - `src/discovery/strategies.py` -- the 13 strategy templates.
   - `src/campaign_brief/` (new feature dir) -- the Next-button Gemini call + regenerate-with-feedback handler. Web endpoint in `web/src/app/api/`.
4. Code paths to retire (in order):
   - `src/people/email_permutation.py` and `src/people/helpers.py:verify_email_waterfall`.
   - `src/search/` (SearXNG, Brave, scraper resolver).
   - `src/people/contact_finder.py`.
   - `src/enrichment/helpers.py:scrape_fallback`.
   - The `enrichment_stale_days` logic and `companies.last_enriched_at` gating in `enrichment/worker.py`.
   - The two-step grounded research + structuring split in `enrichment/worker.py` and the prompts in `src/enrichment/prompts/research.py` + `structure.py` (collapse to one prompt).
   - The Gemini client's grounding-vs-json-mode incompatibility branch (`src/gemini/client.py:64-73`) once Gemini 3 Pro is the locked model.
5. Hunter API key wiring -- user provides key at implementation time; store via the existing api_keys / credentials pattern.
6. Web flow -- multi-step campaign-creation form: step 1 (name, target description, optional sample emails), step 2 (review AI plan + draft sample), step 3 (regenerate-with-feedback loop until approve, then save).
7. Phase 2 (after Phase 1 ships and outreach data flows): self-refining ICP loop, cross-campaign cross-pollination.

8. **Prompt-hardening deliverables (per F16) -- non-negotiable:**
   - Every new or rewritten prompt file (`src/discovery/strategies.py`, `src/campaign_brief/prompts.py`, `src/enrichment/prompts/single_call.py`, `src/people/prompts.py`, `src/person_research/prompts.py`, `src/scoring/prompts.py`, `src/email/prompts.py`) follows the **Strict Prompt Template** below. Output structure must be identical across model tiers from Gemini 3 Pro down through Gemini 2.5 Flash.
   - Update `src/gemini/client.py` so callers can detect which tier served the request (the pool already returns model metadata; surface it on the result dict). Tier-aware single-vs-two-step splitting lives in the worker, not the client.
   - Add a tolerant JSON extractor (`src/utils/json_extract.py`) that handles markdown fences, leading/trailing prose, partial truncation. Used by every worker after `gemini_client.generate(...)`.
   - Add a single-retry-on-malformed-JSON helper (`src/utils/json_retry.py`) that re-runs a Gemini call with the prior malformed output appended as context plus an explicit "Return ONLY the JSON object, no prose, no markdown fences" instruction.
   - Add a prompt-golden-test harness in `tests/prompts/` that runs each new prompt against the same input across multiple tier configurations (mocked or live) and asserts schema compliance. CI gate.
   - Migrate the existing `src/gemini/client.py:64-73` grounding-vs-json-mode incompatibility branch into a tier-detection branch: on Gemini 3 the combined call works; on 2.5 the wrapper transparently splits into two calls and the caller still receives a single typed result.

### Strict Prompt Template (locked spec for all redesign prompts)
Every prompt file must follow this structure verbatim. The prompt teaches the model to produce strong-model output regardless of which tier served the call.

```
## Task
<one-line statement of what to do>

## Inputs (each is a templated placeholder filled by the caller)
- {input_a}: <semantics, type, example>
- {input_b}: <semantics, type, example>

## Output Format -- EXACT
Return ONLY a valid JSON object matching this schema. No markdown fences. No prose before or after. No explanation. No preamble.

{
  "field_a": "string -- max 500 chars, no newlines",
  "field_b": ["string"],
  "field_c": 0,
  "field_d": false
}

### Field-by-field rules
- field_a: <semantics>. Use empty string "" if not determinable. NEVER write "Unknown", "N/A", "No data found", or any sentinel string.
- field_b: list of strings. Empty list [] if no items. Each string max 100 chars.
- field_c: integer 1-10. Use 0 if no signal.
- field_d: boolean. false if not determinable.

## Process -- follow exactly
1. <concrete step>
2. <concrete step>
3. <concrete step>

## Hard Rules (model MUST obey regardless of capability)
- Output is JSON ONLY. No prose before or after. No markdown fences.
- If a field cannot be filled, use the type-appropriate empty value: "" for strings, [] for lists, 0 for integers, false for booleans.
- Never fabricate facts. If uncertain, output the empty value.
- Never use emojis.
- Never include keys not in the schema. Never omit keys in the schema.
- Never include comments inside the JSON.

## Output Examples
### Good output
{"field_a": "Patagonia is a US outdoor brand with EU operations", "field_b": ["sustainability", "outdoor"], "field_c": 8, "field_d": true}

### Bad outputs (do NOT do these)
- "Here is the JSON: {...}"          (has prose before)
- "```json\n{...}\n```"               (has markdown fence)
- {"field_a": "Unknown", ...}        (uses sentinel string instead of "")
- {"field_a": "...", "extra": "..."} (extra keys not in schema)
- {"field_a": "..."}                 (missing required keys)
```

The template is enforced by code review and by the prompt-golden-test harness. New prompts that don't follow it are rejected.

## Key Findings

### F1: Gemini Deep Research API exists and matches the redesign brief almost exactly
**Finding:** Google launched two new agents on the Gemini API on 2026-04-21: `deep-research-preview-04-2026` (~$1-3/task, 80 searches, 250k in / 60k out tokens) and `deep-research-max-preview-04-2026` (~$3-7/task, 160 searches, 900k in / 80k out tokens). Both run on Gemini 3.1 Pro via the Interactions API with `background=True`. They iterate planning -> searching -> reading -> reasoning autonomously and return cited reports. They support MCP, URL Context, file uploads, code execution, and a "collaborative planning" hook where the caller can review/refine the plan before execution.
**Evidence:** ai.google.dev/gemini-api/docs/deep-research; blog.google announcement 2026-04-21.
**Implications:** This is a near-perfect fit for both the discovery layer (pull a fresh ICP-matched company list) and the enrichment + person-research layers (one comprehensive report per company, citations included). The 20-minute typical latency is fine for an offline, async pipeline running on a 5-minute cycle.

### F2: Deep Research does NOT support structured output natively
**Finding:** The Gemini docs explicitly state "The Deep Research Agent currently doesn't support structured outputs." Output is a free-text report with citations.
**Evidence:** ai.google.dev/gemini-api/docs/deep-research API reference.
**Implications:** Same shape as our current two-step enrichment: grounded research -> JSON-structuring pass. A Deep-Research-driven design must keep a small structuring step (a non-grounded `json_mode` Gemini call). This is cheap and the structuring prompt can be much shorter because the input report is already comprehensive.

### F3: Standard `google_search` grounding on Gemini 3 supports tool combos and JSON mode in one call
**Finding:** On Gemini 3 models, `google_search` grounding can be combined in a single API call with code execution, URL context, custom function calling, and structured output. Billing is per executed search query (not per prompt) on Gemini 3. Response includes `groundingMetadata` with `webSearchQueries`, `groundingChunks`, and `groundingSupports` for inline citations.
**Evidence:** ai.google.dev/gemini-api/docs/google-search.
**Implications:** For tasks where a few searches are sufficient (e.g. validating one company, finding contacts at one domain), a single Gemini 3 grounded call with structured-output schema replaces the current "scrape + parse" two-step. Deep Research is overkill for those cases. We end up with a two-tier strategy: Deep Research for breadth (discovery, full company profile), grounded Gemini 3 for depth on a known target (website resolution, contact extraction, person mini-research).

### F4: Current discovery layer is a 3-step search-engine pipeline that Gemini can replace end-to-end
**Finding:** `src/discovery/worker.py:67-275` runs: (1) Gemini generates 10-20 queries from `campaign_target` (not grounded), (2) Brave/SearXNG executes each query and collects snippets, (3) Gemini parses snippets into company JSON. SearXNG-via-Decodo and Brave key are both still configured. Discovery then writes companies with `Discovered` status; enrichment picks them up.
**Evidence:** Code read of `discovery/worker.py`, `discovery/prompts.py`. Memory `reference_searxng_proxy.md` confirms SearXNG runs on the GCP server via Decodo proxy.
**Implications:** Three round-trips and an external scraper become one Deep Research call: input = full campaign context + ICP, output = "list of N matching companies with name, website, location, one-line fit reason, citations". The query-generation prompt and the SearXNG infrastructure both become dead weight. Decodo proxy can be retired (or kept only for SMTP / contact-side work).

### F5: Current enrichment layer has 4 LLM calls + 1-2 search calls per company
**Finding:** `src/enrichment/worker.py` per-company chain: (a) website resolver via SearXNG, (b) optional grounded Gemini website-lookup fallback, (c) grounded Gemini research (free text, ~9 categories), (d) JSON-structuring Gemini call, (e) optional scrape fallback. Each call is sequential and serially gated by website resolution.
**Evidence:** Code read of `enrichment/worker.py:170-245`, `enrichment/prompts/research.py`, `enrichment/prompts/structure.py`.
**Implications:** Steps (a)+(b) collapse: Deep Research can find the canonical website while researching the company; or a single grounded Gemini 3 call with `URL Context + google_search + json schema` does both lookup and structuring. Step (e) (scrape fallback) is obsolete once Deep Research is the primary path; if Deep Research fails for a company, the company simply has poor public footprint and is not a good lead anyway. Net: 5 calls -> 1-2 calls.

### F6: Person research + scoring is also a duplicated parse cycle
**Finding:** `src/person_research/worker.py` runs one grounded Gemini call per contact, stores free text. `src/scoring/worker.py` then re-reads that free text + company context and structures it per campaign into job_title + scoring + reasoning. Person research and scoring run as two separate workers with their own poll cycles.
**Evidence:** Code read of `person_research/worker.py:1-60`, `scoring/worker.py:1-60`.
**Implications:** Either (a) move structuring inline with research like enrichment does (research step + structuring step in same worker), or (b) collapse all three person-side steps into one Deep Research call per (contact, campaign) pair. Option (b) is more accurate (Deep Research can pull current activity, recent role moves, content the contact has authored); cost is ~$1-3/contact which the user has agreed to.

### F7: AI-generated cold emails are now baseline; per-campaign style is the differentiator
**Finding:** 2026 industry data: AI-personalized B2B emails get 2-3x higher reply rates than templates, but inboxes are now full of generic AI copy. Top performers win on micro-segmentation, problem-focused messaging, and per-campaign style/voice that humans approve.
**Evidence:** Saleshandy 2026 Cold Email AI report; Instantly 2026 benchmark; Salesforge AI personalization report; martechseries 2026-04 industry data.
**Implications:** The user's "Next button -> AI-drafts-style -> human-approves" flow IS the right pattern. The approved style should be stored as part of the campaign record and injected as a system prompt into every downstream email_gen call. Without this anchor, the email generator will drift to generic AI voice.

## Data & Evidence

### Current pipeline call shape (per company processed end-to-end)
- Discovery: 1 query-gen call (Gemini, no grounding) + ~15 SearXNG/Brave searches + 1 parse call (Gemini json) = 2 LLM + 15 search
- Enrichment: 1 SearXNG resolver + (0-1 Gemini grounded website lookup) + 1 grounded research + 1 structuring + (0-1 scrape fallback) = 2-4 LLM + 1-2 search
- People: 1 SearXNG search + 1 parse call + 0-3 SMTP probes per email permutation per contact = 2 LLM + 1 search + N SMTP per contact
- Person research: 1 grounded call per contact = 1 LLM
- Scoring: 1 structuring call per (contact x campaign) pair = 1 LLM
- Email gen: 1 generation call per (contact x campaign) = 1 LLM

Per company with K contacts and M campaigns linked: ~7 + 2K + 2KM LLM calls + 16+K external searches.

### Pricing reference points
- Gemini 2.5 Pro: ~$1.25/M input, ~$10/M output (2026 listed)
- Gemini 3.1 Pro (via Deep Research): ~$1-3 per task baseline, $3-7 per Max task
- Brave Search API: ~$3/1k queries (free tier 2k/mo)
- SearXNG self-hosted: server cost only, but Decodo proxy ~$10-50/mo
- 20 RPD free-tier Gemini was the prior bottleneck (memory `project_gemini_quota.md`); paid billing is now the assumption

## Literature & References

### R1: Gemini Deep Research API (developer docs)
**Source:** https://ai.google.dev/gemini-api/docs/deep-research
**Summary:** Two model IDs (`deep-research-preview-04-2026`, `deep-research-max-preview-04-2026`) accessible via Interactions API with `background=True`. Supports MCP, URL Context, code execution, file uploads, multimodal. No structured outputs. 20-min typical, 60-min max latency.
**Relevance:** Foundation for the redesign -- both discovery and enrichment can call this.

### R2: Grounding with Google Search (developer docs)
**Source:** https://ai.google.dev/gemini-api/docs/google-search
**Summary:** Single-call grounded search on Gemini 2.5/3 with `google_search` tool. Gemini 3 bills per query, supports tool combos and structured outputs in the same call.
**Relevance:** Lighter alternative to Deep Research for known-target lookups (website resolution, single-company validation, contact discovery).

### R3: Deep Research Max launch (Google blog)
**Source:** https://blog.google/innovation-and-ai/models-and-research/gemini-models/next-generation-gemini-deep-research/
**Summary:** Built on Gemini 3.1 Pro with extended test-time compute. Generates charts/infographics natively. Has "collaborative planning" review-before-execute phase. Two deployment tiers: Deep Research (lower latency/cost) and Deep Research Max (asynchronous max-comprehensiveness).
**Relevance:** "Collaborative planning" is the exact mechanism we want for the campaign Next-button flow -- show the research plan to the user, let them refine before kicking off the cold-email-style draft.

### R4: 2026 cold email industry benchmarks
**Source:** https://martechseries.com/content/email-mktg/b2b-cold-email-reply-rates-jump-2-3x-when-ai-personalization-replaces-templates-new-industry-data-reveals/
**Summary:** AI-personalized cold email gets 2-3x reply rates over templates. The 2026 problem: AI copy is now baseline, generic AI emails fail. Differentiation is now micro-segmentation, problem-focused angle, per-campaign voice.
**Relevance:** Justifies persisting an approved per-campaign style at the campaign record level rather than regenerating ad-hoc per email.

### R5: Saleshandy 2026 Cold Email AI guide
**Source:** https://www.saleshandy.com/blog/cold-email-ai/
**Summary:** Best practice is human-in-the-loop fine-tuning of AI copy to lock brand voice; AI is best at variation generation, follow-ups, and tone adjustment, not initial campaign-style discovery without human anchor.
**Relevance:** Backs the user's "human approves the style template" gating step.

### R6: Salesforge 2026 AI cold email strategies
**Source:** https://www.salesforge.ai/blog/10-ai-powered-cold-email-strategies
**Summary:** Top campaigns use micro-segmentation, problem-focused messaging, frequent A/B, and engagement-based delivery feedback. Cold-start campaigns benefit most from a strong per-segment template that humans iterated on.
**Relevance:** Confirms the value of campaign-level style anchoring.

### R7: Gemini 3 Pro -- structured output + grounded search + URL context, one call
**Source:** https://ai.google.dev/gemini-api/docs/structured-output / https://ai.google.dev/gemini-api/docs/gemini-3
**Summary:** On Gemini 3 Pro, a single `generateContent` request can include `tools=[{"google_search": {}}, {"url_context": {}}]` together with `responseMimeType="application/json"` and `responseJsonSchema=...`. The model searches, reads referenced URLs, and emits typed JSON in one round trip.
**Relevance:** This is what replaces the current two-step "grounded research -> JSON structure" pattern in `enrichment/worker.py`. One call instead of two, with citations attached.

### R8: Deep Research collaborative planning is programmatic
**Source:** https://ai.google.dev/gemini-api/docs/deep-research / buildfastwithai 2026 tutorial
**Summary:** Setting `agent_config={"collaborative_planning": True}` on the initial `client.interactions.create()` call returns a research plan instead of executing immediately. A follow-up `interactions.create(previous_interaction_id=...)` with the user's refinement keeps the conversation in planning mode until the caller flips it off. Then the agent runs the refined plan with `background=True` and the caller polls or streams.
**Relevance:** This IS the "Next button" mechanism the user wants. The campaign creation UI gets two screens: (1) name + target description, (2) review-the-plan + feedback. Once approved, the agent generates the cold-email style/template and the campaign is created with both the target description AND the approved email style.

### R9: Clay and Apollo are evolving toward the agentic-LLM model
**Source:** https://www.landbase.com/blog/top-ai-platforms-for-semantic-b2b-search / https://prospeo.io/s/icp-ai-agent / https://www.octavehq.com/post/using-clay-ai-research-with-your-gtm-data
**Summary:** 2026 winners (Clay, Landbase, Octave) define ICP in natural language and use LLM agents over 1,000+ business signals to qualify in real time, replacing static-database filtering. Static DB tools (Apollo, ZoomInfo) are losing ground for accuracy on mid-market and emerging companies.
**Relevance:** Validates the "Gemini agent does discovery directly" approach for our exact niche (mid-market EU fashion). Static DBs (Apollo) underperform on the long tail of emerging brands; LLMs over fresh web data outperform.

### R10: Modular three-layer prompt design for brand voice
**Source:** https://brimlabs.ai/blog/llm-personas-how-system-prompts-influence-style-tone-and-intent/ / https://word.studio/tone-of-voice-style-prompts-descriptions/ / https://searchengineland.com/guide/how-to-train-in-house-llms-on-brand-voice
**Summary:** Best practice is splitting prompts into (1) Persona/Voice layer (vocabulary, cadence, dos/donts), (2) Constraints layer (length, format, banned phrases), (3) Context/Source layer (per-prospect facts). The voice layer should be a one-page brief stored once per campaign, not regenerated.
**Relevance:** The "approved email style" the user wants to capture is exactly the Persona/Voice layer. Stored on `campaigns.email_style_profile`, prepended to `GENERATE_EMAIL` for every email in that campaign.

### R11: Hunter.io / Apollo email accuracy still beats LLM-only email finding
**Source:** https://www.cleanlist.ai/blog/2026-03-07-hunter-vs-apollo / https://generect.com/blog/hunter-io-api/
**Summary:** Hunter (107M contacts) and Apollo (275M) achieve <2% bounce after their own verification, but Hunter's "pattern guessing" (first.last format) drops accuracy on decision-makers. LLMs cannot reliably extract verified emails from open-web sources because emails are not indexed publicly. The 2026 best practice is Hunter/Apollo for the email itself, LLM for context/personalization.
**Relevance:** Email permutation + SMTP verify (current people layer) stays. We don't replace it with LLM grounding. But we CAN replace the SearXNG-based contact discovery (finding the *names* of decision-makers) with Gemini grounded search -- and then run the existing permutator + verifier on the names found.

### F14: User-locked email-finding pipeline (2026-04-29) -- pattern-first, no permutator
**Finding:** User confirmed the email-discovery chain. Locked sequence per contact:
1. **Per company (cached forever in `companies.email_pattern`):** call Hunter Domain Search free tier once. Store the returned pattern (e.g. `{first}.{last}`).
2. **Per contact:** Gemini grounded call -- "find published email for `<first> <last>` at `<domain>`". If a public email is found in the open web (team pages, conference bios, GitHub commits, press releases), use it directly.
3. **Else:** deterministically construct the email from the cached pattern + the contact's first/last name + the company domain. No call.
4. **Always:** SMTP verify the resulting email regardless of source (Gemini-found OR pattern-constructed). Set `email_verified = (smtp_probe_result == ok)`.
5. **If pattern is missing AND Gemini finds nothing:** contact is stored with `email = ""` and `email_verified = false`. Downstream campaign-scoring + email-gen skip it. No fallback construction.
6. **No permutator. No SMTP probing across multiple candidates.** A single email per contact, verified or not.

**Evidence:** User message 2026-04-29 in this research session.
**Implications:**
- `src/people/email_permutation.py` and the `EmailPermutator` class become dead code. Worker no longer iterates through 8-12 candidate addresses per contact.
- `src/people/smtp_verify/` stays as the single email verifier, but is called once per contact instead of N times per contact.
- `src/people/helpers.py:verify_email_waterfall` (waterfall over permutations) can be removed.
- New `src/people/pattern_lookup.py` module wraps Hunter Domain Search with a Postgres-backed cache (`companies.email_pattern`, `companies.email_pattern_source` -- `hunter` / `gemini` / `none`).
- New schema migration: `ALTER TABLE companies ADD COLUMN email_pattern TEXT, ADD COLUMN email_pattern_source TEXT`.
- Hunter API key needs to be stored alongside other API keys (likely in `notes/credentials.local.md` and surfaced via `src.config`).
- Open thread on Hunter / Apollo (in Open Threads section) is **resolved**: yes Hunter free tier, no Apollo.
- Coverage trade-off explicitly accepted: contacts at companies where Hunter has no pattern AND no email is publicly published get `email_verified = false` and are dropped from outreach. This is the user's stated preference: accuracy over coverage.

### F8: User direction (locked 2026-04-29) -- no Deep Research, no stale refresh, infinite loops
**Finding:** User confirmed the redesign direction:
1. Campaign creation Next button uses standard Gemini 3 grounded calls -- not Deep Research. Fast turn-around for sample-email feedback loops.
2. Discovery runs as a continuous infinite loop; no Deep Research scheduled sweeps.
3. SearXNG / Brave / Decodo proxy infrastructure is retired entirely. Pure Gemini grounded search for everything.
4. No data refresh / no `enrichment_stale_days` re-enrichment. Once a company or contact is enriched, the data persists; we don't re-run on a schedule.
5. The whole architecture is single-call Gemini 3 Pro with grounded search + structured output, in continuous worker loops.
**Evidence:** User message 2026-04-29 in this research session.
**Implications:** Architecture candidate A1 (Minimal Gemini-Grounded Refactor) is the locked direction. A2 and A3 move to Discarded. Schema changes shrink: only `campaigns.email_style_profile` (and the sample email fields) are needed. No `interaction_id`, no `brief_status`, no async polling worker.

### F10: Hunter's Domain Search exposes the company's email pattern -- one credit unlocks all contacts at a company
**Finding:** Hunter's `GET /v2/domain-search?domain=X` endpoint returns a `pattern` field (e.g. `{first}.{last}`, `{f}{last}`, `{first}`) plus up to 10 known emails at that domain. One API credit = one pattern detection. Free tier is 50 credits/month, permanent. Once the pattern is known and cached, every contact discovered at that domain produces a deterministic constructed email -- no per-contact API cost.
**Evidence:** https://hunter.io/api/domain-search ; https://hunter.io/api ; rate limited to 15 RPS / 500 RPM; free plan results capped at first 10 emails.
**Implications:** Per company we make ONE Hunter call (cached forever -- patterns don't churn). 50 free credits/month = patterns for 50 unique companies/month, more than enough for current pipeline volume. Paid tier ($34/mo) unlocks 500 patterns/month if scale demands. Combined with our existing SMTP verifier this gives us the same accuracy profile as paid email-finders at zero or near-zero cost.

### F11: Open-source `email-pattern-finder` replicates Hunter's domain-pattern detection for free
**Finding:** The Apify-published `email-pattern-finder` (open source on GitHub) detects company email patterns from public signals only: company website team pages, GitHub public commit author emails, WHOIS/RDAP registrant fields, with optional Hunter integration. Outputs a detected pattern, confidence score, and ready-to-use addresses. Twelve pattern templates evaluated.
**Evidence:** https://github.com/apifyforge/email-pattern-finder
**Implications:** Backup or replacement for Hunter when out-of-credits. GitHub commit harvesting is especially strong for tech-forward fashion brands (engineers' commits expose `firstname.lastname@brand.com`). Means "pattern detection" can run fully free at unbounded scale. Trade-off: implementation effort (~200 lines Python) and lower coverage on companies with no GitHub presence and locked-down team pages.

### F12: Partial-mask reconstruction is mostly redundant once we have pattern + name + domain
**Finding:** Sites like RocketReach / Lusha / ContactOut sometimes display masked emails (`j****.s****@p******.com`) in their UI as paywall teasers, but this is almost always behind a login wall and scraping it is a clear ToS violation. More importantly: once we have (a) the email PATTERN from Hunter or open-source detection and (b) the contact's first+last name and (c) the domain, we already have the full email deterministically. Mask information adds no signal in that case.
**Evidence:** Hunter pattern endpoint returns `{first}.{last}` style template; combined with name+domain, the email is fully determined. Manual review of RocketReach / Lusha shows mask reveal requires logged-in session.
**Implications:** Mask reconstruction is only useful in a narrow edge case: the pattern is unusual / unknown for that domain AND the mask happens to reveal a length or character that disambiguates. Even there, Gemini grounded search for "exemplar email at $domain" is a cleaner free signal than scraping a paywalled mask. Mask-reconstruction therefore drops to "interesting-but-not-worth-implementing" tier; the real win is pattern-first lookup.

### F13: Gemini grounded search is the right primitive for emails published explicitly on the open web
**Finding:** A material fraction of decision-maker emails are published openly: company team pages list senior contacts, conference speaker bios include emails, GitHub public commits expose engineer addresses, press release boilerplate lists PR contacts, founder profiles on Crunchbase / AngelList sometimes show direct emails. Standard Gemini grounded search can surface these in one call when prompted explicitly.
**Evidence:** General observation; corroborated by `email-pattern-finder` using these exact sources for pattern detection (F11). Hunter pattern detection internally uses these too (F10).
**Implications:** Add an explicit "search the open web for `Jane Smith` `patagonia.com` email" step inside the people worker before falling back to pattern construction. Costs ~$0.001 per Gemini call (negligible) and catches the cases where the email is literally published. Pattern + SMTP verify becomes the fallback path, not the primary.

### F9: Continuous-loop discovery needs explicit "already-found" feedback to the model
**Finding:** If discovery runs forever in a tight loop with the same campaign target, Gemini grounded search will return the same top-ranked candidates over and over. The current discovery code dedupes on `companies_db.find_by_name` AFTER the LLM returns, which means tokens and search budget are wasted on duplicates.
**Evidence:** `src/discovery/worker.py:231-275` -- dedup is strictly post-hoc by name.
**Implications:** The new discovery prompt must include the already-known company names as context and instruct the model to *exclude* them and find new candidates. Without this, every cycle returns the same 20 companies and the discoverable universe is never expanded. NOTE: F15 supersedes this with a stronger multi-strategy rotation design -- exclude-list is necessary but not sufficient.

### F16: Prompt files must be strict + self-defending because the key cache can downshift the model
**Finding:** The Gemini supply path runs through `src/api_keys/retry_with_fallback.py` (`KeyPoolManager` per memory `project_redesign_decisions.md` D10/D12). The pool rotates keys, descends tiers under quota pressure, and trips a circuit breaker -- meaning a request preferring Gemini 3 Pro can land on Gemini 2.5 Pro, Gemini 2.5 Flash, or an even weaker tier when the higher tiers are unavailable. Architecture sets a *preference*, not a guarantee.
**Evidence:** `src/gemini/client.py:35-39` imports from `src.api_keys.retry_with_fallback`. Existing client documentation states "Key selection, tier descent, per-key 429 rotation, and the pool-level circuit breaker are owned by `KeyPoolManager`." Some redesign primitives (combined `google_search + url_context + responseJsonSchema` in one call) require Gemini 3; on Gemini 2.5 grounding and json_mode are mutually exclusive (per `src/gemini/client.py:64-73`).
**Implications:** Prompts must produce identical structure and quality regardless of which tier serves the request. Two complementary defenses are needed:
1. **Strict prompt design (the prompt itself defends).** Every prompt file follows a hardened template -- explicit JSON schema in-prompt, field-by-field rules, type-appropriate empty values, hard "Output ONLY JSON, no prose, no markdown fences" rules, good/bad output examples, anti-fabrication rules. The prompt teaches a weak model how to behave like a strong one.
2. **Tier-aware code paths (the worker defends).** When the pool reports Gemini 3 served the call, callers exploit combined tools (one call). When the pool falls back to 2.5, the wrapper auto-splits into the legacy two-step (grounded research -> non-grounded structuring) and the structuring prompt parses the grounded text into the same output schema. The output type is invariant; only the call shape changes underneath.
3. **Robust JSON parsing.** All callers route response text through a tolerant JSON extractor that handles markdown fences, leading/trailing prose, and partial truncation. Parse failures trigger one retry with the malformed output appended as "your previous output was malformed, return ONLY the JSON object" before bubbling.

This is non-negotiable for the redesign: the locked single-call enrichment / single-call person-research / single-call scoring all assume strong-model behavior. Without F16's defenses, a tier downshift produces malformed JSON and breaks the worker's status transitions, leaving rows stuck mid-pipeline.

### F15: Continuous-loop discovery -- multi-strategy rotation with intent signals (the smart pattern)
**Finding:** The 2026 industry-leading approach (Clay, ZoomInfo, 6sense, Apollo) replaces "static-list prospecting" with "live, signal-led account discovery." Instead of one search query that returns the same top-ranked companies forever, the discovery loop rotates through multiple search strategies, each tapping a different slice of the universe. The highest-converting signal types per the 2026 G2 / Reply / 6sense data: leadership changes, funding events, hiring velocity, product launches, regulatory milestones.
**Evidence:** https://reply.io/blog/intent-signals/ ; https://learn.g2.com/ai-sales-intelligence-in-prospecting ; https://www.clay.com/ ; https://www.autobound.ai/blog/state-of-ai-sales-prospecting-2026
**Implications:** Each campaign maintains a `discovery_strategy_index` (integer, increments per cycle, modulo number of strategies). Each cycle the worker picks one strategy and runs a single Gemini grounded structured call with that strategy's prompt template, the campaign's `icp_brief`, the exclude-list of already-known names, and (for adjacency strategies) the current top-N highest-DPP-score companies as positive examples. After a full rotation, restart from strategy 0 -- but timeline / signal strategies will surface different companies because the world has moved.

**Recommended strategy rotation (13 strategies, full rotation ~65 min at 5-min cycle):**

*Tier 1 -- intent signals (highest freshness, surface companies in motion):*
- S01: Hiring signal -- "$ICP brands that posted a sustainability/compliance/DPP-adjacent role in the last 60 days"
- S02: Funding signal -- "$ICP brands that raised seed/Series A/strategic in the last 6 months"
- S03: Leadership-change signal -- "$ICP brands with new CEO/CMO/Head of Sustainability in the last 90 days"
- S04: Product-launch signal -- "$ICP brands that launched new collections this quarter"
- S05: Market-expansion signal -- "$ICP brands that just entered new EU markets"
- S06: Regulatory signal -- "$ICP brands publicly preparing for ESPR / EU DPP / Ecodesign compliance"

*Tier 2 -- breadth coverage (rotate through ICP axes):*
- S07: Geographic micro-segment -- rotate Copenhagen / Stockholm / Berlin / Amsterdam / Paris / Milan / Barcelona / Lisbon / Antwerp / Eindhoven (sub-rotates inside the call, e.g. "$ICP brands headquartered in Copenhagen")
- S08: Sub-niche cycling -- rotate streetwear / denim / footwear / eyewear / accessories / swimwear / lingerie / kidswear / vintage / athletic
- S09: Certification cycling -- rotate B-Corp / GOTS / OEKO-TEX / Fair Trade / Bluesign / Cradle to Cradle
- S10: Adjacency walking -- "brands similar to {top 3 highest-DPP-score companies in this campaign}" (positive-seed expansion)

*Tier 3 -- long-tail signals (run occasionally):*
- S11: Trade show exhibitor lists -- "Premium Berlin 2026 exhibitors", "Pitti Uomo new brands", "Copenhagen Fashion Week emerging brands"
- S12: Award/recognition lists -- "Drapers Sustainable Fashion Awards finalists", "Forbes 30 Under 30 Europe Fashion", "BoF 500"
- S13: Media-list discovery -- "Business of Fashion EU emerging brands last 3 months", "Vogue Business sustainable EU brands"

**Each strategy is just a different system prompt + different user message; the worker still makes one Gemini grounded structured call per cycle per campaign.** No new infrastructure required. The strategies are templated with placeholders (`$ICP`, `$EXCLUDED_NAMES`, `$TOP_SEEDS`) filled from the campaign row.

**Why this beats single-query exclude-list:**
- Each strategy taps a fundamentally different distribution of the company universe -- they are not redundant searches.
- Tier 1 strategies refresh themselves naturally: new hires happen daily, funding rounds close weekly, product launches roll seasonally. The same prompt re-run a week later returns NEW companies because new events have occurred.
- Adjacency walking (S10) creates a virtuous loop with enrichment: as we identify high-DPP-score winners, the next adjacency cycle uses them as seeds, surfacing more companies in the same cluster.
- Tier 2 forces breadth: we don't accidentally miss the entire German market because the model defaulted to Dutch brands.
- Tier 3 surfaces the long tail (event-driven, awards-driven) that headline search rarely returns.

**Schema additions for this design:**
- `campaigns.discovery_strategy_index INTEGER NOT NULL DEFAULT 0`
- `campaigns.icp_brief TEXT NOT NULL DEFAULT ''` (already planned for the Next-button flow)
- Optionally: `campaigns.last_strategy_run_at TIMESTAMPTZ` for observability (which strategy ran when)

### R13: Hunter Domain Search API
**Source:** https://hunter.io/api/domain-search
**Summary:** REST endpoint `GET https://api.hunter.io/v2/domain-search?domain=X&api_key=Y` returns the company's email pattern, organization metadata, and up to 10 known emails. Costs 1 credit per call. Free tier 50 credits/month, permanent.
**Relevance:** Single source of truth for the email pattern per domain. Pattern is cached forever in our DB; subsequent contacts at the same company use the cached pattern and never call Hunter again.

### R14: Open-source email pattern finder
**Source:** https://github.com/apifyforge/email-pattern-finder
**Summary:** Detects email patterns from publicly-visible signals (team pages, GitHub commits, WHOIS, optional Hunter). 12 pattern templates, confidence scoring, ranked alternates. MIT-licensed.
**Relevance:** Free fallback when Hunter is over-quota or ToS-restrictive. Can be vendored or used as a reference implementation in `src/people/pattern_detector.py`.

### R15: Email scraping legal landscape
**Source:** https://seamless.ai/customers/blog/technology/email-extractor-legality
**Summary:** Scraping publicly-rendered pages without explicit ToS prohibition is generally legal in the US. Scraping login-walled or ToS-restricted pages (RocketReach, Lusha when logged in) is illegal under CFAA and clearly ToS-violating. GDPR adds business-legitimate-interest tests for EU residents but doesn't bar B2B prospecting outright.
**Relevance:** Directs us away from scraping mask-display sites and towards public-source pattern detection. The recommended pipeline (Hunter pattern + open-source pattern finder + Gemini grounded explicit-email search + SMTP verify) is on the safe side of all three regimes.

### R12: Gemini API rate limits and Deep Research polling pattern
**Source:** https://ai.google.dev/gemini-api/docs/rate-limits / https://medium.com/google-cloud/how-to-use-the-gemini-deep-research-api-in-production-978055873a39
**Summary:** Tier 1 paid = 150-300 RPM, Tier 2 (after $250 cumulative spend) = 1,000+ RPM, shared per project. Deep Research uses the Interactions API: `interactions.create(... background=True)` returns a partial Interaction with an `id`; poll until `status == "completed"` (or `failed`). Production pattern: kick off, store `interaction_id`, return immediately. A separate cron / Cloud Run callback / poller fetches results later.
**Relevance:** Confirms an async-queue pattern is needed for Deep Research integration. The existing supervised-worker loop in `main.py` can host a "Deep Research poller" worker that picks up rows with status `Research Pending` and an `interaction_id`, polls, and writes results.

## Existing Architecture Notes (from code)

### N1: GeminiClient currently disables json_mode when grounding is on
`src/gemini/client.py:64-73` -- when both flags are set, the wrapper logs a warning and ignores `json_mode`. This was a Gemini 2.5 limitation. On Gemini 3 Pro it is no longer true (R7). The wrapper needs an update so callers can pass both for the new combined-call enrichment.

### N2: SDK is `google-genai` (new SDK), not legacy `google-generativeai`
`requirements.txt` confirms. The `google-genai` SDK supports `client.models.generate_content` (current usage) and `client.interactions.create` (Deep Research). Adding Deep Research support is a new code path, not an SDK migration.

### N3: API key pool wraps every generateContent call
`src/api_keys/retry_with_fallback.py` provides `gemini_generate_content` with key rotation, tier descent, and circuit breaker. A parallel `gemini_interaction_create` helper will be needed for Deep Research, with the same pool semantics. (Or Deep Research can be billed against a single dedicated key, since per-task cost is high and rotation is less critical.)

### N4: Campaigns table has no email_style field yet
`schema/001_init.sql:21-29` -- only `name`, `target_description`, `status`. New schema migration needed: add `email_style_profile TEXT NOT NULL DEFAULT ''`, optionally `sample_email_subject TEXT` + `sample_email_body TEXT` for the human-approved exemplar.

### N5: Web app already has a `campaigns/` route under the dashboard
`web/src/app/(dashboard)/campaigns/` exists. New flow becomes a multi-step form: step 1 = name + target, step 2 = AI plan + draft + feedback, step 3 = approve and save.

## Architecture Candidates

### A1: Minimal Gemini-Grounded Refactor -- LOCKED DIRECTION (per F8)
**Description:**
- Discovery: replace 3-step (queries -> SearXNG -> parse) with one Gemini 3 Pro grounded structured-output call per campaign per cycle. Returns `[{name, website, location, fit_reason, citations}]`. SearXNG and Brave retired from discovery.
- Enrichment: replace 2-step (research -> structure) with one Gemini 3 Pro call combining `google_search + url_context + responseJsonSchema`. Website resolution waterfall collapses (the same call can find the site if missing). Scrape fallback removed.
- People discovery: replace SearXNG search + parser with one Gemini 3 Pro grounded structured call returning `[{name, title, linkedin_url}]`. Email permutation + SMTP verify pipeline stays.
- Person research + scoring: merge the two workers into one call per (contact, campaign) using grounded + structured output.
- Campaign creation: simple Gemini 3 Pro grounded call (no Deep Research) that takes name + target + a handful of competitor exemplars and returns persona/voice/sample email JSON. User reviews + regenerates with feedback.

**Handles targets:** Discovery, enrichment, contact discovery, person research, scoring, campaign-style creation.
**Missing data strategy:** Schema field "Unknown"/empty when grounding returns no signal. Companies with poor public footprint stay below DPP fit threshold and don't progress.
**Pros:** Zero new infrastructure. Same worker shape, same Postgres state machine. Each call is sub-second to a few seconds. Easy to roll back per stage.
**Cons:** Still misses the "deep" multi-step reasoning Deep Research does. Each stage's call still has limited search budget (~5-10 queries per call typical). Doesn't fully exploit the user's "cost is no concern, accuracy first" stance.
**Complexity:** Low. ~1 week of refactoring. No new SDK paths.

### A2: Deep Research Backbone (max accuracy, async-heavy)
**Description:**
- Discovery: one Deep Research Max task per campaign per week. ~160 searches, 200-500 candidate companies with full citations. Stored as raw report; a follow-up Gemini 3 structured call extracts the JSON list.
- Enrichment: one Deep Research task (standard tier) per company. ~80 searches per company. Output: full company brief with citations. Structuring follow-up extracts profile JSON.
- People discovery: one Deep Research task per company finds named decision-makers + LinkedIn URLs + content they've authored. Email permutator + SMTP verifier still runs for the address.
- Person research: one Deep Research task per (contact, campaign) pair builds the personalization corpus. Structuring step writes the scored relevance + outreach hooks.
- Campaign creation: Deep Research collaborative-planning-mode call. Plan shown to user; user refines via additional planning turns; final execution generates ICP brief + sample email + voice profile.

**Handles targets:** Same as A1 but each stage is the deepest possible.
**Missing data strategy:** Deep Research includes "research gaps" sections by design. Companies with no useful citations get auto-rejected.
**Pros:** Highest possible accuracy. Citations on every fact. Fresh data on every run (Deep Research re-searches each call). Collaborative planning aligns with the user's review-feedback flow naturally.
**Cons:** ~$1-3 per task standard, $3-7 Max. End-to-end per company with K contacts: ~$6 + $5K = $20-30 per company at standard. 20-min typical latency means async polling worker becomes mandatory; pipeline cycle time stretches from minutes to hours. New Interactions API integration with poll/store/resume; new "InteractionPending" status states across all tables.
**Complexity:** High. ~3-4 weeks. Async-job infrastructure, new SDK integration, polling worker, schema additions for `interaction_id` columns on companies/contacts/contact_campaigns, error and timeout handling.

### A3: Hybrid -- Deep Research at Anchors, Grounded Gemini 3 Inline (RECOMMENDED)
**Description:**
- **Campaign creation (Next button):** Deep Research with `collaborative_planning=True`. Plan returned to UI, user adds constraints / refines / regenerates. On approve, agent runs the refined plan and returns: ICP brief (the campaign's intelligent target description), persona/voice profile, sample cold email, banned phrases. All four stored on the campaign record. The user-facing "Next button" is exactly the planning step; the user-facing "regenerate with feedback" is another planning turn or a final Gemini 3 structured rewrite of the sample.
- **Discovery:** Deep Research Max once per campaign (kickoff or weekly refresh) for the bulk ICP-driven prospect sweep. Companies inserted with full citations. Plus a lightweight Gemini 3 Pro grounded structured call every cycle to top up with fresh-news-driven additions (companies that just launched, raised, expanded into EU, etc.) -- this is the "freshness" loop that the heavy Deep Research run can't capture between weekly runs.
- **Enrichment:** single Gemini 3 Pro grounded structured call per company. Combines `google_search + url_context + responseJsonSchema`. Website resolution, full profile, DPP fit score, key selling points -- all in one ~5s call. The current 4-call chain collapses.
- **People discovery:** single Gemini 3 Pro grounded structured call per company finds named decision-makers + LinkedIn URLs. Email permutator + SMTP verifier still runs for emails (per F11).
- **Person research + scoring:** single Gemini 3 Pro grounded structured call per (contact, campaign) pair. Replaces both `person_research` and `scoring` workers. Output: structured contact profile + relevance score + 3-5 personalized outreach hooks.
- **Email generation:** unchanged logic, but the prompt is now scoped by the campaign's persisted persona/voice/banned-phrases. Subject + body emit in the campaign's locked style.

**Handles targets:** Campaign creation, discovery (with freshness), enrichment, people discovery, person research + scoring, email generation.
**Missing data strategy:** Same as A1 (Unknown / empty), but Deep Research at the discovery anchor catches the long tail that single grounded calls miss. Per-company Gemini 3 calls are fast enough that retries-on-thin-data are cheap.
**Pros:**
- Matches depth-vs-breadth: Deep Research where it actually pays off (campaign brief + initial company list -- one-time anchor work that defines all downstream quality). Fast grounded calls everywhere else.
- Workers and Postgres state machine stay roughly the same. Discovery worker becomes Deep Research dispatcher + poller + Gemini 3 freshness top-up. Enrichment, people, person-research/scoring all collapse from multi-call to single-call.
- Total LLM call count drops from ~7 + 2K + 2KM per company to ~4 + K + KM. Fewer round-trips, fewer parse-failure recovery paths.
- Cost bounded: ~$5-7 per campaign brief + $5-7 per discovery sweep per week + ~$0.05 per company per cycle. For 100 companies with 3 contacts each, ongoing cycle cost is ~$5-15.
- Email style is locked per-campaign and lives at the campaign record -- the exact best practice from R10.
**Cons:**
- Two integration paths (Interactions API for Deep Research + generateContent for grounded calls). Two clients in the key cache. Polling worker for Deep Research interactions.
- Deep Research has 20-min latency. Campaign creation flow has to handle "show planning preview, user reviews and approves, agent executes ~20 min, results land later". UX implication: the campaign is created in `Pending Brief` state; the user gets a notification when the brief + sample email are ready, OR we use the lighter Gemini 3 grounded call for the sample email so the user sees something immediately and the Deep Research enrichment of the ICP follows.
- Schema additions: `campaigns.email_style_profile`, `campaigns.sample_email_subject`, `campaigns.sample_email_body`, `campaigns.icp_brief`, `campaigns.banned_phrases JSONB`, `campaigns.dr_interaction_id` (for the in-flight Deep Research run), `campaigns.brief_status TEXT`.
**Complexity:** Medium. ~2-3 weeks. Most of the savings come from the single-call collapses (A1-style); Deep Research is bolted on at two anchor points only. Falls back gracefully to A1 if Deep Research is unavailable / over-quota.

## Open Threads
- [x] ~~Block-or-async on Deep Research for campaign Next button~~ -- N/A, Deep Research dropped (F8).
- [x] ~~Discovery cadence~~ -- continuous infinite loop, no Deep Research (F8).
- [x] ~~Stale-refresh logic~~ -- removed entirely (F8 / D8).
- [x] ~~Feedback / regenerate loop on sample email~~ -- second Gemini 3 grounded call with original draft + user feedback as system context (F8).
- [x] ~~SearXNG / Brave / Decodo retirement~~ -- yes, all retired (F8 / D9).
- [x] ~~**Hunter.io / Apollo email lookup decision**~~ -- RESOLVED (F14): Hunter free tier yes, Apollo no, permutator dropped entirely.
- [ ] **Worker split for person_research and scoring** -- merge into one worker (cleaner) or keep two workers each making a single grounded call (more failure-isolated)? Default recommendation: merge, since the data flow is strictly sequential and they share the same campaign + contact context.
- [x] ~~**Continuous-loop discovery dedup feedback**~~ -- RESOLVED (F15): multi-strategy rotation with 13 strategies in three tiers (intent signals, breadth axes, long-tail). Exclude-list passed in addition to strategy axis.
- [x] ~~**Campaign Next button sample-email seed input**~~ -- RESOLVED (user 2026-04-29): yes, optional separate field on the form. User pastes 1-3 example emails; voice profile generator uses them as seed.
- [x] ~~**Person research and scoring worker split**~~ -- RESOLVED (user 2026-04-29): keep as two separate workers. Each makes one grounded structured call. Person research writes to `contacts.body` + sets contact status to `Researched`. Scoring picks up `Researched` contacts, makes its own call per `(contact, campaign)` pair, writes to `contact_campaigns`. Failure isolation preserved; scoring prompt can be iterated independently.
- [x] ~~**Hunter API account**~~ -- RESOLVED (user 2026-04-29): Avelero has a Hunter account; user will provide API key at implementation time. Next-steps list includes "wire Hunter key into `src.config` and add a `pattern_lookup` module."

## Discarded Approaches

### D1: Build a custom multi-step research agent on top of Gemini 3 with tool-use (function calling)
Investigated but rejected. Deep Research already provides this capability with planning + iterative search + reasoning + citations + reports. Building our own would duplicate Google's work and lag on quality. We'd save the per-task fee but spend developer time and accept lower accuracy.

### D2: Replace email permutation + SMTP verify with LLM-only email finding
Rejected per F11. Email addresses for non-public-facing decision-makers are not reliably indexed in open web. Hunter/Apollo verified DB plus permutation + SMTP probe is still the correct path. LLMs are not the right primitive for this specific subtask.

### D3: Use Vertex AI grounding-with-your-own-search-API
Rejected. We have no curated proprietary search corpus to ground on; we want fresh public web. Native `google_search` grounding is the right primitive.

### D4: Move all enrichment offline into one weekly Deep Research Max sweep per campaign (no per-company calls)
Rejected. Deep Research Max with breadth across the ICP is great for *finding* candidates but cannot produce per-company structured profiles at scale -- it would either generate one mega-report (uncoupled from per-company DB rows) or run as N tasks (which is just A2). The hybrid (find with Deep Research, profile with Gemini 3) covers both correctly.

### D5: Keep the current 7-stage pipeline but swap underlying calls one-by-one without merging stages
Considered as a smaller-step migration. Rejected because the wins from collapsing person_research + scoring (one call instead of two) and enrichment research + structure (one call instead of two) are the largest accuracy AND latency improvements. Stage merging is essentially free with Gemini 3's combined-tool support and pays off immediately.

### D6: A2 -- Deep Research Backbone (max accuracy, async-heavy)
**Reason rejected (per F8, user 2026-04-29):** User explicitly does not want Deep Research used anywhere in the pipeline. The 20-min latency, async polling infrastructure, and per-task cost are all overkill for the user's preferred design where the architecture stays a tight continuous loop of fast standard Gemini calls with grounded search.

### D7: A3 -- Hybrid (Deep Research at anchors)
**Reason rejected (per F8, user 2026-04-29):** Same as D6. Even at the two anchor points (campaign creation, weekly discovery sweep) Deep Research is unwanted. The user prefers fast Gemini 3 grounded calls everywhere with strong system prompts that drive thorough searches.

### D8: Periodic stale-refresh of company / contact data (`enrichment_stale_days`)
**Reason rejected (per F8, user 2026-04-29):** User confirms once a company or contact has been correctly enriched, the data is treated as stable. Most fields don't churn. Re-enriching on a schedule wastes calls. The current `enrichment_stale_days` logic in `enrichment/worker.py:271-292` and the `last_enriched_at` index on `companies` will be removed from the worker (column can stay for audit, but isn't used to gate re-enrichment).

### D9: Brave Search and SearXNG / Decodo as fallback search providers
**Reason rejected (per F8, user 2026-04-29):** User wants pure Gemini grounding. SearXNG, Brave, the website resolver, and the Decodo rotating proxy all retire. The supporting code in `src/search/`, `src/people/contact_finder.py`, and the `BraveSearchClient` / `SearXNGClient` selection in `main.py` becomes dead code.

### D10: Email permutator + SMTP-waterfall over multiple candidate addresses
**Reason rejected (per F14, user 2026-04-29):** User locks the new email pipeline as pattern-first deterministic construction (with Gemini grounded "published email" as priority and SMTP verify as the gate), no permutation. Probing 8-12 candidate addresses per contact is replaced by probing exactly one. `EmailPermutator` and `verify_email_waterfall` are removed. Contacts that can't be resolved by pattern + Gemini get `email_verified = false` and are dropped from outreach -- accuracy over coverage.

## Architecture Candidates

<!-- Candidate approaches that emerge from research -->

## Open Threads

<!-- Lines of inquiry not yet resolved -->

## Discarded Approaches

<!-- Approaches investigated and rejected, with reasons -->
