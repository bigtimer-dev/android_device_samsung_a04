#!/usr/bin/env python3
"""
Samsung Galaxy A04 (SM-A045M, binary rev H / Fused 17) Odin image packer & verifier.

Supports:
  1. pack-boot  : Wraps a custom boot.img or recovery.img with Samsung's stock
                  SEANDROIDENFORCE + SignerVer02 trailer, stock AVB0 block, and
                  updated AVBf footer (matching the verified layout of Magisk's
                  patched boot.img), optionally creating an Odin .tar archive.
  2. pack-super : Builds a Samsung-compatible dynamic super.img using lpmake,
                  preserves stock block 0 (SignerVer02), and writes an Odin-safe
                  Android sparse image using only RAW (<=64 MiB) and DONT_CARE
                  (zero-run skipping, never FILL 0xCAC2) chunks, then verifies
                  every non-empty partition via lpunpack + SHA-256.
  3. verify     : Audits a boot/recovery/super image for Samsung Odin compatibility.
"""

import argparse
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

BLK = 4096
MAX_RAW_BLOCKS = (64 * 1024 * 1024) // BLK  # 64 MiB max RAW chunk for Odin
SPARSE_MAGIC = 0xED26FF3A
CHUNK_RAW = 0xCAC1
CHUNK_FILL = 0xCAC2
CHUNK_DONT_CARE = 0xCAC3

SUPER_DEVICE_SIZE = 7029653504
SUPER_GROUP_NAME = "main"
SUPER_GROUP_SIZE = 7025459200
SUPER_METADATA_SIZE = 65536
SUPER_METADATA_SLOTS = 2

BOOT_PART_SIZE = 33554432      # 32 MiB
RECOVERY_PART_SIZE = 38797312  # 37 MiB


def align_up(val: int, align: int) -> int:
    return (val + align - 1) // align * align


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def extract_stock_boot_trailer(stock_path: Path):
    """Extract (part_size, se_signer_528, avb0_blob) from a stock Samsung boot/recovery image."""
    data = stock_path.read_bytes()
    part_size = len(data)
    se_idx = data.find(b"SEANDROIDENFORCE")
    if se_idx == -1:
        raise ValueError(f"SEANDROIDENFORCE not found in {stock_path}")
    se_block = data[se_idx : se_idx + 528]
    if b"SignerVer02" not in se_block:
        raise ValueError(f"SignerVer02 not found after SEANDROIDENFORCE in {stock_path}")

    avbf_idx = part_size - 64
    if data[avbf_idx : avbf_idx + 4] != b"AVBf":
        raise ValueError(f"AVBf footer not found at end of {stock_path}")
    magic, vmaj, vmin, orig_size, vb_off, vb_size = struct.unpack(
        ">4sIIQQQ", data[avbf_idx : avbf_idx + 36]
    )
    avb0_blob = data[vb_off : vb_off + vb_size]
    if avb0_blob[:4] != b"AVB0":
        raise ValueError(f"AVB0 magic not found at offset {vb_off} in {stock_path}")
    return part_size, se_block, avb0_blob, (vmaj, vmin)


