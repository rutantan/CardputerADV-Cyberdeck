# Cyberdeck OS

A small menu-driven OS for the **M5Stack Cardputer ADV** (ESP32-S3, 8 MB flash, no PSRAM), written in
MicroPython on top of the UIFlow 2 firmware. Every app runs on its own: the menu stores the app's name and resets,
then the app starts with all the RAM. Pressing Esc (or quitting) in the app resets back to the menu.

The screenshots here (see [Screenshots](#screenshots)).

## Install
Each [release](https://github.com/rutantan/CardputerADV-Cyberdeck/releases) has two firmwares:

| File | For | How |
|---|---|---|
| `cyberdeck.bin` | Cyberdeck with a guest slot for another firmware (Meshtastic, games...) | Flash over USB at 0x0: `esptool.py --chip esp32s3 --port /dev/ttyACM0 write_flash 0x0 cyberdeck.bin` |
| `cyberdeck-m5launcher.bin` | Cyberdeck as one app among others in M5Launcher. No guest slot, no *Install firmware* | Copy it to the SD card and install it with M5Launcher |

M5Launcher does not apply a firmware's partition table, so `cyberdeck.bin` has to be flashed over USB.
Use *Settings > Backup sett.* before updating: the settings come back from the SD card after flashing.

---

## What goes where

| Place | What | How it gets there |
|---|---|---|
| Firmware (app partition) | Every app and library in `freeze/`, frozen (read-only, fast, less RAM) | `./build_firmware.sh` |
| `/flash` (internal, 700 KB) | `boot.py`, `main.py`, the launcher `main_cyberdeck.py`, `settings.py`, the fonts in `res/font/`, and the files the apps create | packed from `filesInFlash/` by `./build_firmware.sh` |
| `/sd` (micro SD card) | Your data: maps, encyclopedia, notes, contacts, IR remotes, calendar | copy manually |

An SD card is optional for most apps. It is **required** for the GPS map and the Encyclopedia.

### SD card layout
Every app keeps its files in `/sd/cyberdeck/`:
```
/sd/cyberdeck/
├── map/<zoom>/<x>/<y>.png      GPS map tiles (256×256 PNG)                     GPS
├── kiwix/                       encyclopedia index (docs.bin, docs/, index/...)  Encyclopedia
├── notes/                       notes (.txt)                                     Notes
├── contacts.vcf                 contacts (vCard)                                 Contacts
├── calendar.ics                 last downloaded calendar                         Calendar
├── ir/                          .ir remote files (Flipper Zero format)          IR remote
│   └── scanned/                 remotes recorded from a real remote
├── sshclient.txt                SSH input history                                SSH Client
└── sshknownhosts.txt            SSH host keys you trusted                        SSH Client
```
Apps create their own folders when they need them. A FAT32 card with 32GB works. You can also use a bigger one and create a 32GB partition.

### Files in /flash
| File | What |
|---|---|
| `settings.json` | All settings (Wi-Fi, theme, brightness, auto off, display size, time zone, `calendarUrl`...) |
| `next_app.txt` | Name of the app to start at the next boot (written by the menu, deleted on start) |
| `res/font/*.vlw` | Fonts: DejaVu Sans Condensed 10/12/16 (all screens), 48 digits and a few symbols, `0-9 + - , ; . : / \ * ^ M S H D Y m s h d y` (Timer), NK57 Mono 10 (SSH terminal), AlienLines16 (hidden text) |
| `notes/` | Notes saved to flash instead of the SD card |
| `calendar.ics` | Calendar, when there is no SD card (max 500 KB) |
| `filemanager.txt` | Folder the File Manager opens next time |
| `sshknownhosts.txt` | SSH host keys, when there is no SD card |

---

## First start
On the very first boot, Cyberdeck asks how to connect:
- **Offline**: no Wi-Fi.
- **Wi-Fi**: the Cardputer scans the networks around it. Scroll the list, press **Enter** on yours and type its password (open networks don't ask for one). **Scan again** at the bottom of the list scans again, and **Esc** goes back.

Keys work the same everywhere: `;` up, `.` down, `,` left, `/` right, **Enter** OK, **Esc** (the `` ` `` key) back.

## Main menu

<img src="screenshots/img/main_menu.png" width="320" alt="main menu"> <img src="screenshots/img/apps_menu.png" width="320" alt="apps menu"> <img src="screenshots/img/tools_menu.png" width="320" alt="tools menu">

- **Apps**: Calendar, Contacts, Encyclopedia, GPS - Lora Cap, IR remote, Notes, Stack - Game, Text Editor
- **Tools**: BT Keyboard, Calculator, File Manager, SSH Client, Timer, Torchlight
- **Settings**
- **Install firmware** / the name of an installed firmware: see [Guest firmware](#guest-firmware)

---

## Apps

### Calendar
Shows your agenda (today, next days...) from an `.ics` calendar link, such as Google Calendar's
"Secret address in iCal format".

<img src="screenshots/img/calendar.png" width="320" alt="calendar">

- **Needs:**
  - Wi-Fi to download.
  - The link set as `calendarUrl` in `/flash/settings.json`. Edit it with the File Manager → Open, or upload a `settings.json` through *OTA Update* or Thonny.
  - The date and time must be set (by Wi-Fi or in *Settings*).
- **Offline:** the last download is kept in `/sd/cyberdeck/calendar.ics`, or in `/flash/calendar.ics` without an SD card. It is shown when there is no Wi-Fi.
- **Details:** handles recurring events and named time zones (e.g. `Europe/London`). Event titles keep their accents.

### Contacts
An address book stored in one vCard file, `/sd/cyberdeck/contacts.vcf`. Any `.vcf` opened in the
File Manager opens here too.

<img src="screenshots/img/contacts.png" width="320" alt="contacts"> <img src="screenshots/img/contact.png" width="320" alt="contact">

- **Keys:** `;` `.` move, `,` `/` page, a letter jumps to names starting with it, Enter shows or edits a contact.
- **Import:** you can import an export from your phone or Google Contacts (vCard 2.1 / 3.0 / 4.0). Photos are skipped. Fields the form does not show are kept.
- **Accents:** name, company and address fields accept accents (see [Typing accents](#typing-accents)).

### IR remote
Uses the Cardputer's IR LED as a TV, soundbar or lights remote. The menu entry opens the File
Manager: pick a `.ir` file.

<img src="screenshots/img/ir_device_type.png" width="320" alt="ir device type"> <img src="screenshots/img/ir_remote.png" width="320" alt="ir remote"> <img src="screenshots/img/ir_buttons.png" width="320" alt="ir buttons">

- **Needs:** `.ir` files in the **Flipper Zero** format, e.g. from the Flipper-IRDB collection on GitHub. Put them in `/sd/cyberdeck/ir/`.
- **Choosing a device type:** opening a file asks for the type (TV, Soundbar/Speaker, Lights, Others), and the keys are laid out for it:
  - `o` on/off, `m` mute, `p` play/pause, `i` input;
  - `-` and `=` volume, arrows and Enter for navigation, digits for channels;
  - Tab switches to the full list of buttons in the file.
- **Supported signals:** raw signals, and these parsed protocols:

  | Protocol | Carrier | Common brands |
  |---|---|---|
  | NEC, NECext | 38 kHz | LG, Hisense, Toshiba, Sanyo, Sharp, Roku, Vizio and most others |
  | Samsung32 | 38 kHz | Samsung, JVC |
  | SIRC, SIRC15, SIRC20 (sent 3 times) | 40 kHz | Sony |
  | RC5, RC5X | 36 kHz | Philips (older), Hitachi, Telefunken, Medion, Bush, Grundig, Loewe, ViewSonic |
  | RC6 | 36 kHz | Philips |
  | Kaseikyo | 37 kHz | Panasonic |
  | RCA | 56 kHz | TCL, Thomson, Ffalcon |

  Buttons that use any other protocol (e.g. Pioneer) are left out of the list. For RC5/RC6 the toggle bit flips on every press, so pressing the same key twice counts as two presses.
- **Recorded remotes** are saved in `/sd/cyberdeck/ir/scanned/`. Open that folder in the File Manager and pick a file to use it as a remote.

### GPS - Lora Cap
Your position on an OpenStreetMap map, with coordinates, altitude and time.

<img src="screenshots/img/gps_map.png" width="320" alt="gps map"> <img src="screenshots/img/gps_info.png" width="320" alt="gps info">

- **Needs the Cap LoRa-1262 with GPS** on the Cardputer's back connector. Set its ID and GPS mode in the app's settings menu.
- **Map tiles** go on the SD card in the standard "slippy map" layout:
  ```
  /sd/cyberdeck/map/<zoom>/<x>/<y>.png      e.g. /sd/cyberdeck/map/15/15562/12425.png
  ```
  256×256 PNG, zoom 3–18; the map starts at zoom 15. Get them either way:
  - **Before you go:**
    - make your own tiles with QGIS from OpenStreetMap data (see [Making map tiles with QGIS](#making-map-tiles-with-qgis));
    - or use a tile downloader that exports `z/x/y.png` folders, with a tile source whose terms allow offline use. Bulk downloading from `tile.openstreetmap.org` is against the OSM tile policy.
    - Cover only the area you need at zooms 12–17: one city at zoom 16 is already thousands of tiles.
  - **On the way:** set *Map source* to **SD+WiFi** in the app. Missing tiles you look at are then downloaded over Wi-Fi and saved to the card. *WiFi idle off* turns the radio off again to save battery.
- **Keys on the map:**
  - arrows move;
  - `-` zooms out and `=` zooms in;
  - Backspace goes back to your position;
  - `G` asks for a latitude and longitude and marks it with a red cross, or a red arrow when it is off screen.

#### Making map tiles with QGIS
QGIS (free, <https://qgis.org>) can draw your own map tiles from OpenStreetMap data. The styles for
it are in [`map_styles/`](map_styles/), one `.qml` file per layer, each with its symbols and labels.

1. **Install the font.** Download **Noto Sans** (free, Google Fonts) and install it *before* opening
   QGIS. Without it, QGIS uses another font for the labels.
2. **Get the map data.** From <https://download.geofabrik.de>, open your continent, then your country
   or region, and download the shapefile zip (`<region>-latest-free.shp.zip`). Unzip it.
3. **Create the project.** QGIS → *Project → New*. Click the CRS button in the bottom-right corner
   and set **EPSG:3857** (WGS 84 / Pseudo-Mercator).
4. **Add the layers.** Drag the `.shp` files from the table below out of the unzipped folder into
   QGIS, or use *Layer → Add Layer → Add Vector Layer*.
5. **Put them in order.** In the Layers panel, drag them into the order of the table, row 1 on top.
6. **Load the styles.** For each layer: double-click it → *Symbology* → **Style** button (bottom left)
   → *Load Style…* → choose its `.qml` from `map_styles/` → *Load Style* → *OK*.

   | # | Layer | Style |
   |---|---|---|
   | 1 | `gis_osm_places_free_1` | `places_geofabrik.qml` |
   | 2 | `gis_osm_places_a_free_1` | `places_areas_geofabrik.qml` |
   | 3 | `gis_osm_transport_free_1` | `transport_points_geofabrik.qml` |
   | 4 | `gis_osm_pois_free_1` | `pois_points_geofabrik.qml` |
   | 5 | `gis_osm_pofw_free_1` | `places_of_worship_points_geofabrik.qml` |
   | 6 | `gis_osm_roads_free_1` | `roads_geofabrik.qml` |
   | 7 | `gis_osm_railways_free_1` | `railways_geofabrik.qml` |
   | 8 | `gis_osm_transport_a_free_1` | `transport_areas_geofabrik.qml` |
   | 9 | `gis_osm_pofw_a_free_1` | `places_of_worship_areas_geofabrik.qml` |
   | 10 | `gis_osm_pois_a_free_1` | `pois_areas_geofabrik.qml` |
   | 11 | `gis_osm_buildings_a_free_1` | `buildings_geofabrik.qml` |
   | 12 | `gis_osm_waterways_free_1` | `waterways_geofabrik.qml` |
   | 13 | `gis_osm_water_a_free_1` | `water_areas_geofabrik.qml` |
   | 14 | `gis_osm_natural_a_free_1` | `natural_areas_geofabrik.qml` |
   | 15 | `gis_osm_protected_areas_a_free_1` | `protected_areas_geofabrik.qml` |
   | 16 | `gis_osm_landuse_a_free_1` | `landuse_geofabrik.qml` |

   Layers ending in `_a` are areas (polygons). A style only loads on the geometry type it was made
   for. The error *"Cannot apply style with symbology to layer with a different geometry type"*
   means the wrong `.qml` was chosen for that layer.
7. **Generate the tiles.** *Processing → Toolbox* → search **Generate XYZ tiles (Directory)** and set:

   | Setting | Value |
   |---|---|
   | Extent | the area you want (from the map canvas or a layer) |
   | Minimum zoom | 12 |
   | Maximum zoom | 17 |
   | DPI | 96 (the styles' zoom levels are made for 96) |
   | Background colour | `#f2efe9` |
   | Tile format | **PNG** (the GPS app only reads `.png` tiles) |
   | Metatile size | 20 (prevents repeated labels at block edges) |
   | Tile width / height | 256 |
   | Use inverted tile Y axis (TMS) | **off** |
   | Output directory | a new empty folder, e.g. `map` |

   Click **Run**.
8. **Copy to the Cardputer.** Copy the *contents* of the output folder to the SD card as
   `/sd/cyberdeck/map/`, so the tiles end up as `/sd/cyberdeck/map/<zoom>/<x>/<y>.png`.

### Encyclopedia
Offline search and reading of Wikipedia-style articles (physics, chemistry, medicine...) made from Kiwix
`.zim` files.

<img src="screenshots/img/encyclopedia_results.png" width="320" alt="encyclopedia results"> <img src="screenshots/img/encyclopedia_article.png" width="320" alt="encyclopedia article">

- **Needs an index on the SD card in `/sd/cyberdeck/kiwix/`**, built on a PC from `.zim` files with the tools in [`kiwix_index_builder/`](kiwix_index_builder/README.md). Without it, the app says "Files should be put into /sd/cyberdeck/kiwix".
- **Search:** type words and press Enter. Plain letters are enough: "schrodinger" finds Schrödinger.
- **Results:** `;` `.` move, Enter opens the article.
- **Reading:**
  - `;` `.` scroll a line, `,` `/` a page;
  - Enter and Backspace go to the next or previous section;
  - Esc goes back.

### Notes
Plain-text notes in `/sd/cyberdeck/notes/`, or `/flash/notes/` without an SD card. They open in the Text Editor.

<img src="screenshots/img/notes.png" width="320" alt="notes">

- **Keys:** `,` `/` switch between SD and FLASH, Enter opens a note or *Create new*, Esc opens a menu (Rename, Copy, Delete, Quit).

### Text Editor
Edits any text file. The menu entry opens the File Manager: pick a file.

<img src="screenshots/img/text_editor.png" width="320" alt="text editor">

- **Keys:**
  - arrows are Fn + `;` `.` `,` `/`, because the plain keys type their characters;
  - Esc opens a menu (Close, Save, Save as, Save and quit, Delete, Quit).
- **Fn lock:** pressing Fn on its own locks it, so `;` `.` `,` `/` move the cursor like the arrows, which is easier for reading.
- **Accents:** typing accents works (see [Typing accents](#typing-accents)).

### Stack - Game
A stacking game. Any key drops the block, Enter pauses, Esc quits.

<img src="screenshots/img/stack.png" width="320" alt="stack">

---

## Tools

### File Manager
Browses the SD card and `/flash`.

<img src="screenshots/img/file_manager.png" width="320" alt="file manager">

- **Keys:** Enter opens a folder or file. Tab shows the options (Open, Rename, Copy, New folder, Delete). Left (`,`) and right (`/`) jump one page up or down.
- **Opening a file:**
  - `.ir` → IR remote;
  - `.vcf` → Contacts;
  - `.bin` → install it as [guest firmware](#guest-firmware);
  - anything else → Text Editor.

### BT Keyboard
Turns the Cardputer into a Bluetooth keyboard and remote for a TV, phone or computer.

<img src="screenshots/img/bt_keyboard.png" width="320" alt="bt keyboard">

- **Pairing:** pair "Cardputer Keyboard" once on the device (Android TV / Google TV: Settings → Remotes & accessories → Pair accessory). The bond is saved in `/flash/bt_keyboard_secrets.json`, so it connects again by itself next time.
- **Needs:** a firmware with Bluetooth (`REMOVE_BLUETOOTH=0` in `build_firmware.sh`, the default).
- **Modes:** Fn+Tab goes to the next one. In the two TV modes plain Tab does too; in Android mode Tab types a Tab.
  - **TV Remote:** the keys of the IR remote's TV screen: `;` `,` `.` `/` arrows, Enter OK, Backspace back, `h` home, `m` mute, `-`/`=` volume, `[`/`]` channel, `p` play/pause, `s` settings, `n` menu, digits.
  - **TV Type:** every key types. Fn+H home, Fn+Backspace back, Fn+`-`/`=` volume, Fn+M mute, Fn+P play/pause, Fn+`[`/`]` previous/next, Fn+F search, Fn+S settings, Fn+N menu, Fn+O power.
  - **Android:** every key types, Tab too. Fn+H home, Fn+Backspace back, Fn+A recent apps, Fn+N notifications, Fn+S screenshot, Fn+K shortcut list, Fn+L lock (Android 15+), Fn+B browser, Fn+Space next keyboard language, Fn+O power, Fn+`-`/`=` volume, Fn+M mute, Fn+P play/pause, Fn+`[`/`]` previous/next, Fn+F search. Alt+Tab switches to the last app.
- **In the typing modes:** Shift, Ctrl and Alt work as on a keyboard, Opt is Meta (the Windows / Search key, so Android's Meta shortcuts work), Fn+`;` `,` `.` `/` are the arrows and Fn+Esc is Esc.
- **Keys:** Esc leaves the app, Opt+Backspace forgets the paired devices.
- **Limits:** the US key layout only (no accented letters), and the `` ` `` character can't be typed. Fn+letter needs the Cardputer ADV. Settings (`s`, Fn+S on the TV) sends the code of Haier's Google TV remote; other TVs may ignore it.

### Timer
A countdown in minutes:seconds (MM:SS). It starts at 01:00 and goes up to 23:59.

<img src="screenshots/img/timer.png" width="320" alt="timer">

- **Keys:** `;` `.` add or remove 5 minutes. Number keys type the time like on a microwave (`1` `2` `3` `0` = 12:30) and Backspace removes the last digit. Enter starts or stops, `,` `/` change the volume (saved when you leave with Esc).
- **After zero:** it keeps counting as a negative time (-00:01, -00:02...) until you press Enter, or until -10:00, where it stops by itself.
- **G15/G2 buttons** (pulled to GND): start the countdown again from the set time, also when it is stopped.
- **Auto off:** paused while the timer runs; it starts counting when the timer stops (Enter or -10:00). The G15/G2 buttons count as key presses.

### Calculator
Type an expression, then press Enter or `=`.

<img src="screenshots/img/calculator.png" width="320" alt="calculator">

- **Keys:** `x` multiplies, `_` types a minus sign.
- **Display:** the last two results stay on screen.

### SSH Client
Logs in to `user@host[:port]` with a password and gives you a shell.

<img src="screenshots/img/ssh.png" width="320" alt="ssh">

- **Needs:** Wi-Fi.
- **Screen:** the output uses the NK57 Mono 10 font. You type in the input line at the bottom, and Enter sends it.
- **Keys:**
  - Fn+`;` and Fn+`.` browse the history;
  - Fn+`,` and Fn+`/` scroll the output;
  - Ctrl+letter sends a control key;
  - Fn+Esc sends Esc;
  - Ctrl+Esc opens a menu.
- **Saved files:**
  - The history goes to `/sd/cyberdeck/sshclient.txt` and is only kept in memory without an SD card.
  - Trusted host keys go to `/sd/cyberdeck/sshknownhosts.txt`, or `/flash/sshknownhosts.txt` without an SD card.
  - A changed host key is reported before you log in.

### Torchlight
Turns the screen white at full brightness.
- **Keys:** Esc goes back to the menu.

---

## Settings

<img src="screenshots/img/settings.png" width="320" alt="settings">

| Setting | What |
|---|---|
| WLAN | Wi-Fi on/off |
| WLAN Setup | Scans for networks: pick yours from the list and type its password. The right column shows the saved network |
| Brightness, Display size, Theme | Screen. Themes recolor every app. |
| Auto off | Powers off after this many minutes without a key press, in every app (default 5, up to 60). Left/right change it by 1 minute; left from 1 turns it OFF. A running Timer and the OTA Update screen keep the Cardputer on; the count starts when they stop. |
| Date, Time, Timezone | Clock. With Wi-Fi, the clock is set from the internet. |
| Storage | Space used / total on `/flash` |
| OTA Update | Starts an access point with an upload page. Open the address shown on screen from a phone or PC, then upload a `.py`, `.mpy` or `.json` file to `/flash`. A file uploaded there replaces the frozen version of that module, so you can fix an app without rebuilding the firmware. |
| Restore previous | Undo the last OTA upload |
| Backup sett. | Saves the settings (not notes or other files) to the SD card (`/sd/cyberdeck/settings.json`). At boot, if the settings in `/flash` are still the defaults (as after flashing the firmware), the backup is used instead. Settings you already set up are never replaced. |
| Version | The Cyberdeck version (1.1) |

## Typing accents
In text entry fields that allow accents (Contacts, Text Editor), `'` `^` `~` `"` wait for the next letter:

| Type | Get |
|---|---|
| `'` + `e` | é (also á í ó ú ý ç) |
| `^` + `o` | ô (also â ê î û) |
| `~` + `a` | ã (also õ ñ) |
| `"` + `u` | ü (also ä ë ï ö ÿ) |
| `''` or `'` + space | a plain `'` |

A key that takes no accent is typed after the accent mark: `'k` gives `'k`. While an accent is waiting, the
cursor shows it (`'_`). File names, passwords, addresses and searches don't use accents.

## Guest firmware
Any other Cardputer firmware `.bin` (another OS, a game) can live next to Cyberdeck in the guest slot (3.8 MB). A 448 KB `spiffs` partition next to it holds the guest's own files (Arduino firmwares such as Meshtastic keep their settings there). Changing the partition table means flashing the Cyberdeck `.bin` over USB at 0x0 once. That also rewrites `/flash` (settings, notes kept in flash: copy them to the SD card first), and the guest has to be installed again.
1. *Install firmware* opens the File Manager. Pick the `.bin` and it is checked and installed.
2. Its name then appears in the main menu. Choose it to start it.
3. It keeps running when it restarts itself. Switching the Cardputer off and on (or the reset button) goes back to Cyberdeck.

`cyberdeck-m5launcher.bin` (for M5Launcher) has no guest slot, so its main menu has no *Install firmware* entry.

---

## Building the firmware (PC)
```bash
./build_firmware.sh            # build cyberdeck.bin and cyberdeck-m5launcher.bin
./build_firmware.sh flash      # build both and flash cyberdeck.bin over USB
./build_firmware.sh setup      # run UIFlow's one-time setup again
./build_firmware.sh clean      # delete both build folders (full rebuild next time)
./build_firmware.sh info       # only show what gets installed and what is changed in UIFlow
```
Each time it starts, the script shows the same information as this section: what it installs and how it changes
UIFlow. `SHOW_BUILD_INFO=0 ./build_firmware.sh` hides it.
Tested on Linux (Ubuntu/Debian). The first run downloads and installs everything the build needs, so it
takes a while (about 30–60 minutes and 4 GB of disk). Later builds take a few minutes.

**What the first run puts on your computer.** Each step is skipped when it is already there:
1. **System packages:** `git`, `python3` (3.9 or newer), `python3-venv` and `build-essential` (`make`, `gcc`). Only the missing ones are installed, with `sudo apt-get install`, and only after you answer **y**. On other Linux distributions the script lists them and stops.
2. **UIFlow MicroPython**, the newest version from [m5stack/uiflow-micropython](https://github.com/m5stack/uiflow-micropython) (about 160 MB), into `uiflow-micropython/` in this folder.
3. **ESP-IDF**, Espressif's SDK, from [espressif/esp-idf](https://github.com/espressif/esp-idf) (about 2 GB). It gets the version that UIFlow's README asks for (now v5.5.5) and goes into `~/esp/esp-idf-<version>`.
4. **The ESP-IDF tools:** ESP-IDF's installer (`install.sh esp32s3`) adds the ESP32-S3 compiler, cmake, ninja, OpenOCD and a Python virtual environment with esptool. They all go into `~/.espressif` (about 1.5 GB). Nothing is added to your shell profile: the script loads this environment by itself each time it runs.
5. **UIFlow's one-time setup**, inside the UIFlow folder: its git submodules, its patches, the littlefs tool and `mpy-cross`.

To remove all of it, delete the UIFlow folder, the ESP-IDF folder and `~/.espressif`.

**Your own paths.** If ESP-IDF or UIFlow are already somewhere else on your computer, put their paths in a
`build_firmware.local.sh` file next to the script. The script reads that file first, and `.gitignore` keeps it out of git:
```bash
ESP_IDF_FOLDER="$HOME/esp/esp-idf-v5.5.5"
UIFLOW_MICROPYTHON_REPOSITORY_FOLDER="$HOME/src/uiflow-micropython"
```
You can also set any setting from the top of `build_firmware.sh` on the command line, e.g. `SERIAL_PORT_OF_THE_CARDPUTER=/dev/ttyACM1 ./build_firmware.sh flash`.

**Newest UIFlow:** the first run downloads the newest UIFlow. The patches in `uiflow-patches/` are made for the
UIFlow version of the time. If a newer UIFlow changed those files, the build stops and names the patch that no longer applies.

- Everything in `freeze/` is frozen into the firmware, and `filesInFlash/` becomes `/flash`. The script explains its settings at the top.
- Montserrat fonts are left out (all screens use the DejaVu `.vlw` fonts), which leaves room for more apps.
- **Partitions (8 MB):**
  - app 3.0 MB: about 2.4 MB used;
  - `/flash` 700 KB;
  - guest slot 3.8 MB, plus 448 KB `spiffs` for the guest's files (`cyberdeck.bin` only).
- **Two firmwares:** each build makes both, one after the other:
  - `cyberdeck.bin` has the guest slot and the CyberDeck bootloader. Flash it over USB at 0x0, because M5Launcher does not apply a partition table.
  - `cyberdeck-m5launcher.bin` has no guest partitions and uses the stock bootloader. Install it with M5Launcher from the SD card.

  Each has its own build folder in UIFlow (`build-cyberdeck` and `build-m5launcher`), so after the first build both only rebuild what changed. `BUILD_BOTH_FIRMWARES=0` builds only `cyberdeck.bin`.
- **To flash a ready `.bin` by hand:**
  1. Install esptool: `pipx install esptool`, or use the one in ESP-IDF's environment.
  2. Find the Cardputer's port: `ls /dev/ttyACM* /dev/ttyUSB*`, or run `dmesg | tail -n 15` right after plugging it in.
  3. Flash it:
     ```bash
     esptool.py --chip esp32-s3 --port /dev/ttyACM0 write_flash 0x0 cyberdeck.bin      # install
     esptool.py --chip esp32-s3 --port /dev/ttyACM0 write_flash -e 0x0 cyberdeck.bin   # erase the flash, then install
     ```

### How UIFlow is patched
The build changes UIFlow's source in two ways: with the patch files in `uiflow-patches/`, and with edits
the script makes on every build.

**Applying the patches.** On every run, the script takes each `uiflow-patches/*.patch` (`git diff` format) and:
1. runs `git apply -R --check`. If that works, the patch is already applied and is skipped;
2. otherwise runs `git apply --check`. If that works, it applies the patch with `git apply`;
3. otherwise UIFlow has changed those lines, and the build stops and names the patch.

**Making or updating a patch.** Edit the files in the UIFlow folder, then save the changes from inside it:
```bash
git diff > ../uiflow-patches/my-change.patch        # or: git diff -- file1 file2 > ...
```
When a UIFlow update breaks a patch:
1. undo the patch with `git checkout -- .`;
2. make the same edits again on the new code;
3. save a new patch with `git diff`.

**What `cyberdeck-size-switches.patch` changes.** It only adds on/off switches. They are off by default, so with
them off UIFlow builds exactly as stock. The script turns them on through its `REMOVE_*` settings.

| UIFlow file | Change | Why |
|---|---|---|
| `m5stack/cmodules/cmodules.cmake` | Builds the m5can, rf433, rmt_ir and esp_zigbee_host C modules only when `CYBERDECK_NO_EXTRA_C_MODULES` is not set | Leaves out CAN, 433 MHz radio, the IR driver and Zigbee (~190 KB, together with Ethernet and mDNS) |
| `m5stack/components/M5Unified/CMakeLists.txt` | Passes `CYBERDECK_NO_HDMI` to the compiler | So the next file can see the switch |
| `m5stack/components/M5Unified/mpy_m5unified.cpp` | Wraps the HDMI displays (M5AtomDisplay, M5ModuleDisplay) in `#ifndef CYBERDECK_NO_HDMI` | Leaves out HDMI support and its FPGA bitstream (~250 KB) |
| `m5stack/main.c` | `rmt_ir_deinit()` is declared weak and is only called if it exists | Otherwise the firmware fails to link without the rmt_ir module |
| `m5stack/network_lan.c` | `lan_connected` moved outside the Ethernet `#if` | `webrepl.c` reads it even when Ethernet is compiled out |

**What `cyberdeck-keyboard-irq-fix.patch` changes.** It's a bug fix, and it's always on.

| UIFlow file | Change | Why |
|---|---|---|
| `m5stack/libs/hardware/keyboard/__init__.py` | The key interrupt handler of the Cardputer ADV keyboard reads the keys and calls the key callback directly, instead of scheduling each step again with `micropython.schedule` | When an app was busy, that queue (4 places) filled up. Keys were lost, and the interrupt was never cleared, so the keyboard stopped working |

**What the script changes in UIFlow on every build** (not in the patch):
- `boards/M5STACK_CardputerADV/mpconfigboard.cmake`: the CJK and Montserrat font flags, plus the switches above, in a marked block at the end.
- `boards/M5STACK_CardputerADV/mpconfigboard.h`: Ethernet, mDNS and (if chosen) Bluetooth turned off.
- `boards/M5STACK_CardputerADV/sdkconfig.board`: the partition table name and the Bluetooth setting.
- `m5stack/partitions_8mb_cyberdeck.csv`: the partition table (app, `/flash`, otadata, guest app slot).
- `m5stack/bootloader_components/main`: the CyberDeck bootloader from `bootloader/`, which replaces ESP-IDF's. It boots the guest app only after a software reset (CyberDeck starting it, or the guest restarting itself); power on, reset button and USB resets boot CyberDeck, which then clears the guest choice.
- `m5stack/cyberdeck_frozen_manifest.py`: the list of frozen modules. It has UIFlow's libraries without the startup launcher, cloud sync and unused drivers, plus `freeze/`.
- `m5stack/fs/user`: UIFlow's default `/flash` files. They are swapped for `filesInFlash/` while the build runs, then put back.

Only the patches depend on UIFlow's code staying the same.

### Screenshots
The screenshots in this README are made on a PC, not on the Cardputer:
```bash
python3 screenshots/make_screenshots.py            # every screenshot (needs Pillow)
python3 screenshots/make_screenshots.py calendar   # only the ones whose name contains "calendar"
```
- `screenshots/emulator.py` runs the real apps from `freeze/` with fake hardware. It draws the 240×135 screen with the same `.vlw` fonts as the device, so text looks the same.
- Each screenshot is a list of key presses in `make_screenshots.py`. The images go to `screenshots/img/` at 2× size.
- The apps read made-up data from `screenshots/demo_sd/` (contacts, calendar, notes, a Samsung TV `.ir` file, a few OpenStreetMap tiles of Greenwich). `screenshots/build_demo_kiwix.py` builds its small Encyclopedia index.

## Folders
| Folder | What |
|---|---|
| `freeze/` | Apps (`apps*`, `tools*`, `gameStack`) and shared libraries (`lib_*`) |
| `filesInFlash/` | Files for `/flash`: boot, launcher, settings, fonts |
| `kiwix_index_builder/` | PC scripts that turn Kiwix `.zim` files into the Encyclopedia index |
| `screenshots/` | PC emulator and demo data that make the README screenshots |
| `map_styles/` | QGIS styles (`.qml`) for making GPS map tiles from OpenStreetMap data |
| `uiflow-patches/`, `bootloader/` | Changes to UIFlow and the CyberDeck bootloader, used by `build_firmware.sh` |
| `uiflow-micropython/` | UIFlow MicroPython, downloaded by `build_firmware.sh` on the first run (not in git) |

## License
Cyberdeck is free for **non-commercial** use under the [PolyForm Noncommercial License 1.0.0](LICENSE).
Personal use, study, hobby projects, and changing and sharing the code are all fine, as long as the license
and its copyright notice come along.

**Commercial use needs my permission.** That includes selling Cyberdeck or a changed version, and shipping it
on a device that is sold. To ask, open an issue on [this repository](https://github.com/rutantan/CardputerADV-Cyberdeck/issues).

Some parts were written by others and keep their own licenses: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
