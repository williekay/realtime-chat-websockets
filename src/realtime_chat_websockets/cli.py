"""CLI: serve (HTTP API), ws (WebSocket server), demo, seed, history, rooms."""
from __future__ import annotations

import argparse
import json
import sys

from .api import serve_api
from .config import AppConfig
from .demo import run_demo
from .errors import AppError
from .server import serve as serve_ws
from .service import ChatService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="realtime-chat-websockets")
    parser.add_argument("--config", help="JSON config file")
    parser.add_argument("--db", help="SQLite path (default from config/env)")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="run the HTTP API")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    ws = sub.add_parser("ws", help="run the WebSocket server")
    ws.add_argument("--host", default="127.0.0.1")
    ws.add_argument("--port", type=int, default=8765)
    sub.add_parser("demo", help="simulated-clients demo (default)")
    sub.add_parser("seed", help="insert labelled synthetic demo messages")
    hist = sub.add_parser("history", help="page persisted room history")
    hist.add_argument("room")
    hist.add_argument("--limit", type=int, default=50)
    hist.add_argument("--offset", type=int, default=0)
    hist.add_argument("-q", "--query", default="")
    rooms = sub.add_parser("rooms", help="list persisted rooms")
    rooms.add_argument("-q", "--query", default="")
    post = sub.add_parser("post", help="post one message as a named user")
    post.add_argument("room")
    post.add_argument("name")
    post.add_argument("text")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = AppConfig.load(args.config, db_path=args.db)
        if args.command in (None, "demo"):
            run_demo()
            return 0
        if args.command == "ws":
            serve_ws(args.host, args.port)
            return 0
        service = ChatService(config)
        if args.command == "serve":
            serve_api(service, args.host or config.host, args.port or config.port)
        elif args.command == "seed":
            print(json.dumps(service.seed(), indent=2))
        elif args.command == "history":
            print(json.dumps(service.history(
                args.room, limit=args.limit, offset=args.offset, query=args.query),
                indent=2))
        elif args.command == "rooms":
            print(json.dumps(service.rooms(query=args.query), indent=2))
        elif args.command == "post":
            print(json.dumps(service.post_as(args.name, args.room, args.text), indent=2))
        return 0
    except AppError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
