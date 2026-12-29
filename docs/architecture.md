# Architecture

Live presence in the hub, durable history in SQLite, framing isolated so the protocol subset can be tested byte-for-byte. The service layer is where validation, persistence, metrics, and structured logging happen for the HTTP path; the socket path uses the hub directly for broadcast.

Layers, outside in: `cli.py` / `api.py` (transport) -> `service.py` (validation, orchestration, metrics, structured logging) -> domain core (pure rules/state machines) and `repository.py` (SQLite). `config.py` loads env/JSON config, `errors.py` defines typed errors mapped to HTTP status codes and CLI exit code 2, `observability.py` provides JSON-lines logging plus counters behind `/metrics`. Python 3.11+ standard library only.
