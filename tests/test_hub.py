import json
import unittest
from realtime_chat_websockets import ChatHub

class HubTests(unittest.TestCase):
    def setUp(self):
        self.hub = ChatHub()
        self.inboxes = {}
    def add(self, name):
        self.inboxes[name] = []
        client, token = self.hub.connect(name, self.inboxes[name].append)
        return client, token
    def messages(self, name):
        return [json.loads(m) for m in self.inboxes[name]]

    def test_broadcast_excludes_sender(self):
        a, _ = self.add("a"); b, _ = self.add("b"); c, _ = self.add("c")
        for client in (a, b, c):
            self.hub.join(client.id, "general")
        delivered = self.hub.say(a.id, "general", "hello")
        self.assertEqual(delivered, 2)
        self.assertEqual([m["text"] for m in self.messages("b") if m["type"] == "message"], ["hello"])
        self.assertEqual([m for m in self.messages("a") if m["type"] == "message"], [])

    def test_room_isolation(self):
        a, _ = self.add("a"); b, _ = self.add("b")
        self.hub.join(a.id, "room-1"); self.hub.join(b.id, "room-2")
        self.assertEqual(self.hub.say(a.id, "room-1", "only here"), 0)
        self.assertEqual(self.messages("b"), [])

    def test_say_without_joining_raises(self):
        a, _ = self.add("a")
        with self.assertRaises(ValueError):
            self.hub.say(a.id, "general", "hello")

    def test_presence_join_and_leave(self):
        a, _ = self.add("a"); b, _ = self.add("b")
        self.hub.join(a.id, "general")
        members = self.hub.join(b.id, "general")
        self.assertEqual(members, ["a", "b"])
        self.assertIn({"type": "presence", "room": "general", "event": "join", "name": "b"},
                      self.messages("a"))
        self.hub.leave(b.id, "general")
        self.assertEqual(self.hub.presence("general"), ["a"])

    def test_resume_keeps_identity_and_rooms(self):
        a, token = self.add("a")
        self.hub.join(a.id, "general")
        self.hub.disconnect(a.id)
        self.assertEqual(self.hub.presence("general"), [])
        new_inbox = []
        resumed = self.hub.resume(token, new_inbox.append)
        self.assertIsNotNone(resumed)
        client, new_token = resumed
        self.assertEqual(client.id, a.id)
        self.assertEqual(client.rooms, {"general"})
        self.assertEqual(self.hub.presence("general"), ["a"])
        self.assertNotEqual(new_token, token)

    def test_token_is_single_use(self):
        a, token = self.add("a")
        self.hub.disconnect(a.id)
        self.assertIsNotNone(self.hub.resume(token, [].append))
        self.assertIsNone(self.hub.resume(token, [].append))

    def test_expired_token_rejected(self):
        now = [1000.0]
        hub = ChatHub(token_ttl_seconds=60, clock=lambda: now[0])
        client, token = hub.connect("a", [].append)
        hub.disconnect(client.id)
        now[0] += 61
        self.assertIsNone(hub.resume(token, [].append))

    def test_disconnected_client_receives_nothing(self):
        a, _ = self.add("a"); b, _ = self.add("b")
        self.hub.join(a.id, "general"); self.hub.join(b.id, "general")
        self.hub.disconnect(b.id)
        self.assertEqual(self.hub.say(a.id, "general", "anyone?"), 0)

if __name__ == "__main__":
    unittest.main()
