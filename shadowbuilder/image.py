"""Builds and checks shadowboot images."""

import hashlib
import os
import struct
from dataclasses import dataclass

from shadowbuilder import crypto, lzx
from shadowbuilder.patching import apply_patches, bundled_patches

SB_PATCHES = "sb_10375.bin"
SD_PATCHES = "sd_12611.bin"

# SHA-256 of the stock bootloaders, with their nonces zeroed
SB_HASH = "edba20defe5edd2252b836f91d5e72018c56848da40381373c7d0fbfb0329304"
SD_HASH = "dc99d50d30c1e8cb974b8fccef17c26de8b3c901964bb39be50b770dc349e6a7"

# SHA-256 of the keys
ONE_BL_KEY_HASH = "d59238767d1bde5b98c35c6bb48a4f5a48fc7e0d2d187a0715b897aa86af8bc1"
SIGNING_KEY_HASH = "ccaa61546964ceeabe61a9dd3761264ea08ca80f1aa6b63aba58dbb475825848"

# Magic, build, QFE, flags, entry point, size, nonce
STAGE_HEADER = struct.Struct(">2s3H2I16s")

SB_PUBLIC_KEY = 0x268
SIGNATURE = 0x20
SIGNED_DATA = 0x120
SD_KERNEL_HASH = 0x24C

# DD1 kernels are an S5, or an S4 on the oldest builds
S4_MAGICS = (b"S4", b"\x03\x34")
KERNEL_MAGICS = (b"CE", b"SE", b"S5", *S4_MAGICS)
KERNEL_UNPACKED_SIZE = 0x28
KERNEL_DATA = 0x30

# Decompressed kernels start with the hypervisor's magic. This is the stage each one comes from
UNPACKED_MAGICS = {b"\x4E\x4E": b"CE", b"\x5E\x4E": b"SE", b"\x5E\x3E": b"S5", b"\xEE\x3E": b"S5"}
UNPACKED_KERNEL = 0x40000

# The oldest DD1 kernels have no build or QFE in their S4 or S5
OLD_DD1_MAGIC = b"\xEE\x3E"
FIRST_S5_BUILD = 1746

# The compressed sizes that SD 12611 accepts
KERNEL_MIN_SIZE = 0x430
KERNEL_MAX_SIZE = 0xF0000

IMAGE_MAGIC = 0xFF4F
IMAGE_ENTRY = 0x1000
IMAGE_ALIGN = 0x1000


class BuildError(ValueError):
    pass


@dataclass
class Bootloaders:
    sb: bytes
    sc: bytes
    sd: bytes


@dataclass
class Keys:
    one_bl: bytes
    signing: crypto.RsaKey | None


def align(size: int, step: int) -> int:
    return (size + step - 1) // step * step


def stage_size(stage: bytes) -> int:
    return STAGE_HEADER.unpack_from(stage)[5]


def read_stage(data: bytes, magics: tuple[bytes, ...], name: str) -> bytes:
    """Checks a bootloader's header, zeroes its nonce and pads it to 0x10 bytes."""
    if len(data) < SIGNED_DATA or data[:2] not in magics:
        names = " or ".join(magic.decode() for magic in magics if magic.isalnum())
        raise BuildError(f"{name}: not a {names}")
    size = stage_size(data)
    if not SIGNED_DATA <= size <= len(data):
        raise BuildError(f"{name}: the size in its header is wrong")
    return data[:0x10] + bytes(0x10) + data[0x20:size] + bytes(-size % 0x10)


def signed_hash(stage: bytes) -> bytes:
    return crypto.rot_sum_sha(stage[:0x10] + stage[SIGNED_DATA:])


def kernel_hash(kernel: bytes) -> bytes:
    return crypto.rot_sum_sha(kernel[:0x10] + kernel[0x20:])


def is_signed(stage: bytes, sb: bytes, salt: bytes) -> bool:
    """Checks a signature the way the SB does."""
    key = crypto.RsaKey(sb[SB_PUBLIC_KEY : SB_PUBLIC_KEY + crypto.PUBLIC_KEY_SIZE])
    return key.verify(stage[SIGNATURE:SIGNED_DATA], signed_hash(stage), salt)


# Kernels


def read_kernel(data: bytes, name: str) -> bytes:
    """Checks a compressed kernel's header, as read_stage does."""
    kernel = read_stage(data, KERNEL_MAGICS, name)
    build = STAGE_HEADER.unpack_from(kernel)[1]
    if kernel[:2] in S4_MAGICS and build != 0:
        raise BuildError(f"{name}: this S4 has build {build}, so it's a bootloader, not a kernel")
    return kernel


