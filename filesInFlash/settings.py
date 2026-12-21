import json, os

PATH = '/flash/settings.json'
DEFAULTS = {
    'firstTimeRun': 1,
    'brightness': 50,
    'autoOffMinutes': 5,             # power off after this many minutes without a key press, 0 = never
    'volume': 50,
    'theme': 0,
	'colorBackground': '0x0a0e16',   # = THEMES[0] (Neon)
	'colorText': '0x9fe7f0',
	'colorAccent': '0x8a2a6e',
	'colorBasic': '0x4a5568',
    'wlanSSID': '',
    'wlanPassword': '',
	'displayWidth': 240,
	'displayHeight': 135,
    'calendarUrl': '',
    'timezone': '0',
    'month': 1,
    'day': 1,
    'year': 2000,
    'hour': 0,
    'minute': 0,
    'guestApp': '',                  # name of the app in the guest slot (ota_0), '' = none

}

def exists():
	try:
		os.stat(PATH)
		return True
	except OSError:
		return False

def load():
    data = dict(DEFAULTS)              # missing keys fall back to defaults
    try:
        with open(PATH) as f:
            data.update(json.load(f))
    except (OSError, ValueError):      # no file yet, or corrupt file
        pass
    return data

def save(data):
    tmp = PATH + '.tmp'                # write to a temp file, then rename
    with open(tmp, 'w') as f:
        json.dump(data, f)
    try:
        os.rename(tmp, PATH)
    except OSError:
        os.remove(PATH)
        os.rename(tmp, PATH)
		
def ensure():
	if exists():
		try:
			with open(PATH) as f:
				json.load(f)
			return
		except ValueError:
			pass
	save(dict(DEFAULTS))
		
# ---------- backup on the SD card ----------
BACKUP_FOLDER = '/sd/cyberdeck'
BACKUP_PATH = BACKUP_FOLDER + '/settings.json'

def backup():
    # Settings > Backup: copies the settings to the SD card (raises OSError without a card)
    try:
        os.mkdir(BACKUP_FOLDER)
    except OSError:                    # already there (or no card: open() below says so)
        pass
    with open(BACKUP_PATH, 'w') as f:
        json.dump(load(), f)

def isDefault():
    # True while the settings in flash were never set up: no file, or the first boot setup
    # (Offline / Wi-Fi) not done yet, as after flashing the firmware
    return load()['firstTimeRun'] == 1

def restoreFromSd():
    # at boot: settings in flash still the default ones and a backup on the SD card -> use the
    # backup. Settings that were set up are kept. Returns True when the backup was used
    if not isDefault():
        return False
    try:
        with open(BACKUP_PATH) as f:
            data = json.load(f)
    except (OSError, ValueError):      # no card, no backup, or a damaged one
        return False
    if not isinstance(data, dict):
        return False
    merged = load()
    merged.update(data)
    save(merged)
    return True

def update(**changes):
	#updates one of more keys
	data = load()
	data.update(changes)
	save(data)
	return data

# themes: (name, colorText, colorBackground, colorBasic, colorAccent)
# dark tinted background, soft (not neon bright) text, a darker accent so the text on bars and
# selected rows stays readable, colorBasic for things not available
THEMES = (
    ('Neon',    0x9fe7f0, 0x0a0e16, 0x4a5568, 0x8a2a6e),   # cyberdeck: soft cyan on navy, plum magenta
    ('Warzone', 0xe8d5c0, 0x1a0f0c, 0x6b5a4e, 0x8b1e14),   # sand text, dark brown, blood red
    ('Matrix',  0x8fe3a0, 0x06100a, 0x3f5a47, 0x1f6b3a),   # green
    ('Amber',   0xffc46b, 0x140c02, 0x6e5636, 0x8a4b00),   # orange, old terminal
    ('Ice',     0xb5d4ff, 0x070c18, 0x4a5878, 0x1e4c9a),   # blue
    ('Violet',  0xd9c2ff, 0x0e0818, 0x5a4d70, 0x5b2a9a),   # purple
    ('Mono',    0xd0d0d0, 0x101010, 0x6a6a6a, 0x4a4a4a),   # gray
)

def themeIndex(theme):
    # unknown values fall back to the first theme
    try:
        theme = int(theme)
    except (TypeError, ValueError):
        return 0
    return theme if 0 <= theme < len(THEMES) else 0

def themeColors(theme):
    # (colorText, colorBackground, colorBasic, colorAccent)
    return THEMES[themeIndex(theme)][1:]

def updateTheme(theme):
    # saves the theme colors so the apps use them too
    name, text, background, basic, accent = THEMES[themeIndex(theme)]
    update(colorText=text, colorBackground=background, colorBasic=basic, colorAccent=accent)
    return name

def getTheme(theme):
    return THEMES[themeIndex(theme)][0]
