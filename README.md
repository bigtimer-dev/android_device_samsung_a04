# LineageOS 22.2 (Android 15) Device Tree for Samsung Galaxy A04 (`a04` / `SM-A045M`)

Native LineageOS 22.2 device tree for the Samsung Galaxy A04 (`SM-A045M`), based on stock firmware `A045MUBSHEZH1` (Android 14 / vendor VNDK 31 / Linux 4.19.191).

## Device Specifications

| Component | Details |
| :--- | :--- |
| **Model** | Samsung Galaxy A04 (`SM-A045M`, codename `a04`) |
| **SoC** | MediaTek Helio P35 (`MT6765`) |
| **GPU** | PowerVR Rogue GE8320 (SkiaGL threaded backend) |
| **Kernel** | Prebuilt stock `4.19.191` (`prebuilt/kernel`, `prebuilt/mt6765.dtb`, `prebuilt/dtbo.img`) |
| **Partitioning** | Non-A/B dynamic partitions (`super`: `system`, `system_ext`, `product`, `vendor`, `odm`) |
| **SELinux** | **Enforcing** |

## Status

- Boots natively in **SELinux Enforcing** mode (all vendor HALs & Teegris TEE daemons confined in their own domains).
- Camera (`camerahalserver` via `libuti32.so -> libutils-v32.so` shim), Audio, Media/OMX codecs, Wi-Fi (`IWifi@1.5`, `ISupplicant@1.4`, `IHostapd@1.3`), RIL, GNSS, Sensors, USB (`musb_hdrc`), and Teegris TEE / KeyMint / Gatekeeper all working.
- ext4 inode headroom configured (`BOARD_*IMAGE_EXTFS_INODE_COUNT := -1`) for MindTheGapps 15 survival across dirty flashes.

## Local Manifest

Save as `.repo/local_manifests/a04.xml` inside your LineageOS 22.2 source tree:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<manifest>
    <project path="device/samsung/a04" name="bigtimer-dev/android_device_samsung_a04" remote="github" revision="lineage-22.2" />
    <project path="vendor/samsung/a04" name="bigtimer-dev/proprietary_vendor_samsung_a04" remote="github" revision="lineage-22.2" />
    <project path="hardware/mediatek" name="LineageOS/android_hardware_mediatek" remote="github" revision="lineage-22.2" />
    <project path="device/mediatek/sepolicy_vndr" name="LineageOS/android_device_mediatek_sepolicy_vndr" remote="github" revision="lineage-22.2" />
</manifest>
```

## Building

```bash
export USE_CCACHE=1
export CCACHE_EXEC=/usr/bin/ccache
source build/envsetup.sh
breakfast a04 userdebug
mka bacon
```

## Samsung Boot Image Packing

Samsung S-Boot (`SM-A045M`) expects `SEANDROIDENFORCE` + `SignerVer02` + `AVB` trailer on `boot` images. Use [tools/pack-samsung-odin.py](tools/pack-samsung-odin.py) with a stock `boot.img` from `A045MUBSHEZH1` before flashing `boot.img` directly:

```bash
python3 device/samsung/a04/tools/pack-samsung-odin.py pack-boot \
    --input out/target/product/a04/boot.img \
    --stock /path/to/stock_boot.img \
    --output boot-samsung.img
```

> **Note:** `precompiled_sepolicy` lives on `/odm` (`/odm/etc/selinux/precompiled_sepolicy`). Whenever flashing `vendor` directly, always flash the matching `odm` image from the same build (`target_files/IMAGES/{vendor,odm}.img`).