def unpack_kernel(data: bytes, name: str) -> bytes:
    """Decompresses a kernel's stage into the hypervisor and kernel."""
    kernel = read_kernel(data, name)
    unpacked_size, zero = struct.unpack_from(">2I", kernel, KERNEL_UNPACKED_SIZE)
    if zero != 0:
        raise BuildError(f"{name}: this kernel is encrypted. Decrypt it first")
    try:
        return lzx.decompress(kernel[KERNEL_DATA : stage_size(kernel)], unpacked_size)
    except lzx.LzxError as error:
        raise BuildError(f"{name}: can't decompress it: {error}") from error


def is_unpacked(data: bytes) -> bool:
    """Tells if a kernel is already decompressed."""
    return data[:2] in UNPACKED_MAGICS


def make_kernel_header(unpacked: bytes, name: str) -> bytes:
    """Checks a decompressed kernel, and makes the header its stage had."""
    if unpacked[UNPACKED_KERNEL : UNPACKED_KERNEL + 2] != b"MZ":
        raise BuildError(f"{name}: no kernel at 0x{UNPACKED_KERNEL:X}, after the hypervisor")
    # Keep the build and QFE. The rest is only for the hypervisor
    magic, version = UNPACKED_MAGICS[unpacked[:2]], unpacked[2:6]
    if unpacked[:2] == OLD_DD1_MAGIC:
        if int.from_bytes(version[:2], "big") < FIRST_S5_BUILD:
            magic = b"\x03\x34"
        version = bytes(4)
    return (magic + version).ljust(KERNEL_DATA, b"\0")


def pack_kernel(original: bytes, unpacked: bytes) -> bytes:
    """Compresses a kernel, with the original's magic, build and flags."""
    packed = lzx.compress(unpacked)
    size = KERNEL_DATA + len(packed)
    header = original[:0xC] + struct.pack(">I", size) + bytes(0x10)
    header += original[0x20:KERNEL_UNPACKED_SIZE] + struct.pack(">2I", len(unpacked), 0)
    return header + packed + bytes(-size % 0x10)


def check_kernel_size(kernel: bytes) -> None:
    size = stage_size(kernel)
    if not KERNEL_MIN_SIZE <= size <= KERNEL_MAX_SIZE:
        raise BuildError(
            f"the compressed kernel is 0x{size:X} bytes, "
            f"but the SD only takes 0x{KERNEL_MIN_SIZE:X} to 0x{KERNEL_MAX_SIZE:X}"
        )


# Bootloaders


def check_bootloaders(loaders: Bootloaders) -> Bootloaders:
    """Checks that the bootloaders are the stock ones the patches are for."""
    sb = read_stage(loaders.sb, (b"SB",), "SB")
    sc = read_stage(loaders.sc, (b"SC",), "SC")
    sd = read_stage(loaders.sd, (b"SD",), "SD")
    if hashlib.sha256(sb).hexdigest() != SB_HASH:
        raise BuildError("SB: not a decrypted, stock SB 10375")
    if not is_signed(sc, sb, crypto.SC_SALT):
        raise BuildError("SC: not a decrypted, stock SC")
    if hashlib.sha256(sd).hexdigest() != SD_HASH:
        raise BuildError("SD: not a decrypted, stock SD 12611")
    return Bootloaders(sb, sc, sd)


def read_keys(one_bl_text: str, signing_data: bytes | None) -> Keys:
    """Checks the 1BL key, in hex, and the signing key if there is one."""
    try:
        one_bl = bytes.fromhex(one_bl_text)
    except ValueError:
        raise BuildError("the 1BL key isn't in hex") from None
    if hashlib.sha256(one_bl).hexdigest() != ONE_BL_KEY_HASH:
        raise BuildError("the 1BL key is wrong")
    if signing_data is None:
        return Keys(one_bl, None)
    if hashlib.sha256(signing_data).hexdigest() != SIGNING_KEY_HASH:
        raise BuildError("the signing key isn't the Xbox 360 SDK's")
    return Keys(one_bl, crypto.RsaKey(signing_data))


def make_sd(stock: bytes, kernel: bytes, key: crypto.RsaKey | None) -> bytes:
    """Patches the SD, gives it the kernel's hash, and signs it."""
    sd = bytearray(apply_patches(stock, bundled_patches(SD_PATCHES), SD_PATCHES))
    sd[SD_KERNEL_HASH : SD_KERNEL_HASH + 0x14] = kernel_hash(kernel)
    if key is not None:
        sd[SIGNATURE:SIGNED_DATA] = key.sign(signed_hash(bytes(sd)), crypto.SD_SALT)
    return bytes(sd)


