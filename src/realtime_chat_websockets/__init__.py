"""Realtime chat: RFC 6455 subset framing plus a rooms/presence hub."""
from .framing import Frame, accept_key, decode_frame, encode_frame
from .hub import ChatHub, Client
from .config import AppConfig
from .errors import AppError, ConflictError, NotFoundError, ValidationError
from .repository import ChatRepository
from .service import ChatService

__all__ = [
    "AppConfig", "AppError", "ChatRepository", "ChatService", "ConflictError", "NotFoundError", "ValidationError","Frame", "accept_key", "decode_frame", "encode_frame", "ChatHub", "Client"]
__version__ = "0.2.0"
