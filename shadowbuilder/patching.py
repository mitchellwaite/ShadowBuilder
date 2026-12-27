"""XeBuild format patches."""

import struct
from pathlib import Path

PATCH_FOLDER = Path(__file__).parent / "patches"

END = 0xFFFFFFFF


class PatchError(ValueError):
    pass


def parse_patches(data: bytes, name: str) -> list[tuple[int, bytes]]:
    """Reads one section of patches, as (offset, data)."""
    patches = []
    position = 0
    # Addon patches have no end marker
    while position < len(data):
        if position + 4 > len(data):
            raise PatchError(f"{name}: patch at 0x{position:X} is cut short")
        (offset,) = struct.unpack_from(">I", data, position)
        if offset == END:
            if position + 4 != len(data):
                raise PatchError(
                    f"{name}: more data after the end marker at 0x{position:X}. "
                    "XeBuild's patches_*.bin files also hold bootloader patches: "
                    "use only the kernel's section"
                )
            break
        if position + 8 > len(data):
            raise PatchError(f"{name}: patch at 0x{position:X} is cut short")
        (words,) = struct.unpack_from(">I", data, position + 4)
        patch = data[position + 8 : position + 8 + words * 4]
        if len(patch) != words * 4:
            raise PatchError(f"{name}: patch at 0x{position:X} is cut short")
        patches.append((offset, patch))
        position += 8 + len(patch)
    return patches


def apply_patches(data: bytes, patches: list[tuple[int, bytes]], name: str) -> bytes:
    patched = bytearray(data)
    for offset, patch in patches:
        if offset + len(patch) > len(patched):
            raise PatchError(f"{name}: patch at offset 0x{offset:X} is past the end of the data")
        patched[offset : offset + len(patch)] = patch
    return bytes(patched)


def bundled_patches(name: str) -> list[tuple[int, bytes]]:
    """Reads a patch file that comes with the tool."""
    return parse_patches((PATCH_FOLDER / name).read_bytes(), name)
