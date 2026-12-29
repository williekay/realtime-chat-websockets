# Realtime Chat over WebSockets

I built this to understand what a WebSocket library actually does for me, by
implementing the protocol myself: the HTTP upgrade handshake, frame encoding
and decoding with client masking, and fragmented message reassembly, using
only the Python standard library. On top of that sits a chat hub with rooms,
presence, broadcast, and reconnection tokens, plus a threaded socket server
that speaks JSON over text frames.

Python 3.11+, standard library only. No dependencies to install.

## What it does

- RFC 6455 subset, implemented from the spec: `Sec-WebSocket-Accept`
  computation, text/binary/close/ping/pong frames, client masking, 7-bit,
  16-bit, and 64-bit payload lengths, fragmentation reassembly.
- Rooms with join/leave and presence notices; a message reaches every other
  connected member of the room and nobody outside it.
- Reconnection tokens: disconnect keeps your identity and room memberships;
  presenting the token within its TTL resumes you on a fresh connection.
  Tokens are single-use and rotate on resume, so a replayed token fails.
- A threaded socket server (`server.py`) and a hub that is transport-agnostic,
  which is what lets the tests and demo run over an in-memory transport.

## Architecture

```
  socket client
      |  HTTP upgrade, then masked frames
      v
  server.py     handshake, frame loop, ping/pong, JSON message routing
      |
  hub.py        rooms, presence, broadcast, reconnection tokens
      |         (transport = any callable delivering one text message)
  framing.py    accept-key, encode_frame / decode_frame (RFC 6455 subset)
```

Wire protocol is JSON text frames: `hello`/`resume` first, then `join` and
`say`. The server replies `welcome` (with your reconnection token), `joined`
(with the member list), and broadcasts `message` and `presence` events.

## Quickstart

```bash
python scripts/demo.py
PYTHONPATH=src python -m unittest discover -s tests -v
PYTHONPATH=src python -m realtime_chat_websockets.server
# listening on ws://127.0.0.1:8765
```

## Demo (measured)

`python scripts/demo.py` runs offline with simulated clients on the in-memory
transport (the same hub code the socket server uses):

- 10 clients join room "general": 45 presence notices delivered
  (0 + 1 + ... + 9 as each join notifies the members already present)
- 50 chat messages sent (5 rounds x 10 clients), 450 delivered
  (each message to the 9 other members), 0 lost
- a disconnected client resumes with its token, keeps its room, and replaying
  the old token is rejected

I also verified the socket server end to end over loopback with two raw-socket
clients doing the real handshake (accept key matched the RFC 6455 example),
joining a room, and exchanging a message.

## Tests

16 tests, all passing (`PYTHONPATH=src python -m unittest discover -s tests`).
Framing tests include the RFC 6455 accept-key test vector, masked and
unmasked round trips, extended payload lengths up to 70,000 bytes, incomplete
buffers, and reserved-bit rejection. Hub tests use the in-memory transport and
cover broadcast excluding the sender, room isolation, presence, resume keeping
identity and rooms, single-use and expired tokens, and disconnected clients
receiving nothing.

## Limitations

Honest list, including the protocol scope:

- RFC 6455 subset: no permessage-deflate or other extensions, no subprotocol
  negotiation, no UTF-8 validation of text payloads. Reserved bits are
  rejected, as the spec requires without an extension.
- Single process, in-memory state. Rooms and tokens reset on restart and do
  not span replicas.
- No authentication: a display name is whatever the client claims, and the
  reconnection token is a bearer credential for that identity.
- No message history or offline queue; a disconnected client misses messages
  sent while it was away.
- Thread per connection, which is fine at this scale and would not be at
  thousands of concurrent sockets.

## License

MIT. See [LICENSE](LICENSE).
