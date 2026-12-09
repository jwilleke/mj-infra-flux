# OpenBao

Secrets store for programs: apps, scripts, and agents. Human passwords stay
in a password manager. Apps keep reading Kubernetes env and config. OpenBao
only supplies those values, later, through External Secrets. Turning OpenBao
off leaves the apps as they are.

This change installs OpenBao and External Secrets Operator. It does not
migrate any secret. SOPS stays, including Authentik and the age key used to
start the cluster.

- __URL__: `https://stuff.nerdsbythehour.com` (LAN and VPN only)
- __Namespace__: `openbao`
- __Chart__: official `openbao` chart `0.30.8`, app image `quay.io/openbao/openbao:2.7.3`
- __In-cluster API__ (ESO): `http://openbao.openbao.svc.cluster.local:8200`
- __Run as__: uid/gid 3003

## Data paths

| What | Where |
| --- | --- |
| Raft | hostPath PV `/mnt/local-k3s-data/openbao` (`storageClassName: ""`, Retain) |
| Audit log | hostPath PV `/mnt/local-k3s-data/openbao-audit` |
| Raft snapshots | `/mnt/tank/jims/data/systems/deby/openbao/snapshots` (CronJob 03:30 America/New_York, newest 14 kept) |
| Unseal key file | `/mnt/tank/jims/data/systems/deby/openbao/unseal.key` (NAS `jims` share, mounted read-only) |

`backup-deby.sh` also rsyncs the live raft directory because it lives under
`/mnt/local-k3s-data`. That copy can be torn. Restore from a snapshot file,
not from the live directory.

