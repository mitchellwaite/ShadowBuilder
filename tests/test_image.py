"""Builds whole images from made-up bootloaders and a made-up key."""

import contextlib
import hashlib
import io
import os
import random
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from shadowbuilder import cli, crypto, image, lzx
from shadowbuilder.patching import PatchError, apply_patches, bundled_patches, parse_patches


def is_prime(n: int, source: random.Random) -> bool:
    if any(n % p == 0 for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)):
        return False
    odd, twos = n - 1, 0
    while odd % 2 == 0:
        odd, twos = odd // 2, twos + 1
    for _ in range(8):
        x = pow(source.randrange(2, n - 1), odd, n)
        if x in (1, n - 1):
            continue
        if not any((x := x * x % n) == n - 1 for _ in range(twos - 1)):
            return False
    return True


def make_key() -> bytes:
    source = random.Random(360)
    primes = []
    while len(primes) < 2:
        n = source.getrandbits(1024) | 3 << 1022 | 1
        if n % 0x10001 != 1 and is_prime(n, source):
            primes.append(n)
    p, q = primes
    key = struct.pack(">2IQ", 0x20, 0x10001, 0) + crypto.write_number(p * q, 0x100)
    key += crypto.write_number(p, 0x80) + crypto.write_number(q, 0x80)
    return key.ljust(crypto.PRIVATE_KEY_SIZE, b"\0")


def make_stage(magic: bytes, build: int, size: int) -> bytearray:
    body = random.Random(magic).randbytes(size - 0x20)
    return bytearray(magic + struct.pack(">3H2I", build, 0x8000, 0, 0x300, size) + bytes(16) + body)


KEY_DATA = make_key()
KEY = crypto.RsaKey(KEY_DATA)
ONE_BL_KEY = b"made-up 1BL key!"
KEYS = image.Keys(ONE_BL_KEY, KEY)


def make_loaders() -> image.Bootloaders:
    sb = make_stage(b"SB", 10375, 0x4100)
    sb[0x268:0x378] = KEY_DATA[:0x110]
    sc = make_stage(b"SC", 17489, 0x5BF0)
    sc[0x20:0x120] = KEY.sign(image.signed_hash(bytes(sc)), crypto.SC_SALT)
    sd = make_stage(b"SD", 12611, 0x4DE0)
    return image.Bootloaders(bytes(sb), bytes(sc), bytes(sd))


LOADERS = make_loaders()

UNPACKED = b"\x5E\x4E" + random.Random(7).randbytes(0x9000) + bytes(0x3000)


def make_kernel(magic: bytes = b"SE", unknown: int = 0, build: int = 17489) -> bytes:
    packed = lzx.compress(UNPACKED)
    header = magic + struct.pack(">3H2I", build, 0x8000, 0, 0, 0x30 + len(packed))
    return header + bytes(24) + struct.pack(">2I", len(UNPACKED), unknown) + packed


KERNEL = make_kernel()


def make_unpacked(magic: bytes = b"\x5E\x4E", build: int = 17489) -> bytes:
    """A decompressed kernel, with a hypervisor's entry point and size."""
    header = magic + struct.pack(">3H2I", build, 0x8000, 0x21E, 0x100, 0x40000)
    hypervisor = (header + random.Random(8).randbytes(0x9000)).ljust(0x40000, b"\0")
    return hypervisor + b"MZ" + random.Random(9).randbytes(0x1000) + bytes(0x3000)


PATCHES = [(0x100, b"\x60\0\0\0"), (0x8000, b"PATCHED!")]


def split(data: bytes) -> list[bytes]:
    return image.split_image(data, ONE_BL_KEY)


class ImageTestCase(unittest.TestCase):
    def setUp(self):
        for name, data in (
            ("SB_HASH", LOADERS.sb),
            ("SD_HASH", LOADERS.sd),
            ("ONE_BL_KEY_HASH", ONE_BL_KEY),
            ("SIGNING_KEY_HASH", KEY_DATA),
        ):
            patcher = mock.patch.object(image, name, hashlib.sha256(data).hexdigest())
            patcher.start()
            self.addCleanup(patcher.stop)


