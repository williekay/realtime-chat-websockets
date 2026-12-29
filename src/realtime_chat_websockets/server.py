"""Threaded socket server speaking the framing subset in framing.py.

Protocol on top of text frames is JSON:
  {"type": "join", "room": "general"}
  {"type": "say", "room": "general", "text": "hello"}
  {"type": "resume", "token": "..."}   (first message, instead of a name)
The first message from a fresh connection is {"type": "hello", "name": "..."}
and the server replies {"type": "welcome", "client_id": ..., "token": ...}.
"""
from __future__ import annotations
import json
import socket
import threading
from .framing import (OP_CLOSE, OP_CONTINUATION, OP_PING, OP_PONG, OP_TEXT,
                      ProtocolError, decode_frame, encode_frame,
                      handshake_response, parse_handshake)
from .hub import ChatHub

class _Connection:
    def __init__(self, sock: socket.socket, hub: ChatHub):
        self.sock = sock
        self.hub = hub
        self.client = None
        self._send_lock = threading.Lock()

    def send_text(self, text: str) -> None:
        with self._send_lock:
            self.sock.sendall(encode_frame(text.encode("utf-8"), OP_TEXT))

    def run(self) -> None:
        try:
            request = b""
            while b"\r\n\r\n" not in request:
                chunk = self.sock.recv(4096)
                if not chunk:
                    return
                request += chunk
                if len(request) > 65536:
                    return
            head, _, buffer = request.partition(b"\r\n\r\n")
            key = parse_handshake(head + b"\r\n\r\n")
            self.sock.sendall(handshake_response(key))
            fragments: list[bytes] = []
            while True:
                decoded = decode_frame(buffer)
                if decoded is None:
                    chunk = self.sock.recv(4096)
                    if not chunk:
                        break
                    buffer += chunk
                    continue
                frame, consumed = decoded
                buffer = buffer[consumed:]
                if frame.opcode == OP_CLOSE:
                    self.sock.sendall(encode_frame(b"", OP_CLOSE))
                    break
                if frame.opcode == OP_PING:
                    self.sock.sendall(encode_frame(frame.payload, OP_PONG))
                    continue
                if frame.opcode in (OP_TEXT, OP_CONTINUATION):
                    fragments.append(frame.payload)
                    if not frame.fin:
                        continue
                    payload = b"".join(fragments)
                    fragments = []
                    self._handle(payload.decode("utf-8"))
        except (ProtocolError, ConnectionError, OSError, UnicodeDecodeError):
            pass
        finally:
            if self.client is not None:
                self.hub.disconnect(self.client.id)
            try:
                self.sock.close()
            except OSError:
                pass

    def _handle(self, text: str) -> None:
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            self.send_text(json.dumps({"type": "error", "error": "invalid JSON"}))
            return
        kind = message.get("type")
        if self.client is None:
            if kind == "resume":
                resumed = self.hub.resume(str(message.get("token", "")), self.send_text)
                if resumed is None:
                    self.send_text(json.dumps({"type": "error", "error": "bad token"}))
                    return
                self.client, token = resumed
            elif kind == "hello":
                try:
                    self.client, token = self.hub.connect(
                        str(message.get("name", "anonymous")), self.send_text)
                except ValueError as exc:
                    self.send_text(json.dumps({"type": "error", "error": str(exc)}))
                    return
            else:
                self.send_text(json.dumps({"type": "error",
                                           "error": "first message must be hello or resume"}))
                return
            self.send_text(json.dumps({"type": "welcome", "client_id": self.client.id,
                                       "token": token,
                                       "rooms": sorted(self.client.rooms)}))
            return
        try:
            if kind == "join":
                room = str(message.get("room", "general"))
                members = self.hub.join(self.client.id, room)
                self.send_text(json.dumps({"type": "joined", "room": room, "members": members,
                                           "history": self.hub.history(room, limit=20)}))
            elif kind == "leave":
                room = str(message.get("room", "general"))
                self.hub.leave(self.client.id, room)
                self.send_text(json.dumps({"type": "left", "room": room}))
            elif kind == "say":
                delivered = self.hub.say(self.client.id, str(message.get("room", "general")),
                                         str(message.get("text", "")))
                self.send_text(json.dumps({"type": "ack", "delivered": delivered}))
            elif kind == "typing":
                self.hub.typing(self.client.id, str(message.get("room", "general")))
            elif kind == "dm":
                delivered = self.hub.direct_message(
                    self.client.id, str(message.get("to", "")), str(message.get("text", "")))
                self.send_text(json.dumps({"type": "ack", "delivered": delivered}))
            elif kind == "history":
                room = str(message.get("room", "general"))
                self.send_text(json.dumps({"type": "history", "room": room, "messages":
                    self.hub.history(room, limit=int(message.get("limit", 50)),
                                     before_seq=message.get("before_seq"))}))
            elif kind == "rooms":
                self.send_text(json.dumps({"type": "rooms", **self.hub.rooms(
                    query=str(message.get("query", "")))}))
            elif kind == "ping":
                self.send_text(json.dumps({"type": "pong"}))
            else:
                self.send_text(json.dumps({"type": "error", "error": f"unknown type {kind!r}"}))
        except (ValueError, KeyError, TypeError) as exc:
            self.send_text(json.dumps({"type": "error", "error": str(exc)}))

def serve(host: str = "127.0.0.1", port: int = 8765, hub: ChatHub | None = None) -> None:
    hub = hub or ChatHub()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((host, port))
        listener.listen()
        print(f"listening on ws://{host}:{port}")
        while True:
            sock, _ = listener.accept()
            threading.Thread(target=_Connection(sock, hub).run, daemon=True).start()

if __name__ == "__main__":
    serve()
