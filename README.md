# Realtime Chat over WebSockets

I built this to understand what a WebSocket library actually does for me, by
implementing the protocol myself: the HTTP upgrade handshake, frame encoding
and decoding with client masking, and fragmented message reassembly, using
only the Python standard library. On top of that sits a chat hub with rooms,
presence, broadcast, direct messages, typing indicators, bounded history,
per-client rate limiting, and reconnection tokens, plus a threaded socket
server, an HTTP JSON API for inspection, and SQLite-persisted history.

Python 3.11+, standard library only. No dependencies to install.

## What it does

- RFC 6455 subset, implemented from the spec: `Sec-WebSocket-Accept`
  computation, text/binary/close/ping/pong frames, client masking, 7-bit,
  16-bit, and 64-bit payload lengths, fragmentation reassembly.
- Rooms with join/leave and presence notices; a message reaches every other
  connected member of the room and nobody outside it.
- Direct messages, typing indicators, room listing with search/pagination,
  and history paging (`before_seq` in the hub, `limit`/`offset`/`q` over HTTP).
- Validation and abuse limits: name/room length and control-character checks,
  2,000-character messages, 60 messages/minute/client by default.
- Reconnection tokens: disconnect keeps identity and room memberships;
  presenting the token within its TTL resumes on a fresh connection. Tokens
  are single-use and rotate on resume, so a replayed token fails.
- Durable history: the service layer writes every accepted message to SQLite
  (the database assigns the lasting sequence number, because the hub's
  in-memory counter resets on restart), so history survives restarts even
  though presence does not.

## Architecture

```mermaid
flowchart TD
    WS[WebSocket client] -->|HTTP upgrade, masked frames| Server[server.py handshake, frame loop, JSON routing]
    HTTP[HTTP client] --> API[api.py /health /metrics /rooms]
    CLI[cli.py demo/ws/serve/seed/history] --> Service
    Server --> Hub[hub.py rooms, presence, broadcast, tokens, rate limits]
    API --> Service[service.py validation, metrics, structured logging]
    Service --> Hub
    Service --> Repo[repository.py SQLite messages + room topics]
    Server --> Framing[framing.py RFC 6455 subset]
    Config[config.py env/JSON] --> Service
```

Wire protocol is JSON text frames: `hello`/`resume` first, then `join`,
`say`, `leave`, `typing`, `dm`, `history`, `rooms`, `ping`. Replies:
`welcome` (reconnection token), `joined` (members plus recent history),
`ack`, and broadcast `message`/`presence`/`typing`/`direct_message` events.
See [docs/api.md](docs/api.md) and [docs/architecture.md](docs/architecture.md).

## Quickstart

```bash
python scripts/demo.py                                   # simulated clients
PYTHONPATH=src python -m unittest discover -s tests -v   # 47 tests
PYTHONPATH=src python -m realtime_chat_websockets ws     # ws://127.0.0.1:8765
PYTHONPATH=src python -m realtime_chat_websockets serve  # HTTP API :8766
PYTHONPATH=src python -m realtime_chat_websockets seed   # synthetic demo data
make test && make demo
docker compose up --build                                # HTTP API, /data volume
```

Docker build and run verified Dec 29, 2026: image `williekay/realtime-chat-websockets:local` built from this Dockerfile and the container health endpoint returned 200.

Config: `CHAT_HOST`, `CHAT_PORT`, `CHAT_DB_PATH`, `CHAT_LOG_LEVEL`, or a
JSON file (`--config` / `CHAT_CONFIG`). See [.env.example](.env.example).

## API example (real output)

```bash
$ PYTHONPATH=src python -m realtime_chat_websockets --db /tmp/chat.db seed
{"seeded_messages": 6, "room": "general", "synthetic": true}
$ curl -s localhost:8766/rooms
{"items": [{"name": "general", "topic": "Synthetic demo room", "messages": 6,
            "members_online": 0}], "total": 1, "limit": 50, "offset": 0}
$ curl -s -X POST localhost:8766/rooms/general/messages \
    -d '{"name": "alice", "text": "hello"}'
{"type": "message", "room": "general", "from": "alice", "text": "hello",
 "seq": 7, "at": "...", "delivered": 0}
```

## Demo (measured)

`python scripts/demo.py`, simulated clients on the in-memory transport (the
same hub code the socket server uses), re-run for this README:

- 10 clients join "general": 45 presence notices delivered (0+1+...+9)
- 50 chat messages sent (5 rounds x 10 clients), 450 delivered, 0 lost
- A disconnected client resumes with its token, keeps its room, and
  replaying the old token is rejected

## Tests

47 tests, all passing. Framing: RFC 6455 accept-key vector, masked/unmasked
round trips, extended lengths to 70,000 bytes, incomplete buffers,
reserved-bit rejection. Hub: broadcast, isolation, presence, resume,
history paging/bounds, typing, DMs, validation, rate limiting. Layers:
SQLite repository, service, config, HTTP API end to end, CLI.

## Design decisions and tradeoffs

- **Transport-agnostic hub**: any callable delivering one text message, so
  tests/demo run without sockets while the server supplies frame sending.
- **Presence is live, history is durable.** Membership only makes sense
  while connected; messages go to SQLite. The split is explicit.
- **Bounded everything**: history per room, message size, send rate. An
  unbounded chat buffer is a memory-exhaustion bug waiting for a client.

## Limitations

- RFC 6455 subset: no permessage-deflate/extensions, no subprotocol
  negotiation, no UTF-8 validation. Reserved bits rejected per spec.
- Single process: presence/tokens do not span replicas; history is one
  SQLite file. Multi-instance needs shared pub/sub and a token store.
- No authentication: a display name is whatever the client claims; the
  reconnection token is a bearer credential for that identity.
- Thread per connection: fine here, not at thousands of sockets.
- HTTP posting creates an ephemeral client per message; it is an
  inspection/demo path, not a second realtime transport.

## Roadmap

- UTF-8 validation and fuller close-code handling.
- Optional permessage-deflate behind a config flag, with tests.
- Redis-backed presence/pub/sub variant showing the multi-instance shape.

## License

MIT. See [LICENSE](LICENSE).