class BuildTests(ImageTestCase):
    def test_stock_sb(self):
        data = image.build_image(KERNEL, [], LOADERS, KEYS, False)
        sb, sc, sd, se = split(data)
        self.assertEqual(sb, LOADERS.sb)
        self.assertEqual(sc, LOADERS.sc)
        self.assertEqual(sd, image.make_sd(LOADERS.sd, se, KEY))
        self.assertTrue(image.is_signed(sd, sb, crypto.SD_SALT))
        # An unpatched kernel keeps its compression
        self.assertEqual(se[: len(KERNEL)], KERNEL)

    def test_patched_sb(self):
        data = image.build_image(KERNEL, [], LOADERS, KEYS, True)
        sb = split(data)[0]
        self.assertEqual(sb, apply_patches(LOADERS.sb, bundled_patches("sb_10375.bin"), ""))
        self.assertNotEqual(sb, LOADERS.sb)

    def test_kernel_patches(self):
        data = image.build_image(KERNEL, PATCHES, LOADERS, KEYS, False)
        unpacked = image.unpack_kernel(split(data)[3], "")
        self.assertEqual(unpacked, apply_patches(UNPACKED, PATCHES, ""))

    def test_keeps_the_header(self):
        for magic, build in (
            (b"CE", 17489),
            (b"SE", 17489),
            (b"S5", 1838),
            (b"S5", 0),
            (b"S4", 0),
            (b"\x03\x34", 0),
        ):
            for patches in ([], PATCHES):
                with self.subTest(magic=magic, build=build, patches=len(patches)):
                    kernel = make_kernel(magic, build=build)
                    data = image.build_image(kernel, patches, LOADERS, KEYS, False)
                    self.assertEqual(split(data)[3][:0xC], kernel[:0xC])

    def test_decompressed_kernel(self):
        for magic, build, header in (
            (b"\x4E\x4E", 17559, b"CE" + struct.pack(">2H", 17559, 0x8000)),
            (b"\x5E\x4E", 17489, b"SE" + struct.pack(">2H", 17489, 0x8000)),
            (b"\x5E\x3E", 1838, b"S5" + struct.pack(">2H", 1838, 0x8000)),
            (b"\xEE\x3E", 1746, b"S5" + bytes(4)),
            (b"\xEE\x3E", 1640, b"\x03\x34" + bytes(4)),
        ):
            for patches in ([], PATCHES):
                with self.subTest(magic=magic, build=build, patches=len(patches)):
                    kernel = make_unpacked(magic, build)
                    stage = split(image.build_image(kernel, patches, LOADERS, KEYS, False))[3]
                    self.assertEqual(stage[:0xC], header + bytes(6))
                    unpacked = image.unpack_kernel(stage, "")
                    self.assertEqual(unpacked, apply_patches(kernel, patches, ""))

    def test_decompressed_matches_compressed(self):
        kernel = make_unpacked()
        compressed = split(image.build_image(kernel, [], LOADERS, KEYS, False))[3]
        stages = [
            split(image.build_image(data, PATCHES, LOADERS, KEYS, False))
            for data in (kernel, compressed)
        ]
        self.assertEqual(*stages)

    def test_header(self):
        data = image.build_image(KERNEL, [], LOADERS, KEYS, False)
        magic, build, _, _, entry, size = struct.unpack_from(">4H2I", data)
        self.assertEqual((magic, build, size), (0xFF4F, 17489, len(data)))
        self.assertEqual(data[entry : entry + 2], b"SB")
        self.assertEqual(len(data) % 0x1000, 0)

    def test_no_key(self):
        data = image.build_image(KERNEL, [], LOADERS, image.Keys(ONE_BL_KEY, None), True)
        sb, _, sd, _ = split(data)
        self.assertFalse(image.is_signed(sd, sb, crypto.SD_SALT))
        with self.assertRaisesRegex(image.BuildError, "no signing key"):
            image.build_image(KERNEL, [], LOADERS, image.Keys(ONE_BL_KEY, None), False)


class BadInputTests(ImageTestCase):
    def check(self, message: str, kernel: bytes = KERNEL, **changes: bytes) -> None:
        loaders = image.Bootloaders(**{**vars(LOADERS), **changes})
        with self.assertRaisesRegex(image.BuildError, message):
            image.build_image(kernel, [], loaders, KEYS, True)

    def test_modified_bootloaders(self):
        for name in ("sb", "sc", "sd"):
            stage = bytearray(getattr(LOADERS, name))
            stage[0x1000] ^= 1
            with self.subTest(name):
                self.check(f"{name.upper()}: not a decrypted, stock", **{name: bytes(stage)})

    def test_swapped_bootloaders(self):
        self.check("SC: not a SC", sc=LOADERS.sd)

    def test_nonce_is_ignored(self):
        sd = LOADERS.sd[:0x10] + b"n" * 0x10 + LOADERS.sd[0x20:]
        loaders = image.Bootloaders(LOADERS.sb, LOADERS.sc, sd)
        image.build_image(KERNEL, [], loaders, KEYS, False)

    def test_encrypted_kernel(self):
        self.check("encrypted", make_kernel(unknown=1))

    def test_not_a_kernel(self):
        self.check("not a CE or SE or S5 or S4$", LOADERS.sb)

    def test_s4_bootloader(self):
        for magic in (b"S4", b"\x03\x34"):
            self.check("has build 1746, so it's a bootloader", make_kernel(magic, build=1746))

    def test_hypervisor_only(self):
        self.check("no kernel at 0x40000", make_unpacked()[:0x40000])

    def test_short_kernel(self):
        self.check("size in its header", KERNEL[:-1])

    def test_kernel_too_big(self):
        with mock.patch.object(image, "KERNEL_MAX_SIZE", 0x1000):
            self.check("the SD only takes")

    def test_wrong_keys(self):
        with self.assertRaisesRegex(image.BuildError, "signing key"):
            image.read_keys(ONE_BL_KEY.hex(), bytes(crypto.PRIVATE_KEY_SIZE))
        with self.assertRaisesRegex(image.BuildError, "1BL key is wrong"):
            image.read_keys("00" * 16, None)
        with self.assertRaisesRegex(image.BuildError, "1BL key isn't in hex"):
            image.read_keys("not hex", None)


