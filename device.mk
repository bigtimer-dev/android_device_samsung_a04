#
# Copyright (C) 2026 The LineageOS Project
#
# SPDX-License-Identifier: Apache-2.0
#

LOCAL_PATH := device/samsung/a04

# Soong namespaces
PRODUCT_SOONG_NAMESPACES += \
    $(LOCAL_PATH)

# Shipping API level (launched with Android 12 / API 31)
PRODUCT_SHIPPING_API_LEVEL := 31
PRODUCT_TARGET_VNDK_VERSION := 31

# Dynamic partitions
PRODUCT_USE_DYNAMIC_PARTITIONS := true

# Screen density (720x1600 HD+, 300 dpi)
PRODUCT_AAPT_CONFIG := normal
PRODUCT_AAPT_PREF_CONFIG := xhdpi

# Overlays (cutout, brightness curve, power_profile, WebView, IMS/Wi-Fi)
DEVICE_PACKAGE_OVERLAYS += \
    $(LOCAL_PATH)/overlay \
    $(LOCAL_PATH)/overlay-lineage

# Enable fastbootd in Lineage Recovery
PRODUCT_PACKAGES += \
    android.hardware.fastboot@1.0-impl-mock \
    fastbootd

# Audio utility & MediaTek telephony helper
PRODUCT_PACKAGES += \
    audio.r_submix.default \
    tinymix \
    MtkInCallService

# VNDK / HIDL base libraries & vndservicemanager for vendor SDK 31 blobs
PRODUCT_PACKAGES += \
    libhidltransport \
    libhidltransport.vendor \
    libhwbinder \
    libhwbinder.vendor \
    libutils-v32 \
    libuti32_symlink32 \
    libuti32_symlink64 \
    vndservicemanager

# Rootdir (custom fstab overriding stock + MTK musb_hdrc USB init + UI/ZRAM perf tuning)
PRODUCT_COPY_FILES += \
    $(LOCAL_PATH)/rootdir/etc/fstab.mt6765:$(TARGET_COPY_OUT_VENDOR)/etc/fstab.mt6765 \
    $(LOCAL_PATH)/rootdir/etc/fstab.mt6765:$(TARGET_COPY_OUT_RAMDISK)/fstab.mt6765 \
    $(LOCAL_PATH)/rootdir/etc/init.a04.usb.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/init.a04.usb.rc \
    $(LOCAL_PATH)/rootdir/etc/z_a04_perf.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/z_a04_perf.rc

# Touch firmwares in Lineage Recovery ramdisk
PRODUCT_COPY_FILES += \
    $(call find-copy-subdir-files,*,$(LOCAL_PATH)/recovery/root,recovery/root)

# Inherit proprietary vendor & odm blobs extracted from stock A045MUBSHEZH1
$(call inherit-product, vendor/samsung/a04/a04-vendor.mk)
