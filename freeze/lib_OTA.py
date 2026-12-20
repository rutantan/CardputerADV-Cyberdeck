# lib_OTA.py - web update (AP + upload page) for the Cardputer launcher
import os, sys, time, gc
import machine
import network
import M5
from M5 import *
import lib_UI                   # fonts (lib_UI.FONT_12 / FONT_16)

DIR = '/flash/'
# what can be written from the phone (path = DIR + name): any name made of letters,
# digits and _ with one of these extensions. Files in /flash are found before the
# frozen modules, so an upload replaces the frozen version of that module.
EXTENSIONS = ('.py', '.mpy', '.json')
# boot.* and main.* start the device: a bad upload could stop it from booting
BLOCKED = ('boot', 'main')
# endings used for the update's own files (x_new.py, x_old.py, x_tmp.py)
RESERVED_ENDINGS = ('_new', '_old', '_tmp')
MAX_NAME = 40
LAST_FILE = DIR + 'ota_last.txt'   # name of the last uploaded file, for restore()
MIN_BATTERY = 10
MAX_SIZE = 200000          # 200kb max
TIMEOUT_MS = 300000        # 5 min without activity
SSID = 'Cardputer-Update'

PAGE_HEAD = """<!doctype html>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Cardputer OS update</title>
<body style="font-family:sans-serif;padding:16px">
<h2>Cardputer OS update</h2>
<p>1. Choose the file:</p>
<input type="file" id="f" onchange="pick()">
<p>2. Name on the device (.py, .mpy or .json, letters, digits and _ only;
boot and main can't be replaced):</p>
<input id="t" style="font-size:18px" size="24"><br><br>"""

PAGE_TAIL = """
<button onclick="go()" style="font-size:18px;padding:8px 16px">Upload</button>
<p id="s"></p>
<script>
function pick(){
  var f=document.getElementById('f').files[0];
  if(f)document.getElementById('t').value=f.name;
}
async function go(){
  var f=document.getElementById('f').files[0], t=document.getElementById('t'), s=document.getElementById('s');
  if(!f){s.textContent='Choose a file first';return}
  if(!t.value){s.textContent='Type the name first';return}
  s.textContent='Uploading '+f.size+' bytes to '+t.value+'...';
  try{
    var r=await fetch('/upload?name='+encodeURIComponent(t.value),{method:'POST',body:f});
    s.textContent=await r.text();
  }catch(e){s.textContent='Connection lost (device may be restarting)'}
}
</script>
</body>"""

_sock = None
_deadline = 0
_pass = ''
_changed = False

# filled by init()
_sta = None
_ap = None
_drawText = None
_restoreWlan = None
_onExit = None
_getColors = None


def init(sta, ap, drawText, restoreWlan, onExit, getColors):
  global _sta, _ap, _drawText, _restoreWlan, _onExit, _getColors
  _sta = sta                    # STA interface object
  _ap = ap                      # AP interface object
  _drawText = drawText          # drawTextCentered(text, x, y, color, font)
  _restoreWlan = restoreWlan    # puts Wi-Fi back to the user's normal state
  _onExit = onExit              # redraws the launcher menu
  _getColors = getColors        # returns (colorText, colorBackground)


# ---- helpers ----
def _page():
  return PAGE_HEAD + PAGE_TAIL

def _split(name):
  # 'lib_OTA.mpy' -> ('lib_OTA', '.mpy')
  dot = name.rfind('.')
  return name[:dot], name[dot:]

def _valid_name(name):
  if not name or len(name) > MAX_NAME or '.' not in name:
    return False
  base, ext = _split(name)
  if not base or ext not in EXTENSIONS or base in BLOCKED:
    return False
  for end in RESERVED_ENDINGS:
    if base.endswith(end):
      return False
  for ch in base:
    if not (ch.isalpha() or ch.isdigit() or ch == '_'):
      return False
  return True

def _sib(path, tag):
  # '/flash/appsGPS.mpy' + 'new' -> '/flash/appsGPS_new.mpy'
  base, ext = _split(path)
  return base + '_' + tag + ext

def _exists(path):
  try:
    os.stat(path)
    return True
  except OSError:
    return False

def _remove(path):
  try:
    os.remove(path)
  except OSError:
    pass

def _copy(src, dst):
  with open(src, 'rb') as fi:
    with open(dst, 'wb') as fo:
      while True:
        chunk = fi.read(1024)
        if not chunk:
          break
        fo.write(chunk)

