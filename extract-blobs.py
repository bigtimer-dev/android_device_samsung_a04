#!/usr/bin/env python3
"""
Extract curated proprietary vendor/odm blobs from stock SM-A045M dump
(/home/bigtimer-dev/Work/a04-rom/extract) into vendor/samsung/a04 and generate:
  - device/samsung/a04/proprietary-files.txt
  - vendor/samsung/a04/Android.bp       (cc_prebuilt_library_shared + prebuilt_root)
  - vendor/samsung/a04/a04-vendor.mk    (PRODUCT_PACKAGES + PRODUCT_COPY_FILES)
  - vendor/samsung/a04/BoardConfigVendor.mk
"""

import argparse
import os
import re
import shutil
from collections import defaultdict
from pathlib import Path

EXCLUDE_PATTERNS = [
    # Auto-generated or owned by device tree / build system
    r"^vendor/build\.prop$",
    r"^vendor/default\.prop$",
    r"^vendor/ro\.prop$",
    r"^vendor/rw\.prop$",
    r"^vendor/recovery-from-boot\.p$",
    r"^vendor/odm_dlkm(/|$)",
    r"^vendor/vendor_dlkm(/|$)",
    r"^vendor/etc/fstab\.mt6765$",
    r"^vendor/etc/selinux(/|$)",
    r"^vendor/etc/vintf/manifest\.xml$",
    r"^vendor/etc/vintf/compatibility_matrix\.xml$",
    r"^vendor/etc/(linker\.config\.pb|NOTICE\.xml\.gz|fs_config_dirs|fs_config_files|group|passwd)$",
    r"^odm/etc/(build\.prop|NOTICE\.xml\.gz|fs_config_dirs|fs_config_files|group|passwd)$",
    r"^odm/etc/selinux(/|$)",
    # Samsung OneUI overlays & test assets (replaced by clean LineageOS overlays)
    r"^vendor/overlay(/|$)",
    r"^vendor/app(/|$)",
    r"^vendor/res(/|$)",
    # Samsung Knox / KG / Vaultkeeper / Engmode daemon / Face biometric bloat
    # (keep libengmode_client.so — required by Samsung RIL libsec-ril.so)
    r"vaultkeeper",
    r"^vendor/(bin|etc/init)/.*engmode",
    r"engmode_manifest\.xml$",
    r"libengmode_server\.so$",
    r"tlc\.kg",
    r"biometrics\.face",
    r"^vendor/apex/com\.samsung\.android\.biometrics\.face",
    # Stock recovery auto-reflash script
    r"^vendor/etc/init/vendor_flash_recovery\.rc$",
    r"^vendor/bin/install-recovery\.sh$",
    # MTK factory/meta test-only init scripts (contain deprecated/non-AOSP keywords)
    r"^vendor/etc/init/hw/(factory|meta)_init.*\.rc$",
    # Crash-looping / redundant vendor services disabled during bring-up
    # (Samsung software C2 conflicts with AOSP media.swcodec; AEE/emservice/PQ/factoryInterface not needed)
    r"^vendor/etc/init/(aee_aedv|aee_aedv64|emservice|factorybsp_service_mtk|samsung\.software\.media\.c2@1\.0-service|vendor\.mediatek\.hardware\.pq@2\.2-service)\.rc$",
    r"^vendor/etc/vintf/manifest/sec_c2_manifest_default0_1_2\.xml$",
    # Standard AOSP vendor shell/utilities built natively by LineageOS
    r"^vendor/bin/(toybox_vendor|toolbox|sh|awk|dumpsys|logwrapper|vndservice|vndservicemanager|boringssl_self_test32|boringssl_self_test64|checkpoint_gc|iw|ip|iptables|ip6tables)$",
    r"^vendor/etc/init/(vndservicemanager|boringssl_self_test)\.rc$",
    # Standard AOSP vendor shared libraries already built from source by LineageOS 22.2
    r"^vendor/lib(64)?/(android\.hardware\.radio@1\.[01]|libbinderdebug|libeffects|libeffectsconfig|libnbaio_mono|librilutils)\.so$",
    r"^vendor/lib(64)?/hw/(audio\.primary\.default|audio\.r_submix\.default|gralloc\.default|local_time\.default|power\.default|vibrator\.default)\.so$",
    r"^vendor/lib(64)?/mediacas/libclearkeycasplugin\.so$",
    r"^vendor/lib(64)?/mediadrm/libdrmclearkeyplugin\.so$",
    r"^vendor/lib(64)?/soundfx/(libaudiopreprocessing|libbundlewrapper|libdownmix|libdynproc|libeffectproxy|libhapticgenerator|libldnhncr|libreverbwrapper|libvisualizer)\.so$",
    # Glob characters disallowed by Soong
    r"[\[\]\*\?\{\}]",
]

