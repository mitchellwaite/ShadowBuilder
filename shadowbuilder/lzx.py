"""LZX, as the CE and SE bootloaders use it.

The data is a list of blocks, each holding one 32 KB frame:

    u16 compressed size, u16 decompressed size, compressed data

The frames share one LZX stream with a 128 KB window. The stream is made of
16-bit little-endian words, read from the top bit down.
"""

import heapq
import struct
from array import array

WINDOW_SIZE = 0x20000
FRAME_SIZE = 0x8000

MIN_MATCH = 2
MAX_MATCH = 257
MAX_OFFSET = WINDOW_SIZE - 3

POSITION_SLOTS = 34
MAIN_SYMBOLS = 256 + POSITION_SLOTS * 8
LENGTH_SYMBOLS = 249
PRETREE_SYMBOLS = 20
ALIGNED_SYMBOLS = 8

VERBATIM = 1
ALIGNED = 2
UNCOMPRESSED = 3

EXTRA_BITS = [0, 0, 0, 0] + [slot // 2 - 1 for slot in range(4, POSITION_SLOTS)]
POSITION_BASE = [sum(1 << bits for bits in EXTRA_BITS[:slot]) for slot in range(POSITION_SLOTS)]

# How hard the compressor looks for matches
KEY_SIZE = 4
MAX_CHAIN = 48
GOOD_MATCH = 64


class LzxError(ValueError):
    pass


def swap_words(data: bytes) -> bytes:
    words = array("H", data)
    words.byteswap()
    return words.tobytes()


# Decompression


def make_table(lengths: list[int], bits: int) -> list[int]:
    """Makes a lookup table of (symbol << 5) | code length."""
    table = []
    for length in range(1, bits + 1):
        for symbol, symbol_length in enumerate(lengths):
            if symbol_length == length:
                table += [symbol << 5 | length] * (1 << (bits - length))
    if table and len(table) != 1 << bits:
        raise LzxError("bad Huffman tree")
    return table


class FrameReader:
    """Reads bits from one frame."""

    def __init__(self, data: bytes):
        self.data = data
        words = struct.unpack(f"<{len(data) // 2}H", data[: len(data) & ~1]) + (0, 0, 0)
        # 48 bits from each word on, so any read is one lookup
        self.windows = [
            a << 32 | b << 16 | c for a, b, c in zip(words, words[1:], words[2:])
        ] + [0, 0]
        self.position = 0

    def read(self, count: int) -> int:
        position = self.position
        self.position = position + count
        if position >> 4 >= len(self.windows):
            raise LzxError("compressed data ends early")
        window = self.windows[position >> 4]
        return window >> (48 - (position & 15) - count) & ((1 << count) - 1)

    def symbol(self, table: list[int], bits: int) -> int:
        entry = table[self.read(bits)]
        self.position += (entry & 31) - bits
        return entry >> 5


class Decompressor:
    def __init__(self):
        self.output = bytearray()
        self.call_size = 0
        self.recent = (1, 1, 1)
        self.main_lengths = [0] * MAIN_SYMBOLS
        self.length_lengths = [0] * LENGTH_SYMBOLS
        self.main_table = []
        self.length_table = []
        self.aligned_table = []
        self.block_type = 0
        self.block_size = 0
        self.block_left = 0

    def frame(self, data: bytes, size: int) -> None:
        reader = FrameReader(data)
        if not self.output and reader.read(1):
            self.call_size = reader.read(16) << 16 | reader.read(16)

        end = len(self.output) + size
        while len(self.output) < end:
            if self.block_left == 0:
                self.start_block(reader)
            before = len(self.output)
            stop = min(end, before + self.block_left)
            if self.block_type == UNCOMPRESSED:
                self.copy_raw(reader, stop - before)
            else:
                self.decode(reader, stop)
            self.block_left -= len(self.output) - before
            if self.block_left < 0 or len(self.output) > end:
                raise LzxError("match runs past the end of its block")

    def start_block(self, reader: FrameReader) -> None:
        # Raw blocks with an odd size are padded
        if self.block_type == UNCOMPRESSED and self.block_size & 1:
            reader.position += 8

        self.block_type = reader.read(3)
        self.block_size = self.block_left = reader.read(24)
        if self.block_size == 0:
            raise LzxError("empty block")

        if self.block_type == UNCOMPRESSED:
            start = ((reader.position | 15) + 1) // 8
            if start + 12 > len(reader.data):
                raise LzxError("compressed data ends early")
            self.recent = struct.unpack_from("<3I", reader.data, start)
            reader.position = (start + 12) * 8
            return

        if self.block_type == ALIGNED:
            self.aligned_table = make_table([reader.read(3) for _ in range(ALIGNED_SYMBOLS)], 7)
        elif self.block_type != VERBATIM:
            raise LzxError(f"bad block type {self.block_type}")
        self.read_lengths(reader, self.main_lengths, 0, 256)
        self.read_lengths(reader, self.main_lengths, 256, MAIN_SYMBOLS)
        self.read_lengths(reader, self.length_lengths, 0, LENGTH_SYMBOLS)
        self.main_table = make_table(self.main_lengths, 16)
        self.length_table = make_table(self.length_lengths, 16)

    @staticmethod
    def read_lengths(reader: FrameReader, lengths: list[int], first: int, last: int) -> None:
        table = make_table([reader.read(4) for _ in range(PRETREE_SYMBOLS)], 15)
        if not table:
            raise LzxError("bad Huffman tree")
        i = first
        while i < last:
            code = reader.symbol(table, 15)
            if code == 17:
                count, value = 4 + reader.read(4), 0
            elif code == 18:
                count, value = 20 + reader.read(5), 0
            elif code == 19:
                count = 4 + reader.read(1)
                value = (lengths[i] - reader.symbol(table, 15)) % 17
            else:
                count, value = 1, (lengths[i] - code) % 17
            if i + count > last:
                raise LzxError("bad Huffman tree")
            lengths[i : i + count] = [value] * count
            i += count

    def copy_raw(self, reader: FrameReader, size: int) -> None:
        start = reader.position // 8
        raw = reader.data[start : start + size]
        if len(raw) != size:
            raise LzxError("compressed data ends early")
        self.output += raw
        reader.position += size * 8

    def decode(self, reader: FrameReader, stop: int) -> None:
        output = self.output
        windows = reader.windows
        main_table = self.main_table
        length_table = self.length_table
        aligned_table = self.aligned_table
        aligned = self.block_type == ALIGNED
        position = reader.position
        r0, r1, r2 = self.recent
        done = len(output)

        try:
            while done < stop:
                entry = main_table[windows[position >> 4] >> (32 - (position & 15)) & 0xFFFF]
                position += entry & 31
                symbol = entry >> 5
                if symbol < 256:
                    output.append(symbol)
                    done += 1
                    continue

                length = symbol & 7
                if length == 7:
                    entry = length_table[windows[position >> 4] >> (32 - (position & 15)) & 0xFFFF]
                    position += entry & 31
                    length += entry >> 5
                length += MIN_MATCH

                slot = (symbol - 256) >> 3
                if slot == 0:
                    offset = r0
                elif slot == 1:
                    offset = r1
                    r0, r1 = r1, r0
                elif slot == 2:
                    offset = r2
                    r0, r2 = r2, r0
                else:
                    extra = EXTRA_BITS[slot]
                    offset = POSITION_BASE[slot] - 2
                    if aligned and extra >= 3:
                        extra -= 3
                        window = windows[position >> 4] >> (48 - (position & 15) - extra)
                        offset += (window & ((1 << extra) - 1)) << 3
                        position += extra
                        entry = aligned_table[
                            windows[position >> 4] >> (41 - (position & 15)) & 0x7F
                        ]
                        position += entry & 31
                        offset += entry >> 5
                    else:
                        window = windows[position >> 4] >> (48 - (position & 15) - extra)
                        offset += window & ((1 << extra) - 1)
                        position += extra
                    r0, r1, r2 = offset, r0, r1

                start = done - offset
                if start < 0 or offset < 1:
                    raise LzxError("match starts before the data")
                if offset >= length:
                    output += output[start : start + length]
                else:
                    # The match overlaps itself, so repeat it
                    output += (output[start:] * (length // offset + 1))[:length]
                done += length
        except IndexError:
            raise LzxError("compressed data ends early") from None

        self.recent = (r0, r1, r2)
        reader.position = position


def undo_calls(data: bytearray, call_size: int) -> None:
    """Undoes LZX's translation of x86 calls, which some old kernels use."""
    for start in range(0, len(data), FRAME_SIZE):
        # The last 10 bytes of a frame are never translated
        last = min(start + FRAME_SIZE, len(data)) - 10
        i = data.find(0xE8, start, max(last, start))
        while i >= 0:
            (target,) = struct.unpack_from("<i", data, i + 1)
            if -i <= target < call_size:
                target += -i if target >= 0 else call_size
                struct.pack_into("<i", data, i + 1, target)
            i = data.find(0xE8, i + 5, max(last, i + 5))


def decompress(data: bytes, size: int) -> bytes:
    """Decompresses a list of blocks into exactly size bytes."""
    decompressor = Decompressor()
    offset = 0
    while len(decompressor.output) < size:
        if offset + 4 > len(data):
            raise LzxError("compressed data ends early")
        packed_size, frame_size = struct.unpack_from(">2H", data, offset)
        offset += 4
        frame = data[offset : offset + packed_size]
        if len(frame) != packed_size or not 0 < frame_size <= FRAME_SIZE:
            raise LzxError(f"bad block at 0x{offset - 4:X}")
        decompressor.frame(frame, frame_size)
        offset += packed_size
    if len(decompressor.output) != size:
        raise LzxError("decompressed data is the wrong size")
    if decompressor.call_size:
        undo_calls(decompressor.output, decompressor.call_size)
    return bytes(decompressor.output)


# Compression


def make_lengths(counts: list[int], limit: int) -> list[int]:
    """Makes Huffman code lengths, none longer than limit."""
    lengths = [0] * len(counts)
    used = [symbol for symbol, count in enumerate(counts) if count]
    if not used:
        return lengths
    if len(used) == 1:
        # A tree needs two codes to be complete
        used.append(0 if used[0] else 1)

    weights = {symbol: max(counts[symbol], 1) for symbol in used}
    while True:
        heap = [(weight, symbol, (symbol,)) for symbol, weight in weights.items()]
        heapq.heapify(heap)
        for symbol in used:
            lengths[symbol] = 0
        while len(heap) > 1:
            weight_a, tie, symbols_a = heapq.heappop(heap)
            weight_b, _, symbols_b = heapq.heappop(heap)
            symbols = symbols_a + symbols_b
            for symbol in symbols:
                lengths[symbol] += 1
            heapq.heappush(heap, (weight_a + weight_b, tie, symbols))
        if max(lengths) <= limit:
            return lengths
        # Flatten the counts until the codes fit
        weights = {symbol: (weight + 1) // 2 for symbol, weight in weights.items()}


def make_codes(lengths: list[int]) -> list[int]:
    codes = [0] * len(lengths)
    code = 0
    for length in range(1, 17):
        code <<= 1
        for symbol, symbol_length in enumerate(lengths):
            if symbol_length == length:
                codes[symbol] = code
                code += 1
    return codes


class FrameWriter:
    """Writes bits to one frame."""

    def __init__(self):
        self.output = bytearray()
        self.bits = 0
        self.count = 0

    def write(self, value: int, count: int) -> None:
        self.bits = self.bits << count | value
        self.count += count
        if self.count >= 1024:
            self.flush()

    def flush(self) -> None:
        left = self.count & 15
        self.output += (self.bits >> left).to_bytes(self.count // 16 * 2, "big")
        self.bits &= (1 << left) - 1
        self.count = left

    def finish(self) -> bytes:
        self.write(0, -self.count & 15)
        self.flush()
        return swap_words(bytes(self.output))


def write_lengths(
    writer: FrameWriter, old: list[int], new: list[int], first: int, last: int
) -> None:
    """Writes code lengths as changes from the last block's."""
    codes = []
    i = first
    while i < last:
        run = 1
        while i + run < last and new[i + run] == new[i]:
            run += 1
        if new[i] == 0 and run >= 20:
            run = min(run, 51)
            codes.append((18, run - 20, 5, None))
        elif new[i] == 0 and run >= 4:
            codes.append((17, run - 4, 4, None))
        elif run >= 4:
            run = min(run, 5)
            codes.append((19, run - 4, 1, (old[i] - new[i]) % 17))
        else:
            run = 1
            codes.append(((old[i] - new[i]) % 17, 0, 0, None))
        i += run

    counts = [0] * PRETREE_SYMBOLS
    for code, _, _, value in codes:
        counts[code] += 1
        if value is not None:
            counts[value] += 1
    tree = make_lengths(counts, 15)
    tree_codes = make_codes(tree)
    for length in tree:
        writer.write(length, 4)
    for code, extra, extra_bits, value in codes:
        writer.write(tree_codes[code], tree[code])
        writer.write(extra, extra_bits)
        if value is not None:
            writer.write(tree_codes[value], tree[value])


def make_slots() -> list[int]:
    """Makes a table of the position slot for each formatted offset."""
    slots = []
    for slot, bits in enumerate(EXTRA_BITS):
        slots += [slot] * (1 << bits)
    return slots


def find_earlier(data: bytes) -> array:
    """Finds the last place each position's first four bytes were seen."""
    earlier = array("i", [-1]) * len(data)
    seen = {}
    for i, key in enumerate(zip(data, data[1:], data[2:], data[3:])):
        earlier[i] = seen.get(key, -1)
        seen[key] = i
    return earlier


class Compressor:
    def __init__(self, data: bytes):
        self.data = data
        self.earlier = find_earlier(data)
        self.slots = make_slots()
        self.recent = (1, 1, 1)
        self.main_lengths = [0] * MAIN_SYMBOLS
        self.length_lengths = [0] * LENGTH_SYMBOLS

    def find_match(self, i: int, end: int, recent: tuple) -> tuple[int, int, int]:
        """Finds the best match at i, as (score, length, offset)."""
        data = self.data
        limit = min(MAX_MATCH, end - i)
        best = (0, 0, 0)
        if limit < MIN_MATCH:
            return best

        # Recent offsets are cheap, so even short matches help
        for offset in recent:
            start = i - offset
            if start >= 0 and data[start] == data[i] and data[start + 1] == data[i + 1]:
                length = 2
                while length < limit and data[start + length] == data[i + length]:
                    length += 1
                score = length * 6 - 7
                if score > best[0]:
                    best = (score, length, offset)
        if best[1] >= GOOD_MATCH or limit < KEY_SIZE:
            return best

        longest = max(best[1], KEY_SIZE - 1)
        if longest >= limit:
            return best
        earlier = self.earlier
        oldest = max(i - MAX_OFFSET, 0)
        start = earlier[i]
        for _ in range(MAX_CHAIN):
            if start < oldest:
                break
            if data[start + longest] == data[i + longest]:
                length = KEY_SIZE
                while length < limit and data[start + length] == data[i + length]:
                    length += 1
                if length > longest:
                    longest = length
                    offset = i - start
                    score = length * 6 - 9 - EXTRA_BITS[self.slots[offset + 2]]
                    if score > best[0]:
                        best = (score, length, offset)
                    if length >= GOOD_MATCH or length == limit:
                        break
            start = earlier[start]
        return best

    def find_tokens(self, start: int, end: int) -> list[tuple]:
        """Splits a frame into (symbol, length symbol, extra, extra bits)."""
        data = self.data
        tokens = []
        r0, r1, r2 = self.recent
        i = start
        match = self.find_match(i, end, (r0, r1, r2))
        while i < end:
            score, length, offset = match
            if score <= 0:
                tokens.append((data[i], -1, 0, 0))
                i += 1
                match = self.find_match(i, end, (r0, r1, r2))
                continue
            if length < GOOD_MATCH:
                # Take a literal if the next match is better
                following = self.find_match(i + 1, end, (r0, r1, r2))
                if following[0] > score + 2:
                    tokens.append((data[i], -1, 0, 0))
                    i += 1
                    match = following
                    continue

            extra = extra_bits = 0
            if offset == r0:
                slot = 0
            elif offset == r1:
                slot = 1
                r0, r1 = r1, r0
            elif offset == r2:
                slot = 2
                r0, r2 = r2, r0
            else:
                slot = self.slots[offset + 2]
                extra = offset + 2 - POSITION_BASE[slot]
                extra_bits = EXTRA_BITS[slot]
                r0, r1, r2 = offset, r0, r1
            header = length - MIN_MATCH
            footer = -1
            if header >= 7:
                header, footer = 7, header - 7
            tokens.append((256 + slot * 8 + header, footer, extra, extra_bits))
            i += length
            match = self.find_match(i, end, (r0, r1, r2))
        self.recent = (r0, r1, r2)
        return tokens

    def frame(self, start: int, end: int) -> bytes:
        tokens = self.find_tokens(start, end)
        main_counts = [0] * MAIN_SYMBOLS
        length_counts = [0] * LENGTH_SYMBOLS
        aligned_counts = [0] * ALIGNED_SYMBOLS
        for symbol, footer, extra, extra_bits in tokens:
            main_counts[symbol] += 1
            if footer >= 0:
                length_counts[footer] += 1
            if extra_bits >= 3:
                aligned_counts[extra & 7] += 1
        main_lengths = make_lengths(main_counts, 16)
        length_lengths = make_lengths(length_counts, 16)
        aligned_lengths = make_lengths(aligned_counts, 7)

        # Use the aligned tree if it saves more than it costs
        aligned_cost = sum(c * n for c, n in zip(aligned_counts, aligned_lengths))
        aligned = aligned_cost + 3 * ALIGNED_SYMBOLS < 3 * sum(aligned_counts)

        writer = FrameWriter()
        if start == 0:
            # No x86 call translation
            writer.write(0, 1)
        writer.write(ALIGNED if aligned else VERBATIM, 3)
        writer.write(end - start, 24)
        if aligned:
            for length in aligned_lengths:
                writer.write(length, 3)
        write_lengths(writer, self.main_lengths, main_lengths, 0, 256)
        write_lengths(writer, self.main_lengths, main_lengths, 256, MAIN_SYMBOLS)
        write_lengths(writer, self.length_lengths, length_lengths, 0, LENGTH_SYMBOLS)
        self.main_lengths = main_lengths
        self.length_lengths = length_lengths

        main_codes = make_codes(main_lengths)
        length_codes = make_codes(length_lengths)
        aligned_codes = make_codes(aligned_lengths)
        for symbol, footer, extra, extra_bits in tokens:
            bits = main_codes[symbol]
            count = main_lengths[symbol]
            if footer >= 0:
                bits = bits << length_lengths[footer] | length_codes[footer]
                count += length_lengths[footer]
            if aligned and extra_bits >= 3:
                low = extra & 7
                bits = bits << (extra_bits - 3) | extra >> 3
                bits = bits << aligned_lengths[low] | aligned_codes[low]
                count += extra_bits - 3 + aligned_lengths[low]
            else:
                bits = bits << extra_bits | extra
                count += extra_bits
            writer.write(bits, count)
        return writer.finish()


def compress(data: bytes) -> bytes:
    """Compresses data into a list of blocks."""
    compressor = Compressor(data)
    output = bytearray()
    for start in range(0, len(data), FRAME_SIZE):
        end = min(start + FRAME_SIZE, len(data))
        frame = compressor.frame(start, end)
        output += struct.pack(">2H", len(frame), end - start) + frame
    return bytes(output)