# Images


def make_header(build: int, size: int) -> bytes:
    header = struct.pack(">4H2I", IMAGE_MAGIC, build, 0x8000, 0, IMAGE_ENTRY, size)
    header = header.ljust(0x60, b"\0")
    # Keyvault size, update offset, update slots, keyvault version and offset, slot size
    header += struct.pack(">2I2H2I", 0, size, 2, 0x712, 0x4000, 0x10000)
    return header.ljust(IMAGE_ENTRY, b"\0")


def encrypt_stage(stage: bytes, parent: bytes) -> tuple[bytes, bytes]:
    """Encrypts a bootloader with a new nonce. Returns it and its key."""
    nonce = os.urandom(0x10)
    key = crypto.stage_key(parent, nonce)
    return stage[:0x10] + nonce + crypto.rc4(key, stage[0x20:]), key


def make_image(sb: bytes, sc: bytes, sd: bytes, kernel: bytes, one_bl_key: bytes) -> bytes:
    build = STAGE_HEADER.unpack_from(kernel)[1]
    sb, _ = encrypt_stage(sb, one_bl_key)
    # The SC's key doesn't depend on the SB's
    sc, key = encrypt_stage(sc, bytes(0x10))
    sd, key = encrypt_stage(sd, key)
    kernel, _ = encrypt_stage(kernel, key)

    stages = sb + sc + sd + kernel
    size = align(IMAGE_ENTRY + len(stages), IMAGE_ALIGN)
    return (make_header(build, size) + stages).ljust(size, b"\0")


def split_image(image: bytes, one_bl_key: bytes) -> list[bytes]:
    """Decrypts an image into its SB, SC, SD and kernel."""
    if struct.unpack_from(">H", image)[0] != IMAGE_MAGIC:
        raise BuildError("not a shadowboot image")
    (offset,) = struct.unpack_from(">I", image, 8)
    stages = []
    key = one_bl_key
    for name, magics in (
        ("SB", (b"SB",)),
        ("SC", (b"SC",)),
        ("SD", (b"SD",)),
        ("kernel", KERNEL_MAGICS),
    ):
        header = STAGE_HEADER.unpack_from(image, offset)
        if header[0] not in magics:
            raise BuildError(f"no {name} at 0x{offset:X}")
        end = offset + align(header[5], 0x10)
        key = crypto.stage_key(bytes(0x10) if name == "SC" else key, header[6])
        body = crypto.rc4(key, image[offset + 0x20 : end])
        stages.append(image[offset : offset + 0x10] + bytes(0x10) + body)
        offset = end
    return stages


def check_image(image: bytes, unpacked: bytes, keys: Keys) -> None:
    """Reads a finished image back, and checks it as the console would."""
    sb, sc, sd, kernel = split_image(image, keys.one_bl)
    if not is_signed(sc, sb, crypto.SC_SALT):
        raise BuildError("the finished image's SC signature is wrong")
    if keys.signing and not is_signed(sd, sb, crypto.SD_SALT):
        raise BuildError("the finished image's SD signature is wrong")
    if sd[SD_KERNEL_HASH : SD_KERNEL_HASH + 0x14] != kernel_hash(kernel):
        raise BuildError("the finished image's kernel hash is wrong")
    if unpack_kernel(kernel, "the finished image's kernel") != unpacked:
        raise BuildError("the finished image's kernel is wrong")


def build_image(
    kernel: bytes,
    patches: list[tuple[int, bytes]],
    loaders: Bootloaders,
    keys: Keys,
    patch_sb: bool,
    name: str = "kernel",
) -> bytes:
    if keys.signing is None and not patch_sb:
        raise BuildError("a stock SB only boots a signed SD, and there's no signing key")
    loaders = check_bootloaders(loaders)

    if is_unpacked(kernel):
        header, unpacked = make_kernel_header(kernel, name), kernel
    else:
        header, unpacked = kernel, unpack_kernel(kernel, name)
    if patches or is_unpacked(kernel):
        unpacked = apply_patches(unpacked, patches, "kernel patches")
        packed = pack_kernel(header, unpacked)
    else:
        # Keep the original compression
        packed = read_kernel(kernel, name)
    check_kernel_size(packed)

    sb = loaders.sb
    if patch_sb:
        sb = apply_patches(sb, bundled_patches(SB_PATCHES), SB_PATCHES)
    sd = make_sd(loaders.sd, packed, keys.signing)

    image = make_image(sb, loaders.sc, sd, packed, keys.one_bl)
    check_image(image, unpacked, keys)
    return image
