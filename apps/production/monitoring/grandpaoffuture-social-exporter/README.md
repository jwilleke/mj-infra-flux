# grandpaoffuture-social-exporter

Prometheus exporter for the GrandpaOfFuture (Limits Off) Grafana dashboard ([mj-infra-flux#357](https://github.com/jwilleke/mj-infra-flux/issues/357), dashboard [Grandpa of the Future (Limits Off)](https://grafana.nerdsbythehour.com/d/grandpaoffuture)).

Every 15 minutes it polls the Postiz Public API (`https://postiz.nerdsbythehour.com/api/public/v1`) and serves the results on `:9108/metrics`. Like `briefing-status`, it is standard-library Python on `python:3.13-alpine`, with the script mounted read-only from a ConfigMap, so no image is built.

## Metrics

| Metric | Labels | Meaning |
| --- | --- | --- |
| `gof_youtube_channel_total` | `metric`, `window_days` | YouTube channel analytics total for the window (default 30 days) |
| `gof_youtube_channel_latest` | `metric` | Latest non-null daily value in that series |
| `gof_youtube_channel_latest_date_timestamp_seconds` | `metric` | Date of that latest point, which shows the ~2-3 day YouTube reporting lag |
| `gof_post_metric` | `platform`, `post_id`, `release_id`, `metric`, `title` | Live per-post snapshot (views, likes, comments, favorites) for published posts |
| `gof_collector_posts_seen` | `platform` | Published posts found in Postiz (90-day lookback) |
| `gof_collector_up` | | 1 if the last poll fully succeeded |
| `gof_collector_errors_total` | | Postiz API / collection errors since start |
| `gof_collector_last_success_timestamp_seconds` | | Time of the last fully successful poll |

Channel `metric` values: `estimated_minutes_watched`, `average_view_duration`, `average_view_percentage`, `subscribers_gained`, `subscribers_lost`, `likes`.

## Secret

`POSTIZ_API_KEY` lives in OpenBao at `kv/apps/monitoring/grandpaoffuture-social-exporter` and reaches the pod through the `grandpaoffuture-social-exporter` ExternalSecret (`deletionPolicy: Retain`). The key is sent as `Authorization: <key>` and is never logged. The key is read from the environment at start, so after rotating it in OpenBao run:

```bash
kubectl -n monitoring rollout restart deployment/grandpaoffuture-social-exporter
```

## Known gaps

- X analytics is disabled in Postiz (`DISABLE_X_ANALYTICS=true`), so X post analytics return `[]`. That is not an error; X metrics appear automatically once it is enabled.
- The Dec 19 Short `I04yTMGq1B8` was posted outside Postiz, so it has no per-post metrics.
- Cloudflare visitor traffic for grandpaoffuture.com is not exported to Prometheus.

## Check

```bash
kubectl -n monitoring port-forward deployment/grandpaoffuture-social-exporter 9108:9108
curl -s localhost:9108/metrics
```
