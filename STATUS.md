# Status

## Now (2026-12-28)

The tool builds complete images, and **retail 17559 boots on a console, from the hard drive or from flash.** The hard
drive image that booted was an earlier one. The latest also loads `bootanim.xex`, `launch.xex` and the `.xexp1` and
`.xttp1` patches from there, and has no recorded run yet. The flash image that booted is for consoles with 17559 in
patch slot 2.

- Decompresses a CE, SE, S5 or S4, patches it, and compresses it again
- Takes a kernel that's already decompressed, and skips that step. No image built this way has been run yet
- Keeps the kernel's magic. A CE used to be written as an SE, which is how the 17559 images that booted were built. No
  image with a CE has been run yet
- Builds images with [DD1 kernels](#dd1-kernels), and patches the SD to accept their S5 or S4. None has been run yet
- Patches the SD, updates its SE hash, and signs it when `SB_priv.bin` is there
- Patches the SB with `--patch-sb`
- Reads each finished image back and checks its signatures, SE hash and kernel before writing it

## Next

1. Boot the latest [17559 images](#17559-images), with the files from `flashfs-17559-shadowboot` in `Filesystems\17559`
   on the hard drive.
2. See if a DD1 kernel boots on a DD2 console. It needs its own patches, as the ones for the DD2 kernels don't fit.
3. Maybe compress better. Recompressed kernels are about 8% bigger than the originals. 17489 comes out at 0xCA866, and
   the SD's limit is 0xF0000.

## Decisions

- **LZX** is written in Python, with xenon-bltool as the reference. No native libraries.
- **SB 10375**, not 14352, as it accepts SD 12611 without changing its entry point. How they compare is
  [below](#sb-10375-instead-of-14352).
- **SD 12611**, not 17489, for every kernel. It writes POST codes, where 17489 just stops. How they compare is
  [below](#sd-12611-instead-of-17489).
- **SC**: any validly signed SC is accepted. It doesn't matter which, as HWINIT is skipped when shadowbooting.
- **SB and SD patches** come with the tool as XeBuild format files. The bootloaders and keys don't.
- **No signing key**: with `--patch-sb` the SD is left unsigned, as that SB skips the check. Otherwise it's an error.
- **XeBuild's full patch files** are refused, as they also hold bootloader patches (below).
- **Encrypted kernels** are refused.
- **Decompressed kernels** are detected by their magic, with no option for it. A hypervisor without its kernel is
  refused.
- **The kernel's stage** is written as the kind it came in as. A decompressed kernel becomes a CE for retail, an SE for
  devkit, and an S5 or S4 for DD1.
- **An S4** is only taken as a kernel if its build is 0. A decompressed `EE3E` kernel becomes an S4 before build 1746,
  and an S5 from then on. Only 1640 and 1746 have been seen, so where it changes between them is a guess.

## Checks

Done on 2026-12-28, for decompressed and DD1 kernels:

- 46 unit tests pass on Python 3.13 and 3.15.
- DD1 1640, 1746 and 1838, and DD2 1838, 1888, 12387, 17489, 17559 and 17700 were each built from the compressed and the
  decompressed file, with the same two test patches and the tests' made-up bootloaders. The compressed files keep their
  header, and the decompressed ones give the same stage, apart from 17559's QFE: 0x8000 in the compressed file used, and
  0 in the decompressed one. The [17559 images](#17559-images) have 0 as well.
- Before the kernel's magic was kept, 1839 and 15574 matched as well, and decompressed 6717 and 9199 built. All of them
  were under the SD's size limit.
- The 4BLs of DD1 1746 and 1838, which are S4s too, are refused.
- DD1 1640, 1746 and 1838 also build with the stock SB 10375, SC 17489 and SD 12611, with a made-up 1BL key and an
  unsigned SD. Only the two patches change the SD's code, and the kernels pass its other header checks.

Done on 2026-12-26:

- 41 unit tests pass on Python 3.13 and 3.15.
- Decompression matches xenon-bltool's output byte for byte for kernels 1888, 12387, 15574, 17489 and 17700.
- Compression was checked by decompressing the result with two other decoders. Microsoft's LZX library, in
  Xbox-360-Crypto, was run on 1888, 12387, 17489 and 17700. xenon-bltool was run on 17489, and on patched 17489 and
  1888.
- The images below were read back with Xbox-360-Crypto's own parser. The SC signature, SE hash and kernel were right in
  all of them, and the SD's header follows a stock SB 10375's rules.

| Kernel | Patches | SB | SD signature |
|---|---|---|---|
| SE 17489 | none | stock, signature valid | valid |
| SE 17489 | `17489_XDKBuild/khv_vfuses_flash.bin` | patched | valid |
| SE 17489 | none | patched | none, built without the key |
| SE 17559 | `17559/khv_17559_glitch2m.bin` | patched | valid |
| CE 17559 (retail) | `17559/khv_17559_shadowboot.bin` | stock, signature valid | valid |
| CE 17559 (retail) | `17559/khv_17559_shadowboot.bin` | patched | valid |
| CE 1888 | `1888/khv_1888_vfuses.bin` | patched | valid |

## Bootloaders

Checked on 2026-12-26 with the key and code in Xbox-360-Crypto. SHA-256 is of the file with its nonce (0x10 to 0x1F)
zeroed, as copies differ only there.

| File | Size | Signature | SHA-256 | Found in |
|---|---|---|---|---|
| SB 10375 | 0x4100 | valid (1BL) | `edba20defe5edd2252b836f91d5e72018c56848da40381373c7d0fbfb0329304` | J-Runner (`SB_10375.bin`) |
| SB 10375 | 0x4100 | **invalid** | `fae522511180b097700a144f0a75414f3c9deef5f8bb21af18c8eb2c58c6cb0b` | J-Runner (`SB_10375_dd1.bin`) |
| SB 14352 | 0x40E0 | valid (1BL) | `2bec3162fcd9837892d0dabd9ea0b92697fb16f9b369ad68542756b416d38e8d` | J-Runner, Xbox360-Shadowboot |
| SC 17489 | 0x5BF0 | valid | `370840c7ed1a75919bd4eea45d1a919fe66d70aba7f7d8f865c27a7baf6ab391` | Xbox360-Shadowboot |
| SC 17489 | 0x6540 | valid | `abad14196e1a2738ef8179ae2b814630ac607310ea19b764d40b670bc3463dc9` | J-Runner (`SC_17489.bin`) |
| SC 17489 | 0x6750 | valid | `05f18b73522a63c9fac07559a71a786d050d28113baf9ef4310a5969b20da57b` | J-Runner (`SC_17489_xenon.bin`) |
| SD 12611 | 0x4DE0 | valid | `dc99d50d30c1e8cb974b8fccef17c26de8b3c901964bb39be50b770dc349e6a7` | J-Runner, Xbox-360-Crypto (`Build`) |
| SD 17489 | 0x4F30 | valid | `8ca6e9408b25e60ccd117cbba53bf6d059b171be22f0b0bb483ffbc9dd5ba64c` | J-Runner, Xbox-360-Crypto |
| SD 17489 | 0x5680 | **invalid** | `ab4bf04258e14bb536718b60344fbaa16aad5884f021d58aa9707b6c17bb0e20` | Xbox360-Shadowboot |

- The tool uses the stock SB 10375 and SD 12611, and refuses the other SBs and SDs.
- `SB_10375_dd1.bin` has one word changed, at 0x1348, to carry on after panic 0x9B.
- The 0x5680 SD isn't stock: it's larger and its signature fails.
- The public key in SB 10375 and 14352, at 0x268, matches the SDK key. That's why a stock SB accepts an SD signed with
  it.
- The hash in SD 17489 matches Xbox360-Shadowboot's `se_17489.bin`, which confirms how the SE hash is computed.

## SB 10375 patches

`sb_10375.bin` is built from `src/2BL/10375/sb_shadowboot.S` in xbox360_xebuild_patches.

| Offset | Stock | Patched | What it does |
|---|---|---|---|
| 0x4F8 | `48000D79` | `60000000` | Skips the fuse check routine at 0x1270 |
| 0x1B08 | `409A0014` | `48000014` | Skips the SC signature check |
| 0x1C64 | `4800019D` | `60000000` | Carries on after a bad SD header (panic 0xAB) |
| 0x1D60 | `409A0014` | `48000014` | Skips the SD signature check |

The routine at 0x1270 is where all the fuse row checks are, and only 0x4F8 leads to it, so they need no patches of their
own. SB 10375 accepts SD 12611's header, so 0x1C64 does nothing for this tool's images.

Until 2026-12-26 the tool had its own set instead, ported from SB 14352's. It patched the four fuse row checks as well
(0x1388, 0x13C8, 0x13FC and 0x14B8), and not 0x1C64.

These patches break the SB's own signature, so the console starting the shadowboot must already skip that check.

## SB 10375 instead of 14352

Compared by disassembling both, on 2026-12-26:

- SB 10375 accepts an SD entry point from 0x270, and SB 14352 from 0x300. SD 12611's is 0x270.
- The fuse checks are the same, so a stock SB 10375 runs on the same consoles as a stock SB 14352.
- For CPU versions 0x710900 and up, SB 10375 sets a register at 0x1144 that SB 14352 leaves alone. What that does on
  those CPUs isn't known.
- J-Runner uses SB 10375 for DevGL images on every board from Xenon to Corona. Those are normal boots.

What a stock SB 10375 does with each console's fuses, worked out from the code at 0x1270:

| Console | Line 0 | Line 1 | Result |
|---|---|---|---|
| Devkit | `C0FFFFFFFFFFFFFF` | `0F0F0F0F0F0F0F0F` | passes |
| Zero-fuse | `C000000000000000` | zero | passes |
| Zero-fuse, with line 0 blank too | zero | zero | panic 0x9B |
| Retail | `C0FFFFFFFFFFFFFF` | `...0FF0` or `...F0F0` | panic 0x9F |

Not confirmed on a console yet: which of the two line 0 values a zero-fuse console has.

Any line 1 other than a devkit's fails the same way, which is why test kits need `--patch-sb` too. A devkit also needs
line 2 to be zero, or it's panic 0xA0.

## SD 12611 patches

| Offset | Stock | Patched | What it does |
|---|---|---|---|
| 0xB28 | `409A0028` | `60000000` | Skips the SE magic check (panic 0xB2), so an S5 or S4 can run |
| 0xC68 | `48000259` | `60000000` | Skips the SE hash check (panic 0xB3) |

This is `sd_shadowboot.bin` for 12611 in xbox360_xebuild_patches. The tool updates the hash as well, so that check would
pass without its patch. The SE's size and entry point are still checked, and also panic with 0xB2.

Fuse and update slot patches aren't needed. The SD skips those checks when the shadowboot flag (0x200) is set in its
header, at 0xCB0.

## Retail 17559 when shadowbooting

Worked out on 2026-12-26 from the 17559 hypervisor and the extra SB patches in `mate_17559`. Not tried on a console.

Four things stop retail 17559 from booting normally. All are fixed in xbox360_xebuild_patches'
`khv_17559_shadowboot.S`, so this tool needs no change:

| Problem | Affects | Fix |
|---|---|---|
| Manufacturing mode, as flags 0x2 and 0x8 aren't set (0x7310) | `--patch-sb`, zero-fuse | FlagFixer (0xB510) sets 0xA |
| Panic on devkit and test kit fuses (0xA3F4) | devkit, test kit | `nop` |
| Erases a keyvault with region 0x7FFF (0x77D4) | devkit, test kit | `nop` |
| Drops a test kit's keyvault (0x7744) | test kit | `b 0x7778` |

Fuse line 1 ends in `0F0F` on a devkit and `F00F` on a test kit.

**Flags.** 0x2 means the CPU is secure (fuse line 0 is programmed), and 0x8 that the lockdown value in fuse line 2
matches the SB's. The SB's fuse routine also sets the bootloader flags (header offset 6), which reach the hypervisor
through the SD. The patch at 0x4F8 skips the routine, and blank fuses don't set 0x2 or 0x8. xbox360_xebuild_patches'
`DD1Support.md` has the result on a console: with the flags at 0, 17559 started `MfgBootLauncher.xex`, and setting 0xA
fixed it.

**`mate_17559`** fixes the flags in the SB instead, with new code at 0x4100, a branch to it at 0x3C0, and a larger size
at 0xC. The code replaces the SB's first 8 bytes in memory with magic `CB`, build 16128 and flags 0x21E. Nothing found
in the SB, SD or 17559 hypervisor reads the magic or build from there.

Checked by running the hypervisor's own code for these steps in a small interpreter, before and after:

| Console | Before | After |
|---|---|---|
| Devkit, region 0x7FFF or 0x00FF | panic at 0xA3F4 | normal |
| Test kit, region 0x7FFF or 0x00FF | panic at 0xA3F4 | normal |
| Zero-fuse | manufacturing mode | normal |
| Retail, `--patch-sb` | manufacturing mode | normal |
| Retail, booted from NAND | normal | normal |

- Use `khv_17559_shadowboot.bin`. The other sets don't have these fixes, and `glitch2m` also reads virtual fuses from
  the console's NAND.
- Retail 17559 only comes as an update to 1888, so there's no CE to start from. Give the tool a decompressed 17559
  instead. The images below used a CE made from one with `xenon-bltool compress`.
- The other places that treat a test kit differently don't matter here. The base set already replaces the four
  HvxSecurity functions and `XeKeysConsoleSignatureVerification`.
- A devkit keyvault with bit 2 set at 0x1A needs a valid signature (0x7658), or it's dropped.
- 17489 has the same manufacturing mode check, at 0x7260. `DD1Support.md` says its dashboard probably starts anyway.

### 17559 images

Built on 2026-12-26 into `output/`, which git ignores. Not run yet. Both use retail 17559 and `khv_17559_shadowboot.bin`
(1628 bytes, 73 patches).

| Image | SB | For | SHA-256 |
|---|---|---|---|
| `xboxromw2d.bin` | stock | devkit, zero-fuse | `89fca0409c08c18c29787f64cadd782c10ae8c9023faa1df6f8eaba021c479be` |
| `xboxromtw2d.bin` | patched | test kit, retail | `126df31122c12fde3b2aab90f673e3cfa6d4ab08d315834ac9d5623d1a89000c` |

Everything is loaded from `\Device\Harddisk0\Partition1\Filesystems\17559`. The patches are in
`src/KHV/17559/inc/sysroot_hdd.S` in xbox360_xebuild_patches, apart from the `launch.xex` path, which is in
`khv_17559.S`:

| File | How it's redirected |
|---|---|
| System files | `Phase1Initialization` (0x800612D0) links `\SystemRoot` to the folder |
| `bootanim.xex` | `AniStartBootAnimation` (0x8006174C, 0x80061758) uses the full path, as it runs before the link is made. The disk driver now starts first (0x80061298), as in `hddbootanim` |
| `launch.xex` | Its path (0x8010BFD0) is now `\SystemRoot\launch.xex` |
| `.xexp1` patches | The flag fixer also sets 0x1000 (booted from patch slot 1). `XexpFlashPatch1Descriptor` (0x80170018) now matches files in the folder, and `XexpSelectPatch` (0x8007DA90, code at 0x80060FA0) looks there instead of in `\Device\Flash` |
| `.xttp1` font patches | XAM loads them from `\SystemRoot` when 0x1000 is set |

The folder's string is at 0x80166C40. The `bootanim.xex` path is the same string, so there's one place to change it.

- **The files must be 17559's.** The base set makes `XexpVerifyMinimumVersion` (0x8007AF08) always pass, so the kernel
  loads any version of `xam.xex`.
- **No fallback to flash,** as that would load the wrong version again. Making the link opens the folder, so if the
  folder is missing, `xam.xex` fails to load and the console should show E79. If only `bootanim.xex` is missing, the
  console boots without the animation.
- **Dashlaunch still needs `lhelper.xex` in the NAND.** Its `launch.xex` has `\Device\Flash\lhelper.xex` built in, and
  doesn't start if that file is missing.
- **The `XexpSelectPatch` change covers XAM too.** It registers its own lookups in `\Device\Flash` for `aac` and the
  `nomni` files, whose `.xex` files aren't in flash. Running the patched kernel code in an interpreter gave the folder
  for `ximedic`, `nomni` and `aac`, and left title update paths alone.
- **Don't mix patched files with their patches.** A `.xex` that already has its patch applied won't load next to its
  `.xexp1`.
- **`ximedic.xex` is patched by hand** in the `flashfs-17559-shadowboot` folder, using xextool 6.6. The page and header
  hashes inside it are right. The original and its patch are in the `unpatched` subfolder.
- **`aac.xex` never loads from the folder.** XAM only loads it from the Optional Media Update package
  (`FFFE07DF\00000002`) on the hard drive, then looks for `aac.xexp1`. So `aac.xexp1` has to stay in the folder, and the
  patched `aac.xex` there isn't used.
- **The `nomni` files are the driver for the USB Wireless N adapter.** XAM tries `\SystemRoot`, then `\Device\Nomnil`, a
  volume it uses while the adapter is plugged in. The patches need versions 8912 (`nomni`, `nomnifwm`) and 12905
  (`nomnifwk`), which weren't found on the PC, so they're left as `.xexp1` files.
- **Fonts.** XAM checks each `.xtt`'s signature with the kernel's `XeCryptBnQwBeSigVerify` and a public key from the
  hypervisor (key 0x39). The base set makes that function (0x80111990) always pass, so any font loads. The 17489 devkit
  fonts aren't signed with the retail key, but have the same characters, shapes and widths as the 17559 fonts with their
  patches. They work on a console. XAM ignores an `.xttp1` that was made for a different font.

### 17559 images for consoles already on 17559

Built on 2026-12-26. **The slot 2 version boots on a console** with 17559 in its second patch slot. The slot 1 version
hasn't been run yet. They load everything from `\Device\Flash`, using `khv_17559_shadowboot.bin` without the eight
patches in `sysroot_hdd.S` (1364 bytes, 65 patches). There's one patch set for each patch slot, and they differ by one
instruction in the flag fixer (0xB510).

| Folder in `output/` | Patch set | Flag | Files it uses |
|---|---|---|---|
| `17559_flash` | `khv_17559_shadowboot_flash.bin` | 0x1000, slot 1 | `.xexp1`, `.xttp1` |
| `17559_flash_slot2` | `khv_17559_shadowboot_flash_slot2.bin` | 0x2000, slot 2 | `.xexp2`, `.xttp2` |

| Image | SB | For | SHA-256 |
|---|---|---|---|
| `17559_flash/xboxromw2d.bin` | stock | devkit, zero-fuse | `014eb7d316e176cd6962dc2a745bb536177c4d2d81f41a48e2f6ea4991c563c5` |
| `17559_flash/xboxromtw2d.bin` | patched | test kit, retail | `122819665ff0ea3db70dc7d224aab64dcff6c2ebd3e5602c6ab2b3682f754224` |
| `17559_flash_slot2/xboxromw2d.bin` | stock | devkit, zero-fuse | `afe30d875fece97705004dadce3f62cc1d5f217c225438c1825e73e7646dd92b` |
| `17559_flash_slot2/xboxromtw2d.bin` | patched | test kit, retail | `d2986d0420858d4b424cea07d2366e2dc860d3491d1256c51cce0905fb8e366c` |

- The NAND must have 17559 on it. On another version this will most likely hang after the boot animation, as the first
  console run did.
- The slot must match the NAND's files. With the wrong one the patches are ignored, leaving `aac`, `ximedic` and the
  fonts without them. The other system files are complete, so they don't depend on it.
- The kernel and XAM check 0x1000 before 0x2000, so only one of them can be set.
- `HalpFlagsInitialization` (0x8015C008) reads the header of the slot that isn't in use. `XeKeysSaveSystemUpdate`
  (0x80109DF0) picks where to save an update from the same flag, but only checks for 0x1000.

## SD 12611 instead of 17489

Compared by disassembling both, on 2026-12-26:

- The decompression, RC4, HMAC and hash code is identical, and so are the SE size limits. Any SE that SD 17489 loads,
  SD 12611 loads too.
- xbox360_xebuild_patches' `DD1Support.md` records a patched SD 12611 booting 17489 and 17559 to the dashboard on a DD1
  devkit. That was a normal boot, not a shadowboot.
- SD 17489 copies a block of 1BL keys from 0x1001FD00 to the hypervisor, at 0x16300 in 17489, if there's anything there.
  SD 12611 doesn't. Hypervisor 17489 then reads the keys from the 1BL ROM itself, at 0x40B0. Nothing in the SB, SC or SD
  writes to 0x1001FD00.
- SD 17489 also looks for a device that identifies itself as `HIRD`, and leaves a marker for the hypervisor if it finds
  one. Without the marker, the hypervisor uses defaults, at 0x1E10. What the device is isn't known.

If a newer devkit fails after POST 0x52, the last two are the first things to look at.

## XeBuild patch files

Checked against the 17489 files that come with J-Runner. Each section ends with `0xFFFFFFFF`:

| Type | Sections |
|---|---|
| JTAG | 1BL, CB, CD, kernel |
| Glitch | CB, CD, kernel |
| Addons (`nofcrt.bin` and others) | kernel only, with no `0xFFFFFFFF` at the end |

Applying a whole `patches_*.bin` to the kernel would write the bootloader patches over the hypervisor.

## DD1 kernels

Checked on 2026-12-28, from NAND dumps. The tool builds images with all of these. SD 12611 refuses their magics, so it
has a [patch](#sd-12611-patches) for that. No image with one has been run yet.

| Build | Compressed stage | Hypervisor magic | Size in its header | Kernel at | Decompressed |
|---|---|---|---|---|---|
| 1640 | S4 (`0334`) | `EE3E` | 0x4DC0 | 0x40000 | 0xF0000 |
| 1746 | S5 (`5335`) | `EE3E` | 0x20000 | 0x40000 | 0x150000 |
| 1838 | S5 (`5335`) | `5E3E` | 0x20000 | 0x40000 | 0x150000 |

- The compressed format is the same as an SE's, and all three are under the SD's size limit.
- The S4 and S5 headers of 1640 and 1746 have a build of 0. The hypervisor's header has the right one. The tool uses the
  stage's build for the image's own header, and theirs in flash is 0 too.
- SD 12611 never checks the hypervisor's magic or size, and starts it with the same code as the DD1 1838 S4. The 1640 S3
  does it the same way, but doesn't clear HSPRG1.
- SD 12611 writes the update's lockdown value to 0x14 in the hypervisor's header, where the 1838 S4 uses 0x1C. It's 0
  when shadowbooting. 1838 has data at 0x14, but no DD1 hypervisor was found to read it, and DD2 1838 is the same.
- 1640 reads the RAM size flags differently. With 512MB, later 2BLs set neither flag, which 1640 takes as 256MB.
- The 1746 and 1838 DD1 hypervisors never read the CPU version (PVR).
- xbox360_xebuild_patches' 1838 sets are for the DD2 kernel. At 45 of the 56 patches in `khv_1838_vfuses.bin`, and 44 of
  the 50 in `khv_1838_vfuses_devkit.bin`, the DD1 kernel has different code.
- Whether a DD1 kernel runs on a DD2 console isn't known.

## Existing ROMs

Decrypted on 2026-12-26 to check the image reference in AGENTS.md. In the two in the table, the keys, SE hash and SD
signature work out as described there. None is known to boot.

| ROM | SB | SC | SD | SE |
|---|---|---|---|---|
| Xbox360-Shadowboot's `xboxromw2d-17489.bin` | 14352, stock | 17489, 0x6540 | 17489, 0x4FC0 | 17489 |
| Xbox-360-Crypto's `Build/xboxromw2d.bin` | 14352, patched | 17489, 0x5BF0 | 17489, 0x56F0 | 17559 |

Both SDs are larger than the stock 0x4F30 one, so they've been modified and signed again.

`mate_17559`'s `xboxrom_17559.bin` is a friend's ROM with the same SB and SD as this tool:

- **SB 10375**, at 0x80: skips the fuse routine (0x4F8) and the SD signature check (0x1D58), and sets the
  [flags](#retail-17559-when-shadowbooting).
- **SC 17489**, 0x5BF0, stock.
- **SD 12611**: skips the SE hash check (0xC50). It isn't signed, and its SE hash wasn't updated.
- **SE**: the retail 17559 kernel, with 58 patches.
- `sb_10375.bin` and `sd_12611.bin` in its `Build` folder are already patched, so this tool refuses them.

The tool's flash header is laid out like the one in Xbox360-Shadowboot's `xboxromw2d-ninja.bin`: the SB at 0x1000, and
no copyright text.

## Console runs

| Date | Image | Result |
|---|---|---|
| 2026-12-26 | Retail 17559 with 65 patches, `\SystemRoot` on the NAND. Which of the two images, and which console, wasn't noted | Played the boot animation, then hung |
| 2026-12-26 | Retail 17559 with 67 patches, `\SystemRoot` in `Filesystems\17559` on the hard drive. Image and console not noted | **Booted to the dashboard** |
| 2026-12-26 | Retail 17559 with the 17489 devkit fonts in place of its own. Image and console not noted | **The fonts work** |
| 2026-12-26 | Retail 17559 from flash, slot 2 set (65 patches), on a console with 17559 in patch slot 2. Which of the two images wasn't noted | **Boots fine** |

So the SB, SD, hypervisor and kernel all work. The first run most likely hung because the kernel loaded the NAND's
`xam.xex`, from another version: the redirect was the only change between the two.
