from __future__ import annotations
import json
from .hub import ChatHub

def run_demo() -> None:
    """Simulated clients over an in-memory transport. No sockets, no network;
    the same hub code the socket server uses, with list appends as delivery."""
    hub = ChatHub()
    inboxes: dict[str, list[str]] = {}
    clients = []
    for i in range(10):
        name = f"user-{i}"
        inboxes[name] = []
        client, _token = hub.connect(name, inboxes[name].append)
        clients.append(client)
    for client in clients:
        hub.join(client.id, "general")
    # Presence notices: each join after the first notifies those already in.
    presence_delivered = hub.delivered
    sent = 0
    for round_no in range(5):
        for client in clients:
            hub.say(client.id, "general", f"message {round_no} from {client.name}")
            sent += 1
    chat_delivered = hub.delivered - presence_delivered
    print("Realtime chat demo (simulated clients, in-memory transport)")
    print(f"clients in room 'general': {len(hub.presence('general'))}")
    print(f"presence notices delivered on join: {presence_delivered}")
    print(f"chat messages sent: {sent}")
    print(f"chat messages delivered: {chat_delivered} "
          f"({sent} sent x {len(clients) - 1} other members)")
    sample = json.loads(inboxes["user-0"][-1])
    print(f"last message in user-0 inbox: {sample['from']}: {sample['text']}")

    # Reconnection: drop user-0, resume with the token, keep the room.
    inboxes["user-0-resumed"] = []
    dropped, token = hub.connect("user-temp", inboxes["user-0"].append)
    hub.join(dropped.id, "general")
    hub.disconnect(dropped.id)
    resumed = hub.resume(token, inboxes["user-0-resumed"].append)
    print(f"resume after disconnect: {'ok' if resumed else 'failed'}, "
          f"rooms kept: {sorted(resumed[0].rooms) if resumed else []}")
    print(f"old token replay accepted: {hub.resume(token, inboxes['user-0'].append) is not None}")

if __name__ == "__main__":
    run_demo()
