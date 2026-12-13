#
# SPDX-FileCopyrightText: The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
#

PRODUCT_MAKEFILES := \
    $(LOCAL_DIR)/custom_piano.mk \
    $(LOCAL_DIR)/lineage_piano.mk

COMMON_LUNCH_CHOICES := \
    custom_piano-cp2a-user \
    custom_piano-cp2a-userdebug \
    custom_piano-cp2a-eng \
    lineage_piano-cp2a-user \
    lineage_piano-cp2a-userdebug \
    lineage_piano-cp2a-eng
