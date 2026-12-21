#!/usr/bin/env bash
# =============================================================================
#  Build a UIFlow MicroPython firmware .bin for the M5Stack Cardputer ADV
#  with your own code baked in.
#
#  - Modules in FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE are compiled and
#    frozen into the firmware (read-only, fast, use less RAM).
#  - Files in FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM are packed into the
#    /flash filesystem (boot.py, the main.py stub, images, data files...).
#
#  Usage:
#    ./build_firmware.sh            build cyberdeck.bin (guest app slot) and
#                                   cyberdeck-m5launcher.bin (for M5Launcher)
#    ./build_firmware.sh flash      build both and flash cyberdeck.bin over USB
#    ./build_firmware.sh setup      force the one-time setup to run again
#    ./build_firmware.sh clean      wipe both build folders (full rebuild next time)
#
#  Any variable below can also be overridden from the command line, e.g.:
#    SERIAL_PORT_OF_THE_CARDPUTER=/dev/ttyACM1 ./build_firmware.sh flash
#  or, to keep your own settings (e.g. where ESP-IDF is), in build_firmware.local.sh
#  next to this script. It is read first if it exists; keep it out of git. Example:
#    ESP_IDF_FOLDER="$HOME/esp/esp-idf-v5.5.5"
#    UIFLOW_MICROPYTHON_REPOSITORY_FOLDER="$HOME/src/uiflow-micropython"
#
#    ./build_firmware.sh info       only show the text below (what gets installed, what
#                                   is changed in UIFlow) and stop
#
#  What the first run installs on your computer, and how UIFlow is patched and changed:
#  see BUILD_INFORMATION below. It is shown every time the script starts
#  (SHOW_BUILD_INFO=0 ./build_firmware.sh hides it).
# =============================================================================
set -euo pipefail

read -r -d '' BUILD_INFORMATION <<'END_OF_BUILD_INFORMATION' || true
=========================== CyberDeck firmware build ===========================