def cmd_pack_boot(args):
    in_path = Path(args.input).resolve()
    stock_path = Path(args.stock).resolve()
    out_path = Path(args.output).resolve()

    part_size, se_block, avb0_blob, (vmaj, vmin) = extract_stock_boot_trailer(stock_path)
    if args.part_size:
        part_size = args.part_size

    raw = in_path.read_bytes()
    if raw[:8] != b"ANDROID!":
        raise ValueError(f"{in_path} does not start with ANDROID! boot magic")

    # Strip any pre-existing SEANDROIDENFORCE or AVB footer if repacking an existing image
    existing_se = raw.find(b"SEANDROIDENFORCE")
    if existing_se != -1:
        raw = raw[:existing_se]
    elif len(raw) >= 64 and raw[-64:-60] == b"AVBf":
        _, _, _, orig_sz, _, _ = struct.unpack(">4sIIQQQ", raw[-64:-28])
        raw = raw[:orig_sz]

    # Align raw payload to 4096 bytes before SEANDROIDENFORCE (matches stock/Magisk layout)
    se_off = align_up(len(raw), BLK)
    orig_size = se_off + len(se_block)
    vb_off = align_up(orig_size, BLK)
    vb_size = len(avb0_blob)

    if vb_off + vb_size + 64 > part_size:
        raise ValueError(
            f"Image too large for partition: need {vb_off + vb_size + 64} B > {part_size} B"
        )

    out_buf = bytearray(part_size)
    out_buf[0 : len(raw)] = raw
    out_buf[se_off : se_off + len(se_block)] = se_block
    out_buf[vb_off : vb_off + vb_size] = avb0_blob

    footer = struct.pack(
        ">4sIIQQQ28s", b"AVBf", vmaj, vmin, orig_size, vb_off, vb_size, b"\x00" * 28
    )
    out_buf[part_size - 64 : part_size] = footer

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_buf)
    print(
        f"[OK] Packed {out_path} ({part_size} B): payload={len(raw)} B, "
        f"SEANDROIDENFORCE@{se_off}, AVB0@{vb_off} ({vb_size} B)"
    )

    if args.tar:
        tar_path = Path(args.tar).resolve()
        member_name = args.tar_name or out_path.name
        with tarfile.open(tar_path, "w", format=tarfile.USTAR_FORMAT) as tf:
            tf.add(out_path, arcname=member_name)
        print(f"[OK] Created Odin archive {tar_path} (member: {member_name})")


def extract_stock_super_block0(stock_super: Path) -> bytes:
    with open(stock_super, "rb") as f:
        hdr = f.read(28)
        magic, maj, minv, fhs, chs, blksz, tblks, tchunks, csum = struct.unpack(
            "<IHHHHIIII", hdr
        )
        if magic == SPARSE_MAGIC:
            f.seek(fhs)
            ctype, _, cblks, totalsz = struct.unpack("<HHII", f.read(12))
            if ctype != CHUNK_RAW or cblks < 1:
                raise ValueError("First sparse chunk of stock super is not RAW")
            blk0 = f.read(BLK)
        else:
            f.seek(0)
            blk0 = f.read(BLK)
    if b"SignerVer02" not in blk0:
        raise ValueError(f"SignerVer02 not found in block 0 of {stock_super}")
    return blk0


def raw_to_odin_sparse(raw_path: Path, out_path: Path, data_end_blk: int, total_blks: int):
    """
    Convert raw super.img to Odin-safe Android sparse image using ONLY RAW (<=64 MiB)
    and DONT_CARE chunks (skipping all-zero 4 KiB blocks, never emitting FILL 0xCAC2).
    """
    zero_blk = b"\x00" * BLK
    # Pass 1: scan up to data_end_blk to build (type, start_blk, count) runs
    runs = []  # list of ('raw'|'dc', start_blk, count)
    scan_chunk_blks = 1024  # 4 MiB read buffer

    with open(raw_path, "rb") as fi:
        cur_blk = 0
        while cur_blk < data_end_blk:
            to_read = min(scan_chunk_blks, data_end_blk - cur_blk)
            buf = fi.read(to_read * BLK)
            mv = memoryview(buf)
            for i in range(to_read):
                b = mv[i * BLK : (i + 1) * BLK]
                # Keep block 0..255 (Samsung header + LP metadata) strictly RAW
                is_zero = (cur_blk + i >= 256) and (b == zero_blk)
                kind = "dc" if is_zero else "raw"
                if runs and runs[-1][0] == kind and (
                    kind == "dc" or runs[-1][2] < MAX_RAW_BLOCKS
                ):
                    runs[-1] = (kind, runs[-1][1], runs[-1][2] + 1)
                else:
                    runs.append((kind, cur_blk + i, 1))
            cur_blk += to_read

    if data_end_blk < total_blks:
        if runs and runs[-1][0] == "dc":
            runs[-1] = ("dc", runs[-1][1], runs[-1][2] + (total_blks - data_end_blk))
        else:
            runs.append(("dc", data_end_blk, total_blks - data_end_blk))

    raw_blks = sum(n for k, _, n in runs if k == "raw")
    dc_blks = sum(n for k, _, n in runs if k == "dc")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(raw_path, "rb") as fi, open(out_path, "wb") as fo:
        fo.write(
            struct.pack(
                "<IHHHHIIII",
                SPARSE_MAGIC,
                1,
                0,
                28,
                12,
                BLK,
                total_blks,
                len(runs),
                0,
            )
        )
        for kind, start, count in runs:
            if kind == "raw":
                fo.write(struct.pack("<HHII", CHUNK_RAW, 0, count, 12 + count * BLK))
                fi.seek(start * BLK)
                remaining = count * BLK
                while remaining > 0:
                    data = fi.read(min(remaining, 16 * 1024 * 1024))
                    fo.write(data)
                    remaining -= len(data)
            else:
                fo.write(struct.pack("<HHII", CHUNK_DONT_CARE, 0, count, 12))

    print(
        f"[OK] Wrote Odin sparse super {out_path} ({out_path.stat().st_size / 1e9:.2f} GB): "
        f"chunks={len(runs)} (RAW={raw_blks * BLK / 1e9:.2f} GB, DONT_CARE={dc_blks * BLK / 1e9:.2f} GB)"
    )


