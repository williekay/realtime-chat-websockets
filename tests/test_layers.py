"""Layered-architecture tests: hub extensions, repository, service,
HTTP API integration, config, and CLI."""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from realtime_chat_websockets import ChatHub, ChatService
from realtime_chat_websockets.api import create_server
from realtime_chat_websockets.cli import main as cli_main
from realtime_chat_websockets.config import AppConfig
from realtime_chat_websockets.errors import ConfigError, ValidationError
from realtime_chat_websockets.repository import ChatRepository


def make_hub(**kwargs):
    hub = ChatHub(**kwargs)
    inboxes = {}
    clients = {}
    for name in ("alice", "bob", "carol"):
        inboxes[name] = []
        clients[name], _ = hub.connect(name, inboxes[name].append)
    return hub, clients, inboxes


class TestHubExtensions(unittest.TestCase):
    def test_history_retained_newest_last(self):
        hub, clients, _ = make_hub()
        hub.join(clients["alice"].id, "general")
        hub.say(clients["alice"].id, "general", "one")
        hub.say(clients["alice"].id, "general", "two")
        history = hub.history("general")
        self.assertEqual([m["text"] for m in history], ["one", "two"])
        self.assertLess(history[0]["seq"], history[1]["seq"])

    def test_history_pagination_before_seq(self):
        hub, clients, _ = make_hub()
        hub.join(clients["alice"].id, "general")
        for i in range(5):
            hub.say(clients["alice"].id, "general", f"m{i}")
        page = hub.history("general", limit=2)
        earlier = hub.history("general", limit=2, before_seq=page[0]["seq"])
        self.assertEqual([m["text"] for m in earlier], ["m1", "m2"])

    def test_history_bounded(self):
        hub, clients, _ = make_hub(history_per_room=3)
        hub.join(clients["alice"].id, "general")
        for i in range(6):
            hub.say(clients["alice"].id, "general", f"m{i}")
        self.assertEqual(len(hub.history("general", limit=200)), 3)

    def test_history_limit_validated(self):
        hub, _, _ = make_hub()
        with self.assertRaises(ValueError):
            hub.history("general", limit=0)

    def test_rooms_listing_search_and_pagination(self):
        hub, clients, _ = make_hub()
        hub.join(clients["alice"].id, "general")
        hub.join(clients["alice"].id, "random")
        hub.join(clients["bob"].id, "general")
        page = hub.rooms(query="gen")
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["members"], 2)
        self.assertEqual(hub.rooms(limit=1, offset=1)["items"][0]["room"], "random")

    def test_typing_broadcast_excludes_sender(self):
        hub, clients, inboxes = make_hub()
        hub.join(clients["alice"].id, "general")
        hub.join(clients["bob"].id, "general")
        inboxes["alice"].clear(); inboxes["bob"].clear()
        self.assertEqual(hub.typing(clients["alice"].id, "general"), 1)
        self.assertEqual(json.loads(inboxes["bob"][0])["type"], "typing")
        self.assertEqual(inboxes["alice"], [])

    def test_typing_requires_membership(self):
        hub, clients, _ = make_hub()
        with self.assertRaises(ValueError):
            hub.typing(clients["alice"].id, "general")

    def test_direct_message(self):
        hub, clients, inboxes = make_hub()
        delivered = hub.direct_message(clients["alice"].id, "bob", "hi bob")
        self.assertEqual(delivered, 1)
        self.assertEqual(json.loads(inboxes["bob"][-1])["text"], "hi bob")
        self.assertEqual(inboxes["carol"], [])

    def test_direct_message_unknown_recipient(self):
        hub, clients, _ = make_hub()
        with self.assertRaises(ValueError):
            hub.direct_message(clients["alice"].id, "nobody", "hi")

    def test_name_validation(self):
        hub = ChatHub()
        with self.assertRaises(ValueError):
            hub.connect("  ", lambda _: None)
        with self.assertRaises(ValueError):
            hub.connect("x" * 65, lambda _: None)

    def test_room_validation(self):
        hub, clients, _ = make_hub()
        with self.assertRaises(ValueError):
            hub.join(clients["alice"].id, "")

    def test_text_validation(self):
        hub, clients, _ = make_hub()
        hub.join(clients["alice"].id, "general")
        with self.assertRaises(ValueError):
            hub.say(clients["alice"].id, "general", "   ")
        with self.assertRaises(ValueError):
            hub.say(clients["alice"].id, "general", "x" * 2001)

    def test_rate_limit(self):
        hub, clients, _ = make_hub(max_messages_per_minute=2)
        hub.join(clients["alice"].id, "general")
        hub.say(clients["alice"].id, "general", "one")
        hub.say(clients["alice"].id, "general", "two")
        with self.assertRaises(ValueError):
            hub.say(clients["alice"].id, "general", "three")
        self.assertEqual(hub.metrics()["rate_limited"], 1)

    def test_metrics_counters(self):
        hub, clients, _ = make_hub()
        hub.join(clients["alice"].id, "general")
        hub.say(clients["alice"].id, "general", "hello")
        metrics = hub.metrics()
        self.assertEqual(metrics["connections"], 3)
        self.assertEqual(metrics["messages"], 1)
        self.assertEqual(metrics["retained_messages"], 1)


