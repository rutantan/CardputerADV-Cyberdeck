#!/usr/bin/env python3
# make_screenshots.py - draws the README screenshots on a PC with emulator.py (needs Pillow).
#
#   python3 screenshots/make_screenshots.py            # every scene
#   python3 screenshots/make_screenshots.py calendar   # scenes whose name contains 'calendar'
#
# Each scene runs in its own process with a fresh /flash (filesInFlash/) and /sd (demo_sd/,
# made-up data only), types its keys and saves the screen as img/<scene>.png at 2x size.

import os
import shutil
import subprocess
import sys
import tempfile
import json

sys.dont_write_bytecode = True          # no __pycache__ in freeze/ from the emulated imports

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
IMG = os.path.join(HERE, 'img')
SCALE = 2

UP, DOWN, LEFT, RIGHT = 59, 46, 44, 47
ENTER, ESC, TAB, BS = 10, 96, 43, 8      # Tab: the Cardputer ADV sends 0x2B


def wait(ms):
    return ('wait', ms)


def play_stack(game):
    """Stack: a few rounds placed by hand (the block is put where it should stop, then the
    game's own key handler stacks it), so the picture is the same every time."""
    import random
    random.seed(7)
    game.setup()
    game.kb_pressed_event(32)                 # the bottom row stays where it is
    for shift in (0, 1, 0, -1, 0, 1):
        row, below = game.matrix[game.currentRow], game.matrix[game.currentRow + 1]
        color = next(c for c in row if c)
        width = sum(1 for c in row if c)
        filled = [i for i, c in enumerate(below) if c]
        start = (filled[0] if filled else 0) + shift
        start = max(0, min(start, game.maxBlockWidth - width))
        for i in range(game.maxBlockWidth):
            row[i] = color if start <= i < start + width else 0
        game.kb_pressed_event(32)
    game.drawMatrix()


# (name, module, function to call (None = the import runs it), keys, extra)
# extra: 'settings' (changes to /flash/settings.json), 'files' ({path: text} written first)
FM_IR = {'files': {'/flash/filemanager.txt': '/sd/cyberdeck/ir'}}
FM_NOTES = {'files': {'/flash/filemanager.txt': '/sd/cyberdeck/notes'}}
WIFI = {'settings': {'wlanSSID': 'Home-Network', 'wlanPassword': 'demo-password'}}
SCENES = [
    ('main_menu', 'main_cyberdeck', None, [], {}),
    ('apps_menu', 'main_cyberdeck', None, [ENTER], {}),
    ('tools_menu', 'main_cyberdeck', None, [DOWN, ENTER], {}),
    ('settings', 'main_cyberdeck', None, [DOWN, DOWN, ENTER], {}),
    ('calendar', 'appsCalendar', 'main', [ENTER], {}),
    ('contacts', 'appsContacts', 'main', [], {}),
    ('contact', 'appsContacts', 'main', [DOWN, DOWN, ENTER], {}),
    ('encyclopedia_results', 'appsKiwix', 'main', ['resistor', ENTER], {}),
    ('encyclopedia_article', 'appsKiwix', 'main', ['resistor', ENTER, ENTER], {}),
    ('gps_map', 'appsGPS', 'main', [DOWN] * 6 + [ENTER, wait(500)], {}),
    ('gps_info', 'appsGPS', 'main', [DOWN] * 6 + [ENTER, wait(500), TAB], {}),
    ('ir_device_type', 'toolsFileManager', 'main', [DOWN, ENTER, ENTER], FM_IR),
    ('ir_remote', 'toolsFileManager', 'main', [DOWN, ENTER, ENTER, ENTER], FM_IR),
    ('ir_buttons', 'toolsFileManager', 'main', [DOWN, ENTER, ENTER, ENTER, TAB], FM_IR),
    ('notes', 'appsNotes', 'main', [], {}),
    ('stack', 'gameStack', play_stack, [], {}),
    ('text_editor', 'toolsFileManager', 'main', [DOWN, DOWN, ENTER, ENTER], FM_NOTES),
    ('bt_keyboard', 'toolsBTKeyboard', 'main', [], {}),
    ('calculator', 'toolsCalculator', 'main', ['1500/3+2*21', ENTER], {}),
    ('file_manager', 'toolsFileManager', 'main', [ENTER, ENTER], {}),
    ('ssh', 'toolsSSHClient', 'main', [ENTER, 'pi@192.168.1.20'], WIFI),
    ('timer', 'toolsTimer', 'main', ['0230', ENTER, wait(2200)], {}),
]


def build_root():
    root = tempfile.mkdtemp(prefix='cyberdeck_')
    shutil.copytree(os.path.join(PROJECT, 'filesInFlash'), os.path.join(root, 'flash'),
                    ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copytree(os.path.join(HERE, 'demo_sd'), os.path.join(root, 'sd'))
    return root


def run_scene(scene):
    name, module, function, keys, extra = scene
    root = build_root()
    try:
        cfg = {'firstTimeRun': 0, 'autoOffMinutes': 0}
        cfg.update(extra.get('settings', {}))
        with open(os.path.join(root, 'flash', 'settings.json'), 'w') as f:
            json.dump(cfg, f)
        for path, text in extra.get('files', {}).items():
            with open(root + path, 'w') as f:
                f.write(text)
        os.chdir(root)
        import emulator
        raw = os.path.join(root, 'screen.png')
        emulator.run(module, keys, raw, root, function)
        from PIL import Image
        im = Image.open(raw)
        im.resize((im.width * SCALE, im.height * SCALE), Image.NEAREST).save(os.path.join(IMG, name + '.png'))
    finally:
        shutil.rmtree(root, ignore_errors=True)


def main():
    os.makedirs(IMG, exist_ok=True)
    if len(sys.argv) > 2 and sys.argv[1] == '--one':
        run_scene(next(s for s in SCENES if s[0] == sys.argv[2]))
        return
    wanted = sys.argv[1:]
    failed = []
    for scene in SCENES:
        if wanted and not any(w in scene[0] for w in wanted):
            continue
        r = subprocess.run([sys.executable, '-B', os.path.abspath(__file__), '--one', scene[0]],
                           capture_output=True, text=True, timeout=120)
        ok = r.returncode == 0 and os.path.exists(os.path.join(IMG, scene[0] + '.png'))
        print(('ok    ' if ok else 'FAIL  ') + scene[0])
        if not ok:
            failed.append(scene[0])
            print(r.stdout[-1500:], r.stderr[-3000:])
    if failed:
        sys.exit(1)


if __name__ == '__main__':
    main()
