# ngdpbase-demo

Public, throwaway demo of [ngdpbase](https://github.com/jwilleke/ngdpbase) at `https://ngdpbase-demo.nerdsbythehour.com`. Anyone evaluating the project can click rather than clone. Source issue: [ngdpbase#1026](https://github.com/jwilleke/ngdpbase/issues/1026).

Runs the __stock base image__ — no addons, no domain config. `geohazardwatch` layers its own image on the same base but tracks its own tag, so the two never move together.

__Never contains anything worth keeping.__ Anything a visitor writes here is disposable and is not backed up.

There is __no scheduled wipe__ — no CronJob, nothing automatic. The volume is only ever reset by an operator deliberately running the commands under [Resetting the demo](#resetting-the-demo).

## How it's exposed publicly — Cloudflare Tunnel (not Traefik)

Same pattern as `demo-yourphr` and `geohazardwatch.com`: no Traefik Ingress, no cert-manager TLS. Cloudflare terminates TLS at the edge and the existing `tunnel-infra-flux` tunnel (`apps/production/cloudflared`) reaches the Service directly over plain in-cluster HTTP — which is what bypasses Authentik by design, since the whole point is that strangers can read it without an account.

```text
Internet → Cloudflare Edge (TLS terminated here)
        → Tunnel → cloudflared (shared with nerdsbythehour.com + geohazardwatch.com)
        → Service ngdpbase-demo.ngdpbase-demo.svc.cluster.local:80 → pod :3000

Storage: hostPath /mnt/local-k3s-data/ngdpbase-demo → /app/data
         Deliberately NOT under /mnt/tank/jims/data/systems/ where the real
         instances live.
```

### Cloudflare dashboard step (manual, not in git)

Zero Trust → existing tunnel (`tunnel-infra-flux`) → __Published application routes__ → add:

| Subdomain | Domain | Type | Service |
|---|---|---|---|
| `ngdpbase-demo` | `nerdsbythehour.com` | `HTTP` | `ngdpbase-demo.ngdpbase-demo.svc.cluster.local:80` |

Saving auto-creates the proxied CNAME — no manual DNS entry, no firewall port.

> __Keep the hostname single-level.__ `demo-yourphr`'s README records a TLS handshake failure at the Cloudflare edge from a two-level subdomain, because the zone's Universal SSL cert covers one wildcard level only.

## Access model

| Who | Can |
|---|---|
| Anonymous | Read every page, and nothing else |
| Signed in | Read, edit, create, upload — __not__ delete or rename |

Accounts come from __magic link only__ (ngdpbase#1026). The password `/register` form is off (`application.registration.password: false`), and accounts created by a magic link are `isExternal` — they hold an empty password hash that no password input can match, so there is no password to guess or leak.

`admin` still has a password and `/login` still accepts it — but it is __never__ the shipped `admin123`. `ngdpbase.user.security.defaultpassword` is fed from the `admin-password` Secret key, and that is what the account is created with on first boot.

This matters most __after a wipe__. `createDefaultAdmin()` only runs when no admin exists, so resetting the volume recreates the account from that config value. Without this wiring, every reset would put `admin`/`admin123` back on a permanently-live public URL — and unlike a private install there is no window in which to fix it before the internet can reach it.

### `/admin/configuration` cannot save here

The dashboard itself works normally — users, roles, trash, backup, logs, required-pages and the rest. The one exception is __saving__ on `/admin/configuration`: `ConfigurationManager.saveCustomConfiguration()` writes `app-custom-config.json`, which on this instance is a read-only `subPath` ConfigMap mount, so the write throws. Viewing is fine.

That is the intended trade — config belongs in this repo, not in a volume that gets wiped. Change settings by editing `configmap.yaml` here and letting Flux roll the pod.

## Secrets

> __Values are in OpenBao, not in git.__ Both Secrets are Kubernetes Secrets filled by two ExternalSecrets (`ngdpbase-demo-secrets-externalsecret.yaml`, `ngdpbase-demo-resend-externalsecret.yaml`) from OpenBao at `kv/apps/ngdpbase-demo/<secret-name>` (mj-infra-flux#257). They used to be made by hand with `kubectl`. Same Secret names and keys, so the Deployment is unchanged.
>
> They survive pod restarts, image bumps and node reboots. After deleting the namespace or rebuilding the cluster, Flux recreates them from OpenBao on its own (OpenBao must be unsealed).

Two Secrets, both distinct from every other instance. Their values must exist in OpenBao __before__ this app first reconciles on a fresh cluster: `ngdpbase-demo-resend` and the `admin-password` key are deliberately not `optional`, so the pod will not start without them.

- `ngdpbase-demo-resend` — OpenBao `kv/apps/ngdpbase-demo/ngdpbase-demo-resend`, keys `api-key` (Resend send-only API key) and `from` (a sender on a Resend-verified domain). Consumed by the `$NGDPBASE_SMTP_PASS` / `$NGDPBASE_MAIL_FROM` env-refs in `configmap.yaml`. __Not optional__: an unset ref throws at startup naming the key, which is what we want — magic link is the only way in, so silently having no mail would leave the demo unauthenticatable with nothing in the logs explaining why.
- `ngdpbase-demo-secrets` — OpenBao `kv/apps/ngdpbase-demo/ngdpbase-demo-secrets`, keys `admin-password` (required, see above) and `session-secret` (optional in the Deployment, but synced from OpenBao like the other key, so set it).

Set or change a value in OpenBao (names only shown here; use the OpenBao UI at stuff.nerdsbythehour.com or `bao kv put`), then restart the pod, because the values are read as environment variables at start:

```bash
bao kv put kv/apps/ngdpbase-demo/ngdpbase-demo-resend api-key=<resend-key> from='<sender>'
bao kv put kv/apps/ngdpbase-demo/ngdpbase-demo-secrets admin-password=<password> session-secret=<random>
kubectl -n ngdpbase-demo rollout restart deployment/ngdpbase-demo
```

Read the admin password back when you need it (OpenBao UI, or `bao kv get -field=admin-password kv/apps/ngdpbase-demo/ngdpbase-demo-secrets`). The ExternalSecrets refresh hourly; to sync sooner run `kubectl -n ngdpbase-demo annotate externalsecret <name> force-sync=$(date +%s) --overwrite`.

Resend's free tier is roughly __100 sends/day__ and every sign-in request spends one. The per-IP budget in `ngdpbase.mail.rate-limit.*` is enabled in the ConfigMap for exactly that reason — do not turn it off here.

## Resetting the demo

__Manual only, and not on any schedule.__ Nothing resets this instance automatically — no CronJob, no timer. Run this when you actually want a clean slate (accumulated spam, a mangled demo, or testing the reseed path), not as routine maintenance.

```bash
kubectl scale deploy/ngdpbase-demo -n ngdpbase-demo --replicas=0
# on deby:
sudo rm -rf /mnt/local-k3s-data/ngdpbase-demo/*
kubectl scale deploy/ngdpbase-demo -n ngdpbase-demo --replicas=1
```

Deletes all 16 directories on the volume: `pages`, `users`, `sessions`, `attachments`, `comments`, `footnotes`, `shares`, `tokens`, `notifications`, `persons`, `roles`, `organizations`, `backups`, `logs`, `search-index`, `config`.

The pod reseeds `required-pages/` from the image on next boot (`HEADLESS_INSTALL=true`), so the shipped documentation plus the Welcome / Sandbox / Feature Tour pages come back automatically. Visitor accounts and edits do not — and neither does any admin password set through the UI, which is why `admin-password` in the Secret is what governs the account after a reset.

## Auto-update

`../image-automation/ngdpbase-demo-policy.yaml` scans `ghcr.io/jwilleke/ngdpbase` every 10m and rewrites the `# {"$imagepolicy": …}`-marked line in `deployment.yaml` for any `>=4.0.0 <5.0.0` tag. Scoped to this directory, so a demo bump never touches geohazardwatch.

## Known behaviour

- __Magic-link tokens are held in memory.__ A pod restart — including an image bump — invalidates every outstanding link. Not a bug; request another.
- __The ConfigMap mount is read-only.__ Admin UI screens that write back to `app-custom-config.json` will fail here. Change config in this repo instead.

## Verify

```bash
kubectl -n ngdpbase-demo get pods                                                        # 1/1 Running
kubectl -n ngdpbase-demo logs deploy/ngdpbase-demo | head -50                            # seeded pages, no config errors
curl -o /dev/null -w "%{http_code}\n" https://ngdpbase-demo.nerdsbythehour.com/          # 200
curl -sI https://ngdpbase-demo.nerdsbythehour.com/ | grep -i location                    # empty — no Authentik redirect
curl -o /dev/null -w "%{http_code}\n" https://ngdpbase-demo.nerdsbythehour.com/register  # 404 — password signup off
```

Then, in a browser with a real mailbox: request a link for an address with no account, confirm it arrives, click it, confirm you can edit but not delete.

## Operations summary

*Moved from homelab `network/apps/ngdpbase-demo.md` (last changed 2026-11-16) for [homelab#87](https://github.com/jwilleke/homelab/issues/87).*

### What it is and does

A public, throwaway copy of ngdpbase so people can try the project without
installing it. It can be wiped at any time.

### Access

| Item | Value |
| --- | --- |
| URL | <https://ngdpbase-demo.nerdsbythehour.com> (public, Cloudflare Tunnel; no Traefik Ingress) |
| Sign-in | ngdpbase login; sign-up is off; admin password from the Secret below |

### Where it runs / where data lives

deby, namespace `ngdpbase-demo`, ngdpbase 5.42.0 (image-automated). Data on
hostPath `/mnt/local-k3s-data/ngdpbase-demo` (2Gi). Treated as disposable.

### Secrets

| Secret | Where |
| --- | --- |
| Session secret, admin password | OpenBao `apps/ngdpbase-demo/ngdpbase-demo-secrets` → Secret `ngdpbase-demo-secrets`, keys `session-secret`, `admin-password` |
| Resend mail | OpenBao `apps/ngdpbase-demo/ngdpbase-demo-resend` → Secret `ngdpbase-demo-resend`, keys `api-key`, `from` |

### Dependencies

[cloudflared](../cloudflared/README.md), Resend.

### Recovery

(a) Pod broken:

```bash
kubectl -n ngdpbase-demo rollout restart deploy/ngdpbase-demo
```

(b) Data lost: start empty. The admin account is recreated from the Secret.

(c) deby rebuilt: recreate both Secrets by hand first (the pod will not start
without them; steps in `apps/production/ngdpbase-demo/README.md`), then
`flux reconcile kustomization apps --with-source`.

### Health checks

```bash
curl -o /dev/null -w "%{http_code}\n" https://ngdpbase-demo.nerdsbythehour.com/   # 200
```

### Known gaps

- Its two Secrets are not in git or OpenBao.
- Saving on `/admin/configuration` fails by design (read-only config mount).
