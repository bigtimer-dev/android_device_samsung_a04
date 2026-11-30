#
# Copyright (C) 2026 The LineageOS Project
#
# SPDX-License-Identifier: Apache-2.0
#

# Inherit common AOSP phone config (64-bit)
$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)

# Inherit device configuration
$(call inherit-product, device/samsung/a04/device.mk)

# Inherit common LineageOS configuration
$(call inherit-product, vendor/lineage/config/common_full_phone.mk)

PRODUCT_NAME := lineage_a04
PRODUCT_DEVICE := a04
PRODUCT_MANUFACTURER := samsung
PRODUCT_BRAND := samsung
PRODUCT_MODEL := SM-A045M

PRODUCT_GMS_CLIENTID_BASE := android-samsung-ss

PRODUCT_BUILD_PROP_OVERRIDES += \
    BuildDesc="a04ub-user 14 UP1A.231005.007 A045MUBSHEZH1 release-keys" \
    BuildFingerprint=samsung/a04ub/a04:14/UP1A.231005.007/A045MUBSHEZH1:user/release-keys \
    DeviceName=a04 \
    DeviceProduct=a04ub
