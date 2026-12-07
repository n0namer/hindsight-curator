# Hindsight PlusVibe reranker — production contract

**Snapshot:** 2026-12-07 (price, usage and RU↔EN acceptance verified 14:37 UTC)  
**Environment:** Hostinger VPS srv1904412, Coolify-managed Hindsight 1.3.1-slim.

## Ownership and boundaries

- **Hindsight API** owns retrieval and reranking. The reranker is configured on the Hindsight API container, not in an agent client.
- **Knowledge Manager** talks to Hindsight REST and owns curation workflows. Its curator LLM is a separate concern; it must not receive the reranker credential.
- **Hermes Curator / Memory Router** is a policy and access layer in front of Hindsight. It passes recall/search requests to Hindsight; Hindsight applies reranking internally. The router must not call PlusVibe reranker directly.
- The reranker credential belongs only to the Hindsight API runtime. Do not copy it into Manager, Hermes, MCPHub, source code, examples, GitHub Actions, or agent-level env files.

## Production Hindsight configuration

Compose source on VPS:

/data/coolify/services/iimetojv5mvhtoffvtuqirrr/docker-compose.yml

Runtime env file:

/data/coolify/services/iimetojv5mvhtoffvtuqirrr/.env

The following settings are active on the Hindsight API service:

~~~dotenv
HINDSIGHT_API_RERANKER_PROVIDER=cohere
HINDSIGHT_API_RERANKER_COHERE_MODEL=qwen3-reranker-8b-rus1
HINDSIGHT_API_RERANKER_COHERE_BASE_URL=https://plusvibeapi.ru/v1/rerank
HINDSIGHT_API_RERANKER_COHERE_API_KEY=${PLUSVIBE_RERANKER_API_KEY}
~~~

The real value is stored as PLUSVIBE_RERANKER_API_KEY=<secret> in the VPS Hindsight `.env` file. File permissions are 0600. The secret is intentionally not reproduced in Git or this document. The Compose file references the variable; it does not contain the literal secret.

### Configuration source of truth

Coolify service environment variables are the first source of truth for this service (Coolify UI: service `hindsight` → Environment Variables). The file `/data/coolify/services/iimetojv5mvhtoffvtuqirrr/.env` is a derived cache written by the platform (mode 0600); it is not the authoritative store. Mirror reranker settings through the standard env-sync path so that a redeploy regenerates the cache with the same values.

> Current state (verified 2026-12-07 14:00 UTC): the live `.env` cache carries the `HINDSIGHT_API_RERANKER_*` values and the running container uses them, but the Coolify environment-variable API for this service returns only `POSTGRES_PASSWORD`, `HINDSIGHT_API_TENANT_API_KEY`, `HINDSIGHT_CP_ACCESS_KEY` and `PLUSVIBE_API_KEY`. The stored Compose source still defaults `HINDSIGHT_API_RERANKER_PROVIDER: rrf`. The reranker settings therefore exist only in the cache file today: a Coolify redeploy would regenerate `.env` from those four variables and silently fall back to `rrf`. Mirroring them into Coolify env is an open action, not a satisfied state.


### Dedicated PlusVibe key

- Label: Central Mem - VPS Hindsight - LLM Reranker
- Key ID: cmxdabnyz26nuzy018odts8ka
- Prefix: sk-pv-82ef26 (prefix only; not a usable credential)
- managed=true, active
- Allowed model: qwen3-reranker-8b-rus1 only
- Created: 2026-12-07
- Key usage at creation: zero; this is not a price quote.

### Main LLM key separation

The existing main key remains separate and unchanged in runtime:
- Key ID: cmx99dsci072izy01leum8dj8
- Existing prefix: sk-pv-345cf4
- It remains used by the Hindsight main LLM and the existing embedding/VLM/failover configuration.
- Intended dashboard label: Central Mem - VPS Hindsight - LLM Main.
- Its current key is manually created (managed=false), so PlusVibe Partner API cannot rename it. Rename it in the PlusVibe dashboard; do not rotate or replace it as part of this change.


### Language support

The selected PlusVibe model ID is qwen3-reranker-8b-rus1. The underlying Qwen3-Reranker-8B model card describes support for 100+ languages and cross-lingual retrieval/reranking; the rus1 suffix must not be interpreted as a Russian-language-only model. This model-family capability is not a substitute for validating the provider's deployed endpoint with Russian↔English examples. See https://huggingface.co/Qwen/Qwen3-Reranker-8B.

## Cost and billing

Use the account-authenticated PlusVibe GET https://plusvibeapi.ru/v1/pricing as the canonical live price source and GET /api/key/usage / key usage endpoint for actual spend. Prices vary by provider route and may change; do not copy a third-party Qwen price into this deployment's cost estimate.

### Verified price (2026-12-07)

