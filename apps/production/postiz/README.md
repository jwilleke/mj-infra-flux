# Postiz — postiz.nerdsbythehour.com

Self-hosted [Postiz](https://postiz.com/) (`ghcr.io/gitroomhq/postiz-app:v2.30.0`) for unified native video upload and scheduling to X and YouTube Shorts, plus Public API and MCP access.

## Access tier

__Tier 2 — public, app-auth__ (same tier as `maps` and `owntracks`): exposed through the existing Cloudflare Tunnel (`tunnel-infra-flux`) -> Traefik path with __no__ Authentik forward-auth middleware. Postiz provides its own user authentication, and X/YouTube OAuth callbacks, the Public API, and the MCP server must be reachable without an interactive SSO redirect in front.

## Architecture

All workloads run in the `postiz` namespace on `deby`:

- `postiz` (`ghcr.io/gitroomhq/postiz-app:v2.30.0`, port `5000`) — bundled Next.js frontend (`/`), NestJS backend (`/api/`), and local upload server (`/uploads/`) behind internal nginx (`client_max_body_size 2G`)
- `postiz-postgres` (`postgres:17-alpine`) — primary Postiz database
- `postiz-redis` (`redis:7.2-alpine`) — queues, rate limiting, and short-lived cache
- `temporal` (`temporalio/auto-setup:1.28.1`, port `7233`) — workflow engine required by Postiz v2.12+
- `temporal-postgresql` (`postgres:16-alpine`) — Temporal persistence store
- `temporal-elasticsearch` (`elasticsearch:7.17.27`, `-Xms256m -Xmx256m`) — Temporal visibility store

Persistent volumes use Retain `hostPath` PVs under `/mnt/local-k3s-data/postiz/`:

| Component | Host path | Size |
| --- | --- | --- |
| Postiz uploads (videos/images) | `/mnt/local-k3s-data/postiz/uploads` | 50Gi |
| Postiz config | `/mnt/local-k3s-data/postiz/config` | 1Gi |
| Postiz PostgreSQL | `/mnt/local-k3s-data/postiz/db` | 10Gi |
| Postiz Redis | `/mnt/local-k3s-data/postiz/redis` | 2Gi |
| Temporal PostgreSQL | `/mnt/local-k3s-data/postiz/temporal-db` | 10Gi |
| Temporal Elasticsearch | `/mnt/local-k3s-data/postiz/temporal-es` | 10Gi |

## Startup ordering and worker health (mj-infra-flux#371)

After `deby`'s weekly reboot on 2026-12-27, `postiz` started before `temporal`. The orchestrator could not connect to `temporal:7233`, logged `Failed to create worker connection, returning null`, and never retried. The probes only checked the frontend (`/`), so the pod stayed Ready with 0 pollers on Temporal task queue `main`, and scheduled posts stalled silently.

- __Init container__ `wait-for-dependencies` (same `temporalio/auto-setup` image as `temporal`) holds the Postiz container until `postiz-postgres:5432` and `postiz-redis:6379` accept connections and `temporal operator cluster health` succeeds through `temporal:7233`.
- __Startup wrapper__ `start-postiz.sh` (ConfigMap `postiz-startup`, mounted at `/opt/postiz-startup`) replaces the image CMD. It starts nginx, the backend and the frontend as before, but starts the orchestrator only after local nginx on `:5000` and `MAIN_URL` both answer with a status below 500. Otherwise, after a restart, workers picked up overdue post workflows seconds before the pod was Ready and ingress routed to it, and media fetches through the public URL failed with 503 (non-retryable). The strategy stays `Recreate` because the uploads and config volumes are `ReadWriteOnce` hostPath volumes.
- __Liveness probe__ runs `liveness.js`. It fails when nginx on `:5000` stops answering, when the orchestrator is still not running 10 minutes after start, or when the orchestrator runs but task queue `main` has no workflow or activity poller seen in the last 5 minutes. Five failures 30 seconds apart restart the container. If Temporal itself is unreachable the poller check is skipped, so the frontend does not restart-loop while Temporal is down.
- __Readiness and startup probes__ still check `/`, so the pod becomes Ready and serves media before the orchestrator starts.

The pod template carries a `checksum/postiz-startup` annotation. Update it whenever `postiz-startup-configmap.yaml` changes so the pod rolls.

Check the workers:

```bash
kubectl -n postiz exec deploy/temporal -- temporal task-queue describe --task-queue main --namespace default --address temporal:7233
kubectl -n postiz logs deploy/postiz | grep -E "start-postiz|http-ready|liveness"
```

## Prerequisites (out of band — complete before merging)

### 1. OpenBao secret (`kv/apps/postiz/postiz-secret`)

Create the KV v2 secret at `kv/apps/postiz/postiz-secret` in OpenBao (`https://stuff.nerdsbythehour.com`). The `ExternalSecret` (`postiz-secret`) syncs all keys into Secret `postiz/postiz-secret` with `deletionPolicy: Retain`.

Required keys:

| Key | Description |
| --- | --- |
| `JWT_SECRET` | Long random string for signing Postiz session JWTs (e.g. `openssl rand -hex 32`) |
| `POSTGRES_PASSWORD` | URL-safe alphanumeric password for `postiz-postgres` (e.g. `openssl rand -hex 24`) |
| `TEMPORAL_POSTGRES_PASSWORD` | Password for `temporal-postgresql` (e.g. `openssl rand -hex 24`) |
| `YOUTUBE_CLIENT_ID` | Google Cloud OAuth 2.0 Web Client ID |
| `YOUTUBE_CLIENT_SECRET` | Google Cloud OAuth 2.0 Web Client Secret |

X (Twitter) keys — choose the set matching your X developer app type (check the "Keys & Tokens" tab in the X Developer Console):

- __Newly created X apps (OAuth 2.0 only)__:
  - `X_OAUTH_VERSION`: `2`
  - `X_CLIENT_ID`: OAuth 2.0 Client ID
  - `X_CLIENT_SECRET`: OAuth 2.0 Client Secret
- __Legacy X apps (OAuth 1.0a)__:
  - `X_API_KEY`: Consumer API Key
  - `X_API_SECRET`: Consumer API Key Secret
- __Optional__: `DISABLE_X_ANALYTICS`: `true` (avoids noisy analytics errors on X plans without analytics access)

Because `postiz` loads `postiz-secret` via `envFrom`, any additional provider keys added to `kv/apps/postiz/postiz-secret` are injected automatically after the next ExternalSecret refresh (or pod restart).

### 2. Cloudflare Tunnel published route and DNS

Add a Published Application Route on `tunnel-infra-flux` in Cloudflare Zero Trust (matching `maps.nerdsbythehour.com`):

- __Public Hostname__: `postiz.nerdsbythehour.com`
- __Service__: `http://traefik.kube-system.svc.cluster.local:80`
- __HTTP Host Header__: `postiz.nerdsbythehour.com`

Also verify `postiz.nerdsbythehour.com` resolves cleanly from LAN (UDM Pro DNS).

### 3. OAuth callback URLs

Configure these exact redirect URIs in the provider developer consoles:

- __X (Twitter)__: `https://postiz.nerdsbythehour.com/integrations/social/x`
  - App Permission: `Read and Write`
  - App Type: `Web App, Automated App or Bot` (for OAuth 2.0 apps) or `Native App` (for legacy OAuth 1.0a apps)
- __Google / YouTube__: `https://postiz.nerdsbythehour.com/integrations/social/youtube`
  - Application type: `Web application`
  - Enable APIs in Google Cloud Console: __YouTube Data API v3__, __YouTube Analytics API__, and __YouTube Reporting API__
  - Add your Google account as an OAuth test user if the consent screen is in Testing mode

## API and MCP endpoints (once live)

Postiz's internal nginx routes `/api/` to the NestJS backend on port `3000`:

- __Public API base URL__: `https://postiz.nerdsbythehour.com/api/public/v1`
  - Authenticate with header `Authorization: <postiz-api-key>`
  - Example: `GET https://postiz.nerdsbythehour.com/api/public/v1/integrations`
- __MCP server (Bearer auth, recommended)__: `https://postiz.nerdsbythehour.com/api/mcp`
  - Authenticate with header `Authorization: Bearer <postiz-api-key>`
- __MCP server (API key in URL)__: `https://postiz.nerdsbythehour.com/api/mcp/<postiz-api-key>`

Generate your API key inside Postiz at __Settings -> Developers -> Public API__.

## Post-install hardening

After creating the initial admin account at <https://postiz.nerdsbythehour.com>, set `DISABLE_REGISTRATION: "true"` in `postiz-configmap.yaml` so no additional accounts can register on the public hostname.