EXCLUDE_RE = [re.compile(p) for p in EXCLUDE_PATTERNS]


def should_exclude(rel: str) -> bool:
    return any(rx.search(rel) for rx in EXCLUDE_RE)


def sanitize_mod_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._@-]", "_", s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/home/bigtimer-dev/Work/a04-rom/extract",
                    help="Extracted stock partition root containing vendor/ and odm/")
    ap.add_argument("--vndk31", default="/home/bigtimer-dev/Work/a04-lineage/vndk31-extract",
                    help="Extracted stock com.android.vndk.v31.apex root containing lib/ and lib64/")
    ap.add_argument("--device-dir", default="/home/bigtimer-dev/Work/a04-lineage/device/samsung/a04")
    ap.add_argument("--vendor-dir", default="/home/bigtimer-dev/Work/a04-lineage/vendor/samsung/a04")
    args = ap.parse_args()

    src_root = Path(args.src).resolve()
    dev_dir = Path(args.device_dir).resolve()
    ven_dir = Path(args.vendor_dir).resolve()
    prop_root = ven_dir / "proprietary"

    if prop_root.exists():
        shutil.rmtree(prop_root)
    prop_root.mkdir(parents=True, exist_ok=True)

    kept_files = []
    excluded_count = 0

    for part in ("vendor", "odm"):
        part_dir = src_root / part
        if not part_dir.exists():
            continue
        for root, dirs, files in os.walk(part_dir):
            dirs.sort()
            files.sort()
            for fname in files:
                src_f = Path(root) / fname
                rel = src_f.relative_to(src_root).as_posix()
                if should_exclude(rel):
                    excluded_count += 1
                    continue
                if src_f.is_symlink():
                    target = os.readlink(src_f)
                    if target in ("toybox_vendor", "toolbox"):
                        excluded_count += 1
                        continue
                    if target.startswith("/"):
                        resolved = src_root / target.lstrip("/")
                        if not resolved.exists() or resolved.is_dir():
                            excluded_count += 1
                            continue
                        src_f = resolved
                    elif not src_f.exists() or src_f.is_dir():
                        excluded_count += 1
                        continue
                dst_f = prop_root / rel
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst_f, follow_symlinks=True)
                # Sanitize proprietary HIDL/AIDL `interface` lines rejected by host_init_verifier
                if rel.startswith("vendor/etc/init/") and rel.endswith(".rc"):
                    txt = dst_f.read_text(errors="replace")
                    new_txt = re.sub(
                        r"^(\s*interface\s+(?:aidl\s+)?(?:vendor\.samsung\.|vendor\.mediatek\.hardware\.(?:composer_ext|apmonitor|dmc|log|mdmonitor|aee|atci))\S+.*)$",
                        r"# [host_init_verifier] \1",
                        txt,
                        flags=re.MULTILINE,
                    )
                    if new_txt != txt:
                        dst_f.write_text(new_txt)
                kept_files.append(rel)

    # Bundle stock VNDK v31 shared libraries required by SDK 31 vendor HALs on Android 15
    # (Android 15 removed com.android.vndk.v31 APEX from /system_ext/apex).
    # Only include libs not already provided by stock vendor or AOSP vendor build.
    VNDK31_BOTH = [
        "android.hardware.authsecret-V1-ndk_platform.so",
        "android.hardware.common-V2-ndk_platform.so",
        "android.hardware.common.fmq-V1-ndk_platform.so",
        "android.hardware.configstore-utils.so",
        "android.hardware.configstore@1.0.so",
        "android.hardware.configstore@1.1.so",
        "android.hardware.confirmationui-support-lib.so",
        "android.hardware.gnss-V1-ndk_platform.so",
        "android.hardware.graphics.common-V2-ndk_platform.so",
        "android.hardware.health.storage-V1-ndk_platform.so",
        "android.hardware.identity-V3-ndk_platform.so",
        "android.hardware.keymaster-V3-ndk_platform.so",
        "android.hardware.light-V1-ndk_platform.so",
        "android.hardware.memtrack-V1-ndk_platform.so",
        "android.hardware.oemlock-V1-ndk_platform.so",
        "android.hardware.power-V2-ndk_platform.so",
        "android.hardware.power.stats-V1-ndk_platform.so",
        "android.hardware.rebootescrow-V1-ndk_platform.so",
        "android.hardware.renderscript@1.0.so",
        "android.hardware.security.keymint-V1-ndk_platform.so",
        "android.hardware.security.secureclock-V1-ndk_platform.so",
        "android.hardware.security.sharedsecret-V1-ndk_platform.so",
        "android.hardware.soundtrigger@2.0-core.so",
        "android.hardware.soundtrigger@2.0.so",
        "android.hardware.vibrator-V2-ndk_platform.so",
        "android.hardware.weaver-V1-ndk_platform.so",
        "android.system.keystore2-V1-ndk_platform.so",
        "android.system.suspend@1.0.so",
        "libRSCpuRef.so",
        "libRSDriver.so",
        "libRS_internal.so",
        "libaudioroute.so",
        "libbacktrace.so",
        "libbcinfo.so",
        "libblas.so",
        "libbufferqueueconverter.so",
        "libcn-cbor.so",
        "libcompiler_rt.so",
        "libcrypto_utils.so",
        "libcurl.so",
        "libdiskconfig.so",
        "libdumpstateutil.so",
        "libevent.so",
        "libexif.so",
        "libexpat.so",
        "libgatekeeper.so",
        "libgui.so",
        "libhidlallocatorutils.so",
        "libjpeg.so",
        "libjsoncpp.so",
        "libldacBT_abr.so",
        "libldacBT_enc.so",
        "liblz4.so",
        "liblzma.so",
        "libmedia_omx.so",
        "libmemtrack.so",
        "libnetutils.so",
        "libpcre2.so",
        "libpiex.so",
        "libpng.so",
        "libpower.so",
        "libradio_metadata.so",
        "libsqlite.so",
        "libstagefright_bufferpool@2.0.so",
        "libstagefright_omx.so",
        "libstagefright_omx_utils.so",
        "libstagefright_xmlparser.so",
        "libsysutils.so",
        "libunwindstack.so",
        "libusbhost.so",
        "libutilscallstack.so",
        "libwifi-system-iface.so",
        "libyuv.so",
    ]
    VNDK31_32_ONLY = [
        "libnl.so",
        "libprocinfo.so",
        "libssl.so",
        "libziparchive.so",
    ]
    SYS_SHIMS_BOTH = [
        "libpackagelistparser.so",
    ]
    vndk_root = Path(args.vndk31).resolve()
    kept_set = set(kept_files)
    vndk_added = 0
    for libdir, names in [
        ("lib", VNDK31_BOTH + VNDK31_32_ONLY),
        ("lib64", VNDK31_BOTH),
    ]:
        for name in names:
            rel = f"vendor/{libdir}/{name}"
            if rel in kept_set:
                continue
            src_f = vndk_root / libdir / name
            if src_f.exists():
                dst_f = prop_root / rel
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst_f, follow_symlinks=True)
                kept_files.append(rel)
                kept_set.add(rel)
                vndk_added += 1
    for libdir in ("lib", "lib64"):
        for name in SYS_SHIMS_BOTH:
            rel = f"vendor/{libdir}/{name}"
            if rel in kept_set:
                continue
            src_f = src_root / "system" / "system" / libdir / name
            if src_f.exists():
                dst_f = prop_root / rel
                dst_f.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_f, dst_f, follow_symlinks=True)
                kept_files.append(rel)
                kept_set.add(rel)
                vndk_added += 1

    # Side-by-side VNDK-31 ABI shims (avoid clobbering AOSP Android 15 libs needed by
    # boringssl_self_test, vndservicemanager, etc., while giving stock SDK 31 HALs their
    # exact ABI symbols: BoringSSL sk_*, android::base::Trim, convertToSensorEvent, C2Allocator).
    def patch_elf_bytes(src_path: Path, dst_path: Path, replacements):
        data = bytearray(src_path.read_bytes())
        for old, new in replacements:
            assert len(old) == len(new), f"Length mismatch: {old} vs {new}"
            old_b, new_b = b"\x00" + old.encode() + b"\x00", b"\x00" + new.encode() + b"\x00"
            if old_b in data:
                data = data.replace(old_b, new_b)
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        dst_path.write_bytes(data)

    shim_specs = [
        (vndk_root / "lib64/libcrypto.so", "vendor/lib64/libcrypt1.so", [("libcrypto.so", "libcrypt1.so")]),
        (vndk_root / "lib64/libssl.so", "vendor/lib64/libss1.so", [("libssl.so", "libss1.so"), ("libcrypto.so", "libcrypt1.so")]),
        (vndk_root / "lib/libbase.so", "vendor/lib/libba31.so", [("libbase.so", "libba31.so")]),
        (vndk_root / "lib64/libbase.so", "vendor/lib64/libba31.so", [("libbase.so", "libba31.so")]),
        (src_root / "vendor/lib/libsensorndkbridge.so", "vendor/lib/libsensorndkbridg1.so", [("libsensorndkbridge.so", "libsensorndkbridg1.so")]),
        (src_root / "vendor/lib64/libsensorndkbridge.so", "vendor/lib64/libsensorndkbridg1.so", [("libsensorndkbridge.so", "libsensorndkbridg1.so")]),
        (src_root / "vendor/lib64/libcodec2_vndk.so", "vendor/lib64/libcodec2_vn31.so", [("libcodec2_vndk.so", "libcodec2_vn31.so")]),
        (vndk_root / "lib/libstagefright_foundation.so", "vendor/lib/libstagefright_foundati31.so", [("libstagefright_foundation.so", "libstagefright_foundati31.so")]),
    ]
    for src_p, rel, reps in shim_specs:
        if src_p.exists():
            patch_elf_bytes(src_p, prop_root / rel, reps)
            if rel not in kept_set:
                kept_files.append(rel)
                kept_set.add(rel)
                vndk_added += 1

    # Repoint verified stock SDK 31 callers to the side-by-side VNDK-31 shims
    caller_patches = {
        "vendor/bin/mtk_agpsd": [("libcrypto.so", "libcrypt1.so"), ("libssl.so", "libss1.so")],
        "vendor/bin/hw/hostapd": [("libcrypto.so", "libcrypt1.so"), ("libssl.so", "libss1.so")],
        "vendor/bin/hw/wpa_supplicant": [("libcrypto.so", "libcrypt1.so"), ("libssl.so", "libss1.so")],
        "vendor/bin/hw/android.hardware.security.keymint-service": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libkeymint.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libpuresoftkeymasterdevice.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libkeymaster4_1support.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libkeymaster4support.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libkeymaster_portable.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libskeymint10device.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libskeymint_cli.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libwvhidl.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib64/libcurl.so": [("libcrypto.so", "libcrypt1.so"), ("libssl.so", "libss1.so")],
        "vendor/lib64/mediadrm/libwvdrmengine.so": [("libcrypto.so", "libcrypt1.so")],
        "vendor/lib/hw/android.hardware.health@2.0-impl-2.1-samsung.so": [("libbase.so", "libba31.so")],
        "vendor/lib64/hw/android.hardware.health@2.0-impl-2.1-samsung.so": [("libbase.so", "libba31.so")],
        "vendor/lib/libnvram.so": [("libbase.so", "libba31.so")],
        "vendor/lib64/libnvram.so": [("libbase.so", "libba31.so")],
        "vendor/lib/libsysenv.so": [("libbase.so", "libba31.so")],
        "vendor/lib64/libsysenv.so": [("libbase.so", "libba31.so")],
        "vendor/bin/dmabuf_dump": [("libbase.so", "libba31.so")],
        "vendor/bin/mnld": [("libsensorndkbridge.so", "libsensorndkbridg1.so")],
        "vendor/lib/libaalservice.so": [("libsensorndkbridge.so", "libsensorndkbridg1.so"), ("libutils.so", "libuti32.so")],
        "vendor/lib64/libaalservice.so": [("libsensorndkbridge.so", "libsensorndkbridg1.so"), ("libutils.so", "libuti32.so")],
        "vendor/lib64/libcam.utils.sensorprovider.so": [("libsensorndkbridge.so", "libsensorndkbridg1.so"), ("libutils.so", "libuti32.so")],
        "vendor/lib64/libSecC2ComponentStore.so": [("libcodec2_vndk.so", "libcodec2_vn31.so")],
        # 32-bit OMX media.codec VNDK-31 stagefright_foundation shim (preserve AOSP libstagefright_foundation.so)
        "vendor/lib/libstagefright_omx.so": [("libstagefright_foundation.so", "libstagefright_foundati31.so")],
        "vendor/lib/libstagefright_softomx.so": [("libstagefright_foundation.so", "libstagefright_foundati31.so")],
        "vendor/lib/libstagefright_softomx_plugin.so": [("libstagefright_foundation.so", "libstagefright_foundati31.so")],
        # Repoint MTK camera & PQ/AAL binaries calling android::Thread::run() in constructors
        # to libuti32.so (-> libutils-v32.so) to avoid Android 15 incStrongRequireStrong() SIGABRT.
        "vendor/bin/hw/camerahalserver": [("libutils.so", "libuti32.so")],
        "vendor/lib64/hw/android.hardware.camera.provider@2.6-impl-mediatek.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam_device3_app.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam_device3_hal.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam_device3_utils.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam.featurepipe.capture.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam.featurepipe.depthmap.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam.featurepipe.streaming.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam_hwnode.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libmtkcam_hwutils.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libcam.hal3a.v3.so": [("libutils.so", "libuti32.so")],
        "vendor/lib64/libcam.iopipe.so": [("libutils.so", "libuti32.so")],
        "vendor/bin/hw/vendor.mediatek.hardware.pq@2.2-service": [("libutils.so", "libuti32.so")],
        "vendor/lib64/hw/vendor.mediatek.hardware.pq@2.11-impl.so": [("libutils.so", "libuti32.so")],
        "vendor/lib/hw/vendor.mediatek.hardware.pq@2.11-impl.so": [("libutils.so", "libuti32.so")],
    }
    for rel, reps in caller_patches.items():
        p = prop_root / rel
        if p.exists():
            patch_elf_bytes(p, p, reps)

    print(f"[INFO] Bundled {vndk_added} VNDK-31/compat shared libraries and shims into vendor/lib{{,64}}")

    # Prebuilt vendor HAL binaries that must override/shadow AOSP default HAL modules
    # so Kati/Soong does not drag in AOSP's conflicting VINTF fragments or binaries.
    PREBUILT_BINARIES = {
        "vendor/bin/hw/android.hardware.security.keymint-service": {
            "name": "android.hardware.security.keymint-service",
            "stem": "android.hardware.security.keymint-service",
            "arch": "64",
            "relative_install_path": "hw",
            "overrides": [],
        },
        "vendor/bin/hw/android.hardware.cas@1.2-service-lazy": {
            "name": "a04_android.hardware.cas@1.2-service-lazy",
            "stem": "android.hardware.cas@1.2-service-lazy",
            "arch": "32",
            "relative_install_path": "hw",
            "overrides": ["android.hardware.cas@1.2-service"],
        },
        "vendor/bin/hw/wpa_supplicant": {
            "name": "wpa_supplicant",
            "stem": "wpa_supplicant",
            "arch": "64",
            "relative_install_path": "hw",
            "overrides": [],
        },
        "vendor/bin/hw/hostapd": {
            "name": "hostapd",
            "stem": "hostapd",
            "arch": "64",
            "relative_install_path": "hw",
            "overrides": [],
        },
        "vendor/bin/hw/android.hardware.wifi@1.0-service-lazy": {
            "name": "android.hardware.wifi@1.0-service-lazy",
            "stem": "android.hardware.wifi@1.0-service-lazy",
            "arch": "64",
            "relative_install_path": "hw",
            "overrides": [],
        },
    }

    # Partition files into:
    # 1. Shared libraries under vendor/lib[64]/.../*.so -> cc_prebuilt_library_shared in Android.bp
    # 2. Prebuilt HAL binaries in PREBUILT_BINARIES -> cc_prebuilt_binary in Android.bp
    # 3. Vendor kernel modules under vendor/lib/modules/*.ko -> BOARD_VENDOR_KERNEL_MODULES
    # 4. Vendor VINTF fragments under vendor/etc/vintf/manifest/*.xml -> vintf_fragment in Android.bp
    # 5. ODM SKU VINTF manifests under odm/etc/vintf/manifest_*.xml -> ODM_MANIFEST_<SKU>_FILES
    # 6. Everything else -> PRODUCT_COPY_FILES in a04-vendor.mk
    shared_libs = defaultdict(dict)  # (subdir, stem) -> {'32': rel, '64': rel}
    prebuilt_bins = []               # (rel, spec)
    kernel_modules = []              # vendor/lib/modules/*.ko
    vintf_fragments = []             # vendor/etc/vintf/manifest/*.xml
    odm_vintf_skus = {}              # sku -> rel
    copy_files = []

    for rel in kept_files:
        m = re.match(r"^vendor/(lib64|lib)/(?:(.+)/)?([^/]+)\.so$", rel)
        if m:
            arch_dir, subdir, stem = m.group(1), m.group(2) or "", m.group(3)
            bit = "64" if arch_dir == "lib64" else "32"
            shared_libs[(subdir, stem)][bit] = rel
        elif rel in PREBUILT_BINARIES:
            prebuilt_bins.append((rel, PREBUILT_BINARIES[rel]))
        elif re.match(r"^vendor/lib/modules/.+\.ko$", rel):
            kernel_modules.append(rel)
        elif re.match(r"^vendor/lib/modules/modules\.", rel):
            # Generated automatically by depmod via BOARD_VENDOR_KERNEL_MODULES
            excluded_count += 1
        elif re.match(r"^vendor/etc/vintf/manifest/.+\.xml$", rel):
            vintf_fragments.append(rel)
        elif re.match(r"^odm/etc/vintf/manifest_([^/]+)\.xml$", rel):
            sku = re.match(r"^odm/etc/vintf/manifest_([^/]+)\.xml$", rel).group(1)
            odm_vintf_skus[sku] = rel
        else:
            copy_files.append(rel)

    # Generate vendor/samsung/a04/Android.bp (root namespace so prefer: true can shadow AOSP HALs;
    # all non-shadowing modules are uniquely prefixed with a04_)
    bp_lines = [
        "// Automatically generated by extract-blobs.py — DO NOT EDIT",
        "",
    ]
    packages = []
    used_mod_names = set()

    for rel, spec in prebuilt_bins:
        mod_name = spec["name"]
        used_mod_names.add(mod_name)
        packages.append(mod_name)
        arch_block = "android_arm64" if spec["arch"] == "64" else "android_arm"
        bp_lines.append("cc_prebuilt_binary {")
        bp_lines.append(f'    name: "{mod_name}",')
        if spec["stem"] != mod_name:
            bp_lines.append(f'    stem: "{spec["stem"]}",')
        bp_lines.append('    owner: "samsung",')
        bp_lines.append("    strip: {")
        bp_lines.append("        none: true,")
        bp_lines.append("    },")
        bp_lines.append("    target: {")
        bp_lines.append(f"        {arch_block}: {{")
        bp_lines.append(f'            srcs: ["proprietary/{rel}"],')
        bp_lines.append("        },")
        bp_lines.append("    },")
        bp_lines.append(f'    compile_multilib: "{spec["arch"]}",')
        if spec["relative_install_path"]:
            bp_lines.append(f'    relative_install_path: "{spec["relative_install_path"]}",')
        if spec["overrides"]:
            ov = ", ".join(f'"{x}"' for x in spec["overrides"])
            bp_lines.append(f"    overrides: [{ov}],")
        bp_lines.append("    check_elf_files: false,")
        bp_lines.append("    prefer: true,")
        bp_lines.append("    soc_specific: true,")
        bp_lines.append("}")
        bp_lines.append("")

    # Modules that must win install-path collisions against AOSP source modules in
    # installs-lineage_a04.mk (Soong emits modules alphabetically, so z_a04_* sorts
    # last and overrides AOSP's stub/newer ABI modules in out/target/product/a04/vendor).
    WIN_OVERRIDES_64 = {
        "android.hardware.security.keymint-V1-ndk_platform",
        "android.hardware.security.secureclock-V1-ndk_platform",
        "android.hardware.security.sharedsecret-V1-ndk_platform",
        "lib_android_keymaster_keymint_utils",
        "libcurl",
        "libkeymaster4_1support",
        "libkeymaster4support",
        "libkeymaster_messages",
        "libkeymaster_portable",
        "libkeymint",
        "libpuresoftkeymasterdevice",
        "libwifi-hal",
    }
    WIN_OVERRIDES_32 = {
        "libstagefright_omx",
        "libstagefright_omx_utils",
        "libstagefright_softomx",
        "libstagefright_softomx_plugin",
        "libstagefright_xmlparser",
    }
    WIN_OVERRIDES_VINTF = {
        "android.hardware.wifi.hostapd.xml",
        "android.hardware.wifi.supplicant.xml",
    }

    def emit_shared_lib(mod_name, stem, subdir, arch_map):
        while mod_name in used_mod_names:
            mod_name += "_dup"
        used_mod_names.add(mod_name)
        packages.append(mod_name)

        has32 = "32" in arch_map
        has64 = "64" in arch_map
        multilib = "both" if (has32 and has64) else ("64" if has64 else "32")

        bp_lines.append("cc_prebuilt_library_shared {")
        bp_lines.append(f'    name: "{mod_name}",')
        bp_lines.append(f'    stem: "{stem}",')
        bp_lines.append('    owner: "samsung",')
        bp_lines.append("    strip: {")
        bp_lines.append("        none: true,")
        bp_lines.append("    },")
        bp_lines.append("    target: {")
        if has32:
            bp_lines.append("        android_arm: {")
            bp_lines.append(f'            srcs: ["proprietary/{arch_map["32"]}"],')
            bp_lines.append("        },")
        if has64:
            bp_lines.append("        android_arm64: {")
            bp_lines.append(f'            srcs: ["proprietary/{arch_map["64"]}"],')
            bp_lines.append("        },")
        bp_lines.append("    },")
        bp_lines.append(f'    compile_multilib: "{multilib}",')
        if subdir:
            bp_lines.append(f'    relative_install_path: "{subdir}",')
        bp_lines.append("    check_elf_files: false,")
        bp_lines.append("    prefer: true,")
        bp_lines.append("    soc_specific: true,")
        bp_lines.append("}")
        bp_lines.append("")

    for (subdir, stem), arches in sorted(shared_libs.items()):
        win64 = (not subdir) and (stem in WIN_OVERRIDES_64) and ("64" in arches)
        win32 = (not subdir) and (stem in WIN_OVERRIDES_32) and ("32" in arches)
        if win64 or win32:
            if win64:
                emit_shared_lib(sanitize_mod_name(f"z_a04_{stem}_64"), stem, subdir, {"64": arches["64"]})
                if "32" in arches and not win32:
                    emit_shared_lib(sanitize_mod_name(f"a04_{stem}_32"), stem, subdir, {"32": arches["32"]})
            if win32:
                emit_shared_lib(sanitize_mod_name(f"z_a04_{stem}_32"), stem, subdir, {"32": arches["32"]})
                if "64" in arches and not win64:
                    emit_shared_lib(sanitize_mod_name(f"a04_{stem}_64"), stem, subdir, {"64": arches["64"]})
            continue

        # Ensure unique Soong module name within namespace even if same stem exists in subdirs
        if subdir:
            mod_name = sanitize_mod_name(f"a04_{subdir.replace('/', '_')}_{stem}")
        else:
            mod_name = sanitize_mod_name(f"a04_{stem}")
        emit_shared_lib(mod_name, stem, subdir, arches)

    for rel in sorted(vintf_fragments):
        fname = os.path.basename(rel)
        prefix = "z_a04_vintf_" if fname in WIN_OVERRIDES_VINTF else "a04_vintf_"
        mod_name = sanitize_mod_name(f"{prefix}{fname}")
        while mod_name in used_mod_names:
            mod_name += "_dup"
        used_mod_names.add(mod_name)
        packages.append(mod_name)
        bp_lines.append("vintf_fragment {")
        bp_lines.append(f'    name: "{mod_name}",')
        bp_lines.append(f'    src: "proprietary/{rel}",')
        bp_lines.append("    soc_specific: true,")
        bp_lines.append("}")
        bp_lines.append("")

    (ven_dir / "Android.bp").write_text("\n".join(bp_lines))

    # Write proprietary-files.txt
    prop_txt = dev_dir / "proprietary-files.txt"
    with open(prop_txt, "w") as f:
        f.write("# Curated proprietary blobs for Samsung Galaxy A04 (SM-A045M, A045MUBSHEZH1)\n")
        for rel in kept_files:
            f.write(rel + "\n")

    # Write vendor/samsung/a04/a04-vendor.mk
    vendor_mk = ven_dir / "a04-vendor.mk"
    with open(vendor_mk, "w") as f:
        f.write("# Automatically generated by extract-blobs.py — DO NOT EDIT\n\n")
        f.write("PRODUCT_PACKAGES += \\\n")
        for i, pkg in enumerate(packages):
            cont = " \\" if i < len(packages) - 1 else ""
            f.write(f"    {pkg}{cont}\n")
        f.write("\nPRODUCT_COPY_FILES += \\\n")
        for i, rel in enumerate(copy_files):
            if rel.startswith("vendor/"):
                dst = "$(TARGET_COPY_OUT_VENDOR)/" + rel[len("vendor/"):]
            elif rel.startswith("odm/"):
                dst = "$(TARGET_COPY_OUT_ODM)/" + rel[len("odm/"):]
            else:
                dst = rel
            cont = " \\" if i < len(copy_files) - 1 else ""
            f.write(f"    vendor/samsung/a04/proprietary/{rel}:{dst}{cont}\n")

    # Write BoardConfigVendor.mk (with BOARD_VENDOR_KERNEL_MODULES)
    bcv_lines = [
        "# Automatically generated by extract-blobs.py",
        "",
        "BOARD_VENDOR_KERNEL_MODULES += \\",
    ]
    for i, rel in enumerate(sorted(kernel_modules)):
        cont = " \\" if i < len(kernel_modules) - 1 else ""
        bcv_lines.append(f"    vendor/samsung/a04/proprietary/{rel}{cont}")
    if odm_vintf_skus:
        bcv_lines.append("")
        bcv_lines.append("ODM_MANIFEST_SKUS += " + " ".join(sorted(odm_vintf_skus)))
        for sku in sorted(odm_vintf_skus):
            bcv_lines.append(
                f"ODM_MANIFEST_{sku.upper()}_FILES += vendor/samsung/a04/proprietary/{odm_vintf_skus[sku]}"
            )
    (ven_dir / "BoardConfigVendor.mk").write_text("\n".join(bcv_lines) + "\n")

    print(
        f"[OK] Extracted {len(kept_files)} blobs (excluded {excluded_count}): "
        f"{len(shared_libs)} cc_prebuilt_library_shared, {len(vintf_fragments)} vintf_fragment, "
        f"{len(odm_vintf_skus)} odm_vintf_skus, {len(kernel_modules)} kernel modules, "
        f"{len(copy_files)} PRODUCT_COPY_FILES -> {ven_dir}"
    )


if __name__ == "__main__":
    main()
