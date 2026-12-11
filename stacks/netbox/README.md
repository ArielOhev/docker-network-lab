# NetBox stack

NetBox runs from the community project [netbox-docker](https://github.com/netbox-community/netbox-docker),
pinned to tag `5.1.2` (NetBox v4.7). We don't copy its files into this repo.
`nb.sh` clones it into `./upstream` (git-ignored) and runs Compose with:

- `upstream/docker-compose.yml` (upstream, unchanged)
- `docker-compose.override.yml` (ours: port 8000, restart policy, metrics,
  and every secret replaced, because upstream's `env/*.env` ship example passwords)
- `.env` (ours, git-ignored, random secrets from `gen-env.sh`)

| Container | Role |
|---|---|
| `netbox` | Django web app and REST/GraphQL API (port 8080 inside, 8000 on host) |
| `netbox-worker` | Background jobs (webhooks, scripts, reports) from the queue |
| `postgres` | PostgreSQL database: all NetBox data |
| `redis` | Valkey (Redis-compatible): job queue |
| `redis-cache` | Valkey: cache |

```bash
./gen-env.sh            # once: random secrets into .env
./nb.sh pull
./nb.sh up -d
./nb.sh ps
./nb.sh exec netbox /opt/netbox/netbox/manage.py createsuperuser
```
