#!/usr/bin/env python3
# YouTube Max'd - add PS5 firmware 14.00-14.42 (ElNino) kernel offsets to the
# pinned PS5 Payload SDK before the Lapy helper and app are linked.
# Copyright (C) 2026 BlackBearReloaded
# SPDX-License-Identifier: GPL-3.0-or-later
"""Give an SDK the firmware 14.x per-firmware address table it is missing.

The pinned public SDK (v0.42) only knows firmware offsets up to 13.60 in
crt/kernel.c; past that it returns -ENOSYS, so the Lapy filesystem helper cannot
run on ElNino firmware (14.00-14.42) and the app stops at startup. Upstream
master adds one shared case block for 14.00/14.10/14.20/14.22/14.23/14.40/14.42;
the values below are copied verbatim from it (commit dfcd88c).

The SDK ships in two layouts:
  * source tree  - crt/kernel.c is present: patch it and rebuild crt1.o in place.
  * prebuilt zip - only target/lib/crt1.o is present (no crt source): fetch the
    matching SDK source, patch its kernel.c, build crt1.o, and overwrite the
    prebuilt object.
Either way the SDK archive pins/SHA-256s in the source distribution are
unchanged; this runs against the installed SDK at build time and is idempotent.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

# Pinned SDK source, matching runtime-sources/SOURCES.json ("PS5-Payload-SDK").
SDK_SRC_VERSION = "v0.42"
SDK_SRC_URL = f"https://github.com/ps5-payload-dev/sdk/archive/refs/tags/{SDK_SRC_VERSION}.tar.gz"
SDK_SRC_SHA256 = "83bd06b5ca578b1d8bdeb1f4e9dcfe798a19a6f9fd31abc24801ea8859e113e0"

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

REQUIRED_13_60 = "case 0x13600000:"


def patch_kernel_source(kernel_c: Path) -> bool:
    """Add the 14.x case to a crt/kernel.c. Returns True if it was changed."""
    text = kernel_c.read_text()
    if "case 0x14000000:" in text:
        return False
    if REQUIRED_13_60 not in text:
        raise RuntimeError(
            f"{kernel_c}: no firmware 13.60 case; unexpected SDK, refusing to guess 14.x offsets")
    if text.count(ANCHOR) != 1:
        raise RuntimeError(
            f"{kernel_c}: expected one switch default to anchor on, found {text.count(ANCHOR)}")
    kernel_c.write_text(text.replace(ANCHOR, FW14_BLOCK + ANCHOR, 1))
    return True


def _make_crt(crt_dir: Path) -> Path:
    """Build crt1.o in crt_dir using the SDK's own crt Makefile. Returns its path."""
    subprocess.run(["make", "-C", str(crt_dir), "clean"], check=True)
    subprocess.run(["make", "-C", str(crt_dir), "crt1.o"], check=True)
    crt1 = crt_dir / "crt1.o"
    if not crt1.is_file():
        raise RuntimeError(f"crt build did not produce {crt1}")
    return crt1


def _rebuild_in_place(sdk: Path) -> None:
    """Rebuild and reinstall crt1.o from the SDK's own crt source tree."""
    crt1 = _make_crt(sdk / "crt")
    lib = sdk / "target" / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    shutil.copy2(crt1, lib / "crt1.o")


def _download(url: str, dest: Path, expected_sha: str) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "youtube-maxd-build"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha:
        raise RuntimeError(f"{url}: SHA-256 {actual}, expected {expected_sha}")
    dest.write_bytes(data)


def _build_from_source(sdk: Path) -> None:
    """Prebuilt SDK: fetch source, patch kernel.c, build crt1.o, overwrite the object."""
    lib = sdk / "target" / "lib"
    crt1_dest = lib / "crt1.o"
    if not crt1_dest.is_file():
        raise RuntimeError(f"{crt1_dest} not found; {sdk} is not a PS5 Payload SDK root")
    with tempfile.TemporaryDirectory(prefix="elnino-sdk-src-") as tmp:
        tmp = Path(tmp)
        tarball = tmp / "sdk-src.tar.gz"
        _download(SDK_SRC_URL, tarball, SDK_SRC_SHA256)
        with tarfile.open(tarball) as archive:
            archive.extractall(tmp, filter="data")
        roots = [p for p in tmp.glob("sdk-*") if (p / "crt" / "kernel.c").is_file()]
        if not roots:
            raise RuntimeError("SDK source tarball has no crt/kernel.c")
        src = roots[0]
        if not patch_kernel_source(src / "crt" / "kernel.c"):
            raise RuntimeError("SDK source already carried 14.x offsets unexpectedly")
        crt1 = _make_crt(src / "crt")
        shutil.copy2(crt1, crt1_dest)


def apply(sdk, rebuild: bool = True) -> bool:
    sdk = Path(sdk)
    kernel_c = sdk / "crt" / "kernel.c"
    stamp = sdk / "target" / "lib" / ".elnino14x"
    if stamp.is_file():
        print(f"ElNino 14.00-14.42 offsets: {sdk} already carries 14.x offsets")
        return False
    if kernel_c.is_file():
        changed = patch_kernel_source(kernel_c)
        if changed and rebuild:
            _rebuild_in_place(sdk)
        where = "patched kernel.c and rebuilt crt1.o" if (changed and rebuild) \
            else "patched kernel.c (crt not rebuilt)" if changed \
            else "already carries 14.x offsets"
    else:
        if not rebuild:
            print(f"ElNino 14.00-14.42 offsets: {sdk} prebuilt SDK; --no-rebuild, nothing done")
            return False
        _build_from_source(sdk)
        where = "prebuilt SDK: rebuilt crt1.o from patched source"
    if rebuild and (stamp.parent.is_dir()):
        stamp.write_text("elnino 14.00-14.42\n")
    print(f"ElNino 14.00-14.42 offsets: {sdk} {where}")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sdk", type=Path, help="PS5 Payload SDK root")
    parser.add_argument("--no-rebuild", action="store_true",
                        help="edit source only; do not build/overwrite crt1.o")
    args = parser.parse_args()
    apply(args.sdk, rebuild=not args.no_rebuild)
    return 0


if __name__ == "__main__":
    sys.exit(main())
