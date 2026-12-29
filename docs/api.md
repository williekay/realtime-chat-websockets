# API notes

WebSocket JSON frames: hello/resume, join, say, leave, typing, dm, history, rooms, ping. HTTP: GET /health /metrics /rooms?q=&limit=&offset=, GET /rooms/{room}/messages?q=&limit=&offset=, POST /rooms/{room}/messages {name,text}, PUT /rooms/{room}/topic {topic}, POST /seed.

All responses are JSON. List endpoints accept `limit`/`offset` and return `{items, total, limit, offset}`. Errors return `{error, detail}` (400 validation, 404 not_found, 409 conflict). `GET /health` and `GET /metrics` exist on every service. Seed/demo data is synthetic and labelled in the payloads.