def _replace(src, dst):
  try:
    os.rename(src, dst)
  except OSError:
    os.remove(dst)
    os.rename(src, dst)

def _message(lines, seconds=2):
  colorText, colorBg = _getColors()
  M5.Display.fillScreen(colorBg)
  y = 45
  for t in lines:
    _drawText(t, 120, y, colorText, lib_UI.FONT_16)
    y += 24
  time.sleep(seconds)

def _draw(status):
  colorText, colorBg = _getColors()
  M5.Display.startWrite()
  M5.Display.fillScreen(colorBg)
  font = lib_UI.FONT_16
  _drawText('Web update', 120, 10, colorText, font)
  _drawText('Wi-Fi: ' + SSID, 120, 32, colorText, font)
  _drawText('Pass: ' + _pass, 120, 52, colorText, font)
  _drawText('Open http://' + _ap.ifconfig()[0], 120, 72, colorText, font)
  _drawText(lib_UI.fitText(status, 236, font), 120, 96, colorText, font)   # long file names are cut
  _drawText('Esc - Finish', 120, 122, colorText, font)
  M5.Display.endWrite()


# ---- update mode ----
def start():
  # Returns True if update mode is running, False if it could not start
  # (in that case the menu has already been redrawn through onExit).
  import socket
  global _sock, _deadline, _pass, _changed
  if Power.getBatteryLevel() < MIN_BATTERY:
    _message(['Battery too low', 'Need ' + str(MIN_BATTERY) + '%+'])
    _onExit()
    return False
  _pass = '%08d' % (int.from_bytes(os.urandom(4), 'big') % 100000000)
  _changed = False
  s = None
  try:
    _sta.active(False)
    _ap.active(True)
    _ap.config(essid=SSID, password=_pass,
               authmode=network.WLAN.SEC_WPA_WPA2)
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('0.0.0.0', 80))
    s.listen(1)
    s.settimeout(0.05)
    _sock = s
  except Exception as e:
    sys.print_exception(e)
    if s:
      try:
        s.close()
      except Exception:
        pass
    _restoreWlan()
    _message(['Could not start', 'update mode'])
    _onExit()
    return False
  _deadline = time.ticks_add(time.ticks_ms(), TIMEOUT_MS)
  _draw('Waiting for file...')
  return True

def stop(msg=None):
  global _sock
  s = _sock
  _sock = None
  if s:
    try:
      s.close()
    except Exception:
      pass
  if _changed:                       # something was saved: restart to apply it
    _message(['Restarting...'], 1)
    machine.reset()
  _restoreWlan()
  if msg:
    _message([msg])
  _onExit()

def _send(cl, status, ctype, body):
  if isinstance(body, str):
    body = body.encode()
  head = 'HTTP/1.1 ' + status + '\r\nContent-Type: ' + ctype + \
         '\r\nContent-Length: ' + str(len(body)) + '\r\nConnection: close\r\n\r\n'
  cl.sendall(head.encode())
  cl.sendall(body)

def _receive(cl, body, length, stage):
  got = len(body)
  with open(stage, 'wb') as f:
    f.write(body)
    while got < length:
      chunk = cl.recv(min(1024, length - got))
      if not chunk:
        break
      f.write(chunk)
      got += len(chunk)
  return got == length

def _check_mpy(stage):
  # header: 'M', mpy version, (arch << 2) | sub-version, ... must match this firmware
  with open(stage, 'rb') as f:
    head = f.read(4)
  mine = sys.implementation._mpy
  if len(head) < 4 or head[0] != ord('M'):
    return 'Not a .mpy file'
  if head[1] != mine & 0xff:
    return 'Wrong .mpy version (v%d, need v%d)' % (head[1], mine & 0xff)
  arch = head[2] >> 2
  if arch and (arch != mine >> 10 or head[2] & 3 != (mine >> 8) & 3):
    return 'Native code for another CPU/version'
  return None

def _check(stage, ext, dest):
  # validate the upload without running it -> error text or None
  if ext == '.mpy':
    return _check_mpy(stage)
  gc.collect()
  with open(stage) as f:
    src = f.read()
  if ext == '.json':
    import json
    json.loads(src)                 # ValueError if broken
  else:
    compile(src, dest, 'exec')      # SyntaxError if broken
  src = None
  gc.collect()
  return None

