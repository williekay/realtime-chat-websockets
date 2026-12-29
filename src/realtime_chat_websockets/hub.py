from __future__ import annotations
import json
import secrets
import threading
import time
from collections import deque
from datetime import datetime, timezone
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

    def __init__(self, token_ttl_seconds: float = 300, clock=time.monotonic,
                 history_per_room: int = 200, max_text_chars: int = 2000,
                 max_messages_per_minute: int = 60):
        if history_per_room < 1 or max_text_chars < 1 or max_messages_per_minute < 1:
            raise ValueError("history/text/rate limits must be positive")
        self._history_per_room = history_per_room
        self._max_text_chars = max_text_chars
        self._max_per_minute = max_messages_per_minute
        self._history: dict[str, deque[dict]] = {}
        self._seq = 0
        self._sent_at: dict[str, deque[float]] = {}
        self.metrics_counters = {"connections": 0, "resumes": 0, "messages": 0,
                                 "typing": 0, "direct_messages": 0, "rate_limited": 0}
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
        name = self._validate_label(name, "name", 64)
        with self._lock:
            self.metrics_counters["connections"] += 1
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
            self.metrics_counters["resumes"] += 1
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
        room = self._validate_label(room, "room", 64)
        with self._lock:
            client = self._clients[client_id]
            client.rooms.add(room)
            self._rooms.setdefault(room, set()).add(client_id)
            self._broadcast(room, {"type": "presence", "room": room,
                                   "event": "join", "name": client.name},
                            exclude=client_id)
            return self.presence(room)

    def leave(self, client_id: str, room: str) -> None:
        room = self._validate_label(room, "room", 64)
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

    @staticmethod
    def _validate_label(value: str, field: str, limit: int) -> str:
        value = str(value).strip()
        if not value or len(value) > limit:
            raise ValueError(f"{field} must be 1-{limit} characters")
        if any(ord(c) < 32 for c in value):
            raise ValueError(f"{field} must not contain control characters")
        return value

    def _check_rate(self, client_id: str) -> None:
        now = self._clock()
        window = self._sent_at.setdefault(client_id, deque())
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= self._max_per_minute:
            self.metrics_counters["rate_limited"] += 1
            raise ValueError("rate limit exceeded: too many messages per minute")
        window.append(now)

    def say(self, client_id: str, room: str, text: str) -> int:
        """Broadcast, retain bounded history, enforce size/rate limits."""
        room = self._validate_label(room, "room", 64)
        text = str(text).strip()
        if not text or len(text) > self._max_text_chars:
            raise ValueError(f"text must be 1-{self._max_text_chars} characters")
        with self._lock:
            client = self._clients[client_id]
            if room not in client.rooms:
                raise ValueError(f"{client.name} has not joined room {room!r}")
            self._check_rate(client_id)
            self._seq += 1
            message = {"type": "message", "room": room, "from": client.name,
                       "text": text, "seq": self._seq,
                       "at": datetime.now(timezone.utc).isoformat()}
            self._history.setdefault(room, deque(maxlen=self._history_per_room)).append(message)
            self.metrics_counters["messages"] += 1
            return self._broadcast(room, message, exclude=client_id)

    def history(self, room: str, *, limit: int = 50, before_seq: int | None = None) -> list[dict]:
        """Newest-last page of retained messages; before_seq pages backwards."""
        if not 1 <= limit <= 200:
            raise ValueError("limit must be 1-200")
        with self._lock:
            items = list(self._history.get(room, ()))
            if before_seq is not None:
                items = [m for m in items if m["seq"] < before_seq]
            return [dict(m) for m in items[-limit:]]

    def rooms(self, *, query: str = "", limit: int = 50, offset: int = 0) -> dict:
        if limit < 1 or offset < 0:
            raise ValueError("limit must be positive and offset non-negative")
        with self._lock:
            rows = [{"room": r, "members": len([c for c in ids if self._clients[c].connected]),
                     "retained_messages": len(self._history.get(r, ()))}
                    for r, ids in sorted(self._rooms.items()) if query.lower() in r.lower()]
            return {"items": rows[offset:offset + limit], "total": len(rows),
                    "limit": limit, "offset": offset}

    def typing(self, client_id: str, room: str) -> int:
        with self._lock:
            client = self._clients[client_id]
            if room not in client.rooms:
                raise ValueError(f"{client.name} has not joined room {room!r}")
            self.metrics_counters["typing"] += 1
            return self._broadcast(room, {"type": "typing", "room": room,
                                          "from": client.name}, exclude=client_id)

    def direct_message(self, client_id: str, to_name: str, text: str) -> int:
        text = str(text).strip()
        if not text or len(text) > self._max_text_chars:
            raise ValueError(f"text must be 1-{self._max_text_chars} characters")
        with self._lock:
            sender = self._clients[client_id]
            targets = [c for c in self._clients.values()
                       if c.name == to_name and c.connected and c.id != client_id]
            if not targets:
                raise ValueError(f"no connected client named {to_name!r}")
            self._check_rate(client_id)
            payload = json.dumps({"type": "direct_message", "from": sender.name, "text": text})
            for target in targets:
                target.transport(payload)
            self.delivered += len(targets)
            self.metrics_counters["direct_messages"] += 1
            return len(targets)

    def metrics(self) -> dict:
        with self._lock:
            return {**self.metrics_counters, "delivered": self.delivered,
                    "clients": len(self._clients),
                    "connected_clients": sum(c.connected for c in self._clients.values()),
                    "rooms": len(self._rooms),
                    "retained_messages": sum(len(v) for v in self._history.values())}
