"""Service layer: hub (live presence/broadcast) + repository (durable
history) + metrics/logging. The WebSocket server and the HTTP API both go
through here, so validation and persistence happen exactly once."""
from __future__ import annotations

from .config import AppConfig
from .errors import ValidationError
from .hub import ChatHub
from .observability import Metrics, get_logger, log_event
from .repository import ChatRepository


class ChatService:
    def __init__(self, config: AppConfig | None = None,
                 repository: ChatRepository | None = None,
                 hub: ChatHub | None = None) -> None:
        self.config = config or AppConfig()
        self.repo = repository or ChatRepository(self.config.db_path)
        self.hub = hub or ChatHub()
        self.metrics = Metrics()
        self.log = get_logger("realtime_chat_websockets", self.config.log_level)

    def connect(self, name: str, transport) -> tuple[object, str]:
        try:
            client, token = self.hub.connect(name, transport)
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        self.metrics.inc("connections")
        log_event(self.log, "client_connected", client_id=client.id, name=client.name)
        return client, token

    def say(self, client_id: str, room: str, text: str) -> dict:
        try:
            delivered = self.hub.say(client_id, room, text)
        except KeyError as exc:
            raise ValidationError(f"unknown client {client_id!r}") from exc
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        message = self.hub.history(room, limit=1)[-1]
        message = {**message, "seq": self.repo.save_message(message)}
        self.metrics.inc("messages")
        log_event(self.log, "message", room=room, seq=message["seq"],
                  delivered=delivered)
        return {**message, "delivered": delivered}

    def post_as(self, name: str, room: str, text: str) -> dict:
        """HTTP-friendly path: an ephemeral client joins, posts, disconnects.
        Identity is still unauthenticated, same as the socket protocol."""
        client, _ = self.connect(name, lambda _text: None)
        self.hub.join(client.id, room)
        try:
            return self.say(client.id, room, text)
        finally:
            self.hub.forget(client.id)

    def history(self, room: str, **kwargs) -> dict:
        return self.repo.history(room, **kwargs)

    def rooms(self, **kwargs) -> dict:
        live = {r["room"]: r for r in self.hub.rooms(limit=10000)["items"]}
        page = self.repo.rooms(**kwargs)
        for item in page["items"]:
            item["members_online"] = live.get(item["name"], {}).get("members", 0)
        return page

    def set_topic(self, room: str, topic: str) -> dict:
        return self.repo.set_topic(ChatHub._validate_label(room, "room", 64), topic)

    def seed(self) -> dict:
        """Synthetic demo data, labelled as such in the messages themselves."""
        self.set_topic("general", "Synthetic demo room")
        posted = [self.post_as(f"demo-user-{i % 3}", "general",
                               f"[synthetic seed] hello from demo message {i}")
                  for i in range(6)]
        return {"seeded_messages": len(posted), "room": "general",
                "synthetic": True}

    def health(self) -> dict:
        return {"status": "ok", **self.repo.stats()}

    def metrics_snapshot(self) -> dict:
        return {**self.metrics.snapshot(), "hub": self.hub.metrics(),
                **self.repo.stats()}
