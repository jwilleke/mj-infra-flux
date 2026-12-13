# Flux image automation

ImageRepository, ImagePolicy, and ImageUpdateAutomation objects live here, all in `flux-system`. New image tags are committed to `master` only during the weekly maintenance window (Saturday 22:00 to Sunday 02:00, America/New_York), except automations labelled `maintenance.nerdsbythehour.com/window-exempt=true`.

`image-automation-window.yaml` is the gate (homelab#118):

- A bootstrap Job (`image-automation-window-bootstrap-v2`) suspends every non-exempt ImageUpdateAutomation as soon as Flux applies this directory. The Job image is `alpine/kubectl:1.36.4` because it includes `/bin/sh`. The earlier `rancher/kubectl:v1.30.3` image does not, and the first bootstrap Job failed for that reason on 2026-11-25.
- CronJobs unsuspend at Saturday 22:00 and suspend at Sunday 02:00 (`timeZone: America/New_York`).
- A guard CronJob every 30 minutes (at :05 and :35, so it never starts together with the Saturday 22:00 or Sunday 02:00 edge job) re-applies that desired state, so a missed Sunday job cannot leave automations pushing all week.
- Automations labelled `maintenance.nerdsbythehour.com/window-exempt=true` are skipped by those jobs. The exemptions are GeoHazardWatch (`geohazardwatch-ngdpbase`, Jim, 2026-12-04), live and demo yourPHR (`yourphr`, `demo-yourphr`, Jim, 2026-12-09) and the ngdpbase demo site (`ngdpbase-demo`, Jim, 2026-12-09): they stay unsuspended and pick up every new release in range.

`spec.suspend` is intentionally omitted from window-gated ImageUpdateAutomation manifests. If it were set in Git, Flux would overwrite the live patch on the next reconcile. Exempt automations declare `spec.suspend: false` so Flux keeps them unsuspended. See the comment at the top of `image-automation-window.yaml`.

The yourphr ImagePolicy is capped at `>=3.0.0 <4.0.0`. Raise the ceiling in Git after a 4.x release is approved.