The unseal key is not under `/mnt/local-k3s-data`. __But it is copied onto
deby:__ `/usr/local/bin/nas-backup-rsync.sh` pulls the whole `jims` module,
and it has __no__ `/data/systems/deby/openbao/` exclude. On 2026-11-23
`/nas-backup/tank_nas-to-deby/jims/data/systems/deby/openbao/` on deby held
`unseal.key`, `recovery.key` and `snapshots/`. The script source is
[`hosts/deby/bin/nas-backup-rsync.sh`](https://github.com/jwilleke/homelab/blob/master/hosts/deby/bin/nas-backup-rsync.sh)
in `jwilleke/homelab`. The exclude (and removing the copied keys) is a
host change that has not been made.

## Dependencies

- cert-manager ClusterIssuer `letsencrypt-production` (Cloudflare DNS-01)
- Traefik 3.7 with `externalTrafficPolicy: Local`
- The NAS export already mounted on deby at `/mnt/tank/jims`
- Authentik at `https://auth.nerdsbythehour.com` for human login, after init
- External Secrets Operator (chart 2.15.0), installed beside this app

Flux order. `apps` depends on none of these:

```text
openbao
external-secrets ──► openbao-secret-store (wait: false)
apps   (unchanged; does not wait on OpenBao)
```

`clusters/deby/openbao-secret-store.yaml` sets `wait: false`. A sealed
OpenBao makes the `ClusterSecretStore` NotReady and does not stall `apps`.

## Configuration

Single raft node. The chart's standalone mode uses pebbledb, which cannot
`bao operator raft snapshot`. The release sets `server.ha.raft` with
`replicas: 1`.

TLS ends at Traefik. The pod listens on HTTP. ESO uses that in-cluster
address. The IngressRoute allows `192.168.68.0/24` and `192.168.11.0/24`
(`ipAllowList`). There is no Cloudflare tunnel route and no public DNS.

Prometheus scrapes `http://openbao.openbao.svc.cluster.local:8200/v1/sys/metrics?format=prometheus`.
Rules `OpenBaoSealed` and `OpenBaoScrapeDown` live in
`apps/production/monitoring/prometheus/config/`.

## Seal

OpenBao 2.7.3 unseals from a key file with the built-in __static__ seal
(`seal "static"`, `current_key = "file:///..."`). No plugin. Shamir would
wait for an operator. Transit, PKCS#11, and cloud KMS need a second trust
service this homelab does not have. `env://` would put the key in the
process environment, which on Kubernetes means a Secret. k3s encryption at
rest is off, so the key stays a file on the NAS mount.

The key id in `helmrelease.yaml` is `deby-2026-11`. That id is permanent
for this key. The ConfigMap stores the path and the id, not the key bytes.

Accepted costs: if the NAS is down when the pod starts, the hostPath is
`type: Directory` and the pod stays Pending. Root on a running deby can
read the key file. The `jims` mount is read-write and shared with the rest
of that export.

## Secrets

Nothing in git is a secret value. The unseal key is not a Kubernetes Secret
and not SOPS. The Authentik OIDC client secret is typed into
`scripts/openbao-bootstrap.sh` at init and stored in OpenBao's OIDC config.

Bootstrap policies, written by that script, not by a manifest:

| Who | Auth | Policy |
| --- | --- | --- |
| Jim (UI and `bao`) | OIDC via Authentik, group `mj` | `admin` |
| External Secrets | Kubernetes auth, role `external-secrets` | read `kv/data/apps/*` and `kv/data/ngdpbase/*` |
| Snapshot CronJob | Kubernetes auth, role `raft-snapshot` | read `sys/storage/raft/snapshot` |
| One agent | AppRole, token TTL 1h | read one logical path |

The ESO policy is still broad: it can read `kv/data/apps/*` and
`kv/data/ngdpbase/*`. Cluster ExternalSecrets (cert-manager, cloudflared,
database, demo-yourphr, esphome-builder, geohazardwatch, maps, monitoring,
owntracks, teslamate, unifi-mcp, yourphr, ngdpbase-demo) sync from `kv/apps/<app>/*`.
Keep `deletionPolicy: Retain` on those objects. Copying a value into
OpenBao is not rotation. Do not put the Flux bootstrap token in OpenBao.
Do not rotate TeslaMate's `encryption-key` as part of a copy: existing
Tesla data would become unreadable.

## One-time init on deby

Do this after the merge is on `master` and Flux has applied it. Until the
key file exists the pod crash-loops. Readiness treats sealed and
uninitialized as healthy, so a pod that can read the key becomes Ready
before `bao operator init`.

### 1. Key file and snapshot directory

On deby, as `jim` (no sudo for the NAS part). The same folder on a Mac is
`/Volumes/jims/data/systems/deby/openbao/`.

The NAS squashes every client user (files show as `977:988`), so `chown` on
the share fails with "Operation not permitted" (tested 2026-11-01). That is
fine: the pod (uid 3003) can still read the file. The trade-off is that
anyone who can mount the `jims` share can also read the key. Accepted for a
one-person LAN.

```bash
mkdir -p /mnt/tank/jims/data/systems/deby/openbao
chmod 0750 /mnt/tank/jims/data/systems/deby/openbao
umask 077
openssl rand -out /mnt/tank/jims/data/systems/deby/openbao/unseal.key 32
chmod 0440 /mnt/tank/jims/data/systems/deby/openbao/unseal.key
mkdir -p /mnt/tank/jims/data/systems/deby/openbao/snapshots
chmod 0770 /mnt/tank/jims/data/systems/deby/openbao/snapshots
base64 /mnt/tank/jims/data/systems/deby/openbao/unseal.key
```

### 2. LastPass secure note

As of 2026-11-23 the recovery key lives on the NAS at
`/mnt/tank/jims/data/systems/deby/openbao/recovery.key` (written at the
2026-11-01 re-init). The LastPass note holds the recovery key from before that
re-init, which no longer works. If you re-init again, refresh the note. Create
a secure note named `deby OpenBao break-glass`. Put in it:

- key id `deby-2026-11`
- the base64 line from the command above (the unseal key, not a password)
- the recovery key the bootstrap script prints on first init
- the root token, unless you revoked it at the end of that same session after an OIDC login worked

Clear the terminal scrollback after the note is saved. Losing both copies
of the unseal key loses the data. The recovery key is how you mint a root
token when Authentik is down. It does not unseal the store.

### 3. LAN DNS

On the UDM, `stuff.nerdsbythehour.com` to `192.168.68.71`. Do not publish
that name in Cloudflare or any public DNS. Certificate issuance is DNS-01
and does not need an A record. The name still shows up in public
certificate logs.

### 4. Bootstrap

From a machine with kubectl to the cluster, after `openbao-0` is Running:

```bash
kubectl -n openbao rollout status statefulset/openbao
scripts/openbao-bootstrap.sh
```

The script enables `kv` v2, kubernetes auth, AppRole, and the file audit
device. It prompts for the Authentik client id and secret. It does not
copy any existing secret. Re-running it leaves an initialized store and
an existing OIDC mount alone. Export `BAO_TOKEN` for that second run.

Create the Authentik provider before answering the prompt:

- Application slug `openbao` (discovery URL `https://auth.nerdsbythehour.com/application/o/openbao/`)
- Confidential OAuth2/OIDC client
- Redirect URIs `https://stuff.nerdsbythehour.com/ui/vault/auth/oidc/oidc/callback` and `http://localhost:8250/oidc/callback`
- Scopes include Authentik's groups scope, claim name `groups`
- Your user is in group `mj` (override with `OPENBAO_OIDC_GROUP`)

Skip the prompt with `OPENBAO_SKIP_OIDC=1`. The script then prints the
root token once so you can put it in the LastPass note.

### 5. Check

- From the LAN or the VPN, open `https://stuff.nerdsbythehour.com` and log in with Authentik.
- CLI: `BAO_ADDR=https://stuff.nerdsbythehour.com bao login -method=oidc role=mj`
- `kubectl -n openbao create job --from=cronjob/openbao-snapshot openbao-snapshot-once` and confirm a file under `/mnt/tank/jims/data/systems/deby/openbao/snapshots`.
- Prometheus target `openbao` is up. `OpenBaoScrapeDown` fires if the process stays down for 15 minutes. That is expected until the pod is actually up.

### AppRole for an agent

After init, still with `BAO_TOKEN` set:

```bash
scripts/openbao-bootstrap.sh approle ngdp-autoupdate ngdpbase/jimstest/page-token
```

The first run prints `role_id` and one `secret_id`. A later run prints
`role_id` only. `--mint` adds another `secret_id`. Token TTL is 1 hour,
max 4 hours. Store the ids with the agent, not in git.

## Break-glass

OIDC down, or Authentik down, and you still need an admin token:

1. The store must already be unsealed. A restart unseals from the NAS key file. The recovery key does not unseal.
2. Read the recovery key from the NAS: `/mnt/tank/jims/data/systems/deby/openbao/recovery.key` (the LastPass copy predates the 2026-11-01 re-init and does not work).
3. `bao operator generate-root` with that recovery key.
4. Fix OIDC. Revoke the generated root token.

Unseal key file lost, LastPass copy still there: decode it back to the NAS path, restart the pod. See recovery case 1.

## Recovery

### NAS key lost, LastPass copy OK

Restore the file to `/mnt/tank/jims/data/systems/deby/openbao/unseal.key` (mode `0440` intended; on 2026-11-23 the NAS showed `0660`, owner uid 977, group `unifi-drive` 988, for both `unseal.key` and `recovery.key`. Group 988 must be able to read it; the pod reads it via supplementalGroups 988) and restart the pod. It auto-unseals. No data is lost.

```bash
umask 077
base64 -d > /tmp/unseal.key
mv /tmp/unseal.key /mnt/tank/jims/data/systems/deby/openbao/unseal.key
chmod 0440 /mnt/tank/jims/data/systems/deby/openbao/unseal.key
kubectl -n openbao delete pod openbao-0
```

`base64 -d` reads the LastPass line from stdin. Do not write that line into a file you keep.

### deby lost, snapshots OK

Rebuild the host, mount `jims` at `/mnt/tank/jims`, and copy the newest file from `/mnt/tank/jims/data/systems/deby/openbao/snapshots` on the NAS. Flux reinstalls OpenBao. The new raft directory is empty, so init once (the script prints a new recovery key; you will throw it away), then restore the newest snapshot. The snapshot is sealed with the NAS key, so that key must be the same file. After restore, the fresh init is gone: use the original recovery key from the NAS file `recovery.key`, not the one from the throwaway init.

```bash
SNAP=/mnt/tank/jims/data/systems/deby/openbao/snapshots/openbao-YYYYMMDDTHHMMSSZ.snap
kubectl -n openbao cp "$SNAP" openbao-0:/tmp/restore.snap
kubectl -n openbao exec openbao-0 -- env BAO_TOKEN="$BAO_TOKEN" bao operator raft snapshot restore -force /tmp/restore.snap
```

### Both key copies lost, or deby and its snapshots lost

The data is unrecoverable. Start a fresh OpenBao (new key file, new init) and re-issue every secret from its source. The inventory below is that list. It never holds values.

## Secret inventory

Name, source, and how to re-issue. Never the value. Add a row in the same
commit that puts the value in OpenBao.

| Name | Source | How to re-issue |
| --- | --- | --- |
| `kv/apps/<app>/<name>` | the system that issued it | re-issue there, then `bao kv put kv/apps/<app>/<name>` |
| `kv/ngdpbase/<path>` | the system that issued it | re-issue there, then `bao kv put` |
| `kv/apps/database/postgresql` (`postgres-password`, `teslamate-password`) | PostgreSQL roles `postgres`, `teslamate` | `ALTER ROLE ... PASSWORD`, then `bao kv put` |
| `kv/apps/teslamate/teslamate` (`encryption-key`, `database-password`) | TeslaMate; `database-password` = `teslamate-password` | DB pw as above; never rotate `encryption-key` casually |
| `kv/apps/cloudflared/cloudflared-token` (`TUNNEL_TOKEN`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/owntracks/owntracks-basic-auth` (`users`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/maps/maps-secret` (`postgres-password`, `secret-key-base`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/geohazardwatch/ngdpbase-ingest-creds` (`client-id`, `client-secret`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/demo-yourphr/demo-yourphr-relay` (`YOURPHR_RELAY_SECRET`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/yourphr/yourphr-relay` (`YOURPHR_RELAY_SECRET`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/monitoring/grafana-oauth` (`client-secret`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/cert-manager/cloudflare-api-token` (`api-token`) | copied from the live Secret | re-issue at the source, then `bao kv put` |
| `kv/apps/monitoring/alertmanager-secrets` (`resend_api_key`) | copied from the live Secret | re-issue at the source, then `bao kv put`, then restart alertmanager |
| `kv/apps/esphome-builder/esphome-builder-auth` (`username`, `password`) | ESPHome dashboard login | `bao kv put`, then restart the esphome-builder deployment |
| `kv/apps/unifi-mcp/unifi-mcp` (`username`, `password`, `api-key`, `mcp-auth-token`) | UniFi local admin + API key (UniFi console); token is self-generated | `bao kv patch`, then restart the unifi-mcp deployment |
| `kv/apps/monitoring/netalertx-api-token` (`token`) | NetAlertX API token (NetAlertX settings on deby) | re-issue in NetAlertX, `bao kv put`, then restart the prometheus statefulset (subPath mount, no live update) |
| `kv/apps/monitoring/homeassistant-api-token` (`token`) | Home Assistant long-lived access token (HA profile, Security tab) | create a new token in HA, `bao kv put`, then restart the prometheus statefulset, then delete the old token in HA |
| `kv/apps/ngdpbase-demo/ngdpbase-demo-secrets` (`admin-password`, `session-secret`) | self-generated (`openssl rand -base64`) | `bao kv put`, then restart the ngdpbase-demo deployment |
| `kv/apps/ngdpbase-demo/ngdpbase-demo-resend` (`api-key`, `from`) | Resend send-only API key and a sender on a Resend-verified domain | re-issue in Resend, `bao kv put`, then restart the ngdpbase-demo deployment |

### Moving a hand-made Secret into OpenBao (cutover order)

Used for the four Secrets moved under mj-infra-flux#257. The ExternalSecret
uses `creationPolicy: Owner`. If a Secret of that name already exists and has
no owner, External Secrets Operator adopts it (adds an `ownerReference`) and
overwrites its data from OpenBao. Nothing is deleted or recreated, so pods keep
running. If a Secret of that name is owned by something else, ESO refuses and
reports an error instead.

1. Copy the live value into OpenBao without printing it. Example for one key
   (run where both `kubectl` and `bao` are logged in; keys must be named
   exactly as in the table above):
   `kubectl -n <ns> get secret <name> -o jsonpath='{.data.<key>}' | base64 -d | bao kv put kv/apps/<ns>/<name> <key>=-`
   For a Secret with several keys, use `bao kv put` once with all `key=value`
   pairs (a second `put` replaces the first, use `bao kv patch` to add keys).
2. Check names only: `bao kv get -format=json kv/apps/<ns>/<name> | jq '.data.data | keys'`.
3. Merge the PR. Flux applies the ExternalSecret.
4. Check `kubectl -n <ns> get externalsecret <name>` shows `SecretSynced` / `True`,
   and the Secret now has an `ownerReference` to the ExternalSecret.
5. Check the consumer is healthy (Prometheus targets `netalertx` and
   `homeassistant` up; ngdpbase-demo pod running).

If OpenBao has no value yet, the ExternalSecret shows an error and the old
Secret is left untouched, so the order above is safe to get wrong in the
cautious direction. The risky direction is a wrong or extra-whitespace value:
ESO would overwrite the working Secret with it at the first sync.

## Snapshots

CronJob `openbao-snapshot` runs at 03:30 America/New_York (`timeZone` set; moved from 02:30 so it
stays clear of the Sunday 02:00 Tank update slot)
and writes `/mnt/tank/jims/data/systems/deby/openbao/snapshots/openbao-<utc>.snap` (mode 0440, group 988). It keeps the
newest 14 files. The folder is on the NAS, so it survives a lost deby.

The Job logs in with its ServiceAccount. It fails until
`scripts/openbao-bootstrap.sh` has created the `raft-snapshot` role.
`CronJobNoRecentSuccess` may fire until the first success. The snapshot
directory must exist before the first run (`type: Directory`).

## Audit log

File device at `/openbao/audit/audit.log` on the audit PV. Bootstrap
enables it. If that file cannot be written (disk full), OpenBao refuses
requests. Free space on `/mnt/local-k3s-data/openbao-audit` from the host.
The audit log can contain request paths. It is on the disk `backup-deby.sh`
sweeps.

## Turn OpenBao off

Apps do not talk to OpenBao directly. They keep the last Kubernetes Secret
that External Secrets Operator synced. SOPS still feeds startup secrets
(Authentik, the age key). Suspending OpenBao (or ESO) stops those
refreshes; it does not immediately break running apps.

```bash
flux suspend kustomization openbao
flux suspend kustomization openbao-secret-store
flux suspend kustomization external-secrets
```

`apps` keeps reconciling. The ESO webhook validates ExternalSecret and
SecretStore objects only. Suspending the operator does not block ordinary
Secrets. Resume with `flux resume kustomization <name>`.

The data and audit PVs are marked prune disabled. Deleting the manifests
does not delete those volumes. Remove the PVCs yourself only when you
mean to wipe the raft data.

## Deployment

Flux applies `clusters/deby/openbao.yaml` from `master`. There is no
separate apply step. Useful checks:

```bash
flux get kustomization openbao external-secrets openbao-secret-store
kubectl -n openbao get pods,pvc
kubectl -n external-secrets get pods
kubectl get clustersecretstore openbao
```

The ClusterSecretStore stays NotReady until bootstrap has created the
kubernetes role. That is expected, and `wait: false` keeps it from
failing the Flux object.

## Troubleshooting

- Pod Pending, event mentions the unseal hostPath. The directory
  `/mnt/tank/jims/data/systems/deby/openbao` is missing or the NAS mount
  is down. Create the directory, or wait for NFS, then the pod starts.
- Pod CrashLoop, log says it cannot read the seal key. The file is
  missing, not 32 bytes, or not readable by uid 3003.
- `OpenBaoSealed` for 5 minutes. The process is up and sealed. The key
  id or the key bytes do not match the data. Restore the LastPass copy
  if the file was replaced. If both copies are gone, the data is gone.
- UI certificate missing. DNS-01 needs the Cloudflare token that cert-manager
  already uses. The LAN A record is not what issues the certificate.
- Middleware blocks you. Your address is outside `192.168.68.0/24` and
  `192.168.11.0/24`. Traefik must see the real client IP
  (`externalTrafficPolicy: Local`).
- Snapshot Job cannot log in. Run the bootstrap script so role
  `raft-snapshot` exists.

## Note: minting a root token from the recovery key

OpenBao 2.5.3+ disables the unauthenticated `sys/generate-root` endpoints by
default (`disable_unauthed_generate_root_endpoints = true` on the listener),
so `bao operator generate-root` with only the recovery key returns 403. To use
the recovery key: temporarily set that listener option to `false` in
`helmrelease.yaml`, reconcile, generate the root token, then revert.

## Operations summary

*Moved from homelab `network/apps/openbao-external-secrets.md` (last changed 2026-11-23) for [homelab#87](https://github.com/jwilleke/homelab/issues/87).*

The full story of the SOPS age key and OpenBao (unseal, recovery, snapshots)
is in [docs/secrets.md](https://github.com/jwilleke/homelab/blob/master/docs/secrets.md). This page
is the short app card for the two Flux apps, so it matches the other pages.

### What it is and does

OpenBao is the password vault for apps on deby. External Secrets Operator reads
values from OpenBao and writes them into ordinary Kubernetes Secrets, so app
folders in git only hold an `ExternalSecret` that names a path. Together they
replace most SOPS files.

### Access

| Item | Value |
| --- | --- |
| OpenBao URL | <https://stuff.nerdsbythehour.com> (LAN and VPN only; Traefik `ipAllowList` for `192.168.68.0/24` and `192.168.11.0/24`; no tunnel, no public DNS) |
| Sign-in | Authentik OIDC for people; Kubernetes auth for External Secrets (role `external-secrets`) and the snapshot job (role `raft-snapshot`) |
| External Secrets | No UI; `kubectl get externalsecret -A` |

### Where it runs / where data lives

| Item | Value |
| --- | --- |
| OpenBao | deby, namespace `openbao`, HelmRelease `openbao` (chart 0.30.8, OpenBao 2.7.3), Flux Kustomization `openbao` |
| Raft data | hostPath `/mnt/local-k3s-data/openbao` |
| Audit log | hostPath `/mnt/local-k3s-data/openbao-audit` |
| Unseal key file | NAS `/mnt/tank/jims/data/systems/deby/openbao/unseal.key` (mounted read-only) |
| Snapshots | CronJob `openbao-snapshot`, daily 03:30 ET → `/mnt/tank/jims/data/systems/deby/openbao/snapshots`, newest 14 kept |
| External Secrets | namespace `external-secrets`, HelmRelease 2.15.0; ClusterSecretStore `openbao` (Host: `openbao.openbao.svc`, Port: `8200`, HTTP, KV v2), Flux Kustomizations `external-secrets` and `openbao-secret-store` |

### Secrets

Names only. Every app page lists its own OpenBao paths (all under `apps/<app>/...`).
Unseal and recovery keys: see [docs/secrets.md](https://github.com/jwilleke/homelab/blob/master/docs/secrets.md).

### Dependencies

- NAS (Tank) mounted at `/mnt/tank/jims` when the pod starts (unseal key)
- Authentik for human login
- Used by: cert-manager, cloudflared, database, demo-yourphr, esphome-builder, geohazardwatch, maps, monitoring, ngdpbase-demo, owntracks, teslamate, unifi-mcp, yourphr

### Recovery

(a) Pod broken:

```bash
kubectl -n openbao get pods
kubectl -n openbao exec openbao-0 -- bao status        # Sealed should be false
flux reconcile helmrelease openbao -n openbao
kubectl -n external-secrets rollout restart deploy
kubectl get clustersecretstore openbao
```

(b) Data lost: restore the newest Raft snapshot. Steps are in
[docs/secrets.md](https://github.com/jwilleke/homelab/blob/master/docs/secrets.md) (Recovery). Do not
restore from the live raft folder copy in deby-backup; it can be torn.

(c) deby rebuilt: the NAS mount must be back first, then Flux brings up
`openbao`, then `openbao-secret-store`. Force a resync after:

```bash
flux reconcile kustomization openbao --with-source
flux reconcile kustomization openbao-secret-store
kubectl get externalsecret -A | grep -v SecretSynced
```

### Health checks

```bash
curl -sI https://stuff.nerdsbythehour.com/ | head -2     # 307 to /ui/
kubectl get externalsecret -A | grep -v SecretSynced     # should list only the header
ls -t /mnt/tank/jims/data/systems/deby/openbao/snapshots | head -3
```

### Known gaps

- The repo copy of `jwilleke/homelab` `hosts/deby/bin/nas-backup-rsync.sh`
  excludes `/data/systems/deby/openbao/`. The live host script lost that
  exclude on the 2026-11-23 reinstall, so the unseal key, recovery key and
  raft snapshots were copied onto deby's `nas-backup` pool at
  `/nas-backup/tank_nas-to-deby/jims/data/systems/deby/openbao/` (still
  present 2026-11-28). After that homelab change is installed, delete the
  leaked folder by hand (`rsync --delete` will not). The ZFS snapshot
  `nas-backup@pre-patch-20261116` also contains it.
- No hand-made Secrets are left: the four that were (`monitoring/netalertx-api-token`, `monitoring/homeassistant-api-token`, `ngdpbase-demo/ngdpbase-demo-secrets`, `ngdpbase-demo/ngdpbase-demo-resend`) now come from OpenBao (mj-infra-flux#257). Authentik and Flux's own bootstrap Secrets are still SOPS.
- If the NAS is down when OpenBao starts, it stays sealed and every ExternalSecret stops refreshing.
