/*
 * CyberDeck bootloader: ESP-IDF's normal bootloader (from the bootloader_override example),
 * plus the boot of the guest app partition (ota_0) after a software reset.
 *
 * CyberDeck starts a guest app with esp32.Partition("ota_0").set_boot() + reset, which writes
 * the choice into the otadata partition. Here the guest is booted only after a software reset
 * (CyberDeck starting it, or the guest restarting itself); power on, the reset button, USB and
 * watchdog resets boot CyberDeck (factory), and CyberDeck then clears otadata
 * (lib_GuestApp.clear_boot). Works with any .bin, the guest needs no changes.
 *
 * build_firmware.sh copies this folder to UIFlow's m5stack/bootloader_components/main.
 *
 * Based on ESP-IDF's examples/custom_bootloader/bootloader_override (bootloader_start.c):
 *   SPDX-FileCopyrightText: 2015-2021 Espressif Systems (Shanghai) CO LTD
 *   SPDX-License-Identifier: Apache-2.0
 * The CyberDeck changes (the guest app boot) are under this repository's LICENSE.
 */
#include <stdbool.h>
#include <sys/reent.h>
#include "sdkconfig.h"
#include "esp_log.h"
#include "bootloader_init.h"
#include "bootloader_utility.h"
#include "bootloader_common.h"
#include "bootloader_flash_priv.h"
#include "soc/soc.h"
#include "soc/usb_serial_jtag_reg.h"
#include "soc/rtc_cntl_reg.h"
#include "esp_rom_sys.h"
#include "soc/reset_reasons.h"
#include "bootloader_flash.h"
#include "bootloader_flash_override.h"
#include "esp_rom_spiflash.h"
#include "esp_rom_efuse.h"

#ifndef FACTORY_INDEX
#define FACTORY_INDEX (-1)       // bootloader_config.h: the factory app (CyberDeck)
#endif

// From ESP-IDF's bootloader_hooks.h (in the stock bootloader main, which this file replaces):
// UIFlow's bootloader_components/boot_hooks defines them, so they are called if present.
extern void __attribute__((weak)) bootloader_before_init(void);
extern void __attribute__((weak)) bootloader_after_init(void);

static const char *TAG = "cyberdeck-boot";

// UIFlow uses USB OTG (TinyUSB), not the built-in USB serial (USB-Serial-JTAG) that guests
// (Arduino firmwares such as Meshtastic) use. Without this a guest never shows up on the PC.
// Like MicroPython's usb_usj_mode(), which only runs before machine.bootloader().
static void guest_usb_serial_on(void)
{
    // CyberDeck's USB driver gave the chip's USB PHY to OTG. That choice is kept in an RTC
    // register, which the software reset into the guest does not clear: back to its power-on
    // value (bits 0-20 are all 0), so the PHY belongs to the built-in USB serial again.
    CLEAR_PERI_REG_MASK(RTC_CNTL_USB_CONF_REG, 0x1FFFFF);
    // The PC still sees CyberDeck's USB device: the D+ line stayed pulled up through the reset.
    // Hold it low long enough for the PC to see a disconnect (UIFlow's boot hook already turned
    // the pull-up off, and the PHY now obeys those settings)...
    SET_PERI_REG_MASK(USB_SERIAL_JTAG_CONF0_REG, USB_SERIAL_JTAG_PAD_PULL_OVERRIDE);
    CLEAR_PERI_REG_MASK(USB_SERIAL_JTAG_CONF0_REG, USB_SERIAL_JTAG_DP_PULLUP);
    esp_rom_delay_us(100 * 1000);
    // ...then put the built-in USB serial's reset values back: it connects and the PC finds it.
    CLEAR_PERI_REG_MASK(USB_SERIAL_JTAG_CONF0_REG, USB_SERIAL_JTAG_PAD_PULL_OVERRIDE);
    SET_PERI_REG_MASK(USB_SERIAL_JTAG_CONF0_REG, USB_SERIAL_JTAG_DP_PULLUP);
    SET_PERI_REG_MASK(USB_SERIAL_JTAG_CONF0_REG, USB_SERIAL_JTAG_USB_PAD_ENABLE);
}

// Arduino firmwares (Meshtastic...) read the flash in QIO (quad) mode; CyberDeck and this
// bootloader use DIO. Quad reads need the flash chip's QE (quad enable) status bit, which a QIO
// bootloader sets and a DIO one does not. Arduino's flash driver (ESP-IDF 4.4) tries to set it
// itself, but on the Cardputer ADV's GigaDevice GD25Q64 (id 0xC84017) it uses a command the chip
// ignores. Without a QIO setup every read of the guest's data came back scrambled (its writes
// landed): NVS looked empty and LittleFS could not be formatted (Meshtastic: critical error 13).
// A DIO build of the same test firmware worked as a guest. Set QE as ESP-IDF's QIO bootloader
// does for GigaDevice chips (16-bit status, bit 9), only when it is not set yet, then the QIO
// pins. DIO firmwares (CyberDeck) don't use the quad lines, so neither makes a difference to them.
#define GIGADEVICE_MFG_ID   0xC8
#define GIGADEVICE_QE_BIT   9
static void guest_flash_quad_enable(void)
{
    if ((bootloader_read_flash_id() >> 16) != GIGADEVICE_MFG_ID) {
        return;
    }
    esp_rom_spiflash_wait_idle(&g_rom_flashchip);
    const unsigned status = bootloader_read_status_16b_rdsr_rdsr2();
    if (!(status & (1 << GIGADEVICE_QE_BIT))) {
        bootloader_execute_flash_command(CMD_WREN, 0, 0, 0);
        bootloader_write_status_16b_wrsr(status | (1 << GIGADEVICE_QE_BIT));
        esp_rom_spiflash_wait_idle(&g_rom_flashchip);
        if (!(bootloader_read_status_16b_rdsr_rdsr2() & (1 << GIGADEVICE_QE_BIT))) {
            ESP_LOGW(TAG, "could not set the flash QE bit: quad (QIO) guests can't read their data");
            return;
        }
    }
    // QE alone was not enough (tested with a QIO guest): a QIO bootloader also gives the flash's
    // WP and HD lines (the 3rd and 4th data lines) to the SPI controller, and the app relies on
    // it. Same call as ESP-IDF's s_flash_set_qio_pins(). DIO guests don't use those lines.
    esp_rom_spiflash_select_qio_pins(esp_rom_efuse_get_flash_wp_gpio(), esp_rom_efuse_get_flash_gpio_info());
}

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

    if (boot_index >= 0) {
        // The guest app runs only after a software reset: CyberDeck starting it, or the guest
        // restarting itself. Any other reset (power on, reset button, USB, watchdog) boots
        // CyberDeck, which then clears otadata. The bootloader writes no otadata itself, and a
        // guest's own restarts (Meshtastic reboots after a settings change) keep it running.
        const soc_reset_reason_t reason = esp_rom_get_reset_reason(0);
        if (reason == RESET_REASON_CORE_SW || reason == RESET_REASON_CPU0_SW) {
            ESP_LOGI(TAG, "guest app ota_%d (software reset), power off/on returns to CyberDeck", boot_index);
            guest_flash_quad_enable();
            guest_usb_serial_on();
        } else {
            ESP_LOGI(TAG, "reset reason %d: CyberDeck instead of the guest app", (int) reason);
            boot_index = FACTORY_INDEX;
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
