/*
 * CyberDeck bootloader: ESP-IDF's normal bootloader (from the bootloader_override example),
 * plus a one-time boot of the guest app partition (ota_0).
 *
 * CyberDeck starts a guest app with esp32.Partition("ota_0").set_boot() + reset, which writes
 * the choice into the otadata partition. Here, when the choice is a guest app, otadata is
 * erased just before the app is loaded: the guest runs this once, and any later reset
 * (reset button, power, or the guest restarting itself) finds otadata empty and boots
 * CyberDeck (factory). Works with any .bin, the guest needs no changes.
 *
 * build_firmware.sh copies this folder to UIFlow's m5stack/bootloader_components/main.
 *
 * Based on ESP-IDF's examples/custom_bootloader/bootloader_override (bootloader_start.c):
 *   SPDX-FileCopyrightText: 2015-2021 Espressif Systems (Shanghai) CO LTD
 *   SPDX-License-Identifier: Apache-2.0
 * The CyberDeck changes (the one-time guest app boot) are under this repository's LICENSE.
 */
#include <stdbool.h>
#include <sys/reent.h>
#include "sdkconfig.h"
#include "esp_log.h"
#include "bootloader_init.h"
#include "bootloader_utility.h"
#include "bootloader_common.h"
#include "bootloader_flash_priv.h"

// From ESP-IDF's bootloader_hooks.h (in the stock bootloader main, which this file replaces):
// UIFlow's bootloader_components/boot_hooks defines them, so they are called if present.
extern void __attribute__((weak)) bootloader_before_init(void);
extern void __attribute__((weak)) bootloader_after_init(void);

static const char *TAG = "cyberdeck-boot";

void __attribute__((noreturn)) call_start_cpu0(void)
{
    // UIFlow's boot_hooks component (USB pull-up) runs here, as in the stock bootloader
    if (bootloader_before_init) {
        bootloader_before_init();
    }
    if (bootloader_init() != ESP_OK) {
        bootloader_reset();
    }
    if (bootloader_after_init) {
        bootloader_after_init();
    }

#ifdef CONFIG_BOOTLOADER_SKIP_VALIDATE_IN_DEEP_SLEEP
    // waking up from deep sleep: go back to the app that was running (CyberDeck or the guest),
    // as the stock bootloader does. Falls through to the normal path if it can't.
    bootloader_utility_load_boot_image_from_deep_sleep();
#endif

    bootloader_state_t bs = {0};
    if (!bootloader_utility_load_partition_table(&bs)) {
        ESP_LOGE(TAG, "load partition table error!");
        bootloader_reset();
    }
    int boot_index = bootloader_utility_get_selected_boot_partition(&bs);
    if (boot_index == INVALID_INDEX) {
        bootloader_reset();
    }

    if (boot_index >= 0 && bs.ota_info.size != 0) {
        ESP_LOGI(TAG, "guest app ota_%d boots once, next reset returns to CyberDeck", boot_index);
        if (bootloader_flash_erase_range(bs.ota_info.offset, bs.ota_info.size) != ESP_OK) {
            ESP_LOGE(TAG, "could not erase otadata");
        }
    }

    // if the chosen app is not valid this falls back to the factory app (CyberDeck)
    bootloader_utility_load_boot_image(&bs, boot_index);
}

#if CONFIG_LIBC_NEWLIB
// Return global reent struct if any newlib functions are linked to bootloader
struct _reent *__getreent(void)
{
    return _GLOBAL_REENT;
}
#endif
