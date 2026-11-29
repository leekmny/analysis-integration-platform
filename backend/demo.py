"""Inert registration samples for fixture runs. The worker never launches these files."""
import struct


def sample_target(tag: bytes) -> bytes:
    # The load segment contains an exit(0) stub and a role tag for distinct hashes.
    payload = bytes.fromhex("b83c00000031ff0f05") + tag
    base = 0x400000
    offset = 64 + 56
    size = offset + len(payload)
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    header = struct.pack("<16sHHIQQQIHHHHHH", ident, 2, 62, 1, base + offset,
                         64, 0, 0, 64, 56, 1, 0, 0, 0)
    segment = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, size, size, 4096)
    return header + segment + payload