def cmd_pack_super(args):
    stock_super = Path(args.stock_super).resolve()
    out_path = Path(args.output).resolve()
    blk0 = extract_stock_super_block0(stock_super)

    part_specs = []
    total_part_bytes = 0
    for spec in args.partition:
        if "=" in spec:
            name, img_str = spec.split("=", 1)
            img_path = Path(img_str).resolve()
            if not img_path.exists():
                raise FileNotFoundError(f"Partition image not found: {img_path}")
            sz = img_path.stat().st_size
            part_specs.append((name, img_path, sz))
            total_part_bytes += sz
        else:
            part_specs.append((spec, None, 0))

    if total_part_bytes > SUPER_GROUP_SIZE:
        raise ValueError(
            f"Total partition bytes ({total_part_bytes}) exceed main group limit ({SUPER_GROUP_SIZE})"
        )

    tmpdir = Path(tempfile.mkdtemp(prefix="a04-super-", dir=str(out_path.parent)))
    try:
        raw_super = tmpdir / "super.raw"
        cmd = [
            "lpmake",
            "--metadata-size", str(SUPER_METADATA_SIZE),
            "--super-name", "super",
            "--metadata-slots", str(SUPER_METADATA_SLOTS),
            "--device", f"super:{SUPER_DEVICE_SIZE}",
            "--group", f"{SUPER_GROUP_NAME}:{SUPER_GROUP_SIZE}",
        ]
        for name, img_path, sz in part_specs:
            cmd += ["--partition", f"{name}:readonly:{sz}:{SUPER_GROUP_NAME}"]
            if img_path is not None and sz > 0:
                cmd += ["--image", f"{name}={img_path}"]
        cmd += ["--output", str(raw_super)]

        print("[INFO] Running lpmake...")
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            sys.stderr.write(res.stdout + res.stderr)
            raise RuntimeError(f"lpmake failed with exit code {res.returncode}")

        # Inject Samsung SignerVer02 block 0
        with open(raw_super, "r+b") as f:
            f.seek(0)
            f.write(blk0)

        # Compute data_end from lpdump
        lp = subprocess.run(
            ["lpdump", str(raw_super)], capture_output=True, text=True, check=True
        ).stdout
        ends = [
            (int(b) - int(a) + 1 + int(c)) * 512
            for a, b, c in re.findall(r"(\d+) \.\. (\d+) linear super (\d+)", lp)
        ]
        if not ends:
            raise RuntimeError("No extents found in lpdump output")
        data_end_blk = (max(ends) + BLK - 1) // BLK
        total_blks = raw_super.stat().st_size // BLK

        # Verify round-trip via lpunpack BEFORE sparsing
        if not args.skip_verify:
            chk_dir = tmpdir / "chk"
            chk_dir.mkdir()
            for name, img_path, sz in part_specs:
                if img_path is not None and sz > 0:
                    subprocess.run(
                        ["lpunpack", "-p", name, str(raw_super), str(chk_dir)],
                        check=True,
                        stdout=subprocess.DEVNULL,
                    )
                    unpacked = chk_dir / f"{name}.img"
                    if sha256_file(unpacked) != sha256_file(img_path):
                        raise RuntimeError(f"Round-trip SHA-256 mismatch on partition {name}")
                    unpacked.unlink()
                    print(f"[OK] Verified partition '{name}' ({sz / 1e6:.1f} MB) SHA-256")

        raw_to_odin_sparse(raw_super, out_path, data_end_blk, total_blks)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def cmd_verify(args):
    p = Path(args.input).resolve()
    with open(p, "rb") as f:
        head = f.read(28)
    magic = struct.unpack("<I", head[:4])[0]
    if magic == SPARSE_MAGIC:
        _, maj, minv, fhs, chs, blksz, tblks, tchunks, _ = struct.unpack("<IHHHHIIII", head)
        counts = {}
        max_raw = 0
        blk0 = None
        with open(p, "rb") as f:
            f.seek(fhs)
            for idx in range(tchunks):
                ctype, _, cblks, totalsz = struct.unpack("<HHII", f.read(12))
                counts[hex(ctype)] = counts.get(hex(ctype), 0) + 1
                if ctype == CHUNK_RAW:
                    max_raw = max(max_raw, cblks * blksz)
                    if idx == 0:
                        blk0 = f.read(blksz)
                        f.seek(totalsz - 12 - blksz, 1)
                    else:
                        f.seek(totalsz - 12, 1)
                else:
                    f.seek(totalsz - 12, 1)
        has_signer = blk0 is not None and b"SignerVer02" in blk0
        has_fill = hex(CHUNK_FILL) in counts
        print(f"Type       : Android Sparse Image ({p.name})")
        print(f"Total blks : {tblks} ({tblks * blksz} B), chunks={tchunks}, types={counts}")
        print(f"Max RAW    : {max_raw / (1024 * 1024):.1f} MiB (limit 64.0 MiB)")
        print(f"SignerVer02: {'OK' if has_signer else 'MISSING!'}")
        print(f"No FILL    : {'OK' if not has_fill else 'FAIL (0xCAC2 present!)'}")
        if not has_signer or has_fill or max_raw > 64 * 1024 * 1024:
            sys.exit(1)
    elif head[:8] == b"ANDROID!":
        data = p.read_bytes()
        se = data.find(b"SEANDROIDENFORCE")
        avb0 = data.find(b"AVB0")
        avbf = len(data) - 64
        has_avbf = data[avbf : avbf + 4] == b"AVBf"
        has_signer = se != -1 and b"SignerVer02" in data[se : se + 528]
        print(f"Type       : Android Boot/Recovery Image ({p.name}, {len(data)} B)")
        print(f"SEANDROID  : {'@' + str(se) if se != -1 else 'MISSING!'}")
        print(f"SignerVer02: {'OK' if has_signer else 'MISSING!'}")
        print(f"AVB0       : {'@' + str(avb0) if avb0 != -1 else 'MISSING!'}")
        print(f"AVBf       : {'OK @' + str(avbf) if has_avbf else 'MISSING!'}")
        if not (has_signer and avb0 != -1 and has_avbf):
            sys.exit(1)
    else:
        print(f"Unknown image format: {head[:16]!r}", file=sys.stderr)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(description="Samsung A04 (SM-A045M) Odin packer & verifier")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("pack-boot", help="Wrap boot.img/recovery.img with Samsung SignerVer02 + AVB trailer")
    pb.add_argument("-i", "--input", required=True, help="Input raw boot.img or recovery.img")
    pb.add_argument("-s", "--stock", required=True, help="Matching stock boot.img or recovery.img")
    pb.add_argument("-o", "--output", required=True, help="Output Odin-ready image")
    pb.add_argument("--part-size", type=int, default=0, help="Override partition size in bytes")
    pb.add_argument("--tar", help="Optional Odin .tar output path")
    pb.add_argument("--tar-name", help="Filename inside .tar (default: output basename)")
    pb.set_defaults(func=cmd_pack_boot)

    ps = sub.add_parser("pack-super", help="Build Odin-safe Samsung super.img")
    ps.add_argument("--stock-super", required=True, help="Stock super.img for block 0 SignerVer02")
    ps.add_argument("-p", "--partition", action="append", required=True,
                    help="Partition spec: name=path.img OR name (for 0-byte empty logical partition)")
    ps.add_argument("-o", "--output", required=True, help="Output sparse super.img")
    ps.add_argument("--skip-verify", action="store_true", help="Skip lpunpack SHA-256 verification")
    ps.set_defaults(func=cmd_pack_super)

    pv = sub.add_parser("verify", help="Verify Samsung Odin compatibility of boot/recovery/super image")
    pv.add_argument("input", help="Image to verify")
    pv.set_defaults(func=cmd_verify)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