`GET /v1/pricing` on this account returns 114 entries (re-checked live at 14:20 and 14:37 UTC) and **contains no rerank models at all** — neither `qwen3-reranker-8b-rus1` nor `bge-reranker` appears, under any query variant (`?kind=rerank`, `?type=rerank`, `?include=all`, `?scope=all`). Reranker pricing therefore cannot be quoted from `/v1/pricing`; do not claim it can.

Two account-specific sources agree on **6.54 ₽ per 1M input tokens** (billed, output 0):

| Source | Value | Note |
| --- | --- | --- |
| `GET /v1/model-capabilities` → `models[kind=rerank].pricing` | `inputRubPer1M: 6.54`, `outputRubPer1M: 0`, RUB, per 1M tokens | account-scoped, `status: active`, `stores_data_in_russia: true` |
| `GET /v1/generations` → `cost_detail.lines[0].ratePerMillion` | `6.54`, `rateBasis: "list"` | actual billed rate on every rerank event |

Same endpoint for reference: `bge-reranker` = 3.93 ₽/1M input, 0 output.

Measured unit cost of a real recall (average over 34 billed Hindsight recalls):

- 28,421 rerank input tokens per recall (~300 candidates plus query) — average of 34 recalls
- 0.1859 RUB per recall
- Minimal 2-document probe: ~356 tokens, 0.0023 RUB
- One recall with a full 300-candidate set therefore costs about 0.19 RUB at this rate.

## Usage of the dedicated key

Snapshot 2026-12-07 14:37 UTC, `GET /v1/keys` for key `cmxdabnyz26nuzy018odts8ka`:

| Field | Value |
| --- | --- |
| `spent` / `spent_total` | 6.16 RUB |
| `last_used_at` | 2026-12-07T14:36:40.466Z |
| `allowed_models` | `["qwen3-reranker-8b-rus1"]` |
| `active` / `managed` | true / true |

From `GET /v1/generations`, paginated back to key creation (41 pages of the account log, deduplicated by event id; snapshot 14:37 UTC): **41 billed events, 968,794 tokens, 6.335913 RUB**, every one `status: completed`, `model: qwen3-reranker-8b-rus1`, zero free/zero-cost events.

| Segment | Events | Tokens | Cost (RUB) | Avg tokens | Avg RUB |
| --- | --- | --- | --- | --- | --- |
| Real Hindsight recalls (>1000 tokens) | 34 | 966,299 | 6.319595 | 28,421 | 0.185874 |
| Minimal endpoint probes | 7 | 2,495 | 0.016317 | 356 | 0.002331 |

Implied rate 6.335913 / 968,794 × 1e6 = **6.54 ₽/1M**, matching every `cost_detail.line.ratePerMillion`. Key created 13:07, first billed event 13:09, last 14:37. Roughly half the spend is real traffic and half is this verification run — that ratio is an artifact of testing, not a production forecast.

## Verification evidence

- Hindsight container was recreated from the Compose file and is running.
- Hindsight health endpoints returned HTTP 200: /health (healthy, database connected), /health/ready (healthy), and /health/live (alive, version 1.3.1).
- Container environment confirms provider cohere, model qwen3-reranker-8b-rus1, base URL https://plusvibeapi.ru/v1/rerank, and the dedicated API key variable is present (secret redacted).
- Startup log reports Reranker: provider=cohere.
- Live request to the configured PlusVibe rerank endpoint returned HTTP 200 with three ranked results. English-only smoke sample ranked the relevant document first: indices [0, 2, 1], scores [0.9934, 0.0302, 0.0].

### Russian↔English mixed-corpus acceptance test (2026-12-07)

Bank `rerank-mixed-test` on the production Hindsight instance, 8 retained documents (4 Russian, 4 English, interleaved: travel/food/infra), queried through `POST /v1/default/banks/rerank-mixed-test/memories/recall` with `trace: true`. Scores below are `results[].scores.reranker` (cross-encoder, normalized 0–1); `final` adds recency/temporal/proof boosts. Every case reports `phase_metrics.reranking.details.reranker_type = "cross-encoder"`, so the PlusVibe endpoint did the scoring, not RRF passthrough.

| # | Query (lang) | Rank of correct doc | reranker score of correct doc | Runner-up | Delta | Rerank phase |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | RU: «Куда пользователь планирует поехать в отпуск весной?» | 1 of 4 | 0.99821 (EN doc: Japan in April) | 0.30319 (RU doc: SPb in summer) | 0.695 | 2.014 s |
| 2 | RU: «Какой кофе пользователь пьёт каждое утро?» | 1 of 4 | 0.99898 (EN doc: flat white) | 0.00040 | 0.999 | 0.318 s |
| 3 | EN: "Where is the user planning to travel for vacation in spring?" | 1 of 6 | 0.99636 (EN doc: Japan in April) | 0.86208 (RU doc: SPb in summer) | 0.134 | 0.814 s |
| 4 | EN: "How much latency does the reranker add per recall?" | 1 of 6 | 0.99878 (EN doc: 120 ms) | 0.13752 (RU doc: reranker cost/languages) | 0.861 | 0.773 s |

