import unittest
from realtime_chat_websockets.framing import (OP_PING, OP_TEXT, ProtocolError,
                                              accept_key, decode_frame,
                                              encode_frame, parse_handshake)

class FramingTests(unittest.TestCase):
    def test_accept_key_rfc6455_vector(self):
        # The worked example from RFC 6455 section 1.3.
        self.assertEqual(accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
                         "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_unmasked_round_trip(self):
        wire = encode_frame(b"hello", OP_TEXT)
        frame, consumed = decode_frame(wire)
        self.assertEqual((frame.opcode, frame.payload, consumed), (OP_TEXT, b"hello", len(wire)))

    def test_masked_client_frame_round_trip(self):
        wire = encode_frame(b"masked hello", OP_TEXT, mask=True,
                            masking_key=b"\x01\x02\x03\x04")
        self.assertTrue(wire[1] & 0x80)
        frame, _ = decode_frame(wire)
        self.assertEqual(frame.payload, b"masked hello")

    def test_extended_lengths(self):
        for size in (126, 1000, 70000):
            payload = b"x" * size
            frame, consumed = decode_frame(encode_frame(payload, OP_TEXT))
            self.assertEqual(frame.payload, payload)

    def test_incomplete_frame_returns_none(self):
        wire = encode_frame(b"hello world", OP_TEXT)
        self.assertIsNone(decode_frame(wire[:4]))
        self.assertIsNone(decode_frame(b""))

    def test_two_frames_in_one_buffer(self):
        wire = encode_frame(b"one", OP_TEXT) + encode_frame(b"two", OP_TEXT)
        first, consumed = decode_frame(wire)
        second, _ = decode_frame(wire[consumed:])
        self.assertEqual((first.payload, second.payload), (b"one", b"two"))

    def test_reserved_bits_rejected(self):
        with self.assertRaises(ProtocolError):
            decode_frame(bytes([0xC1, 0x00]))

    def test_parse_handshake(self):
        request = (b"GET /chat HTTP/1.1\r\nHost: localhost\r\n"
                   b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
                   b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                   b"Sec-WebSocket-Version: 13\r\n\r\n")
        self.assertEqual(parse_handshake(request), "dGhlIHNhbXBsZSBub25jZQ==")
        with self.assertRaises(ProtocolError):
            parse_handshake(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")

if __name__ == "__main__":
    unittest.main()