class PatchTests(unittest.TestCase):
    def test_parse(self):
        data = struct.pack(">3I", 0x100, 1, 0x60000000) + struct.pack(">I", 0xFFFFFFFF)
        self.assertEqual(parse_patches(data, ""), [(0x100, b"\x60\0\0\0")])
        # Addons have no end marker
        self.assertEqual(parse_patches(data[:-4], ""), [(0x100, b"\x60\0\0\0")])

    def test_several_sections(self):
        section = struct.pack(">4I", 0x100, 1, 0x60000000, 0xFFFFFFFF)
        with self.assertRaisesRegex(PatchError, "bootloader patches"):
            parse_patches(section * 3, "patches_g2mjasper.bin")

    def test_cut_short(self):
        data = struct.pack(">4I", 0x100, 2, 0, 0)
        for size in (2, 4, 6, 8, 12, 15):
            with self.subTest(size), self.assertRaisesRegex(PatchError, "cut short"):
                parse_patches(data[:size], "")

    def test_past_the_end(self):
        with self.assertRaisesRegex(PatchError, "past the end"):
            apply_patches(bytes(0x100), [(0xFE, bytes(4))], "")

    def test_bundled_patches_fit(self):
        self.assertEqual(len(bundled_patches("sb_10375.bin")), 4)
        nop = b"\x60\0\0\0"
        self.assertEqual(bundled_patches("sd_12611.bin"), [(0xB28, nop), (0xC68, nop)])


class CryptoTests(unittest.TestCase):
    def test_rc4(self):
        self.assertEqual(crypto.rc4(b"Key", b"Plaintext").hex(), "bbf316e8d940af0ad3")

    def test_signature(self):
        digest = bytes(range(20))
        signature = KEY.sign(digest, crypto.SD_SALT)
        self.assertTrue(KEY.verify(signature, digest, crypto.SD_SALT))
        self.assertFalse(KEY.verify(signature, digest, crypto.SC_SALT))
        self.assertFalse(KEY.verify(signature, bytes(20), crypto.SD_SALT))


class CommandTests(ImageTestCase):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(folder.name)
        Path("bootloaders").mkdir()
        Path("keys").mkdir()
        for name in ("sb", "sc", "sd"):
            Path(f"bootloaders/{name}.bin").write_bytes(getattr(LOADERS, name))
        Path("keys/SB_priv.bin").write_bytes(KEY_DATA)
        Path("keys/1blkey.txt").write_text(ONE_BL_KEY.hex().upper() + "\n")
        Path("se.bin").write_bytes(KERNEL)

    def run_tool(self, *args: str) -> tuple[int, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = cli.main(list(args))
        return code, output.getvalue()

    def test_build(self):
        patch = struct.pack(">3I", 0x100, 1, 0x60000000)
        Path("patches.bin").write_bytes(patch)
        code, output = self.run_tool("se.bin", "-p", "patches.bin", "--patch-sb")
        self.assertEqual(code, 0, output)
        self.assertIn("Patches: 1", output)
        self.assertNotIn("decompressed", output)
        self.assertEqual(len(split(Path("xboxromw2d.bin").read_bytes())), 4)

    def test_build_decompressed(self):
        Path("unpacked.bin").write_bytes(make_unpacked())
        code, output = self.run_tool("unpacked.bin")
        self.assertEqual(code, 0, output)
        self.assertIn("unpacked.bin, already decompressed", output)
        self.assertEqual(len(split(Path("xboxromw2d.bin").read_bytes())), 4)

    def test_missing_files(self):
        for name in ("keys/1blkey.txt", "bootloaders/sc.bin"):
            Path(name).unlink()
            code, output = self.run_tool("se.bin")
            self.assertEqual(code, 1)
            self.assertIn(f"{Path(name)} is missing", output)
            self.assertFalse(Path("xboxromw2d.bin").exists())

    def test_never_overwrites_an_input(self):
        for name in ("se.bin", "bootloaders/sd.bin", "keys/SB_priv.bin"):
            before = Path(name).read_bytes()
            with self.subTest(name):
                self.assertEqual(self.run_tool("se.bin", "-o", name)[0], 1)
                self.assertEqual(Path(name).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