Interpretation:

- Russian query retrieved and top-ranked an English document (cases 1, 2) — cross-lingual matching works in the RU→EN direction, not just same-language.
- English query top-ranked the correct Russian document as runner-up with a high score (case 3: 0.862) while the correct English document won — the model sees cross-language relevance as strong, not noise.
- Case 1 separates near-neighbours correctly: a Russian doc that is also about travel but in a different season scores 0.303, well under the correct English doc at 0.998.
- Latency of the rerank phase on this small corpus: 0.318–2.014 s for 4–6 candidates (first call includes connection setup). At production scale the phase is capped by `HINDSIGHT_API_RERANKER_MAX_CANDIDATES` (default 300).
- Caveat: 8-document corpus, 4 queries. This is an acceptance test for cross-lingual direction and score separation, not a ranking-quality benchmark.

## Provider and endpoint format (Hindsight 1.3.1 source)

`HINDSIGHT_API_RERANKER_PROVIDER` accepts, per `hindsight-api-slim/hindsight_api/config.py`: `local` (default), `tei`, `cohere`, `openrouter`, `zeroentropy`, `siliconflow`, `nvidia`, `hindsight`, `typesafe` (deprecated), `alibaba`, `google`, `flashrank`, `onnx`, `litellm`, `litellm-sdk`, `jina-mlx`, `rrf`. Fallback members are added as `HINDSIGHT_API_RERANKER_<n>_PROVIDER`.

`cohere` with `HINDSIGHT_API_RERANKER_COHERE_BASE_URL` set does not use the Cohere SDK: it builds `CohereCompatibleRerankClient` with `rerank_url = base_url` verbatim, `include_top_n=False`, and posts:

```json
{"model": "<id>", "query": "...", "documents": ["...", "..."], "return_documents": false}
```

It reads `results[].index` and `results[].relevance_score`, and requires `raise_for_status` to pass. Consequences for a PlusVibe base URL:

- The base URL must be the **full** rerank path (`https://plusvibeapi.ru/v1/rerank`), not a host root — nothing is appended.
- `top_n` is not sent, so the provider returns every scored document. PlusVibe's `/v1/rerank` honours `top_n` when present (values 1–4 and 300 verified), but omission is fine: all documents come back scored.
- Because `top_n` is absent, `HINDSIGHT_API_RERANKER_MAX_CANDIDATES` (default 300) is what bounds request size. PlusVibe's limit is 300 documents per request and ~100 KB flat / ~50 KB with `return_documents` — Hindsight sends flat text and no documents, so it lands inside both.
- `HINDSIGHT_API_RERANKER_COHERE_MAX_CONCURRENT` (default 16) caps in-flight rerank calls per process.

## Operational rules

1. Only Hindsight API receives PLUSVIBE_RERANKER_API_KEY.
2. Main LLM/embeddings/VLM/failover continue to use their existing main-key variables; do not silently merge the two keys.
3. Do not add a secret value to .env.example, Git, docs, tickets, logs, screenshots, or agent prompts.
4. After changing reranker config, recreate only the Hindsight API service; do not restart Manager, Hermes, MCPHub, or PostgreSQL unnecessarily.
5. Verify the running container environment (redacting secret), startup log, and one real rerank response. Record multilingual and price evidence separately.
6. Rollback: restore the timestamped Compose/.env backups on the VPS and recreate only the API service.

## Deployment evidence / rollback

- Env backup created: /data/coolify/services/iimetojv5mvhtoffvtuqirrr/.env.backup-reranker-20261207130707
- Compose backup created alongside the live Compose file with suffix .bak-reranker-<timestamp>.
- Compose validation: docker compose config -q passed.
- API service recreated as iimetojv5mvhtvtuqirrr-api-1; DB healthy.
- Coolify's application status for `api` reads `exited` while the deployed endpoint answers: `https://memory.srv1904412.hstgr.cloud/health` returns 200 (`status: healthy`, `database: connected`) and `/version` reports `api_version: 1.3.1`. `/health`, `/health/ready` and `/health/live` all returned 200 on 2026-12-07 13:5x–14:0x UTC. Treat the Coolify status field as unreliable for this compose service; use the health endpoints.
- Reranking is actually running in production: `GET /metrics` exposes `hindsight_recall_phase_duration_seconds{phase="reranking"}` with `_count 22` and `_sum 31.158 s`, and every traced recall reports `reranker_type: "cross-encoder"`.


## Hermes Curator-specific integration

The router's .env.example describes HINDSIGHT_BASE_URL and HINDSIGHT_API_KEY for its upstream Hindsight REST connection. Those credentials authorize the router to call Hindsight; they are not the PlusVibe reranker key.

Do not add HINDSIGHT_API_RERANKER_* or PLUSVIBE_RERANKER_API_KEY to the router's runtime. The router should not call the PlusVibe rerank endpoint directly. Hindsight receives recall requests and applies its configured reranker server-side.
