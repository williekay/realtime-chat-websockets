# Changelog

## 0.2.0

- Hub: bounded history with paging, rooms search/pagination, typing, direct messages, validation, per-client rate limiting, metrics.
- Layers: config (env/JSON), typed errors, structured JSON logging, SQLite repository (messages, room topics), service layer, HTTP API, CLI subcommands.
- WebSocket protocol: leave/typing/dm/history/rooms/ping, joined includes recent history, say acknowledges deliveries.
- Dockerfile, docker-compose, Makefile, .env.example, docs/, CI Python 3.11/3.12. Tests 16 -> 47.

## 0.1.0

- Initial release: domain core, demo, tests, CI.
