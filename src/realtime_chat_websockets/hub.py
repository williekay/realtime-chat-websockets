from __future__ import annotations
import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

# A transport delivers one text message to one client. The socket server
# supplies a frame-sending transport; tests and the demo supply in-memory
# list appends. The hub itself never touches a socket.
Transport = Callable[[str], None]

@dataclass
class Client:
    id: str
    name: str
    transport: Transport
    rooms: set[str] = field(default_factory=set)
    connected: bool = True

class ChatHub:
    """Rooms, presence, broadcast, and reconnection tokens.

    On connect a client gets a reconnection token. If the connection drops,
    presenting the token within the TTL resumes the same client identity and
    room memberships on a fresh transport. Tokens are single-use: resuming
    rotates the token, so a leaked old token cannot be replayed.
    """

    def __init__(self, token_ttl_seconds: float = 300, clock=time.monotonic):
        self._lock = threading.RLock()
        self._clients: dict[str, Client] = {}
        self._rooms: dict[str, set[str]] = {}
        self._tokens: dict[str, tuple[str, float]] = {}  # token -> (client_id, expiry)
        self._ttl = token_ttl_seconds
        self._clock = clock
        self._counter = 0
        self.delivered = 0

    def _issue_token(self, client_id: str) -> str:
        token = secrets.token_urlsafe(24)
        self._tokens[token] = (client_id, self._clock() + self._ttl)
        return token

    def connect(self, name: str, transport: Transport) -> tuple[Client, str]:
        with self._lock:
            self._counter += 1
            client = Client(id=f"client-{self._counter}", name=name, transport=transport)
            self._clients[client.id] = client
            return client, self._issue_token(client.id)

    def resume(self, token: str, transport: Transport) -> tuple[Client, str] | None:
        """Resume a disconnected client. Returns (client, new_token) or None
        for an unknown, expired, or already-used token."""
        with self._lock:
            entry = self._tokens.pop(token, None)  # single-use either way
            if entry is None:
                return None
            client_id, expiry = entry
            if self._clock() > expiry:
                return None
            client = self._clients.get(client_id)
            if client is None:
                return None
            client.transport = transport
            client.connected = True
            return client, self._issue_token(client.id)

    def disconnect(self, client_id: str) -> None:
        """Mark disconnected but keep identity and rooms for a resume."""
        with self._lock:
            client = self._clients.get(client_id)
            if client is not None:
                client.connected = False

    def forget(self, client_id: str) -> None:
        """Remove a client entirely, including room memberships."""
        with self._lock:
            client = self._clients.pop(client_id, None)
            if client is None:
                return
            for room in client.rooms:
                self._rooms.get(room, set()).discard(client_id)
            self._tokens = {t: v for t, v in self._tokens.items() if v[0] != client_id}

    def join(self, client_id: str, room: str) -> list[str]:
        with self._lock:
            client = self._clients[client_id]
            client.rooms.add(room)
            self._rooms.setdefault(room, set()).add(client_id)
            self._broadcast(room, {"type": "presence", "room": room,
                                   "event": "join", "name": client.name},
                            exclude=client_id)
            return self.presence(room)

    def leave(self, client_id: str, room: str) -> None:
        with self._lock:
            client = self._clients[client_id]
            client.rooms.discard(room)
            self._rooms.get(room, set()).discard(client_id)
            self._broadcast(room, {"type": "presence", "room": room,
                                   "event": "leave", "name": client.name},
                            exclude=client_id)

    def presence(self, room: str) -> list[str]:
        with self._lock:
            return sorted(self._clients[cid].name
                          for cid in self._rooms.get(room, set())
                          if self._clients[cid].connected)

    def _broadcast(self, room: str, message: dict, exclude: str | None = None) -> int:
        text = json.dumps(message)
        delivered = 0
        for cid in list(self._rooms.get(room, set())):
            if cid == exclude:
                continue
            client = self._clients.get(cid)
            if client is not None and client.connected:
                client.transport(text)
                delivered += 1
        self.delivered += delivered
        return delivered

    def say(self, client_id: str, room: str, text: str) -> int:
        """Broadcast a chat message to a room. Returns deliveries made.
        The sender does not receive their own message back."""
        with self._lock:
            client = self._clients[client_id]
            if room not in client.rooms:
                raise ValueError(f"{client.name} has not joined room {room!r}")
            return self._broadcast(room, {"type": "message", "room": room,
                                          "from": client.name, "text": text},
                                   exclude=client_id)
