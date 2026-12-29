"""A clearly scoped RFC 6455 subset, implemented from the spec.

Supported: the opening handshake accept-key computation, text/binary/close/
ping/pong frames, client masking, 7-bit / 16-bit / 64-bit payload lengths,
and fragmented message reassembly at the connection layer (server.py).
Not supported: permessage-deflate or any other extension, subprotocol
negotiation beyond echoing nothing, and UTF-8 validation of text payloads.
"""
from __future__ import annotations
import base64
import hashlib
import os
import struct
from dataclasses import dataclass

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONTINUATION, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10

class ProtocolError(Exception):
    pass

def accept_key(client_key: str) -> str:
    digest = hashlib.sha1((client_key.strip() + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")

def handshake_response(client_key: str) -> bytes:
    return (
        "HTTP/1.1 101 Switching Protocols\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Accept: {accept_key(client_key)}\r\n"
        "\r\n"
    ).encode("ascii")

def parse_handshake(request: bytes) -> str:
    """Validate an upgrade request and return the Sec-WebSocket-Key."""
    try:
        text = request.decode("iso-8859-1")
    except UnicodeDecodeError as exc:
        raise ProtocolError("handshake is not decodable") from exc
    lines = text.split("\r\n")
    if not lines or not lines[0].startswith("GET "):
        raise ProtocolError("handshake must be a GET request")
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()
    if headers.get("upgrade", "").lower() != "websocket":
        raise ProtocolError("missing Upgrade: websocket")
    key = headers.get("sec-websocket-key")
    if not key:
        raise ProtocolError("missing Sec-WebSocket-Key")
    return key

@dataclass
class Frame:
    opcode: int
    payload: bytes
    fin: bool = True

def encode_frame(payload: bytes, opcode: int = OP_TEXT, mask: bool = False,
                 masking_key: bytes | None = None) -> bytes:
    """Encode one frame. Servers must not mask; clients must. `mask=True`
    exists so tests (and a client) can produce client-style frames."""
    first = (0x80 if True else 0) | opcode
    length = len(payload)
    mask_bit = 0x80 if mask else 0
    if length < 126:
        header = bytes([first, mask_bit | length])
    elif length <= 0xFFFF:
        header = bytes([first, mask_bit | 126]) + struct.pack(">H", length)
    else:
        header = bytes([first, mask_bit | 127]) + struct.pack(">Q", length)
    if not mask:
        return header + payload
    key = masking_key or os.urandom(4)
    if len(key) != 4:
        raise ValueError("masking_key must be 4 bytes")
    masked = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return header + key + masked

def decode_frame(buffer: bytes) -> tuple[Frame, int] | None:
    """Decode one frame from the front of `buffer`.

    Returns (frame, bytes_consumed), or None if the buffer does not yet hold
    a complete frame (the caller reads more from the socket and retries).
    Raises ProtocolError on reserved bits or a 64-bit length with the high
    bit set, both forbidden by RFC 6455.
    """
    if len(buffer) < 2:
        return None
    first, second = buffer[0], buffer[1]
    fin = bool(first & 0x80)
    if first & 0x70:
        raise ProtocolError("reserved bits set without a negotiated extension")
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    offset = 2
    if length == 126:
        if len(buffer) < offset + 2:
            return None
        length = struct.unpack(">H", buffer[offset:offset + 2])[0]
        offset += 2
    elif length == 127:
        if len(buffer) < offset + 8:
            return None
        length = struct.unpack(">Q", buffer[offset:offset + 8])[0]
        if length >> 63:
            raise ProtocolError("64-bit payload length with high bit set")
        offset += 8
    masking_key = None
    if masked:
        if len(buffer) < offset + 4:
            return None
        masking_key = buffer[offset:offset + 4]
        offset += 4
    if len(buffer) < offset + length:
        return None
    payload = buffer[offset:offset + length]
    if masking_key is not None:
        payload = bytes(b ^ masking_key[i % 4] for i, b in enumerate(payload))
    return Frame(opcode=opcode, payload=payload, fin=fin), offset + length
