"""Command line for ShadowBuilder."""

import argparse
import sys
from pathlib import Path

from shadowbuilder.image import Bootloaders, build_image, is_unpacked, read_keys
from shadowbuilder.patching import parse_patches

BOOTLOADER_FILES = [Path("bootloaders") / name for name in ("sb.bin", "sc.bin", "sd.bin")]
ONE_BL_KEY_FILE = Path("keys") / "1blkey.txt"
SIGNING_KEY_FILE = Path("keys") / "SB_priv.bin"


def existing_file(value: str) -> Path:
    path = Path(value)
    if not path.is_file():
        raise argparse.ArgumentTypeError(f"file not found: {value}")
    return path


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="shadowbuilder",
        description="Builds shadowboot images for the Xbox 360.",
    )
    parser.add_argument(
        "kernel",
        type=existing_file,
        help="CE, SE, S5 or S4 blob (hypervisor and kernel), compressed or decompressed",
    )
    parser.add_argument(
        "-p",
        "--patches",
        type=existing_file,
        help="XeBuild format patches to apply to the kernel",
    )
    parser.add_argument(
        "-s",
        "--patch-sb",
        action="store_true",
        help="patch the SB to run on a test kit or retail console",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("xboxromw2d.bin"),
        help="output ROM (default: %(default)s)",
    )
    return parser


def run(args: argparse.Namespace) -> None:
    inputs = [args.kernel, *BOOTLOADER_FILES, ONE_BL_KEY_FILE, SIGNING_KEY_FILE]
    if args.patches:
        inputs.append(args.patches)
    if args.output.resolve() in [path.resolve() for path in inputs]:
        raise ValueError(f"{args.output} is an input file, so it can't be the output")

    for path in [*BOOTLOADER_FILES, ONE_BL_KEY_FILE]:
        if not path.is_file():
            raise ValueError(f"{path} is missing. See \"Files you supply\" in README.md")
    loaders = Bootloaders(*(path.read_bytes() for path in BOOTLOADER_FILES))
    signing_data = SIGNING_KEY_FILE.read_bytes() if SIGNING_KEY_FILE.is_file() else None
    keys = read_keys(ONE_BL_KEY_FILE.read_text(encoding="utf-8-sig"), signing_data)
    patches = []
    if args.patches:
        patches = parse_patches(args.patches.read_bytes(), str(args.patches))

    kernel = args.kernel.read_bytes()
    image = build_image(kernel, patches, loaders, keys, args.patch_sb, str(args.kernel))
    args.output.write_bytes(image)

    signed = "signed" if keys.signing else f"not signed, as {SIGNING_KEY_FILE} is missing"
    print(f"Kernel:  {args.kernel}{', already decompressed' if is_unpacked(kernel) else ''}")
    print(f"Patches: {len(patches)}")
    print(f"SB:      {'patched' if args.patch_sb else 'stock'}")
    print(f"SD:      patched, {signed}")
    print(f"Wrote {args.output}, 0x{len(image):X} bytes")


def main(argv: list[str] | None = None) -> int:
    args = make_parser().parse_args(argv)
    try:
        run(args)
    except (ValueError, OSError) as error:
        print(f"shadowbuilder: error: {error}", file=sys.stderr)
        return 1
    return 0
