# Standing decisions

This page records decisions about how the cluster infrastructure is changed and configured. Rules about how work is planned, reviewed and merged are in [mjs-project-template docs/workflow.md](https://github.com/jwilleke/mjs-project-template/blob/master/docs/workflow.md).

## How changes are made

- Infrastructure changes are made through Flux, in this repository, or through the proper control plane, such as the Cloudflare dashboard for tunnel routes. They are not made ad hoc on the hosts. Decided by jwilleke, recorded 2026-11-19.
- Changes are edited on a branch and sent as a pull request. Flux applies them after merge. A host's copy of this repository is read-only and is only pulled. Recorded 2026-11-21. Who reviews and merges is in the shared workflow.

## Charts and secrets

- Flux Helm charts for Authentik, External Secrets and the secrets store stay pinned to exact versions, not latest. They are bumped only by pull request, for merge in the Saturday maintenance window, so release notes can be read first. Decided by jwilleke on 2026-11-26.
- Cluster secrets are stored in the central secrets store and pulled in with an ExternalSecret, never as encrypted repository files or plain Kubernetes Secrets. Decided by jwilleke on 2026-11-28.
- The secrets store on the cluster is usable by jwilleke, by scripts and agents, and by APIs and cluster apps. Decided by jwilleke, recorded 2026-11-21.
