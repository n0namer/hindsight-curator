# Hindsight PlusVibe reranker — production contract

**Snapshot:** 2026-12-07  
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

The real value is stored as PLUSVIBE_RERANKER_API_KEY=<secret> in the VPS Hindsight .env file. File permissions are 0600. The secret is intentionally not reproduced in Git or this document. The Compose file references the variable; it does not contain the literal secret.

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

**Price for qwen3-reranker-8b-rus1 has not yet been verified from the account's live price response.** Do not state a ₽/1M figure until that response or an actual billed usage record is captured. Separate key usage is the way to attribute spend.

## Verification evidence

- Hindsight container was recreated from the Compose file and is running.
- Hindsight health endpoints returned HTTP 200: /health (healthy, database connected), /health/ready (healthy), and /health/live (alive, version 1.3.1).
- Container environment confirms provider cohere, model qwen3-reranker-8b-rus1, base URL https://plusvibeapi.ru/v1/rerank, and the dedicated API key variable is present (secret redacted).
- Startup log reports Reranker: provider=cohere.
- Live request to the configured PlusVibe rerank endpoint returned HTTP 200 with three ranked results. English-only smoke sample ranked the relevant document first: indices [0, 2, 1], scores [0.9934, 0.0302, 0.0].
- **This smoke sample is not a multilingual acceptance test.** Russian↔English cross-language cases and live price/usage capture remain pending until recorded below.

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


## Hermes Curator-specific integration

The router's .env.example describes HINDSIGHT_BASE_URL and HINDSIGHT_API_KEY for its upstream Hindsight REST connection. Those credentials authorize the router to call Hindsight; they are not the PlusVibe reranker key.

Do not add HINDSIGHT_API_RERANKER_* or PLUSVIBE_RERANKER_API_KEY to the router's runtime. The router should not call the PlusVibe rerank endpoint directly. Hindsight receives recall requests and applies its configured reranker server-side.