class TestRepositoryAndService(unittest.TestCase):
    def setUp(self):
        self.service = ChatService(repository=ChatRepository(":memory:"))

    def test_post_persists_and_history_pages(self):
        for i in range(4):
            self.service.post_as("alice", "general", f"message {i}")
        page = self.service.history("general", limit=2, offset=0)
        self.assertEqual(page["total"], 4)
        self.assertEqual([m["text"] for m in page["items"]],
                         ["message 2", "message 3"])

    def test_history_search(self):
        self.service.post_as("alice", "general", "hello world")
        self.service.post_as("alice", "general", "goodbye")
        page = self.service.history("general", query="hello")
        self.assertEqual(page["total"], 1)

    def test_topic_and_rooms(self):
        self.service.set_topic("general", "Announcements")
        self.service.post_as("alice", "general", "hi")
        rooms = self.service.rooms()
        self.assertEqual(rooms["items"][0]["topic"], "Announcements")
        self.assertEqual(rooms["items"][0]["messages"], 1)

    def test_seed_is_labelled_synthetic(self):
        result = self.service.seed()
        self.assertTrue(result["synthetic"])
        history = self.service.history("general")
        self.assertIn("[synthetic seed]", history["items"][0]["text"])

    def test_invalid_post_raises_typed_error(self):
        with self.assertRaises(ValidationError):
            self.service.post_as("", "general", "hi")

    def test_health_and_metrics(self):
        self.service.seed()
        self.assertEqual(self.service.health()["status"], "ok")
        self.assertGreater(self.service.metrics_snapshot()["persisted_messages"], 0)

    def test_persistence_across_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "chat.db")
            ChatService(repository=ChatRepository(db)).post_as("a", "general", "durable")
            reopened = ChatService(repository=ChatRepository(db))
            self.assertEqual(reopened.history("general")["total"], 1)


class TestConfig(unittest.TestCase):
    def test_env_override(self):
        old = os.environ.get("CHAT_PORT")
        os.environ["CHAT_PORT"] = "9999"
        try:
            self.assertEqual(AppConfig.load().port, 9999)
        finally:
            if old is None:
                del os.environ["CHAT_PORT"]
            else:
                os.environ["CHAT_PORT"] = old

    def test_file_config_and_unknown_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({"port": 1234}))
            self.assertEqual(AppConfig.load(str(path)).port, 1234)
            path.write_text(json.dumps({"nope": 1}))
            with self.assertRaises(ConfigError):
                AppConfig.load(str(path))

    def test_invalid_port(self):
        with self.assertRaises(ConfigError):
            AppConfig(port=70000)


class TestApiIntegration(unittest.TestCase):
    def setUp(self):
        self.service = ChatService(repository=ChatRepository(":memory:"))
        self.server = create_server(self.service, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def call(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_health_and_metrics(self):
        self.assertEqual(self.call("GET", "/health")[1]["status"], "ok")
        self.assertIn("hub", self.call("GET", "/metrics")[1])

    def test_post_then_history_and_rooms(self):
        status, _ = self.call("POST", "/rooms/general/messages",
                              {"name": "alice", "text": "hello api"})
        self.assertEqual(status, 201)
        _, history = self.call("GET", "/rooms/general/messages?q=hello")
        self.assertEqual(history["total"], 1)
        _, rooms = self.call("GET", "/rooms")
        self.assertEqual(rooms["items"][0]["name"], "general")

    def test_seed_endpoint(self):
        status, result = self.call("POST", "/seed", {})
        self.assertEqual(status, 201)
        self.assertTrue(result["synthetic"])

    def test_topic_endpoint(self):
        status, _ = self.call("PUT", "/rooms/general/topic", {"topic": "News"})
        self.assertEqual(status, 200)

    def test_validation_error_shape(self):
        status, body = self.call("POST", "/rooms/general/messages",
                                 {"name": "", "text": "hi"})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"], "validation_error")

    def test_unknown_route_404(self):
        self.assertEqual(self.call("GET", "/nope")[0], 404)


class TestCli(unittest.TestCase):
    def test_seed_and_history_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "chat.db")
            self.assertEqual(cli_main(["--db", db, "seed"]), 0)
            self.assertEqual(cli_main(["--db", db, "history", "general"]), 0)
            self.assertEqual(cli_main(["--db", db, "rooms"]), 0)
            self.assertEqual(
                cli_main(["--db", db, "post", "general", "alice", "from cli"]), 0)


if __name__ == "__main__":
    unittest.main()
