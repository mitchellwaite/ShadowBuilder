import random
import struct
import unittest

from shadowbuilder import lzx


def code_like(size: int, seed: int) -> bytes:
    """Makes data that compresses about as well as a kernel does."""
    source = random.Random(seed)
    words = [source.randbytes(4) for _ in range(300)]
    data = bytearray()
    while len(data) < size:
        if data and source.random() < 0.3:
            start = source.randrange(len(data))
            data += data[start : start + source.randrange(4, 400)]
        else:
            data += source.choice(words)
    return bytes(data[:size])


class RoundTripTests(unittest.TestCase):
    def check(self, data: bytes) -> bytes:
        packed = lzx.compress(data)
        self.assertEqual(lzx.decompress(packed, len(data)), data)
        return packed

    def test_one_byte(self):
        self.check(b"A")

    def test_short(self):
        self.check(b"shadowboot")

    def test_zeros(self):
        packed = self.check(bytes(lzx.FRAME_SIZE * 2))
        self.assertLess(len(packed), 1000)

    def test_random(self):
        self.check(random.Random(1).randbytes(lzx.FRAME_SIZE + 5))

    def test_every_length_of_run(self):
        self.check(b"".join(bytes([n & 0xFF]) * n for n in range(1, 300)))

    def test_code_past_the_window(self):
        data = code_like(lzx.WINDOW_SIZE + lzx.FRAME_SIZE + 123, 2)
        packed = self.check(data)
        self.assertLess(len(packed), len(data) // 2)

    def test_farthest_match(self):
        source = random.Random(3)
        chunk = source.randbytes(64)
        self.check(chunk + source.randbytes(lzx.MAX_OFFSET - 64) + chunk)
        self.check(chunk + source.randbytes(lzx.MAX_OFFSET - 63) + chunk)

    def test_block_headers(self):
        packed = lzx.compress(bytes(lzx.FRAME_SIZE + 100))
        size, frame = struct.unpack_from(">2H", packed)
        self.assertEqual(frame, lzx.FRAME_SIZE)
        last_size, last_frame = struct.unpack_from(">2H", packed, 4 + size)
        self.assertEqual(last_frame, 100)
        self.assertEqual(len(packed), 8 + size + last_size)


class DecompressTests(unittest.TestCase):
    def test_raw_block(self):
        # No call translation, block type 3, 5 bytes, then padding
        bits = (3 << 24 | 5) << 4
        frame = struct.pack("<2H", bits >> 16, bits & 0xFFFF)
        frame += struct.pack("<3I", 1, 1, 1) + b"hello\0"
        packed = struct.pack(">2H", len(frame), 5) + frame
        self.assertEqual(lzx.decompress(packed, 5), b"hello")

    def test_undo_calls(self):
        # A call at 0x20 to 0x120, stored as an absolute address
        data = bytearray(100)
        struct.pack_into("<Bi", data, 0x20, 0xE8, 0x120)
        lzx.undo_calls(data, 0x10000)
        self.assertEqual(struct.unpack_from("<i", data, 0x21)[0], 0x100)

    def test_wrong_size(self):
        packed = lzx.compress(b"shadowboot")
        with self.assertRaises(lzx.LzxError):
            lzx.decompress(packed, 9)
        with self.assertRaises(lzx.LzxError):
            lzx.decompress(packed, 11)

    def test_damaged_data(self):
        packed = lzx.compress(code_like(5000, 4))
        source = random.Random(5)
        for _ in range(200):
            damaged = bytearray(packed)
            damaged[source.randrange(len(damaged))] ^= 1 << source.randrange(8)
            try:
                lzx.decompress(bytes(damaged), 5000)
            except lzx.LzxError:
                pass


class HuffmanTests(unittest.TestCase):
    def test_lengths_fit_the_limit(self):
        # Fibonacci counts make the deepest trees
        counts = [1, 1]
        while len(counts) < 30:
            counts.append(counts[-1] + counts[-2])
        lengths = lzx.make_lengths(counts, 16)
        self.assertLessEqual(max(lengths), 16)
        self.assertEqual(sum(1 << (16 - length) for length in lengths), 1 << 16)

    def test_one_symbol(self):
        self.assertEqual(sorted(lzx.make_lengths([0, 0, 9, 0], 16)), [0, 0, 1, 1])


if __name__ == "__main__":
    unittest.main()
