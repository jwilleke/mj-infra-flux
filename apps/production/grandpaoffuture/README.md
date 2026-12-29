# grandpaoffuture

Public site at `https://grandpaoffuture.com`: Jim's hub for his "Limits Off" ("Grandpa of the Future") articles, with references and links to and from X and YouTube. Source issue: [mj-infra-flux#333](https://github.com/jwilleke/mj-infra-flux/issues/333).

Runs the __stock__ [`ngdpbase`](https://github.com/jwilleke/ngdpbase) image, no add-ons. Modelled on [`geohazardwatch`](../geohazardwatch/README.md) (storage, Service, LAN Ingress) and [`ngdpbase-demo`](../ngdpbase-demo/README.md) (admin password from a Secret, public via the Cloudflare Tunnel).

## Architecture

- __Image__: `ghcr.io/jwilleke/ngdpbase:X.Y.Z`, the stock image.
- __Storage__: ngdpbase's two-tier layout, split across two hostPath volumes, like `geohazardwatch`:
  - __Fast tier__ (`FAST_STORAGE=/app/fast`): `hostPath /mnt/local-k3s-data/grandpaoffuture` on deby's local disk (covered by `backup-deby.sh`). Holds config (`config/app-custom-config.json`), the per-instance `.env`, users, sessions, agent tokens, logs, search index and scheduled-job state. Must be local disk (ngdpbase#1714).
  - __Slow tier__ (`SLOW_STORAGE=/app/data`): `hostPath /mnt/tank/jims/data/systems/grandpaoffuture` on NFS. Holds pages, attachments, comments, footnotes and backups.
  - Both are `DirectoryOrCreate`: this is a new site, so an empty fast tier on first boot is the intended fresh install.
- __Database__: none; everything is files.
- __Public path__: Cloudflare Tunnel -> Service `grandpaoffuture.grandpaoffuture.svc.cluster.local:80` -> pod `:3000`. Bypasses Traefik and Authentik, so anyone can read without an account.
- __Internal path__: Traefik Ingress on `grandpaoffuture.nerdsbythehour.com` with a cert-manager Let's Encrypt cert, to check the pod independently of the tunnel.

## How it's exposed publicly: Cloudflare Tunnel (not Traefik)

```text
Internet -> Cloudflare Edge (TLS terminated here)
        -> Tunnel -> cloudflared (apps/production/cloudflared, shared tunnel)
        -> Service grandpaoffuture.grandpaoffuture.svc.cluster.local:80 -> pod :3000
```

### Cloudflare dashboard step (manual, not in git)

Zero Trust -> existing tunnel -> __Published application routes__ -> add:

| Subdomain | Domain | Type | Service |
|---|---|---|---|
| (blank, apex) | `grandpaoffuture.com` | `HTTP` | `grandpaoffuture.grandpaoffuture.svc.cluster.local:80` |
| `www` (optional) | `grandpaoffuture.com` | `HTTP` | `grandpaoffuture.grandpaoffuture.svc.cluster.local:80` |

Saving auto-creates the proxied DNS record. If `www` is added, a Cloudflare Redirect Rule from `www.grandpaoffuture.com` to the apex keeps one canonical address (the site's `ngdpbase.application.base-url` is the apex).

## Access model

| Who | Can |
|---|---|
| Anonymous | Read public pages and search; nothing else (default policy `anonymous-read-only`) |
| `admin` (Jim) | Everything, including publishing and editing |
| Agent holding an agent token minted by `admin` | `POST /api/page/ingest`, `GET /api/page-source/:page`, `GET /api/page-metadata/:page` only |

Sign-ups are off: `ngdpbase.application.registration: false` (as on geohazardwatch), the password `/register` form is off, and magic-link sign-in and auto-provisioning are off. No mail is configured, so there is no password-reset mail.

### Site configuration

`configmap.yaml` (`grandpaoffuture-seed`) holds the first-boot `app-custom-config.json`. The `seed-config` init container copies it to `/app/fast/config/app-custom-config.json` __only if that file does not exist__, so later edits on the volume (including saves from `/admin/configuration`) survive restarts and image bumps. To reset to the seeded values, delete the file on the host and restart the pod.

Main seeded keys:

| Key | Value | Why |
|---|---|---|
| `ngdpbase.application-name` | `Grandpa of the Future` | Site title |
| `ngdpbase.application.base-url` | `https://grandpaoffuture.com` | Links in pages, feeds and ingest responses |
| `ngdpbase.application.registration` | `false` | No open sign-ups |
| `ngdpbase.auth.agent-token.enabled` | `true` | Lets `admin` mint `ngdp_at_...` tokens for `POST /api/page/ingest` |
| `ngdpbase.user.security.defaultpassword` | `$NGDPBASE_ADMIN_PASSWORD` | The bootstrap `admin` account is created with the Secret's password, never `admin123` |
| `ngdpbase.application.organization.file` | `grandpaoffuture-com.json` | Anchor Organization (ngdpbase#1027), mounted read-only from the same ConfigMap |

### Branding

The tab icon and the 24px header logo both come from `ngdpbase.favicon-path` when that key is set in the custom config (otherwise ngdpbase uses the theme default, `/themes/default/assets/favicon.svg`). This site sets `"ngdpbase.favicon-path": "https://cdn.nerdsbythehour.com/icons-logos/grandpaoffuture.com/grandpaoffuture-favicon.svg"`, both in the seed config and, through `apply-branding`, in the existing live config. The CDN serves a copy of `branding/favicon.svg`, stored in the shared `icons-logos/grandpaoffuture.com/` folder. Using this URL clears ngdpbase's default-favicon warning on `/admin`.

`branding/` holds the Grandpa of the Future artwork, made from `iycd/assets/grandpa-of-the-future-avatar.jpg` (the YouTube/X channel avatar):

| File | Served at | Notes |
|---|---|---|
| `favicon.svg` | `/favicon.svg` | SVG wrapping the avatar, scaled to 256x256; local copy of the CDN icon for direct requests |
| `favicon.ico` | `/favicon.ico` | 16, 32 and 48 px, for clients that ask for `/favicon.ico` directly |
| `apple-touch-icon.png` | `/apple-touch-icon.png` | 180x180; ngdpbase emits no `apple-touch-icon` link, so this only answers direct requests |

They are packed into the `grandpaoffuture-branding` ConfigMap by `configMapGenerator` and mounted read-only over the matching files in `/app/public`, which ngdpbase serves as static files. The generated name carries a content hash, so changing an asset rolls the pod.

Because `seed-config` never rewrites an existing `app-custom-config.json`, the `apply-branding` init container sets `ngdpbase.favicon-path` in the live file to the CDN URL when the key is absent or still `/favicon.svg`. Any other value (for example a favicon chosen later in `/admin/configuration`) is left alone, as is every other key except `ngdpbase.front-page` (see below).

When the SVG changes, update both `branding/favicon.svg` and the shared CDN file. The CDN marks this file as `immutable` and caches it for 30 days, so use a new CDN filename and update both configuration values if the changed icon must appear immediately.

### Front page

The site's front page is `ngdpbase.front-page` (ngdpbase default `Welcome`). Jim approved the `Grandpa of the Future` page as the welcome page, so the seed sets `"ngdpbase.front-page": "Grandpa of the Future"`.

On the live file, `apply-branding` sets `ngdpbase.front-page` to `Grandpa of the Future` only when the key is absent or still `Welcome`. Any other value (for example a front page chosen later in `/admin/configuration`) is left alone, as is every other key.

Flux note: Flux's source-controller leaves `*.png` files out of its repository artifact by default. The repo-root `.sourceignore` re-includes `apps/production/grandpaoffuture/branding/apple-touch-icon.png` so the `grandpaoffuture-branding` ConfigMap can be built.

ngdpbase has no config key for a default OpenGraph image, a separate logo, or an apple-touch icon.

## Secrets

> __Values are in OpenBao, not in git.__ One ExternalSecret (`grandpaoffuture-secrets-externalsecret.yaml`) fills Secret `grandpaoffuture-secrets` from OpenBao at `kv/apps/grandpaoffuture/grandpaoffuture-secrets`.

__Create the OpenBao secret BEFORE merging the PR that adds this app.__ `admin-password` is deliberately not `optional`, so without the Secret the pod stays in `CreateContainerConfigError`. The `apps` Flux Kustomization has `wait: true`, so that would leave `apps` unhealthy (the lesson from #331, Postiz).

| Key | Description |
|---|---|
| `admin-password` | Password for the bootstrap `admin` account, applied on the first boot only. Required. |
| `session-secret` | Session secret (optional in the Deployment; set it anyway). Random, at least 32 characters. |
| `authentik-oidc-client-secret` | Client secret of the Authentik OIDC provider `grandpaoffuture sign-in` (optional in the Deployment). |
| `authentik-oidc-client-id` | Client ID of the Authentik OIDC provider `grandpaoffuture sign-in` (optional; read by the `apply-authentik-config` init container). |
| `authentik-bearer-audience` | Client ID (= audience) of the shared Authentik `ngdpbase` provider, used for Authentik API bearer tokens (optional; read by the `apply-authentik-config` init container). |

```bash
bao kv put kv/apps/grandpaoffuture/grandpaoffuture-secrets admin-password='<strong-password>' session-secret="$(openssl rand -hex 32)"
```

### Authentik sign-in and API tokens

Jim chose to sign in to this site with Authentik as well (option C): both the interactive OIDC sign-in and Authentik API bearer tokens (JWTs), the same pair `jimstest` uses.

- __Authentik__: OAuth2/OIDC provider `grandpaoffuture sign-in` (confidential, authorization code, implicit consent, same signing key and `openid email profile` scopes as `jimstest sign-in`), redirect URI `https://grandpaoffuture.com/auth/oauth/authentik/callback`. Application `grandpaoffuture` ("Grandpa of the Future"), bound to the Authentik group `family`. Its Library launch URL is `https://grandpaoffuture.com/login` for now; it moves to the GET start route once [ngdpbase#2941](https://github.com/jwilleke/ngdpbase/issues/2941) ships.
- __Site config__: `ngdpbase.auth.oidc.providers.authentik` (issuer `https://auth.nerdsbythehour.com/application/o/grandpaoffuture/`, client secret only as the env reference `$AUTHENTIK_OIDC_CLIENT_SECRET`), `ngdpbase.auth.authentik-bearer.*` pointing at the shared Authentik `ngdpbase` provider (issuer, JWKS URL and audience as on `jimstest`), and `ngdpbase.security.egress.allowed-ranges: ["192.168.68.0/24"]`, because ngdpbase's outbound guard blocks LAN addresses unless allowed and Authentik resolves to `192.168.68.71`.
- __Existing site__: the seed never rewrites an existing `app-custom-config.json`, so the `apply-authentik-config` init container adds these keys when they are absent and leaves any value already set alone.
- __DNS__: the pod sets `dnsConfig` `ndots: 1`; with the default `ndots: 5` the Alpine image could not resolve `auth.nerdsbythehour.com`.
- __Secret__: `authentik-oidc-client-secret` in OpenBao `kv/apps/grandpaoffuture/grandpaoffuture-secrets`, synced to Secret key `authentik-oidc-client-secret` and exposed as `AUTHENTIK_OIDC_CLIENT_SECRET` (optional). The OIDC client ID and the bearer audience (Authentik client IDs, which GitGuardian flags as high-entropy strings) are also kept in OpenBao as `authentik-oidc-client-id` and `authentik-bearer-audience`, synced to the same Secret and passed to the `apply-authentik-config` init container as `AUTHENTIK_OIDC_CLIENT_ID` and `AUTHENTIK_BEARER_AUDIENCE` (optional). They are not written in git. The seed ConfigMap does not carry the Authentik settings; the init container adds them on first boot and on the existing site, and skips the OIDC provider or the bearer keys while its client ID is missing from the Secret. The authentik provider entry is written with `trust-mfa`: true (ngdpbase#1633), so an Authentik sign-in that reports Authentik's own second factor counts as AAL2; when the entry already exists, the init container sets `trust-mfa`: true if it is missing or false, and fills in `client-id` from the Secret if it is missing.
- __LAN/VPN only__: `auth.nerdsbythehour.com` is not on the Cloudflare Tunnel, so Authentik sign-in only works from the LAN or VPN. The site's own `/login` (password and passkey) is still reachable from the internet through the tunnel; nothing here restricts it.
- __First OIDC sign-in__: an Authentik identity signs in only after it is connected to an account. The first time, sign in with the passkey, then connect Authentik under Profile -> Sign-in methods -> Connect. `/admin` needs AAL2; an OIDC sign-in is AAL1 unless the provider's `trust-mfa` is set, so an admin is asked for the passkey as a second step or has to step up.

The values are read as environment variables at start. After changing one, run `kubectl -n grandpaoffuture rollout restart deployment/grandpaoffuture`. Changing `admin-password` later does __not__ change the existing `admin` password; change that in the UI.

## First deploy notes

1. Create the OpenBao secret above.
2. Merge the PR. Flux creates the namespace, seeds storage and starts the pod.
3. Add the Cloudflare Tunnel route (table above).
4. Sign in at `https://grandpaoffuture.com/login` as `admin` with the OpenBao `admin-password`. Optionally change the display name to Jim.
5. Mint the agent ingest token: Profile -> __My tokens and devices__ -> mint a token with the `page-create` and `page-edit` scopes, then give it to the agent as `NGDP_API_TOKEN` for `POST /api/page/ingest`. Agent tokens are short-lived by design: `ngdpbase.auth.agent-token.max-ttl-hours` defaults to 24, and a token can be extended up to that ceiling. This site raises it to 90 days: `ngdpbase.auth.agent-token.max-ttl-hours: 2160` (Jim, 2026-12-21). `seed-config` never rewrites an existing file, so the live `/app/fast/config/app-custom-config.json` was edited to match on 2026-12-21.
6. The front page is `Grandpa of the Future` (`ngdpbase.front-page`); change it in `/admin/configuration` if wanted.

## Auto-update

[`../image-automation/grandpaoffuture-policy.yaml`](../image-automation/grandpaoffuture-policy.yaml) scans `ghcr.io/jwilleke/ngdpbase` every 10m and rewrites the `# {"$imagepolicy": ...}`-marked line in `deployment.yaml` for any `>=5.58.0 <6.0.0` tag. Scoped to this directory. Labelled window-exempt like the other ngdpbase sites.

## Verify

```bash
kubectl -n grandpaoffuture get pods                                                   # 1/1 Running
kubectl -n grandpaoffuture logs deploy/grandpaoffuture -c seed-config                 # seeded on first boot
curl -o /dev/null -w "%{http_code}\n" https://grandpaoffuture.com/                    # 200
curl -sI https://grandpaoffuture.com/ | grep -i location                              # empty: no Authentik redirect
curl -o /dev/null -w "%{http_code}\n" https://grandpaoffuture.nerdsbythehour.com/     # 200 (LAN)
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://grandpaoffuture.com/api/page/ingest \
  -H "Content-Type: application/json" -d '{}'                                         # 401: anonymous cannot publish
```
