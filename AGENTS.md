# ShadowBuilder

A very simple Python tool that builds Xbox 360 shadowboot images.

## Where things go

- **STATUS.md** is where status goes: what's done, what's next, findings, console runs and open questions. Update it
  as work lands. Never record status in this file or in README.md.
- **README.md** says what the tool is and how to use it. Keep it short.
- **AGENTS.md** (this file) holds the rules for agents, and the reference facts they need.

## Git

- Working directly on `main` is fine. No feature branch is needed.
- **Never commit or push without the user's approval.** Ask each time: approval for one commit doesn't cover the next,
  and approval to commit isn't approval to push.

## What the tool does

Inputs:

- a CE, SE, S5 or S4 blob (the hypervisor and kernel), compressed or already decompressed;
- a `.bin` of XeBuild format patches for that blob;
- a flag that says whether to patch the SB so the shadowboot runs on a test kit or retail console.

It always uses the same predefined SB, SC and SD, which the user supplies along with the keys. The SD is always patched,
then signed with the SDK's key when that key is available.

The SB and SD patches are XeBuild format files that come with the tool, in `shadowbuilder/patches/`.

Keep it simple: one command, few options, no manifests or config files. Ask before adding an input or option.

## What stays out of the repository

Microsoft binaries (bootloaders, kernels, ROMs) and keys. `bootloaders/` and `keys/` are ignored by git except for
their `.gitkeep` files, and so is every `*.bin` except the tool's own patches. Tests make their own data.

The tool knows the bootloaders and keys only by their SHA-256.

## Code

- Python 3.10 or newer. Prefer the standard library, and ask before adding a dependency.
- Keep comments simple: the shortest comment that says what the code does.
- Everything on the console is big-endian: use `>` in `struct` formats.
- Check inputs (magic, sizes, patch bounds) and fail with a message that names the file and the problem.
- Never overwrite an input file.

Run the tests with:

```
python -m unittest discover -s tests
```

A build that passes its checks can still fail to boot. Only the user can test on a console, so don't call something
working on hardware until they've said so. Record each run in STATUS.md.

| Module | What it does |
|---|---|
| `cli.py` | Reads the arguments and files |
| `image.py` | Checks the inputs, builds the image, then reads it back and checks it |
| `patching.py` | Reads and applies XeBuild patches |
| `lzx.py` | Compresses and decompresses the kernel |
| `crypto.py` | RC4, `XeCryptRotSumSha` and RSA signatures |

Only the bundled patches' `.bin` files are kept here. Their sources are in the
[xbox360_xebuild_patches](https://github.com/mitchellwaite/xbox360_xebuild_patches) repository on GitHub. To change a
patch, change and build it there, then copy the `.bin` here:

| Here | Source there |
|---|---|
| `sb_10375.bin` | `src/2BL/10375/sb_shadowboot.S` |
| `sd_12611.bin` | `src/4BL/12611/sd_shadowboot.S` |

`lzx.py` was written from the format, with xenon-bltool as the reference. xenon-bltool is GPL-2, so don't copy its code
here.

## Image reference

From `shadowboot.py` and `build_lib.py` in Xbox-360-Crypto, and from disassembling the bootloaders.

Layout: a 0x80-byte flash header (magic `0xFF4F`), then SB, SC, SD and SE one after another from the header's entry
offset, each padded to 0x10. The whole image is padded to 0x1000. The tool puts the SB at 0x1000.

The image needs no SMC or keyvault, so their sizes in the header are zero. The SB only checks an SMC if it has pairing
data at 0x20, and a stock SB's is all zero.

Each bootloader starts with a 0x20-byte header: magic (2), build (2), QFE (2), flags (2), entry point (4), size (4),
nonce (0x10). Everything after it is RC4 encrypted.

Each RC4 key is the first 0x10 bytes of HMAC-SHA1(parent, nonce):

| Stage | Parent |
|---|---|
| SB | 1BL key |
| SC | 0x10 zero bytes |
| SD | SC key |
| SE | SD key |

Order of work:

1. Decompress the kernel, unless it already is. Its LZX data starts at 0x30, and its uncompressed size is at 0x28.
2. Apply the patches. Offsets are into the decompressed data: the hypervisor is at 0, the kernel at 0x40000.
3. Compress it again, with the same magic, build and QFE. With no patches, keep the original compressed data if there is
   any.
4. Patch the SD, and write the SE's hash to it at 0x24C.
5. Sign the SD. The signature is at 0x20 and is 0x100 bytes; the salt is `XBOX_ROM_4`.
6. Patch the SB, if asked.
7. Encrypt each stage and write the image.

The kernel's stage is called SE here, but its magic depends on the kernel. A decompressed kernel has no stage header,
only the hypervisor's, and its magic says which stage to write:

| Kernel | Hypervisor magic | Stage | Stage's build and QFE |
|---|---|---|---|
| Retail | `4E4E` | CE | the hypervisor's |
| Devkit | `5E4E` | SE | the hypervisor's |
| DD1 1838 | `5E3E` | S5 | the hypervisor's |
| DD1 1746 | `EE3E` | S5 | 0 |
| DD1 1640 | `EE3E` | S4 (`0334`) | 0 |

An S4 with a build is a 4BL, not a kernel. The flags, entry point and size in the hypervisor's header are its own, and
the stage has zero for the first two. That size varies between builds, so don't use it to find the kernel. The kernel is
always at 0x40000, and starts with `MZ`.

Hashes are `XeCryptRotSumSha`. The SE's covers `[0:0x10]` and `[0x20:]`, padding included. The SD's signature covers
`[0:0x10]` and `[0x120:]`.

The SE hash is inside the signed part of the SD, so any change to the SE means signing the SD again.

What SD 12611 needs from the SE:

- a magic that ends in `345`, which CE and SE do but S5 and S4 don't. The patched SD takes any magic;
- a compressed size from 0x430 to 0xF0000, header included;
- the exact size in its header, before padding: the decompressor must use up every byte;
- zero at 0x2C, as anything else means the kernel is still encrypted.

LZX here has a 0x20000 window. The data is a list of blocks: compressed size (2), uncompressed size (2), then the data.
Each block is one 0x8000-byte frame, padded to 16 bits, and the Huffman tables and recent offsets carry over between
frames. CE 1888 also uses LZX's x86 call translation; the tool can read that but never writes it.

SB 10375 and SD 12611 go together: SB 10375 accepts an SD entry point from 0x270, which is SD 12611's. SB 14352 needs
0x300 or more, so it refuses SD 12611.

### SD 12611 POST codes

| Code | Meaning |
|---|---|
| 0x40 | SD started |
| 0x41 | Checking where the SE is |
| 0x42, 0x43 | Copying the SE's header, then checking it |
| 0x44 | Copying the SE |
| 0x45, 0x46, 0x47 | Making the SE's key, setting up RC4, decrypting |
| 0x48, 0x49 | Hashing the SE, then comparing the hash |
| 0x4B | Decompressing |
| 0x52 | Starting the hypervisor |
| 0xB1 | Panic: the SE is at a bad address |
| 0xB2 | Panic: the SE's header is bad |
| 0xB3 | The SE's hash is wrong. The patched SD carries on after this |
| 0xB4 | Panic: decompression failed |

Codes 0x4D to 0x51 and 0xB5 to 0xB7 are for fuses and update slots, which are skipped when shadowbooting.

The signing key is 0x390 bytes, SHA-256 `ccaa61546964ceeabe61a9dd3761264ea08ca80f1aa6b63aba58dbb475825848`. Check the
hash before using it.
