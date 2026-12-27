# Twiggy Genie — portable deployment overlay

This overlay is based on the supplied, current Git repository ZIP. It adds a container deployment without replacing the existing React UI, MCP tools, SQLite models, recommendation logic or order guardrails. It changes only configuration support and the cost-reporting distinction between local and hosted inference. The original Windows startup script and local default ports remain usable.

## Important limitations

- This package is deployment preparation, **not a deployed cloud service**. A compatible, authorized always-available host, persistent storage, an HTTPS public URL, and a Gemma inference endpoint are still required. No cloud account was created and no services were billed.
- GitHub Pages cannot host the Python processes. It can remain the static frontend once it points to the hosted backend. The container also serves the same frontend on its own origin, which is simpler and avoids CORS entirely.
- Use only simulated/demo data. Do not expose the original customer database or real credentials; the container initializes a new database from the supplied restaurant and dish datasets.
- SQLite uses a persistent named volume and a single application replica (one API process, one MCP process, one gateway). Do not scale this configuration to multiple replicas or attach an ephemeral disk as production storage. Make backups and avoid deleting the volume. No real payments/delivery are implemented.
- JWT bearer authentication is retained; automatic OAuth client registration is not implemented. Existing tokens from the local demo will not work with a new secret or issuer/audience. A new test account is required.
- The image uses the original pinned dependency versions and Python 3.15 (as used by the Windows project). Container build and live model interoperability must be verified on the target host. This package has not been executed with Docker or a real Gemma endpoint in the preparation environment.

## 1. Apply the overlay

Extract the downloaded overlay into the **existing repository root** (the folder that contains backend, frontend, data and README.md). Merge folders and replace the six modified backend files when prompted. Keep a local backup first. Do not replace the working repo with an empty folder.

The new backend files are cloud_start.py and cloud_gateway.py. Other files are Dockerfile, .dockerignore, compose.yaml, .env.cloud.example and this guide. The existing GitHub Pages workflow stays unchanged.

From the repository root (PowerShell), verify:
```powershell
git status --short
Test-Path .\Dockerfile
Test-Path .\backend\cloud_start.py
```

## 2. Optional local container test

Only proceed if Docker is installed and you can use it in your environment. Do not overwrite an existing private config.

```powershell
if (-not (Test-Path .env.cloud)) {
    Copy-Item .env.cloud.example .env.cloud
    $secret = python -c "import secrets; print(secrets.token_hex(32))"
    (Get-Content .env.cloud -Raw).Replace("replace_with_unique_random_64_hex_characters", $secret) | Set-Content -Encoding utf8 .env.cloud
}
git check-ignore .env.cloud
docker compose up --build -d
docker compose logs -f
```

For a local test, LM Studio should already be running with the intended Gemma model and be reachable from Docker on host.docker.internal:1234. If it only binds to localhost or the host firewall blocks Docker, configure access under your own local trusted setup; do not publish the model port on the internet. If unavailable, login/catalogue may work, but natural language requests that need Gemma will fail.

Open http://localhost:8080 and create a fictitious test account. Check http://localhost:8080/health. Try a menu search, recommendations, cart, preview, manual confirmation, tracking and cancellation with simulated orders. Restart the container and verify your test account and order remain.

```powershell
docker compose restart
docker compose ps
```

Stop it with docker compose down. Do not use down -v unless you intentionally want to erase the demo database.

## 3. On an authorized cloud host

Build Dockerfile, deploy one instance, set PORT to 8080 (or the host's assigned port), mount a durable volume at /var/lib/twiggy, and set environment variables privately. Never publish LM Studio directly, upload a JWT secret to a public repo, or add an inference key to the frontend.

| Environment variable | Cloud value |
|---|---|
| JWT_SECRET | Newly generated, private random secret, 32+ characters |
| TWIGGY_PUBLIC_URL | Actual HTTPS backend origin, no path, e.g. https://your-backend.example.invalid |
| TWIGGY_CORS_ORIGINS | https://themrmarcos.github.io (exact origin, no repo path) |
| TWIGGY_DB_PATH | /var/lib/twiggy/twiggy.db |
| LM_STUDIO_URL | Authorized Gemma-compatible HTTPS inference base URL, with /v1 if required by the provider |
| GENIE_MODEL | Actual Gemma model identifier from the endpoint |
| GENIE_API_KEY | Provider token if required; server-side only |
| GENIE_INFERENCE_MODE | hosted (cost unknown; no false zero-cost claim) |
| PORT | 8080 or assigned port |

TLS termination is at the cloud ingress or authorized reverse proxy. Only the gateway is exposed; API and MCP stay on loopback inside the container. Compose maps port 8080 on the host loopback for local testing; a public cloud ingress or reverse proxy must provide HTTPS independently. Do not expose raw internal API, MCP or model ports.

## 4. Connect the already-deployed GitHub Pages frontend (optional)

After the backend is really online, open the backend /health page from a separate network. In GitHub repository Settings > Secrets and variables > Actions > Variables, add repository variable VITE_API_URL with the public backend HTTPS origin (not the GitHub Pages URL, not localhost). Never put a secret in a VITE_ variable, since it is compiled into public JavaScript.

Run the existing Deploy Twiggy Genie Frontend workflow on the latest main branch. Open Pages in incognito. Register a new fictional test account and exercise the complete order flow. Verify the exact frontend origin is allowlisted by the gateway.

Alternatively, submit the real full-app URL served by the cloud container after it has passed all tests. The static Pages link alone is not a working solution.

## 5. Commit only safe files

Review git diff and avoid pushing .env.cloud, databases, temporary archives or private customer data. The original .gitignore already excludes .env.*; use explicit staging for the files in this overlay. The sample file is deliberately named .env.cloud.example (safe placeholders only) and may require git add -f for that exact file.

Example:
```powershell
git add Dockerfile .dockerignore compose.yaml DEPLOYMENT.md backend/cloud_start.py backend/cloud_gateway.py backend/database.py backend/auth.py backend/mcp_auth.py backend/mcp_server.py backend/genie_agent.py backend/telemetry.py
git add -f .env.cloud.example
git diff --cached --name-only
```

Only commit after reviewing the staged list. Keep the reported prior local evaluation scores unchanged until new tests have actually run.

## Test checklist before submission

- Public URL loads in incognito, with laptop off.
- Signup/login; JWT denies unauthorized requests; isolated user carts.
- MCP bearer tools/list and tools/call via public /mcp.
- Model-based recommendation as well as deterministic routes.
- Preview/confirmation, high-value confirmation, track/cancel, budget/allergen isolation.
- Persistent DB after restart.
- Full official intent evaluation with honest metrics and documented failures.
- Host approved and available through Jan 31; no reliance on a laptop tunnel.