def _install(dest):
  stage = _sib(dest, 'new')
  ext = _split(dest)[1]
  # 1) check the file without running anything
  try:
    err = _check(stage, ext, dest)
  except MemoryError:
    err = 'Out of memory'
  except Exception as e:
    sys.print_exception(e)
    err = 'Invalid JSON' if ext == '.json' else 'Syntax error'
  if err:
    _remove(stage)
    return False, err
  # 2) backup (if the file already exists), then replace
  msg = 'OK'
  try:
    if _exists(dest):
      _copy(dest, _sib(dest, 'old'))
    _replace(stage, dest)
    # a .py of the same name is imported before the .mpy: move it to the backup
    if ext == '.mpy':
      py = _split(dest)[0] + '.py'
      if _exists(py):
        _replace(py, _sib(py, 'old'))
        msg = 'OK (old .py kept as backup)'
  except OSError as e:
    sys.print_exception(e)
    return False, 'File error'
  try:
    with open(LAST_FILE, 'w') as f:
      f.write(dest[len(DIR):])
  except OSError:
    pass
  return True, msg

def _handle(cl):
  global _changed
  cl.settimeout(5)
  buf = b''
  while b'\r\n\r\n' not in buf:
    chunk = cl.recv(512)
    if not chunk:
      return
    buf += chunk
    if len(buf) > 4096:
      return
  head, body = buf.split(b'\r\n\r\n', 1)
  lines = head.split(b'\r\n')
  parts = lines[0].split(b' ')
  if len(parts) < 2:
    return
  method = parts[0]
  target = parts[1]
  name = None
  path = target
  if b'?' in target:
    path, query = target.split(b'?', 1)
    if query.startswith(b'name='):
      name = query[5:].decode()      # names are plain ASCII, no URL decoding needed
  length = 0
  for line in lines[1:]:
    if line.lower().startswith(b'content-length:'):
      length = int(line.split(b':', 1)[1].strip().decode())

  if method == b'GET' and path == b'/':
    _send(cl, '200 OK', 'text/html', _page())
  elif method == b'POST' and path == b'/upload':
    if not _valid_name(name):        # only plain .py/.mpy/.json names in /flash
      _send(cl, '400 Bad Request', 'text/plain', 'Name not allowed')
      return
    if length <= 0 or length > MAX_SIZE:
      _send(cl, '413 Payload Too Large', 'text/plain', 'Bad file size')
      return
    dest = DIR + name
    stage = _sib(dest, 'new')
    _draw('Receiving ' + name)
    if not _receive(cl, body, length, stage):
      _remove(stage)
      _send(cl, '400 Bad Request', 'text/plain', 'Upload incomplete')
      _draw('Upload incomplete')
      return
    ok, msg = _install(dest)
    if ok:
      _changed = True
      _send(cl, '200 OK', 'text/plain',
            'Saved ' + name + ' (' + msg + '). Upload more, or press Esc on the Cardputer to restart.')
      _draw('Saved ' + name)
    else:
      _send(cl, '400 Bad Request', 'text/plain', name + ': ' + msg)
      _draw(msg)
  else:
    _send(cl, '404 Not Found', 'text/plain', 'Not found')

def poll():
  # call from loop() while update mode is running
  global _deadline
  s = _sock
  if s is None:
    return
  if time.ticks_diff(time.ticks_ms(), _deadline) > 0:
    stop('Update timed out')
    return
  try:
    cl, addr = s.accept()
  except OSError:
    return
  _deadline = time.ticks_add(time.ticks_ms(), TIMEOUT_MS)
  try:
    _handle(cl)
  except Exception as e:
    sys.print_exception(e)
    _draw('Request failed')
  try:
    cl.close()
  except Exception:
    pass


# ---- restore previous version (of the last uploaded file by default) ----
def restore(name=None):
  if name is None:
    try:
      with open(LAST_FILE) as f:
        name = f.read().strip()
    except OSError:
      name = ''
    if not name:
      _message(['No previous', 'version found'])
      _onExit()
      return
  dest = DIR + name
  old = _sib(dest, 'old')
  tmp = _sib(dest, 'tmp')
  if not _exists(old):
    _message(['No previous', 'version found'])
    _onExit()
    return
  try:
    _copy(dest, tmp)            # current -> tmp
    _replace(old, dest)         # old -> main
    _replace(tmp, old)          # current becomes the new "old"
  except OSError as e:
    sys.print_exception(e)
    _message(['Restore failed'])
    _onExit()
    return
  _message(['Restored.', 'Restarting...'], 1)
  machine.reset()