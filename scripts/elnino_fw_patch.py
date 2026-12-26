#!/usr/bin/env python3
# YouTube Max'd - add PS5 firmware 14.00-14.42 (ElNino) kernel offsets to the
# pinned PS5 Payload SDK before the Lapy helper and app are linked.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later
"""Inject the firmware 14.x kernel-offset case into an SDK's crt/kernel.c.

The pinned public SDK (v0.42) resolves KERNEL_ADDRESS_* per firmware in
crt/kernel.c and returns -ENOSYS for anything past 13.60. On ElNino firmware
(14.00-14.42) the Lapy elevation payload then gets no kernel read/write, so
/data elevation fails and the app refuses to start. ps5-payload-dev/sdk master
adds one shared case block for 14.00/14.10/14.20/14.22/14.23/14.40/14.42; the
offset values below are copied verbatim from it
(commit dfcd88c, "Added 14.42 Support").

This edit is applied to the SDK checkout at build time rather than repinning the
SDK archive, so every existing archive pin and SHA-256 in the source
distribution is unchanged. crt/kernel.c is compiled into crt1.o (which embeds
kernel.o), so the SDK's crt is rebuilt and reinstalled into target/lib after the
edit. The step is idempotent: a kernel.c that already carries the 14.x case is
left untouched.
"""

import argparse
import subprocess
import sys
from pathlib import Path

# The anchor is the one-and-only switch default in crt/kernel.c; the 14.x block
# is inserted immediately before it. Keep the trailing newline layout identical
# to the surrounding cases so the file still compiles with -Werror.
ANCHOR = "  default:\n    return -ENOSYS;"

FW14_BLOCK = """  case 0x14000000:
  case 0x14100000:
  case 0x14200000:
  case 0x14220000:
  case 0x14230000:
  case 0x14400000:
  case 0x14420000:
    KERNEL_ADDRESS_TEXT_BASE        = KERNEL_ADDRESS_DATA_BASE - 0x0CE0000;
    KERNEL_ADDRESS_ALLPROC          = KERNEL_ADDRESS_DATA_BASE + 0x28D9EA0;
    KERNEL_ADDRESS_SECURITY_FLAGS   = KERNEL_ADDRESS_DATA_BASE + 0x0DA4064;
    KERNEL_ADDRESS_ROOTVNODE        = KERNEL_ADDRESS_DATA_BASE + 0x315B510;
    KERNEL_ADDRESS_BUS_DATA_DEVICES = KERNEL_ADDRESS_DATA_BASE + 0x20A8878;
    KERNEL_OFFSET_VMSPACE_P_ROOT    = 0x1d0;
    KERNEL_OFFSET_VMSPACE_VM_PMAP   = 0x2e8;
    break;

"""

# Proof the SDK we are patching is the one these offsets were taken against: it
# must carry the 13.60 case and must not already stop earlier than expected.
REQUIRED_13_60 = "case 0x13600000:"


def patch_kernel_source(kernel_c: Path) -> bool:
    """Add the 14.x case to crt/kernel.c. Returns True if the file was changed."""
    text = kernel_c.read_text()
    if "case 0x14000000:" in text:
        return False
    if REQUIRED_13_60 not in text:
        raise RuntimeError(
            f"{kernel_c}: no firmware 13.60 case; this is not the expected SDK, "
            "refusing to guess 14.x offsets")
    if text.count(ANCHOR) != 1:
        raise RuntimeError(
            f"{kernel_c}: expected exactly one switch default to anchor on, "
            f"found {text.count(ANCHOR)}")
    kernel_c.write_text(text.replace(ANCHOR, FW14_BLOCK + ANCHOR, 1))
    return True


def rebuild_crt(sdk: Path) -> None:
    """Rebuild crt1.o from the patched source and reinstall it into target/lib.

    Uses the SDK's own crt Makefile and toolchain; runs on the Linux/WSL build
    host where clang/llvm are present.
    """
    crt = sdk / "crt"
    subprocess.run(["make", "-C", str(crt), "clean"], check=True)
    subprocess.run(["make", "-C", str(crt), "install", f"DESTDIR={sdk}"], check=True)


def apply(sdk: Path, rebuild: bool = True) -> bool:
    sdk = Path(sdk)
    kernel_c = sdk / "crt" / "kernel.c"
    if not kernel_c.is_file():
        raise RuntimeError(f"{kernel_c} not found; is {sdk} a PS5 Payload SDK root?")
    changed = patch_kernel_source(kernel_c)
    if not changed:
        verb = "already carries 14.x offsets"
    elif rebuild:
        rebuild_crt(sdk)
        verb = "patched kernel.c and rebuilt crt1.o"
    else:
        verb = "patched kernel.c (crt not rebuilt)"
    print(f"ElNino 14.00-14.42 offsets: {sdk} {verb}")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path, help="PS5 Payload SDK root (contains crt/kernel.c)")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="edit the source only; do not rebuild/reinstall crt1.o")
    args = parser.parse_args()
    apply(args.sdk, rebuild=not args.no_rebuild)
    return 0


if __name__ == "__main__":
    sys.exit(main())
