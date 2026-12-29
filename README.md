# ShadowBuilder

A simple Python tool that builds shadowboot images for the Xbox 360.

Give it a kernel, and optionally a set of patches for that kernel, and it builds a shadowboot ROM around them using a
fixed SB, SC and SD.

See [STATUS.md](STATUS.md) for what works today.

## Requirements

- Python 3.10 or newer, and nothing else to install
- The bootloaders and keys listed under [Files you supply](#files-you-supply)

## Usage

Run it from the repository's folder:

```
python -m shadowbuilder <kernel> [--patches PATCHES] [--patch-sb] [-o OUTPUT]
```

| Argument | Meaning |
|---|---|
| `kernel` | CE, SE, S5 or S4 blob: the hypervisor and kernel, decrypted. It can be compressed or already decompressed |
| `-p`, `--patches` | `.bin` of XeBuild format patches to apply to the kernel |
| `-s`, `--patch-sb` | Patch the SB so the shadowboot runs on a test kit or retail console |
| `-o`, `--output` | Output ROM. Default: `xboxromw2d.bin` |

For example, a patched 17489 kernel for a retail console:

```
python -m shadowbuilder se_17489.bin --patches khv_17489.bin --patch-sb
```

The tool detects what kind of kernel it has by itself, and writes it to the ROM as the same kind:

| Kernel | Written as |
|---|---|
| Retail | CE |
| Devkit | SE |
| DD1 | S5, or S4 for builds before 1746 |

A decompressed file must hold the hypervisor and the kernel together, as `xenon-bltool decompress` writes them. An S4 is
only taken if its build is 0, as in later builds the S4 is a bootloader.

Which build a console needs:

| Console | Command | Signing key |
|---|---|---|
| Devkit or zero-fuse | without `--patch-sb` | required |
| Test kit or retail | with `--patch-sb` | used if it's there |

Devkits look for the ROM as `xboxromw2d.bin`, and test kits as `xboxromtw2d.bin`.

## Files you supply

These aren't included in the repository. Bootloaders must be decrypted and unpatched: the tool applies its own patches.

| Path | What it is |
|---|---|
| `bootloaders/sb.bin` | SB (2BL) 10375 |
| `bootloaders/sc.bin` | SC (3BL), any version |
| `bootloaders/sd.bin` | SD (4BL) 12611 |
| `keys/1blkey.txt` | The 1BL key, as 32 hex digits |
| `keys/SB_priv.bin` | The Xbox 360 SDK's signing key, used to sign the SD |

`SB_priv.bin` is the same file J-Runner with Extras uses for DevGL images. Its "Enable DevGL" option extracts it from
an SDK installer to `xeBuild/common/SB_priv.bin`.

Without `SB_priv.bin` the SD can't be signed. The tool then only builds with `--patch-sb`, as a stock SB refuses an
unsigned SD.

The tool uses SD 12611 for every kernel, as it writes POST codes that show how far a boot got.
[AGENTS.md](AGENTS.md#sd-12611-post-codes) lists them.

## Patch format

Big-endian, repeated for each patch and ended by `0xFFFFFFFF`:

| Size | Field |
|---|---|
| 4 | Offset into the decompressed hypervisor and kernel |
| 4 | Number of 32-bit words |
| words × 4 | Data |

XeBuild's own `patches_*.bin` files also hold bootloader patches, so the tool refuses them. Use a file with only the
kernel's patches.

The SB and SD patches come with the tool, in the same format, in [shadowbuilder/patches](shadowbuilder/patches). Their
sources are in the [xbox360_xebuild_patches](https://github.com/mitchellwaite/xbox360_xebuild_patches) repository on
GitHub.

## Credits

- [xbox360_xebuild_patches](https://github.com/mitchellwaite/xbox360_xebuild_patches): SB and SD patches
- [xenon-bltool](https://github.com/mitchellwaite/xenon-bltool): kernel compression reference
- [Xbox-360-Crypto](https://github.com/GoobyCorp/Xbox-360-Crypto): shadowboot format and signing reference
- [XDKbuild](https://github.com/xvistaman2005/XDKbuild): names of the SB's checks
- [J-Runner with Extras](https://github.com/Octal450/J-Runner-with-Extras): SDK key extraction