WHAT THE FIRST RUN INSTALLS ON YOUR COMPUTER
Each step is skipped when it is already there, so later builds start at once.
 1. System packages: git, python3 (3.9+), python3-venv, build-essential (make, gcc).
    Only the missing ones, and only after you answer "y": "sudo apt-get install"
    (Debian/Ubuntu). On other systems the script lists them and stops.
 2. UIFlow MicroPython, newest version (git clone of
    https://github.com/m5stack/uiflow-micropython, about 160 MB), into
    uiflow-micropython/ next to this script (UIFLOW_MICROPYTHON_REPOSITORY_FOLDER).
 3. ESP-IDF, Espressif's SDK, in the version UIFlow's README asks for (e.g. v5.5.5),
    from https://github.com/espressif/esp-idf (about 2 GB), into
    ~/esp/esp-idf-<version> (ESP_IDF_FOLDER).
 4. ESP-IDF's installer (install.sh esp32s3): ESP32-S3 compiler, cmake, ninja,
    OpenOCD and a Python virtual environment with esptool, all in ~/.espressif
    (about 1.5 GB; IDF_TOOLS_PATH puts it elsewhere). Nothing is added to your
    shell profile: this script loads that environment itself every time.
 5. UIFlow's one-time setup inside its folder: git submodules, UIFlow's own
    patches, the littlefs tool and mpy-cross.
 To remove it all: delete the UIFlow folder, the ESP-IDF folder and ~/.espressif.

HOW UIFLOW IS PATCHED
Every uiflow-patches/*.patch (git diff format) is applied to the UIFlow folder:
 - "git apply -R --check" works   -> already applied, skipped;
 - else "git apply --check" works -> applied with "git apply";
 - else UIFlow changed those lines -> the build stops and names the patch.
To make or update a patch: edit the files in the UIFlow folder, then from there
   git diff > ../uiflow-patches/my-change.patch
After a UIFlow update breaks a patch: undo it (git checkout -- .), do the same
edits again on the new code and save a new patch with git diff.

WHAT cyberdeck-size-switches.patch CHANGES IN UIFLOW
It only adds on/off switches; they are off by default, so with the switches off
UIFlow builds as stock. This script turns them on (see the REMOVE_* settings):
 - m5stack/cmodules/cmodules.cmake: the m5can, rf433, rmt_ir and esp_zigbee_host
   C modules are built only without CYBERDECK_NO_EXTRA_C_MODULES (~190 KB with
   Ethernet and mDNS).
 - m5stack/components/M5Unified/CMakeLists.txt: passes CYBERDECK_NO_HDMI to the compiler.
 - m5stack/components/M5Unified/mpy_m5unified.cpp: the HDMI displays (M5AtomDisplay,
   M5ModuleDisplay) and their FPGA bitstream are left out with CYBERDECK_NO_HDMI (~250 KB).
 - m5stack/main.c: rmt_ir_deinit() is "weak" and only called when it exists, so the
   firmware still links without the rmt_ir module.
 - m5stack/network_lan.c: lan_connected moved outside the Ethernet #if, because
   webrepl.c reads it even when Ethernet is compiled out.

WHAT cyberdeck-keyboard-irq-fix.patch CHANGES IN UIFLOW (always on)
 - m5stack/libs/hardware/keyboard/__init__.py (Cardputer ADV keyboard driver): the
   key interrupt handler reads the keys and calls the key callback directly, instead
   of scheduling each step again with micropython.schedule. When the app was busy,
   that queue (4 places) filled up: keys were lost, and the interrupt was never
   cleared, so the keyboard stopped working.

WHAT THIS SCRIPT CHANGES IN UIFLOW ON EVERY BUILD (not in the patch)
 - boards/M5STACK_CardputerADV/mpconfigboard.cmake: CJK and Montserrat font flags,
   and the switches above (in a marked block at the end).
 - boards/M5STACK_CardputerADV/mpconfigboard.h: Ethernet, mDNS and (if chosen)
   Bluetooth turned off.
 - boards/M5STACK_CardputerADV/sdkconfig.board: partition table name, Bluetooth.
 - m5stack/partitions_8mb_cyberdeck.csv: app + /flash + otadata + guest app slot.
 - m5stack/bootloader_components/main: the CyberDeck bootloader (boots the guest
   app after software resets, power off/on returns to CyberDeck) replaces ESP-IDF's.
 - m5stack/cyberdeck_frozen_manifest.py: UIFlow's libraries without the startup
   launcher, cloud sync and unused drivers, plus your freeze/ folder.
 - m5stack/fs/user: UIFlow's default /flash files are swapped for filesInFlash/
   while the build runs and put back afterwards.
Only the patches depend on UIFlow's code staying the same.
================================================================================
END_OF_BUILD_INFORMATION

# folder of this script (the CyberDeck project): the default paths below start here
CYBERDECK_PROJECT_FOLDER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
[[ -f "$CYBERDECK_PROJECT_FOLDER/build_firmware.local.sh" ]] && . "$CYBERDECK_PROJECT_FOLDER/build_firmware.local.sh"

# ----------------------------- folders and settings --------------------------
# UIFlow MicroPython: downloaded (newest version) on the first run if the folder is missing
UIFLOW_MICROPYTHON_REPOSITORY_FOLDER="${UIFLOW_MICROPYTHON_REPOSITORY_FOLDER:-$CYBERDECK_PROJECT_FOLDER/uiflow-micropython}"
UIFLOW_MICROPYTHON_GIT_URL="${UIFLOW_MICROPYTHON_GIT_URL:-https://github.com/m5stack/uiflow-micropython.git}"
# ESP-IDF version: empty = the one UIFlow's README asks for ("--branch vX.Y.Z" line)
ESP_IDF_VERSION="${ESP_IDF_VERSION:-}"
# ESP-IDF folder: empty = $IDF_PATH if ESP-IDF's export.sh was already run in this shell,
# else ~/esp/esp-idf-<version>; downloaded and installed on the first run if missing
ESP_IDF_FOLDER="${ESP_IDF_FOLDER:-${IDF_PATH:-}}"
ESP_IDF_GIT_URL="${ESP_IDF_GIT_URL:-https://github.com/espressif/esp-idf.git}"

FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE="${FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE:-$CYBERDECK_PROJECT_FOLDER/freeze}"
FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM="${FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM:-$CYBERDECK_PROJECT_FOLDER/filesInFlash}"

FINISHED_FIRMWARE_BIN_OUTPUT_FILE="${FINISHED_FIRMWARE_BIN_OUTPUT_FILE:-$CYBERDECK_PROJECT_FOLDER/cyberdeck.bin}"

UIFLOW_BOARD_NAME="${UIFLOW_BOARD_NAME:-M5STACK_CardputerADV}"
SERIAL_PORT_OF_THE_CARDPUTER="${SERIAL_PORT_OF_THE_CARDPUTER:-/dev/ttyACM0}"
SERIAL_BAUD_RATE_FOR_FLASHING="${SERIAL_BAUD_RATE_FOR_FLASHING:-1500000}"

# 1 = leave out the UIFlow startup launcher/menu and ezdata cloud sync (smaller firmware).
#     Your boot.py must then NOT import "startup" or "m5sync" (the 2-line boot.py is fine).
# 0 = stock UIFlow content.
#     Which accessory drivers stay is set by REMOVE_M5_UNITS_AND_ACCESSORY_DRIVERS below.
BUILD_MINI_FIRMWARE_WITHOUT_UIFLOW_STARTUP_AND_CLOUD="${BUILD_MINI_FIRMWARE_WITHOUT_UIFLOW_STARTUP_AND_CLOUD:-1}"

# 1 = leave out the Chinese / Japanese / Korean 24px fonts (Widgets.FONTS.EFontCN24,
#     EFontJA24, EFontKR24, AlibabaPuHuiTiCN24, AlibabaSansJA24, AlibabaSansKR24). Saves ~1 MB.
# 0 = keep them.
# (This edits the FONT_ALIBABA* lines of the board's mpconfigboard.cmake on every build.)
REMOVE_CHINESE_JAPANESE_KOREAN_FONTS="${REMOVE_CHINESE_JAPANESE_KOREAN_FONTS:-1}"

# Only used by the MINI build:
# 1 = leave out M5 Units, Chain, USB, Modbus and every accessory driver except the ones
#     the Cardputer itself needs (keyboard, buttons, GPS cap). Saves ~650 KB.
#     After this, "from unit import ..." / "from chain import ..." no longer work.
#     Still available: hardware.*, cap.GPSCap / LoRa868Cap / LoRa1262Cap, lora.
# 0 = keep all accessory drivers.
REMOVE_M5_UNITS_AND_ACCESSORY_DRIVERS="${REMOVE_M5_UNITS_AND_ACCESSORY_DRIVERS:-1}"

# 1 = /flash gets only the files from FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM.
#     UIFlow normally adds its own m5stack/fs/user folder too: res/ (sample images),
#     apps/helloworld.py, libs/, certificate/ and README.md. The build moves that folder
#     aside while it runs and puts it back afterwards (the UIFlow repo is left as it was).
# 0 = keep UIFlow's default /flash files.
REMOVE_UIFLOW_DEFAULT_FLASH_FILES="${REMOVE_UIFLOW_DEFAULT_FLASH_FILES:-1}"

# ---- size trimming: parts of UIFlow that CyberDeck on the Cardputer does not use ----
# Montserrat font sizes built into the firmware (Widgets.FONTS.MontserratNN); every size
# not listed is left out. Available: 12 14 16 18 20 22 24 30 36 40 44 48. The big ones
# cost a lot (40 = 68 KB, 44 = 81 KB, 48 = 94 KB). The DejaVu9/12/18/24/40/56/72 names
# are aliases of 12/14/18/24/40/44/48 and disappear with them. Widgets.FONTS.ASCII7 (tiny
# built-in font) is always there.
# Stock UIFlow keeps "12 14 16 18 24 40 44 48". CyberDeck keeps none: its text uses the .vlw
# fonts in /flash/res/font (DejaVuSansCd10/12/16, DejaVuSansCd48_DigitsOnly for the timer),
# so any Widgets.FONTS.MontserratNN left in the code fails with AttributeError. UIFlow's
# widgets.Label (not used by CyberDeck) needs 14 as its default font.
MONTSERRAT_FONT_SIZES_TO_KEEP="${MONTSERRAT_FONT_SIZES_TO_KEEP:-}"

# 1 = leave out M5AtomDisplay / M5ModuleDisplay (HDMI) support and its FPGA bitstream. ~250 KB.
REMOVE_HDMI_DISPLAY_SUPPORT="${REMOVE_HDMI_DISPLAY_SUPPORT:-1}"

# 1 = no Bluetooth: "import bluetooth", m5ble and bleuart no longer exist. ~190 KB.
#     Changing this setting forces a full rebuild (the ESP-IDF config is regenerated).
# 0 = keep it: the BT Keyboard tool (toolsBTKeyboard) needs it.
REMOVE_BLUETOOTH="${REMOVE_BLUETOOTH:-0}"

# 1 = leave out Ethernet (network.LAN), mDNS (reaching the device as name.local) and the
#     C modules m5can (hardware.CAN), rf433, rmt_ir (hardware.IR) and esp_zigbee_host. ~190 KB.
REMOVE_ETHERNET_MDNS_CAN_RF433_IR_ZIGBEE="${REMOVE_ETHERNET_MDNS_CAN_RF433_IR_ZIGBEE:-1}"

# Patches for the UIFlow repo that add the switches used above (they change nothing
# unless a switch is on). Applied on every build if they are not applied yet.
UIFLOW_PATCHES_FOLDER="${UIFLOW_PATCHES_FOLDER:-$CYBERDECK_PROJECT_FOLDER/uiflow-patches}"

# CyberDeck bootloader (boots the guest app after software resets, see bootloader/main/bootloader_start.c).
# Used when GUEST_APP_PARTITION=1; otherwise UIFlow's stock bootloader is built.
CYBERDECK_BOOTLOADER_FOLDER="${CYBERDECK_BOOTLOADER_FOLDER:-$CYBERDECK_PROJECT_FOLDER/bootloader}"

# 1 = small partition table so the firmware takes little room in M5Launcher, leaving
#     space for other apps: app partition + /flash only (no UIFlow "sys" partition,
#     /system is not mounted; the MINI build does not use it).
# 0 = stock UIFlow 8 MB table (5.25 MB app + 1 MB sys + 1.68 MB /flash = whole flash).
SMALL_PARTITION_TABLE_FOR_M5LAUNCHER="${SMALL_PARTITION_TABLE_FOR_M5LAUNCHER:-1}"
# Sizes for the small table, multiples of 0x1000 (4 KB). The build fails if the
# firmware does not fit in the app partition; raise it when you freeze more apps.
# 0x2FF000 = 3068 KB app (about 600 KB free with the 2.4 MB firmware) + 0xAF000 = 700 KB /flash:
# with otadata after them the guest app partition starts on a 64 KB boundary (0x3C0000) with no
# gap. Moving space between the app and the guest slot only works in 64 KB steps.
APP_PARTITION_SIZE="${APP_PARTITION_SIZE:-0x2FF000}"                 # 3.0 MB
FLASH_FILESYSTEM_PARTITION_SIZE="${FLASH_FILESYSTEM_PARTITION_SIZE:-0xAF000}"   # 700 KB = /flash
# 1 = add a second app partition (ota_0) that gets the flash left after /flash, for
#     other firmwares (Game Station, Studio, Launcher apps...) started from CyberDeck, plus the
#     8 KB otadata partition that says which app partition boots. CyberDeck stays in "factory".
#     Flash the .bin over USB at 0x0: a Launcher install does not apply the partition table.
# 0 = no second app partition (the space after /flash stays unused).
GUEST_APP_PARTITION="${GUEST_APP_PARTITION:-1}"
# Size of the "spiffs" data partition at the end of the flash, taken from the guest area, for
# the guest firmware's files. Arduino firmwares mount LittleFS/SPIFFS on the partition labeled
# "spiffs" (Meshtastic keeps its settings and node list there and cannot save them without it).
# 0x70000 = 448 KB (M5 Launcher's default spiffs size on 8 MB boards; Meshtastic needs about
# 150-250 KB), which leaves 3.8 MB for ota_0. 0 = no data partition: ota_0 gets the whole guest
# area. Multiple of 0x1000.
GUEST_DATA_PARTITION_SIZE="${GUEST_DATA_PARTITION_SIZE:-0x70000}"
# -----------------------------------------------------------------------------

UIFLOW_M5STACK_PORT_FOLDER="$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER/m5stack"
UIFLOW_BOARD_FOLDER="$UIFLOW_M5STACK_PORT_FOLDER/boards/$UIFLOW_BOARD_NAME"
UIFLOW_BOARD_USER_FILESYSTEM_FOLDER="$UIFLOW_BOARD_FOLDER/files/user"
# Each firmware has its own build folder, so switching between them only rebuilds what changed:
#   build-cyberdeck    cyberdeck.bin (guest app slot, CyberDeck bootloader)
#   build-m5launcher   cyberdeck-m5launcher.bin (no guest app slot, stock bootloader)
# Keep the names short: MicroPython puts the build folder's path about 480 times in one command
# line (its list of sources and include folders), and Linux allows at most 128 KB for it.
# With UIFlow's own build-<board> name it is already just over that limit.
UIFLOW_BUILD_FOLDER_NAME="build-cyberdeck"
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" && "$GUEST_APP_PARTITION" != "1" ]]; then
  UIFLOW_BUILD_FOLDER_NAME="build-m5launcher"
fi
UIFLOW_BUILD_OUTPUT_FOLDER="$UIFLOW_M5STACK_PORT_FOLDER/$UIFLOW_BUILD_FOLDER_NAME"
GENERATED_FROZEN_MODULES_MANIFEST_FILE="$UIFLOW_M5STACK_PORT_FOLDER/cyberdeck_frozen_manifest.py"
ONE_TIME_SETUP_DONE_MARKER_FILE="$UIFLOW_M5STACK_PORT_FOLDER/.cyberdeck_one_time_setup_done"

REQUESTED_ACTION="${1:-build}"
SHOW_BUILD_INFO="${SHOW_BUILD_INFO:-1}"
if [[ "$REQUESTED_ACTION" == "info" ]]; then
  echo "$BUILD_INFORMATION"
  exit 0
fi
[[ "$SHOW_BUILD_INFO" == "0" ]] || echo "$BUILD_INFORMATION"

fail() { echo "ERROR: $*" >&2; exit 1; }
step() { echo; echo "==> $*"; }

# ----------------------------- two firmwares ---------------------------------
# "build" and "flash" make two .bin files, one after the other, each in its own build folder:
#  - FINISHED_FIRMWARE_BIN_OUTPUT_FILE (cyberdeck.bin): with the guest app slot (otadata,
#    ota_0, spiffs) and the CyberDeck bootloader. Flash it over USB at 0x0.
#  - M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE (cyberdeck-m5launcher.bin): no guest partitions,
#    stock bootloader, for installing with M5Launcher. CyberDeck sees there is no ota_0 and
#    hides "Install firmware".
# Each has its own build folder (build-cyberdeck and build-m5launcher), so after the
# first time both only rebuild what changed. The M5Launcher one is built first, so "flash"
# writes cyberdeck.bin at the end. BUILD_BOTH_FIRMWARES=0 (or GUEST_APP_PARTITION=0) builds one.
M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE="${M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE:-${FINISHED_FIRMWARE_BIN_OUTPUT_FILE%.bin}-m5launcher.bin}"
BUILD_BOTH_FIRMWARES="${BUILD_BOTH_FIRMWARES:-1}"
if [[ "$BUILD_BOTH_FIRMWARES" == "1" && "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" && \
      "$GUEST_APP_PARTITION" == "1" && ( "$REQUESTED_ACTION" == "build" || "$REQUESTED_ACTION" == "flash" ) ]]; then
  THIS_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
  step "Firmware 1 of 2: for M5Launcher, no guest app slot -> $M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE"
  BUILD_BOTH_FIRMWARES=0 SHOW_BUILD_INFO=0 GUEST_APP_PARTITION=0 \
    FINISHED_FIRMWARE_BIN_OUTPUT_FILE="$M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE" bash "$THIS_SCRIPT" build
  step "Firmware 2 of 2: with the guest app slot -> $FINISHED_FIRMWARE_BIN_OUTPUT_FILE"
  BUILD_BOTH_FIRMWARES=0 SHOW_BUILD_INFO=0 GUEST_APP_PARTITION=1 \
    FINISHED_FIRMWARE_BIN_OUTPUT_FILE="$FINISHED_FIRMWARE_BIN_OUTPUT_FILE" bash "$THIS_SCRIPT" "$REQUESTED_ACTION"
  step "Both firmwares ready"
  echo "   $FINISHED_FIRMWARE_BIN_OUTPUT_FILE  (guest app slot; flash over USB at 0x0)"
  echo "   $M5LAUNCHER_FIRMWARE_BIN_OUTPUT_FILE  (no guest app slot; install with M5Launcher)"
  exit 0
fi

# ----------------------------- first run: install what is missing ----------
# See "FIRST RUN" at the top for what this installs and where.

# 1. system tools: git, Python 3.9+ with venv, make and gcc (for mpy-cross and littlefs).
#    cmake, ninja and the ESP32-S3 compiler come later with ESP-IDF's own installer.
MISSING_SYSTEM_PACKAGES=()
for TOOL_AND_PACKAGE in git:git python3:python3 make:build-essential gcc:build-essential; do
  command -v "${TOOL_AND_PACKAGE%%:*}" >/dev/null 2>&1 || MISSING_SYSTEM_PACKAGES+=("${TOOL_AND_PACKAGE#*:}")
done
if command -v python3 >/dev/null 2>&1; then
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || fail "ESP-IDF needs Python 3.9 or newer"
  python3 -c 'import venv, ensurepip' 2>/dev/null || MISSING_SYSTEM_PACKAGES+=(python3-venv)
fi
if (( ${#MISSING_SYSTEM_PACKAGES[@]} )); then
  mapfile -t MISSING_SYSTEM_PACKAGES < <(printf '%s\n' "${MISSING_SYSTEM_PACKAGES[@]}" | sort -u)
  step "Missing system packages: ${MISSING_SYSTEM_PACKAGES[*]}"
  command -v apt-get >/dev/null 2>&1 || \
    fail "install them with your package manager (see https://docs.espressif.com/projects/esp-idf/en/stable/esp32s3/get-started/linux-macos-setup.html), then run this again"
  echo "   They can be installed now with:"
  echo "   sudo apt-get install -y ${MISSING_SYSTEM_PACKAGES[*]}"
  [[ -t 0 ]] || fail "run that command, then run this script again"
  read -r -p "   Install them now (asks for your password)? [y/N] " INSTALL_ANSWER
  [[ "$INSTALL_ANSWER" == [yY]* ]] || fail "install them, then run this script again"
  sudo apt-get update
  sudo apt-get install -y "${MISSING_SYSTEM_PACKAGES[@]}"
fi

# 2. UIFlow MicroPython, newest version
if [[ ! -d "$UIFLOW_M5STACK_PORT_FOLDER" ]]; then
  [[ ! -e "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER" ]] || [[ -z "$(ls -A "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER")" ]] || \
    fail "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER exists but is not UIFlow MicroPython (no m5stack/ folder); remove it or set UIFLOW_MICROPYTHON_REPOSITORY_FOLDER"
  step "Downloading the newest UIFlow MicroPython into $UIFLOW_MICROPYTHON_REPOSITORY_FOLDER"
  git clone --depth 1 "$UIFLOW_MICROPYTHON_GIT_URL" "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER"
fi
[[ -d "$UIFLOW_BOARD_FOLDER" ]] || fail "board $UIFLOW_BOARD_NAME not found in $UIFLOW_M5STACK_PORT_FOLDER/boards"

# 3. ESP-IDF in the version UIFlow asks for
if [[ -z "$ESP_IDF_VERSION" ]]; then
  # e.g. "git clone --depth 1 --branch v5.5.5 https://github.com/espressif/esp-idf.git"
  ESP_IDF_VERSION="$(grep -E 'clone .*espressif/esp-idf' "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER/README.md" 2>/dev/null \
    | grep -oE -- '--branch v[0-9]+\.[0-9]+(\.[0-9]+)?' | head -1 | cut -d' ' -f2 || true)"
  [[ -n "$ESP_IDF_VERSION" ]] || fail "could not read the ESP-IDF version from UIFlow's README.md; set ESP_IDF_VERSION (e.g. v5.5.5)"
fi
ESP_IDF_FOLDER="${ESP_IDF_FOLDER:-$HOME/esp/esp-idf-$ESP_IDF_VERSION}"
ESP_IDF_JUST_DOWNLOADED=0
if [[ ! -f "$ESP_IDF_FOLDER/export.sh" ]]; then
  [[ ! -e "$ESP_IDF_FOLDER" ]] || [[ -z "$(ls -A "$ESP_IDF_FOLDER")" ]] || \
    fail "$ESP_IDF_FOLDER exists but is not ESP-IDF (no export.sh); remove it or set ESP_IDF_FOLDER"
  step "Downloading ESP-IDF $ESP_IDF_VERSION into $ESP_IDF_FOLDER (about 2 GB, this takes a while)"
  mkdir -p "$(dirname "$ESP_IDF_FOLDER")"
  git -c advice.detachedHead=false clone --depth 1 --branch "$ESP_IDF_VERSION" "$ESP_IDF_GIT_URL" "$ESP_IDF_FOLDER"
  git -C "$ESP_IDF_FOLDER" submodule update --init --recursive --depth 1
  ESP_IDF_JUST_DOWNLOADED=1
else
  INSTALLED_ESP_IDF_VERSION="$(git -C "$ESP_IDF_FOLDER" describe --tags 2>/dev/null || true)"
  [[ -z "$INSTALLED_ESP_IDF_VERSION" || "$INSTALLED_ESP_IDF_VERSION" == "$ESP_IDF_VERSION"* ]] || \
    echo "WARNING: ESP-IDF in $ESP_IDF_FOLDER is $INSTALLED_ESP_IDF_VERSION, UIFlow asks for $ESP_IDF_VERSION."
fi

# 4. ESP-IDF tools and Python environment (in ~/.espressif): installed when new, or when
#    export.sh can't load them (e.g. a Python update removed the virtual environment)
if [[ "$ESP_IDF_JUST_DOWNLOADED" == "1" ]] || ! bash -c ". '$ESP_IDF_FOLDER/export.sh'" >/dev/null 2>&1; then
  step "Installing the ESP-IDF tools for the ESP32-S3 into ${IDF_TOOLS_PATH:-$HOME/.espressif} (compiler, Python environment...)"
  "$ESP_IDF_FOLDER/install.sh" esp32s3
fi

# ----------------------------- sanity checks ---------------------------------
[[ -d "$UIFLOW_BOARD_FOLDER" ]] || fail "board $UIFLOW_BOARD_NAME not found in $UIFLOW_M5STACK_PORT_FOLDER/boards"
[[ -d "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE" ]] || fail "freeze folder not found: $FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"
[[ -d "$FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM" ]] || fail "flash folder not found: $FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM"
[[ -f "$FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM/main.py" ]] || \
  echo "WARNING: no main.py in $FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM - nothing will start at boot."

# .mpy files in the freeze folder are frozen as they are (they must be built by an
# mpy-cross of the same .mpy version as the firmware). A module that exists as both
# .py and .mpy there would be frozen twice.
for FROZEN_MPY_FILE in "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"/*.mpy; do
  [[ -e "$FROZEN_MPY_FILE" ]] || continue
  if [[ -e "${FROZEN_MPY_FILE%.mpy}.py" ]]; then
    fail "$(basename "${FROZEN_MPY_FILE%.mpy}") is in the freeze folder as both .py and .mpy; keep only one"
  fi
done

# A module that exists in both folders: the /flash copy wins and hides the frozen one
# (MicroPython looks in /flash before the frozen modules)
for FROZEN_MODULE_FILE in "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"/*.py "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"/*.mpy; do
  [[ -e "$FROZEN_MODULE_FILE" ]] || continue
  FROZEN_MODULE_NAME="$(basename "${FROZEN_MODULE_FILE%.*}")"
  for FLASH_EXTENSION in py mpy; do
    if [[ -e "$FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM/$FROZEN_MODULE_NAME.$FLASH_EXTENSION" ]]; then
      echo "WARNING: $FROZEN_MODULE_NAME is in both folders; the /flash copy ($FROZEN_MODULE_NAME.$FLASH_EXTENSION) will be used, not the frozen one."
    fi
  done
done

# ----------------------------- ESP-IDF environment ---------------------------
step "Loading ESP-IDF environment from $ESP_IDF_FOLDER"
set +u                                   # export.sh uses unset variables
# shellcheck disable=SC1091
. "$ESP_IDF_FOLDER/export.sh" >/dev/null
set -u

cd "$UIFLOW_M5STACK_PORT_FOLDER"

# ----------------------------- extra actions ---------------------------------
if [[ "$REQUESTED_ACTION" == "clean" ]]; then
  step "Removing the build folders of both firmwares"
  rm -rf "$UIFLOW_M5STACK_PORT_FOLDER/build-cyberdeck" "$UIFLOW_M5STACK_PORT_FOLDER/build-m5launcher"
  exit 0
fi
if [[ "$REQUESTED_ACTION" == "setup" ]]; then
  rm -f "$ONE_TIME_SETUP_DONE_MARKER_FILE"
fi

# ----------------------------- one-time setup --------------------------------
if [[ ! -f "$ONE_TIME_SETUP_DONE_MARKER_FILE" ]]; then
  step "One-time setup: submodules, patches, littlefs tool, mpy-cross (this takes a while)"
  make submodules
  make patch
  make littlefs
  make mpy-cross
  touch "$ONE_TIME_SETUP_DONE_MARKER_FILE"
else
  echo "One-time setup already done (run './build_firmware.sh setup' to redo it)."
fi

# ----------------------------- CJK fonts -------------------------------------
UIFLOW_BOARD_CMAKE_FILE="$UIFLOW_BOARD_FOLDER/mpconfigboard.cmake"
if [[ "$REMOVE_CHINESE_JAPANESE_KOREAN_FONTS" == "1" ]]; then CJK_FONT_FLAG=0; else CJK_FONT_FLAG=1; fi
step "Chinese/Japanese/Korean fonts: $([[ $CJK_FONT_FLAG == 1 ]] && echo kept || echo removed)"
sed -i -E "s/^set\((FONT_ALIBABA[A-Z_]+_[A-Z]+24) [01]\)/set(\1 $CJK_FONT_FLAG)/" "$UIFLOW_BOARD_CMAKE_FILE"
grep -E "^set\(FONT_ALIBABA" "$UIFLOW_BOARD_CMAKE_FILE"

# ----------------------------- UIFlow patches --------------------------------
for UIFLOW_PATCH_FILE in "$UIFLOW_PATCHES_FOLDER"/*.patch; do
  [[ -e "$UIFLOW_PATCH_FILE" ]] || continue
  if git -C "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER" apply -R --check "$UIFLOW_PATCH_FILE" 2>/dev/null; then
    echo "UIFlow patch already applied: $(basename "$UIFLOW_PATCH_FILE")"
  elif git -C "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER" apply --check "$UIFLOW_PATCH_FILE" 2>/dev/null; then
    step "Applying UIFlow patch $(basename "$UIFLOW_PATCH_FILE")"
    git -C "$UIFLOW_MICROPYTHON_REPOSITORY_FOLDER" apply "$UIFLOW_PATCH_FILE"
  else
    fail "UIFlow patch $(basename "$UIFLOW_PATCH_FILE") does not apply (UIFlow changed?); update it or remove it from $UIFLOW_PATCHES_FOLDER"
  fi
done

# ----------------------------- size trimming ---------------------------------
# Rewrites the block between the ">>> build_firmware.sh" and "<<< build_firmware.sh"
# marker lines at the end of FILE (removes it when BODY is empty).
replace_build_script_block() {
  local FILE="$1" COMMENT="$2" BODY="$3"
  sed -i "\|^$COMMENT >>> build_firmware.sh|,\|^$COMMENT <<< build_firmware.sh|d" "$FILE"
  if [[ -n "$BODY" ]]; then
    printf '%s >>> build_firmware.sh: generated, rewritten on every build\n%s\n%s <<< build_firmware.sh\n' \
      "$COMMENT" "$BODY" "$COMMENT" >> "$FILE"
  fi
}

step "Montserrat font sizes kept: ${MONTSERRAT_FONT_SIZES_TO_KEEP:-none}"
[[ " $MONTSERRAT_FONT_SIZES_TO_KEEP " == *" 14 "* ]] || \
  echo "NOTE: Montserrat 14 is not kept; UIFlow's widgets.Label (its default font) would fail."
# CyberDeck code that still uses a Montserrat size that is left out breaks at run time
for MONTSERRAT_FONT_SIZE in 12 14 16 18 20 22 24 30 36 40 44 48; do
  [[ " $MONTSERRAT_FONT_SIZES_TO_KEEP " == *" $MONTSERRAT_FONT_SIZE "* ]] && continue
  FILES_USING_THE_SIZE="$(grep -l "FONTS\.Montserrat$MONTSERRAT_FONT_SIZE\b" \
    "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"/*.py "$FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM"/*.py 2>/dev/null || true)"
  [[ -z "$FILES_USING_THE_SIZE" ]] || \
    echo "WARNING: Montserrat$MONTSERRAT_FONT_SIZE is left out but still used in: $(echo $FILES_USING_THE_SIZE | xargs -n1 basename | tr '\n' ' ')"
done
for MONTSERRAT_FONT_SIZE in 12 14 16 18 20 22 24 30 36 40 44 48; do
  MONTSERRAT_FONT_FLAG=0
  [[ " $MONTSERRAT_FONT_SIZES_TO_KEEP " == *" $MONTSERRAT_FONT_SIZE "* ]] && MONTSERRAT_FONT_FLAG=1
  sed -i -E "s/^set\(FONT_MONTSERRAT_$MONTSERRAT_FONT_SIZE [01]\)/set(FONT_MONTSERRAT_$MONTSERRAT_FONT_SIZE $MONTSERRAT_FONT_FLAG)/" \
    "$UIFLOW_BOARD_CMAKE_FILE"
done

UIFLOW_BOARD_HEADER_FILE="$UIFLOW_BOARD_FOLDER/mpconfigboard.h"
BOARD_CMAKE_SETTINGS=""
BOARD_HEADER_SETTINGS=""
BOARD_SDKCONFIG_SETTINGS=""
# Keep the builder's folder names (e.g. /home/<user>/...) out of the firmware: some UIFlow C
# modules embed __FILE__, and ESP-IDF's path hiding does not cover them.
BOARD_CMAKE_SETTINGS+='get_filename_component(CYBERDECK_UIFLOW_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)'$'\n'
BOARD_CMAKE_SETTINGS+='add_compile_options("-ffile-prefix-map=${CYBERDECK_UIFLOW_ROOT}=uiflow-micropython" "-ffile-prefix-map=$ENV{IDF_PATH}=esp-idf")'$'\n'
if [[ "$REMOVE_HDMI_DISPLAY_SUPPORT" == "1" ]]; then
  BOARD_CMAKE_SETTINGS+="set(CYBERDECK_NO_HDMI 1)"$'\n'
fi
if [[ "$REMOVE_ETHERNET_MDNS_CAN_RF433_IR_ZIGBEE" == "1" ]]; then
  BOARD_CMAKE_SETTINGS+="set(CYBERDECK_NO_EXTRA_C_MODULES 1)"$'\n'
  BOARD_HEADER_SETTINGS+="#define MICROPY_PY_NETWORK_LAN              (0)"$'\n'
  BOARD_HEADER_SETTINGS+="#define MICROPY_HW_ENABLE_MDNS_QUERIES      (0)"$'\n'
  BOARD_HEADER_SETTINGS+="#define MICROPY_HW_ENABLE_MDNS_RESPONDER    (0)"$'\n'
fi
if [[ "$REMOVE_BLUETOOTH" == "1" ]]; then
  BOARD_HEADER_SETTINGS+="#define MICROPY_PY_BLUETOOTH                (0)"$'\n'
  BOARD_SDKCONFIG_SETTINGS+="CONFIG_BT_ENABLED=n"$'\n'
fi
step "HDMI displays: $([[ $REMOVE_HDMI_DISPLAY_SUPPORT == 1 ]] && echo removed || echo kept)," \
  "Bluetooth: $([[ $REMOVE_BLUETOOTH == 1 ]] && echo removed || echo kept)," \
  "Ethernet/mDNS/CAN/RF433/IR/Zigbee: $([[ $REMOVE_ETHERNET_MDNS_CAN_RF433_IR_ZIGBEE == 1 ]] && echo removed || echo kept)"
replace_build_script_block "$UIFLOW_BOARD_CMAKE_FILE" "#" "${BOARD_CMAKE_SETTINGS%$'\n'}"
replace_build_script_block "$UIFLOW_BOARD_HEADER_FILE" "//" "${BOARD_HEADER_SETTINGS%$'\n'}"
replace_build_script_block "$UIFLOW_BOARD_FOLDER/sdkconfig.board" "#" "${BOARD_SDKCONFIG_SETTINGS%$'\n'}"
# MicroPython keeps its generated module list (genhdr) between builds and does not drop
# modules whose source left the build, so the link fails. Wipe it when a setting changed.
TRIM_SETTINGS_STAMP="fonts=$MONTSERRAT_FONT_SIZES_TO_KEEP hdmi=$REMOVE_HDMI_DISPLAY_SUPPORT bt=$REMOVE_BLUETOOTH extra=$REMOVE_ETHERNET_MDNS_CAN_RF433_IR_ZIGBEE"
TRIM_SETTINGS_STAMP_FILE="$UIFLOW_BUILD_OUTPUT_FOLDER/.cyberdeck_trim_settings"
if [[ -d "$UIFLOW_BUILD_OUTPUT_FOLDER/genhdr" && "$(cat "$TRIM_SETTINGS_STAMP_FILE" 2>/dev/null)" != "$TRIM_SETTINGS_STAMP" ]]; then
  echo "Size-trimming settings changed: regenerating MicroPython's module and qstr lists."
  rm -rf "$UIFLOW_BUILD_OUTPUT_FOLDER/genhdr"
fi

# ----------------------------- partition table -------------------------------
UIFLOW_BOARD_SDKCONFIG_FILE="$UIFLOW_BOARD_FOLDER/sdkconfig.board"
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" ]]; then
  PARTITION_TABLE_CSV_NAME="partitions_8mb_cyberdeck.csv"
  (( APP_PARTITION_SIZE % 0x1000 == 0 && FLASH_FILESYSTEM_PARTITION_SIZE % 0x1000 == 0 )) || \
    fail "APP_PARTITION_SIZE and FLASH_FILESYSTEM_PARTITION_SIZE must be multiples of 0x1000"
  FLASH_FILESYSTEM_PARTITION_OFFSET=$(( 0x10000 + APP_PARTITION_SIZE ))
  FLASH_FILESYSTEM_PARTITION_END=$(( FLASH_FILESYSTEM_PARTITION_OFFSET + FLASH_FILESYSTEM_PARTITION_SIZE ))
  (( FLASH_FILESYSTEM_PARTITION_END <= 0x800000 )) || fail "partitions do not fit in 8 MB"
  if [[ "$GUEST_APP_PARTITION" == "1" ]]; then
    OTADATA_PARTITION_OFFSET=$FLASH_FILESYSTEM_PARTITION_END
    OTADATA_PARTITION_END=$(( OTADATA_PARTITION_OFFSET + 0x2000 ))
    # app partitions must start on a 64 KB boundary
    GUEST_APP_PARTITION_OFFSET=$(( (OTADATA_PARTITION_END + 0xFFFF) & ~0xFFFF ))
    (( GUEST_DATA_PARTITION_SIZE % 0x1000 == 0 )) || fail "GUEST_DATA_PARTITION_SIZE must be a multiple of 0x1000"
    GUEST_APP_PARTITION_SIZE=$(( 0x800000 - GUEST_APP_PARTITION_OFFSET - GUEST_DATA_PARTITION_SIZE ))
    GUEST_DATA_PARTITION_OFFSET=$(( GUEST_APP_PARTITION_OFFSET + GUEST_APP_PARTITION_SIZE ))
    (( GUEST_APP_PARTITION_SIZE >= 0x100000 )) || fail "less than 1 MB left for the guest app partition"
    (( GUEST_APP_PARTITION_OFFSET == OTADATA_PARTITION_END )) || \
      echo "NOTE: $(( (GUEST_APP_PARTITION_OFFSET - OTADATA_PARTITION_END) / 1024 )) KB unused before the guest app partition (64 KB alignment)."
  fi
  step "Small partition table: app $APP_PARTITION_SIZE + /flash $FLASH_FILESYSTEM_PARTITION_SIZE$([[ $GUEST_APP_PARTITION == 1 ]] && printf ' + guest app 0x%x + guest data 0x%x' $GUEST_APP_PARTITION_SIZE $GUEST_DATA_PARTITION_SIZE)"
  {
    echo "# Generated by build_firmware.sh - do not edit, it is rewritten on every build."
    echo "# Name,   Type, SubType, Offset,  Size, Flags"
    echo "nvs,      data, nvs,     0x9000,  0x6000,"
    echo "phy_init, data, phy,     0xf000,  0x1000,"
    printf "factory,  app,  factory, 0x10000, 0x%x,\n" "$APP_PARTITION_SIZE"
    printf "vfs,      data, fat,     0x%x, 0x%x,\n" "$FLASH_FILESYSTEM_PARTITION_OFFSET" "$FLASH_FILESYSTEM_PARTITION_SIZE"
    if [[ "$GUEST_APP_PARTITION" == "1" ]]; then
      printf "otadata,  data, ota,     0x%x, 0x2000,\n" "$OTADATA_PARTITION_OFFSET"
      printf "ota_0,    app,  ota_0,   0x%x, 0x%x,\n" "$GUEST_APP_PARTITION_OFFSET" "$GUEST_APP_PARTITION_SIZE"
      if (( GUEST_DATA_PARTITION_SIZE > 0 )); then
        printf "spiffs,   data, spiffs,  0x%x, 0x%x,\n" "$GUEST_DATA_PARTITION_OFFSET" "$GUEST_DATA_PARTITION_SIZE"
      fi
    fi
  } > "$UIFLOW_M5STACK_PORT_FOLDER/$PARTITION_TABLE_CSV_NAME"
  cat "$UIFLOW_M5STACK_PORT_FOLDER/$PARTITION_TABLE_CSV_NAME"
else
  PARTITION_TABLE_CSV_NAME="partitions_8mb.csv"
  step "Stock UIFlow 8 MB partition table"
fi
# The board's sdkconfig.board is applied last, so the line there wins over the 8 MB default.
sed -i '/^CONFIG_PARTITION_TABLE_CUSTOM_FILENAME=/d' "$UIFLOW_BOARD_SDKCONFIG_FILE"
echo "CONFIG_PARTITION_TABLE_CUSTOM_FILENAME=\"$PARTITION_TABLE_CSV_NAME\"" >> "$UIFLOW_BOARD_SDKCONFIG_FILE"
# An existing build keeps its own sdkconfig, which would ignore the change above.
if [[ -f "$UIFLOW_BUILD_OUTPUT_FOLDER/sdkconfig" ]]; then
  sed -i -E "s/^(CONFIG_PARTITION_TABLE_(CUSTOM_)?FILENAME=).*/\1\"$PARTITION_TABLE_CSV_NAME\"/" \
    "$UIFLOW_BUILD_OUTPUT_FOLDER/sdkconfig"
fi
# Bluetooth on/off changes many ESP-IDF options: when the existing build was made with the
# other setting, its sdkconfig is deleted so it is regenerated from the board defaults.
if [[ -f "$UIFLOW_BUILD_OUTPUT_FOLDER/sdkconfig" ]]; then
  if grep -q '^CONFIG_BT_ENABLED=y' "$UIFLOW_BUILD_OUTPUT_FOLDER/sdkconfig"; then BUILD_HAS_BLUETOOTH=1; else BUILD_HAS_BLUETOOTH=0; fi
  if [[ "$BUILD_HAS_BLUETOOTH" == "$REMOVE_BLUETOOTH" ]]; then
    step "Bluetooth setting changed: regenerating the ESP-IDF config (full rebuild)"
    rm -f "$UIFLOW_BUILD_OUTPUT_FOLDER/sdkconfig"
  fi
fi

# ----------------------------- bootloader ------------------------------------
# A component named "main" in m5stack/bootloader_components replaces ESP-IDF's bootloader
# main. The bootloader is a separate CMake project that only looks for components when it
# is configured, so a build folder's bootloader is rebuilt from scratch when the bootloader
# it needs changes. Each build folder remembers which one it was built with (stamp file),
# so switching between the two firmwares does not rebuild it.
UIFLOW_BOOTLOADER_MAIN_FOLDER="$UIFLOW_M5STACK_PORT_FOLDER/bootloader_components/main"
BOOTLOADER_STAMP_FILE="$UIFLOW_BUILD_OUTPUT_FOLDER/.cyberdeck_bootloader"
reset_bootloader_build() {
  rm -rf "$UIFLOW_BUILD_OUTPUT_FOLDER/bootloader" "$UIFLOW_BUILD_OUTPUT_FOLDER/bootloader-prefix"
}
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" && "$GUEST_APP_PARTITION" == "1" ]]; then
  [[ -f "$CYBERDECK_BOOTLOADER_FOLDER/main/bootloader_start.c" ]] || fail "CyberDeck bootloader not found in $CYBERDECK_BOOTLOADER_FOLDER/main"
  BOOTLOADER_WANTED="cyberdeck $(cd "$CYBERDECK_BOOTLOADER_FOLDER/main" && find . -type f | sort | xargs md5sum | md5sum | cut -c1-32)"
  BOOTLOADER_DESCRIPTION="CyberDeck bootloader (guest apps run until power off/on)"
  if ! diff -rq "$CYBERDECK_BOOTLOADER_FOLDER/main" "$UIFLOW_BOOTLOADER_MAIN_FOLDER" >/dev/null 2>&1; then
    rm -rf "$UIFLOW_BOOTLOADER_MAIN_FOLDER"
    cp -rp "$CYBERDECK_BOOTLOADER_FOLDER/main" "$UIFLOW_BOOTLOADER_MAIN_FOLDER"   # -p: same file times, no recompile
  fi
else
  BOOTLOADER_WANTED="stock"
  BOOTLOADER_DESCRIPTION="stock bootloader (no guest app partition)"
  rm -rf "$UIFLOW_BOOTLOADER_MAIN_FOLDER"
fi
if [[ "$(cat "$BOOTLOADER_STAMP_FILE" 2>/dev/null)" != "$BOOTLOADER_WANTED" ]]; then
  step "Bootloader: $BOOTLOADER_DESCRIPTION, built again for $UIFLOW_BUILD_FOLDER_NAME"
  reset_bootloader_build
  mkdir -p "$UIFLOW_BUILD_OUTPUT_FOLDER"
  echo "$BOOTLOADER_WANTED" > "$BOOTLOADER_STAMP_FILE"
else
  echo "Bootloader: $BOOTLOADER_DESCRIPTION, unchanged."
fi

# ----------------------------- /flash filesystem -----------------------------
step "Copying $FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM -> /flash"
rm -rf "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER"
mkdir -p "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER"
cp -rL "$FOLDER_WITH_FILES_TO_PUT_ON_FLASH_FILESYSTEM"/. "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER"/
# PC-side Python caches are useless on the device and only take flash space
find "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER" \( -name '__pycache__' -o -name '*.pyc' \) -prune -exec rm -rf {} +
ls -la "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER"

# UIFlow's own default /flash files (m5stack/fs/user): swapped for a copy of our files while
# make runs (an empty folder would make UIFlow's copy step fail), put back on exit, even on errors.
UIFLOW_DEFAULT_FLASH_FILES_FOLDER="$UIFLOW_M5STACK_PORT_FOLDER/fs/user"
restore_uiflow_default_flash_files() {
  if [[ -d "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER.uiflow-default" ]]; then
    rm -rf "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER"
    mv "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER.uiflow-default" "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER"
  fi
}
restore_uiflow_default_flash_files       # left over from an interrupted build
if [[ "$REMOVE_UIFLOW_DEFAULT_FLASH_FILES" == "1" ]]; then
  step "Leaving out UIFlow's default /flash files (res, apps, libs, certificate, README.md)"
  trap restore_uiflow_default_flash_files EXIT
  mv "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER" "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER.uiflow-default"
  mkdir -p "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER"
  cp -rL "$UIFLOW_BOARD_USER_FILESYSTEM_FOLDER"/. "$UIFLOW_DEFAULT_FLASH_FILES_FOLDER"/
fi

# ----------------------------- frozen modules manifest -----------------------
step "Writing frozen-modules manifest for $FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE"
{
  echo '# Generated by build_firmware.sh - do not edit, it is rewritten on every build.'
  if [[ "$BUILD_MINI_FIRMWARE_WITHOUT_UIFLOW_STARTUP_AND_CLOUD" == "1" ]]; then
    # Same as boards/manifest.py + boards/manifest_m5stack.py + the board manifest,
    # minus the UIFlow startup launcher (startup/*) and the cloud sync lib (ezdata).
    echo '# MINI build: UIFlow base without the startup launcher and ezdata'
    echo 'include("$(MPY_DIR)/../m5stack/modules/manifest.py")'
    if [[ "$REMOVE_M5_UNITS_AND_ACCESSORY_DRIVERS" == "1" ]]; then
      echo '# Accessory drivers trimmed: no unit / chain / usb / modbus, only the driver'
      echo '# modules used by hardware.MatrixKeyboard, hardware.Button and cap.GPSCap'
      UIFLOW_LIBRARY_MANIFESTS="bleuart software hardware image_plus m5ble m5espnow requests2 umqtt utility iot_devices cap"
      echo 'package("driver", ("__init__.py", "tca8418.py", "button.py", "atgm336h.py", "timer_thread.py"), base_path="$(MPY_DIR)/../m5stack/libs")'
    else
      UIFLOW_LIBRARY_MANIFESTS="bleuart driver software hardware image_plus m5ble m5espnow modbus/modbus requests2 umqtt utility iot_devices unit chain cap usb"
    fi
    if [[ "$REMOVE_BLUETOOTH" == "1" ]]; then
      UIFLOW_LIBRARY_MANIFESTS="$(echo " $UIFLOW_LIBRARY_MANIFESTS " | sed -e 's/ bleuart / /' -e 's/ m5ble / /')"
    fi
    for UIFLOW_LIBRARY_MANIFEST in $UIFLOW_LIBRARY_MANIFESTS; do
      echo "include(\"\$(MPY_DIR)/../m5stack/libs/$UIFLOW_LIBRARY_MANIFEST/manifest.py\")"
    done
    for UIFLOW_LIBRARY_MODULE in boot_option color_conv attitude_estimator label_plus pid warnings; do
      echo "module(\"$UIFLOW_LIBRARY_MODULE.py\", base_path=\"\$(MPY_DIR)/../m5stack/libs\")"
    done
    echo 'require("mip")'
    echo 'require("ntptime")'
    echo 'include("$(MPY_DIR)/extmod/asyncio")'
    echo 'require("ssl")'
  else
    echo '# Everything UIFlow normally includes (base libs + this board + startup launcher):'
    echo 'include("$(MPY_DIR)/../m5stack/boards/manifest.py")'
  fi
  echo '# Your modules:'
  echo "freeze(\"$(realpath "$FOLDER_WITH_MODULES_TO_FREEZE_INTO_FIRMWARE")\")"
} > "$GENERATED_FROZEN_MODULES_MANIFEST_FILE"
cat "$GENERATED_FROZEN_MODULES_MANIFEST_FILE"
# makemanifest.py only regenerates frozen_content.c when a module file is NEWER than it,
# so modules removed from the manifest (or deleted from the freeze folder) would stay in
# the firmware. Deleting it forces a fresh one (the compiled .mpy cache is still reused).
rm -f "$UIFLOW_BUILD_OUTPUT_FOLDER/frozen_content.c"

# ----------------------------- build -----------------------------------------
step "Building firmware for $UIFLOW_BOARD_NAME"
make BOARD="$UIFLOW_BOARD_NAME" BUILD="$UIFLOW_BUILD_FOLDER_NAME" FROZEN_MANIFEST="$GENERATED_FROZEN_MODULES_MANIFEST_FILE" pack_all

NEWEST_PACKED_FIRMWARE_BIN="$(ls -t "$UIFLOW_BUILD_OUTPUT_FOLDER"/uiflow-*.bin | head -1)"
mkdir -p "$(dirname "$FINISHED_FIRMWARE_BIN_OUTPUT_FILE")"
cp "$NEWEST_PACKED_FIRMWARE_BIN" "$FINISHED_FIRMWARE_BIN_OUTPUT_FILE"
# UIFlow's packer stops at the end of /flash. Fill the otadata partition with 0xFF
# (erased) too, so flashing the .bin always resets the boot choice to CyberDeck (factory)
# instead of leaving whatever an earlier firmware wrote at that address.
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" && "$GUEST_APP_PARTITION" == "1" ]]; then
  FINISHED_FIRMWARE_BIN_BYTES=$(stat -c %s "$FINISHED_FIRMWARE_BIN_OUTPUT_FILE")
  (( FINISHED_FIRMWARE_BIN_BYTES <= OTADATA_PARTITION_OFFSET )) || fail "packed .bin is bigger than expected"
  head -c $(( OTADATA_PARTITION_END - FINISHED_FIRMWARE_BIN_BYTES )) /dev/zero | tr '\0' '\377' \
    >> "$FINISHED_FIRMWARE_BIN_OUTPUT_FILE"
fi
echo "$TRIM_SETTINGS_STAMP" > "$TRIM_SETTINGS_STAMP_FILE"

step "Partition usage"
FIRMWARE_APP_IMAGE_BYTES=$(stat -c %s "$UIFLOW_BUILD_OUTPUT_FOLDER/micropython.bin")
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" ]]; then
  printf "   app  : %7d KB used of %5d KB (%d%%), %d KB free\n" \
    $(( FIRMWARE_APP_IMAGE_BYTES / 1024 )) $(( APP_PARTITION_SIZE / 1024 )) \
    $(( FIRMWARE_APP_IMAGE_BYTES * 100 / APP_PARTITION_SIZE )) $(( (APP_PARTITION_SIZE - FIRMWARE_APP_IMAGE_BYTES) / 1024 ))
  printf "   flash: %7d KB partition (/flash)\n" $(( FLASH_FILESYSTEM_PARTITION_SIZE / 1024 ))
  if [[ "$GUEST_APP_PARTITION" == "1" ]]; then
    printf "   guest: %7d KB app partition (ota_0) for other firmwares\n" $(( GUEST_APP_PARTITION_SIZE / 1024 ))
    if (( GUEST_DATA_PARTITION_SIZE > 0 )); then
      printf "   guest: %7d KB data partition (spiffs) for their files\n" $(( GUEST_DATA_PARTITION_SIZE / 1024 ))
    fi
  else
    printf "   unused flash after the last partition: %d KB\n" \
      $(( (0x800000 - 0x10000 - APP_PARTITION_SIZE - FLASH_FILESYSTEM_PARTITION_SIZE) / 1024 ))
  fi
else
  printf "   app image: %d KB\n" $(( FIRMWARE_APP_IMAGE_BYTES / 1024 ))
fi
step "Firmware ready: $FINISHED_FIRMWARE_BIN_OUTPUT_FILE"
if [[ "$SMALL_PARTITION_TABLE_FOR_M5LAUNCHER" == "1" && "$GUEST_APP_PARTITION" == "1" ]]; then
  echo "   Flash at offset 0x0 over USB (./build_firmware.sh flash). Installing it with M5Launcher"
  echo "   would not apply its partition table (no guest app partition)."
else
  echo "   Flash at offset 0x0, or copy it to the SD card and install it with M5Launcher."
fi

# ----------------------------- flash (optional) ------------------------------
if [[ "$REQUESTED_ACTION" == "flash" ]]; then
  step "Flashing to $SERIAL_PORT_OF_THE_CARDPUTER"
  esptool.py --chip esp32s3 --port "$SERIAL_PORT_OF_THE_CARDPUTER" --baud "$SERIAL_BAUD_RATE_FOR_FLASHING" \
    write_flash 0x0 "$FINISHED_FIRMWARE_BIN_OUTPUT_FILE"
fi
