# Memory Router

[![ci](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/ci.yml/badge.svg)](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/ci.yml)
[![coverage](https://img.shields.io/badge/coverage-%E2%89%A590%25%20%28CI--gated%29-brightgreen)](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/ci.yml)
[![codeql](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/codeql.yml/badge.svg)](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/codeql.yml)
[![aislop](https://badges.scanaislop.com/score/mickey-kras/hindsight-memory-router.svg)](https://scanaislop.com/mickey-kras/hindsight-memory-router)
[![main validation + SonarQube](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/publish.yml/badge.svg?branch=main)](https://github.com/mickey-kras/hindsight-memory-router/actions/workflows/publish.yml?query=branch%3Amain)
[![docker image](https://img.shields.io/docker/image-size/mickeykrasilnikov/hindsight-memory-router/latest?label=docker%20image)](https://hub.docker.com/r/mickeykrasilnikov/hindsight-memory-router)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Memory Router controls access to [Hindsight](https://github.com/vectorize-io/hindsight) memory banks for OpenClaw and compatible clients. It authenticates callers, limits requests, scans memory content and encrypts unsafe content in quarantine. Use separate write banks for agents. Allow selected shared reads without direct access to Hindsight.

Hindsight is the only supported backend.

Use Memory Router with your own compatible client or the optional [agent integrations](https://github.com/mickey-kras/hindsight-memory-router-integrations). GPU Workload Supervisor is not necessary.

## How it fits together

<a href="https://mickey-kras.github.io/hindsight-memory-router/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/generated/overview-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/architecture/generated/overview-light.svg">
    <img alt="Agents use Integrations, Memory Router, and Hindsight; Memory Router and its encrypted quarantine are highlighted." src="docs/architecture/generated/overview-light.svg">
  </picture>
</a>

[Explore the architecture and request flows](https://mickey-kras.github.io/hindsight-memory-router/) | [Integrations repository](https://github.com/mickey-kras/hindsight-memory-router-integrations)

## Install and start

Docker Compose, OpenSSL and a reachable Hindsight service are necessary. Download or clone this repository. Run commands from the repository root.

1. On a trusted admin machine, create a quarantine keypair:

   ```sh
   umask 077
   openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:4096 -out quarantine-private.pem
   openssl pkey -in quarantine-private.pem -pubout -out quarantine-public.pem
   base64 < quarantine-public.pem | tr -d '\n'
   ```

2. Keep the private key in secure storage outside the router host.
   Put only the base64 public key in the deployment's `.env` as `QUARANTINE_PUBLIC_KEY`.
   Configure `HINDSIGHT_BASE_URL` if Hindsight is not reachable at `http://hindsight:8888` on the Compose network.
   Compose does not start Hindsight.

3. Start the router.
   Check the readiness:

   ```sh
   docker compose up -d
   curl --fail http://localhost:8890/health/ready
   ```

A successful readiness check means router storage and Hindsight are reachable. Compose builds the image and stores SQLite state in a named volume. The published port is loopback-only.

## Connect an agent

Configure [principal credentials and bank grants](docs/security/authentication.md) with the [Compose registry mount](docs/deployment/docker.md#principal-registry).
Then follow [OpenClaw setup](docs/integrations/openclaw.md).
Router and admin operations fail closed until you configure credentials.

The integration must use HTTPS. Add a [TLS terminator](docs/deployment/docker.md#network-exposure-and-tls) before you connect the integration or expose the router beyond the host.
The router accepts plain HTTP upstreams only for private hosts. Set `HINDSIGHT_REQUIRE_SECURE_TRANSPORT=true` to make HTTPS mandatory for every upstream.

## Documentation

- [Getting started](docs/getting-started.md) and [configuration](docs/configuration.md)
- [Docker deployment and upgrades](docs/deployment/docker.md)
- [Quarantine review](docs/operations/quarantine-review.md) and [security](SECURITY.md)
- [All documentation](docs/README.md), including API, architecture, operations and releases

## Hindsight retrieval and reranking

The Hindsight API owns retrieval/reranking configuration. This router only calls Hindsight REST and must not hold a PlusVibe reranker key. See [the production integration contract](docs/RERANKER-INTEGRATION.md).

## Knowledge Curator

This fork adds an optional Knowledge Curator on top of the router. It keeps the router's safe retain path, quarantine and quotas, and adds classify-before-write: every item is classified into one of 7 outcomes before any write, every write is verified with a readback, dry runs plan without writing, and every decision is appended to a JSONL journal. Document ids are derived by convention from the entity (`svc-billing-api`, `log-payments`, …), never random.

Forked from [mickey-kras/hindsight-memory-router](https://github.com/mickey-kras/hindsight-memory-router) (MIT).

Routes:

- `POST /v1/curator/banks/{bank_id}/ingest` — classify, write, read back
- `GET /v1/curator/banks/{bank_id}/decisions?limit=N` — decision journal

| Outcome | When the curator decides it |
| --- | --- |
| `CREATE` | New knowledge — no document exists for the convention-derived id |
| `UPDATE` | Same `source_ref` reports a new version of a known fact |
| `APPEND` | Addition to an existing append-only document (`log-*`) |
| `LINK` | The item references existing documents, which stay untouched |
| `CONTRADICTION` | An independent source conflicts — both versions are kept, never auto-merged |
| `DUPLICATE` | A repeat of already-stored content — nothing is written |
| `REJECT` | Irrelevant or unsafe (e.g. contains a secret) — nothing is written |

```sh
curl -sS -X POST http://127.0.0.1:8890/v1/curator/banks/curator-test/ingest \
  -H 'Content-Type: application/json' -H 'X-Request-Id: 9f1c5f3e-2a6c-4e5b-9d7f-1c2b3a4d5e6f' \
  -d '{"text":"Service billing-api listens on TCP port 18081.","entity":{"kind":"svc","name":"billing-api"},"source_ref":"repo:acme/platform/README.md@a1b2c3d","observed_at":"2026-12-06T01:00:00Z","revision":"1"}'
```

Abbreviated `200` response:

```json
{
  "document_id": "svc-billing-api",
  "outcome": "CREATE",
  "upstream_calls": 1,
  "writes": [{"op": "retain", "document_id": "svc-billing-api", "update_mode": "replace"}],
  "readback": {"ok": true, "checked": ["document_exists", "content_match", "…"],
               "document": {"content_hash": "3bd31a…", "memory_unit_count": 1, "revision": "1"}},
  "reason": null,
  "journal": {"seq": 41, "path": "/…/decisions.jsonl", "replayed": false}
}
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `MEMORY_ROUTER_CURATOR_ENABLED` | `false` | Enable the curator routes |
| `MEMORY_ROUTER_CURATOR_JOURNAL_PATH` | `./data/curator/decisions.jsonl` | Path of the JSONL decision journal |
| `MEMORY_ROUTER_CURATOR_PROTECTED_BANKS` | `hermes` | Banks that refuse ingest with `403 bank_protected` |
| `MEMORY_ROUTER_CURATOR_READBACK_TIMEOUT_MS` | `10000` | Readback verification timeout in milliseconds |

Full contract, outcome rules and the acceptance suite: [Knowledge Curator](docs/curator.md) and the [curator quickstart](docs/reference/curator-quickstart.md).

[MIT license](LICENSE) | [Third-party notices](THIRD_PARTY_NOTICES.md).


