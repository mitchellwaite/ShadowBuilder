"""The Xbox 360's hashing, encryption and signing."""

import hashlib
import hmac
import struct

MASK64 = (1 << 64) - 1

SC_SALT = b"XBOX_ROM_3"
SD_SALT = b"XBOX_ROM_4"

PUBLIC_KEY_SIZE = 0x110
PRIVATE_KEY_SIZE = 0x390
SIGNATURE_SIZE = 0x100


def rc4(key: bytes, data: bytes) -> bytes:
    state = list(range(256))
    j = 0
    for i in range(256):
        j = (j + state[i] + key[i % len(key)]) & 0xFF
        state[i], state[j] = state[j], state[i]

    stream = bytearray(len(data))
    i = j = 0
    for n in range(len(data)):
        i = (i + 1) & 0xFF
        a = state[i]
        j = (j + a) & 0xFF
        b = state[j]
        state[i] = b
        state[j] = a
        stream[n] = state[(a + b) & 0xFF]
    mixed = int.from_bytes(data, "big") ^ int.from_bytes(stream, "big")
    return mixed.to_bytes(len(data), "big")


def stage_key(parent: bytes, nonce: bytes) -> bytes:
    """Makes a bootloader's RC4 key from its nonce and its parent's key."""
    return hmac.digest(parent, nonce, "sha1")[:0x10]


def rot_sum(data: bytes) -> bytes:
    a = b = c = d = 0
    for (word,) in struct.iter_unpack(">Q", data):
        b = (b + word) & MASK64
        a += b < word
        b = (b << 29 | b >> 35) & MASK64
        d = (d - word) & MASK64
        c -= d > word
        d = (d << 31 | d >> 33) & MASK64
    return struct.pack(">4Q", a & MASK64, b, c & MASK64, d)


def rot_sum_sha(data: bytes) -> bytes:
    """XeCryptRotSumSha. The data must be a multiple of 8 bytes."""
    total = rot_sum(data)
    inverse = bytes(~byte & 0xFF for byte in total)
    return hashlib.sha1(total * 2 + data + inverse * 2).digest()


def read_number(data: bytes) -> int:
    """Reads a big number, stored as 64-bit words with the lowest first."""
    words = struct.unpack(f">{len(data) // 8}Q", data)
    return int.from_bytes(struct.pack(f">{len(words)}Q", *reversed(words)), "big")


def write_number(value: int, size: int) -> bytes:
    words = struct.unpack(f">{size // 8}Q", value.to_bytes(size, "big"))
    return struct.pack(f">{len(words)}Q", *reversed(words))


class RsaKey:
    """A 2048-bit XeCrypt key, public or private."""

    def __init__(self, data: bytes):
        if len(data) not in (PUBLIC_KEY_SIZE, PRIVATE_KEY_SIZE):
            raise ValueError("RSA key is the wrong size")
        words, self.e = struct.unpack_from(">2I", data)
        if words != 0x20 or self.e not in (3, 0x10001):
            raise ValueError("not a 2048-bit RSA key")
        self.n = read_number(data[0x10:0x110])
        self.d = None
        if len(data) == PRIVATE_KEY_SIZE:
            p = read_number(data[0x110:0x190])
            q = read_number(data[0x190:0x210])
            if p * q != self.n:
                raise ValueError("RSA key is damaged")
            self.d = pow(self.e, -1, (p - 1) * (q - 1))
        # The console works in Montgomery form
        self.scale = pow(2, 2048 * (self.e - 1), self.n)

    @staticmethod
    def pad(digest: bytes, salt: bytes) -> int:
        """Pads a hash into the number that gets signed."""
        inner = hashlib.sha1(bytes(8) + digest + salt).digest()
        block = bytearray(rc4(inner, bytes(0xE0) + b"\x01" + salt) + inner + b"\xBC")
        block[0] &= 0x7F
        return int.from_bytes(block, "big")

    def sign(self, digest: bytes, salt: bytes) -> bytes:
        value = self.pad(digest, salt) * self.scale % self.n
        return write_number(pow(value, self.d, self.n), SIGNATURE_SIZE)

    def verify(self, signature: bytes, digest: bytes, salt: bytes) -> bool:
        value = pow(read_number(signature), self.e, self.n)
        return value == self.pad(digest, salt) * self.scale % self.n
