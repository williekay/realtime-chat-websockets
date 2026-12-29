"""HTTP JSON API (stdlib http.server) beside the WebSocket server.

The socket server is the realtime path; this API is the inspectable one:
health, metrics, room listing, paginated/searchable history, and posting
a message without holding a socket open.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .errors import AppError, NotFoundError, ValidationError
from .service import ChatService


def _page_params(query: dict) -> dict:
    try:
        return {"limit": int(query.get("limit", ["50"])[0]),
                "offset": int(query.get("offset", ["0"])[0]),
                "query": query.get("q", [""])[0]}
    except ValueError as exc:
        raise ValidationError("limit/offset must be integers") from exc


def make_handler(service: ChatService):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # structured logging lives in service
            pass

        def _send(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > 65536:
                raise ValidationError("request body too large")
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValidationError("body must be JSON") from exc
            if not isinstance(data, dict):
                raise ValidationError("body must be a JSON object")
            return data

        def _route(self, method: str) -> None:
            parsed = urlparse(self.path)
            parts = [unquote(p) for p in parsed.path.split("/") if p]
            query = parse_qs(parsed.query)
            try:
                if method == "GET" and parts == ["health"]:
                    self._send(200, service.health())
                elif method == "GET" and parts == ["metrics"]:
                    self._send(200, service.metrics_snapshot())
                elif method == "GET" and parts == ["rooms"]:
                    self._send(200, service.rooms(**_page_params(query)))
                elif method == "GET" and len(parts) == 3 and parts[0] == "rooms" \
                        and parts[2] == "messages":
                    self._send(200, service.history(parts[1], **_page_params(query)))
                elif method == "POST" and len(parts) == 3 and parts[0] == "rooms" \
                        and parts[2] == "messages":
                    data = self._body()
                    self._send(201, service.post_as(
                        str(data.get("name", "")), parts[1], str(data.get("text", ""))))
                elif method == "PUT" and len(parts) == 3 and parts[0] == "rooms" \
                        and parts[2] == "topic":
                    self._send(200, service.set_topic(
                        parts[1], str(self._body().get("topic", ""))))
                elif method == "POST" and parts == ["seed"]:
                    self._send(201, service.seed())
                else:
                    raise NotFoundError(f"no route {method} {parsed.path}")
            except AppError as exc:
                self._send(exc.status, {"error": exc.code, "detail": str(exc)})
            except Exception as exc:  # keep the socket usable, report honestly
                self._send(500, {"error": "internal_error", "detail": str(exc)})

        def do_GET(self):
            self._route("GET")

        def do_POST(self):
            self._route("POST")

        def do_PUT(self):
            self._route("PUT")

    return Handler


def create_server(service: ChatService, host: str, port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(service))


def serve_api(service: ChatService, host: str, port: int) -> None:
    server = create_server(service, host, port)
    print(f"HTTP API on http://{host}:{port} (GET /health /metrics /rooms)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
