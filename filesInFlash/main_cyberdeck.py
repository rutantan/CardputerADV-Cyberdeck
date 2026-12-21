import os, sys
import M5
import gc
from M5 import *
from hardware import MatrixKeyboard
import network
import time
import machine
import settings
import lib_UI
import lib_Files
import lib_WiFi

kb = None
Btn15 = None

whichMenuIam = None

#display
height = None
width = None
centerpointX = None
centerpointY = None
displayBrightness = None
displayWidth = None
widthOfMenuItem = None
heightOfMenuItem = None
paddingTop = 15
lineHeight = 22
menuTop = 0 
previousMenuIndex = None   # set by menuUpKey/menuDownKey: the next drawMainMenu draws only the two rows that change
menuItemVisible = 5

#theme and colors
theme = None
colorText = None
colorBackground = None
colorBasic = None
colorAccent = None

#wlan
isWlanOn = None
wlanSSID = None
wlanPassword = None
wlan_sta = None
wlan_ap = None
wlanNetworks = []                     # first boot network picker: [(ssid, rssi, isOpen)] from lib_WiFi.scan()
wlanPickedNetwork = None              # the one chosen in the picker, the password screen is for it
wlanPasswordTitle = ''
wlanScanReturnTo = 'initialSetup'     # screen the network picker goes back to: 'initialSetup' or 'menuSettings'


keyPressedInt = None
dateTime = None
lastSavedHour = -1
keyPressedString = None
displayHeight = None
lastConnectionAttempt = None
lastUpdatedStatusBar = None
menuIndex = 0
i = None
inputItem1 = None
inputItem2 = None
options = None
options2 = None
firstTimeRun = True

#clock: the RTC runs in UTC, the screens show local time (UTC + timezone hours)
VERSION = '1.1'                       # Cyberdeck version, shown in Settings > Version
MINIMUM_VALID_YEAR = 2024             # before this the clock was never set (it starts at 1970)
timezone = 0                          # hours from UTC, -12 .. 12 (settings 'timezone')
timezoneName = ''                     # settings 'timezone' when it is a name (e.g. 'Europe/Lisbon' from appsCalendar)
isTimezoneChanged = False
isClockSynced = False                 # True after the NTP sync worked (once per boot)
lastNtpAttempt = None
clockField = 'date'                   # what the clockSetup screen edits: 'date' or 'time'
clockSetupMessage = ''

# Apps and Tools menus, in alphabetical order: (label, short name, module started by main.py)
# IR remote and Text Editor open the File Manager (pick a .ir / text file there)
APPS_MENU = (
  ('BT Keyboard', 'BTK', 'toolsBTKeyboard'),
  ('Calendar', 'CLD', 'appsCalendar'),
  ('Contacts', 'CTC', 'appsContacts'),
  ('Encyclopedia', 'NCY', 'appsKiwix'),
  ('GPS - Lora Cap', 'GPS', 'appsGPS'),
  ('IR remote', 'IRR', 'toolsFileManager'),
  ('Notes', 'NTS', 'appsNotes'),
  ('Stack - Game', 'STC', 'gameStack'),
  ('Text Editor', 'TED', 'toolsFileManager'),
)
TOOLS_MENU = (
  ('BT Keyboard', 'BTK', 'toolsBTKeyboard'),
  ('Calculator', 'CLC', 'toolsCalculator'),
  ('File Manager', 'FLM', 'toolsFileManager'),
  ('SSH Client', 'SSH', 'toolsSSHClient'),
  ('Timer', 'TMR', 'toolsTimer'),
  ('Torchlight', 'TRC', 'toolsTorchlight'),
)

MARKER = "/flash/next_app.txt"       # main.py reads this at boot and starts the app instead of the OS
def setAppToLaunchNextBoot(name):
    with open(MARKER, "w") as f:
        f.write(name)
    machine.reset()

ota = None                            # lib_OTA while the update mode is loaded (otaLoad / otaUnload)

def otaLoad():
  global ota
  if ota is not None:
    return True
  try:
    import lib_OTA
  except ImportError:
    return False
  ota = lib_OTA
  ota.init(wlan_sta, wlan_ap, drawTextCentered, wlanApply, otaBackToMenu, getColors)
  return True

def otaUnload():
  global ota
  if ota is None:
    return
  ota = None
  sys.modules.pop('lib_OTA', None)     # drop the module so its RAM can be freed
  import gc
  gc.collect()

drawTextCentered = lib_UI.drawTextCentered   # in lib_UI, the apps use the same one

def themeSwitch(theme):
  global colorAccent, colorBackground, colorBasic, colorText
  colorText, colorBackground, colorBasic, colorAccent = settings.themeColors(theme)   # themes are in settings.THEMES
  lib_UI.setColors(colorText, colorBackground, colorAccent)   # lib_UI draws the menus with the theme colors
  updateStatusBar()

def wlanApply():
  # turns the WLAN on/off, lib_WiFi does the work (also called by lib_OTA after its own AP)
  if isWlanOn:
    lib_WiFi.startSta()                # wlanTick() connects
  else:
    lib_WiFi.off()

def wlanTick():
  # keeps STA connected without blocking (tries again every minute)
  if isWlanOn:
    lib_WiFi.tick(wlanSSID, wlanPassword)


def readTimezone(value):
  # hours from the settings value ('0', -3, 'UTC+2'...), None if it is a name like 'Europe/Lisbon'
  text = str(value).upper().replace('UTC', '').replace('GMT', '').strip()
  try:
    return int(float(text or '0'))
  except ValueError:
    return None

def timezoneText():
  if timezoneName:
    return timezoneName
  return 'UTC' + ('+' if timezone >= 0 else '') + str(timezone)

def isClockSet():
  return time.gmtime()[0] >= MINIMUM_VALID_YEAR

def localTime():
  # local date and time as a time.gmtime() tuple
  return time.gmtime(time.time() + timezone * 3600)

def saveClock():
  # settings keep the local date and time (same as appsCalendar), used when the clock was lost
  dateTimeNow = localTime()
  settings.update(year=dateTimeNow[0], month=dateTimeNow[1], day=dateTimeNow[2], hour=dateTimeNow[3], minute=dateTimeNow[4])

def setClock(year, month, day, hour, minute):
  # sets the RTC (UTC) from a local date and time
  utc = time.gmtime(time.mktime((year, month, day, hour, minute, 0, 0, 0)) - timezone * 3600)
  machine.RTC().datetime((utc[0], utc[1], utc[2], utc[6], utc[3], utc[4], utc[5], 0))
  saveClock()

def syncClock():
  # internet time, tried once a minute while connected until it works
  global isClockSynced, lastNtpAttempt, lastSavedHour
  lastNtpAttempt = time.ticks_ms()
  try:
    import ntptime
    ntptime.settime()
    isClockSynced = True
    saveClock()
    lastSavedHour = localTime()[3]
  except Exception as e:
    print('ntp error', e)

def checkClockInput(text):
  # returns (year, month, day, hour, minute) from the clockSetup text, or an error message
  if not isClockSet() and clockField == 'time':
    return 'Set the date first'
  now = localTime()
  if clockField == 'date':
    parts = text.split('/')
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
      return 'Use dd/mm/yyyy'
    day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
    if year < 100:
      year += 2000
    if not (MINIMUM_VALID_YEAR <= year <= 2099 and 1 <= month <= 12 and 1 <= day <= 31):
      return 'Invalid date'
    if time.gmtime(time.mktime((year, month, day, 0, 0, 0, 0, 0)))[2] != day:   # 31/4, 30/2...
      return 'Invalid date'
    if isClockSet():
      return (year, month, day, now[3], now[4])
    return (year, month, day, 0, 0)
  parts = text.split(':')
  if len(parts) != 2 or not all(part.isdigit() for part in parts):
    return 'Use hh:mm'
  hour, minute = int(parts[0]), int(parts[1])
  if not (0 <= hour <= 23 and 0 <= minute <= 59):
    return 'Invalid time'
  return (now[0], now[1], now[2], hour, minute)

def openClockSetup(field):
  global clockField, inputItem1, clockSetupMessage
  clockField = field
  clockSetupMessage = ''
  inputItem1 = ''
  if isClockSet():
    now = localTime()
    if field == 'date':
      inputItem1 = '%02d/%02d/%d' % (now[2], now[1], now[0])
    else:
      inputItem1 = '%02d:%02d' % (now[3], now[4])
  drawClockSetup()

def drawClockSetup(fullRedraw=True):
  # title, label, one input box, hints on the bottom
  global whichMenuIam
  whichMenuIam = 'clockSetup'
  M5.Display.startWrite()
  lib_UI.setFont(lib_UI.FONT_16)
  if fullRedraw:
    M5.Display.fillScreen(colorBackground)
    drawTextCentered('Set date' if clockField == 'date' else 'Set time', 120, 10, colorText, lib_UI.FONT_16)
    M5.Display.setCursor(20, 30)
    M5.Display.print('Date (dd/mm/yyyy):' if clockField == 'date' else 'Time (hh:mm):', colorText)
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(10, displayHeight - 15)
    M5.Display.print('Esc - Cancel', colorText)
    x = lib_UI.textWidth('Enter - Save', lib_UI.FONT_12)
    M5.Display.setCursor(displayWidth - int(x) - 10, displayHeight - 15)
    M5.Display.print('Enter - Save', colorText)
    lib_UI.setFont(lib_UI.FONT_16)
  M5.Display.fillRect(20, 50, 200, 20, colorAccent)
  M5.Display.setCursor(20, 50)
  M5.Display.print(inputItem1, colorText)
  M5.Display.fillRect(20, 80, 200, 20, colorBackground)
  M5.Display.setCursor(20, 80)
  M5.Display.print(clockSetupMessage, colorText)
  M5.Display.endWrite()

def closeClockSetup():
  global whichMenuIam, lastUpdatedStatusBar
  whichMenuIam = 'menuSettings'
  M5.Display.fillScreen(colorBackground)
  lastUpdatedStatusBar = -10000          # status bar drawn again on next loop
  drawMainMenu()

# Alternate wlan sta/ap on/off
def wlanSwitch():                     # Settings > WLAN ON/OFF
  global isWlanOn
  isWlanOn = not isWlanOn
  wlanApply()

# Wi-Fi network picker (first boot and Settings > WLAN Setup): scan, pick a network from the list, type its password
def wlanScanOpen(returnTo):
  global wlanScanReturnTo
  wlanScanReturnTo = returnTo
  wlanScanStart()

def wlanScanStart():
  global whichMenuIam, wlanNetworks, menuIndex, menuTop, previousMenuIndex
  M5.Display.startWrite()
  M5.Display.fillScreen(colorBackground)
  drawTextCentered('Scanning Wi-Fi...', 120, 60, colorText, lib_UI.FONT_16)
  M5.Display.endWrite()
  wlanNetworks = lib_WiFi.scan()
  whichMenuIam = 'wlanScan'
  menuIndex = 0
  menuTop = 0
  previousMenuIndex = None
  drawMainMenu()

def drawWlanPassword():
  M5.Display.startWrite()
  lib_UI.drawTextEntry(wlanPasswordTitle, inputItem2)
  M5.Display.endWrite()

def wlanScanClose():
  # back to the screen that opened the picker (main menu after the first boot setup)
  global whichMenuIam, menuIndex, menuTop, lastUpdatedStatusBar
  menuTop = 0
  if wlanScanReturnTo == 'menuSettings':
    whichMenuIam = 'menuSettings'
    menuIndex = 1                       # on 'WLAN Setup'
  elif settings.load()['firstTimeRun'] == 1:
    whichMenuIam = 'initialSetup'
    menuIndex = 1                       # on 'Wi-Fi'
  else:
    whichMenuIam = 'mainMenu'
    menuIndex = 0
  lastUpdatedStatusBar = -10000          # status bar drawn again on next loop
  M5.Display.fillScreen(colorBackground)
  drawMainMenu()

def wlanPickConnect(ssid, password):
  # saves the network, turns STA on (wlanTick connects) and leaves the picker
  global wlanSSID, wlanPassword, isWlanOn, lastConnectionAttempt
  wlanSSID = ssid
  wlanPassword = password
  settings.update(wlanSSID=ssid, wlanPassword=password, firstTimeRun=0)
  lastConnectionAttempt = -60000
  isWlanOn = True
  wlanApply()
  wlanScanClose()

GUEST_NAME_MAX_CHARS = 16

def hasGuestSlot():
  # cyberdeck.bin has a guest app partition (ota_0); cyberdeck-m5launcher.bin has none,
  # so its main menu has no 'Install firmware' / guest app entry
  try:
    import esp32
    return bool(esp32.Partition.find(esp32.Partition.TYPE_APP, label='ota_0'))
  except Exception:
    return False

HAS_GUEST_SLOT = hasGuestSlot()   # checked once at boot

def guestSlotHasApp():
  # an app image starts with 0xE9; Delete (lib_GuestApp.remove) erases it to 0xFF
  try:
    import esp32
    head = bytearray(1)
    esp32.Partition.find(esp32.Partition.TYPE_APP, label='ota_0')[0].readblocks(0, head)
    return head[0] == 0xE9
  except Exception:
    return False
GUEST_APP_OPTIONS = ['Open', 'Rename', 'Delete']

def guestAppLabel(name):
  # the guest app's name as the menu shows it: long names (often the .bin file name) are capped
  if len(name) <= GUEST_NAME_MAX_CHARS:
    return name
  return name[:GUEST_NAME_MAX_CHARS - 2] + '..'

# Describe this function...
def drawMainMenu():
  global centerpointX, centerpointY, whichMenuIam, height, width, isWlanOn, keyPressedInt, displayBrightness, displayWidth, dateTime, keyPressedString, displayHeight, wlanSSID, wlanPassword, lastConnectionAttempt, lastUpdatedStatusBar, menuIndex, i, inputItem1, widthOfMenuItem, inputItem2, heightOfMenuItem, kb, wlan_sta, wlan_ap, Btn15, menuItemVisible, menuIndex, options, options2, colorAccent, colorBackground, colorBasic, colorText, menuItemVisible, firstTimeRun, previousMenuIndex
  M5.Display.startWrite()
  M5.Display.setBrightness(int(displayBrightness) * 255 // 100)
  if whichMenuIam=='mainMenu':
    firstTimeRun = False
    options = ['Apps', 'Tools', 'Settings']
    options2 = ['PPS' , 'TLS' , 'SET']
    if HAS_GUEST_SLOT:
      guestApp = settings.load().get('guestApp', '')   # app installed in the guest slot (File Manager > .bin)
      if guestApp:
        options = options + [guestAppLabel(guestApp)]
        options2 = options2 + ['RN']
      else:
        options = options + ['Install firmware']
        options2 = options2 + ['NST']
    drawMenu(options, options2, True)
  elif whichMenuIam=='menuTools':
    options = [item[0] for item in TOOLS_MENU]
    options2 = [item[1] for item in TOOLS_MENU]
    drawMenu(options, options2, True)
  elif whichMenuIam=='menuApps':
      options = [item[0] for item in APPS_MENU]
      options2 = [item[1] for item in APPS_MENU]
      drawMenu(options, options2, True)
  elif whichMenuIam=='menuSettings':
    cfg = settings.load()
    stat = os.statvfs("/")
    flashsize = stat[1] * stat[2]
    flashfree = stat[0] * stat[3]
    flashused = round(flashsize - flashfree)
    flashused = round(flashsize - flashfree)
    if isClockSet():
      now = localTime()
      dateText = str(now[2]) + '/' + str(now[1]) + '/' + str(now[0])
      timeText = '%02d:%02d' % (now[3], now[4])
    else:
      dateText = 'not set'
      timeText = 'not set'
    options = ['WLAN', 'WLAN Setup', 'Brightness', 'Auto off', 'Display size', 'Theme', 'Date', 'Time', 'Timezone', 'Storage','OTA Update', 'Restore previous', 'Backup sett.', 'Version']
    options2 = ['ON' if isWlanOn else 'OFF', wlanSSID or '', str(displayBrightness) + '%', autoOffText(), str(displayWidth)+'x'+str(displayHeight), settings.getTheme(theme), dateText, timeText, timezoneText(), str(flashused)+'/'+str(flashsize) ,'', '', 'to SD', VERSION]
    drawMenu(options, options2)
  elif  whichMenuIam == 'initialSetup':
    if previousMenuIndex is None:
      M5.Display.fillScreen(colorBackground)
      drawTextCentered('Cyberdeck OS', 120, 8, colorText, lib_UI.FONT_16)
    options = ['Offline', 'Wi-Fi']
    options2 = ['', 'pick network']
    drawMenu(options, options2)
  elif whichMenuIam == 'wlanScan':
    if previousMenuIndex is None:
      M5.Display.fillScreen(colorBackground)
      drawTextCentered('Choose Wi-Fi', 120, 8, colorText, lib_UI.FONT_16)
    options = [network[0] for network in wlanNetworks] + ['Scan again']
    options2 = [('open ' if network[2] else '') + str(lib_WiFi.signalPercent(network[1])) + '%' for network in wlanNetworks] + ['']
    drawMenu(options, options2)
  else:
    pass
  M5.Display.endWrite()
  previousMenuIndex = None   # any other redraw is a full one

def menuUpKey():
  global menuIndex, previousMenuIndex
  previousMenuIndex = menuIndex
  menuIndex = (menuIndex - 1) % len(options)
  drawMainMenu()

def menuDownKey():
  global menuIndex, previousMenuIndex
  previousMenuIndex = menuIndex
  menuIndex = (menuIndex + 1) % len(options)
  drawMainMenu()


def drawMenu(options, options2, isThereHiddenText=False):
  # list drawing is in lib_UI (same one the apps use)
  # previousMenuIndex (set by menuUpKey / menuDownKey): only the old and new selected rows are drawn
  global menuIndex, menuTop
  if menuIndex is None:
    menuIndex = 0
  if isThereHiddenText:
    menuTop = lib_UI.drawListWithHiddenText(options, options2, menuIndex, menuTop, 0, previousMenuIndex)
  else:
    menuTop = lib_UI.drawList(options, options2, menuIndex, menuTop, 0, None, previousMenuIndex)

# Describe this function...
def updateStatusBar():
  global centerpointX, centerpointY, whichMenuIam, height, width, isWlanOn, keyPressedInt, displayBrightness, displayWidth, dateTime, keyPressedString, displayHeight, wlanSSID, wlanPassword, lastConnectionAttempt, lastUpdatedStatusBar, menuIndex, i, inputItem1, widthOfMenuItem, inputItem2, heightOfMenuItem, kb, wlan_sta, wlan_ap, Btn15, colorAccent, colorBackground, colorBasic, colorText, lastSavedHour
  wlanTick()
  if lib_WiFi.isConnected():
    if not isClockSynced and (lastNtpAttempt is None or time.ticks_diff(time.ticks_ms(), lastNtpAttempt) >= 60000):
      syncClock()
  dateTime = None
  if isClockSet():                  # never save or show 1970
    dateTime = localTime()
    if lastSavedHour != dateTime[3]:
      saveClock()
      lastSavedHour = dateTime[3]
  M5.Display.startWrite()
  # volume, date and time (when the clock is set), wifi icon and battery: lib_UI
  lib_UI.drawStatusBar('', dateTime, lib_WiFi.iconState(isWlanOn))
  lastUpdatedStatusBar = time.ticks_ms()
  M5.Display.endWrite()


# Keyboard: read by polling in loop() with lib_UI.pollKeys, not with kb.set_callback() (see lib_UI)
def kb_pressed_event(key):
  global kb, wlan_sta, wlan_ap, Btn15, whichMenuIam, height, width, isWlanOn, keyPressedInt, displayBrightness, displayWidth, dateTime, centerpointX, keyPressedString, displayHeight, centerpointY, wlanSSID, wlanPassword, lastConnectionAttempt, text, lastUpdatedStatusBar, menuIndex, inputItem1, widthOfMenuItem, inputItem2, heightOfMenuItem, i, options, menuItemVisible, colorAccent, colorBackground, colorBasic, colorText, theme, isContactsRequested
  global timezone, timezoneName, isTimezoneChanged, clockSetupMessage, lastSavedHour
  global wlanPickedNetwork, wlanPasswordTitle, menuTop
    # keyPressedString: the typed character, keyPressedInt: the key code (Fn+arrows as the plain arrow keys)
  keyPressedString = chr(key)
  keyPressedInt = lib_UI.plainKey(key)
  if whichMenuIam=='initialSetup':
    # 59 up, 46 down, 96 esc, 10 enter
    if keyPressedInt==59:
        menuUpKey()
    elif keyPressedInt==46:
        menuDownKey()
    elif keyPressedInt==10:
      if menuIndex==0:
        isWlanOn = False
        wlanApply()
        inputItem1 = ''
        inputItem2 = ''
        settings.update(firstTimeRun=0)
        whichMenuIam = 'mainMenu'
        M5.Display.fillScreen(colorBackground)
        drawMainMenu()
      elif menuIndex==1:
        wlanScanOpen('initialSetup')
      else:
        pass
    else:
      pass
  elif whichMenuIam=='wlanScan':
    # 59 up, 46 down, 96 esc, 10/13 enter
    if keyPressedInt==59:
      menuUpKey()
    elif keyPressedInt==46:
      menuDownKey()
    elif keyPressedInt==96:
      wlanApply()                             # the scan turned STA on: back to the WLAN ON/OFF state
      wlanScanClose()
    elif keyPressedInt==10 or keyPressedInt==13:
      if menuIndex >= len(wlanNetworks):      # 'Scan again'
        wlanScanStart()
      elif wlanNetworks[menuIndex][2]:        # open network, no password
        wlanPickConnect(wlanNetworks[menuIndex][0], '')
      else:
        wlanPickedNetwork = wlanNetworks[menuIndex][0]
        wlanPasswordTitle = wlanPickedNetwork
        inputItem2 = ''
        whichMenuIam = 'wlanPassword'
        drawWlanPassword()
  elif whichMenuIam=='wlanPassword':
    # 10/13 enter, 96 esc, 8 backspace
    if keyPressedInt==10 or keyPressedInt==13:
      if len(inputItem2) >= 8:
        wlanPickConnect(wlanPickedNetwork, inputItem2)
      else:
        wlanPasswordTitle = 'Password: 8+ characters'
        drawWlanPassword()
    elif keyPressedInt==96:
      whichMenuIam = 'wlanScan'                # back to the list, no new scan
      drawMainMenu()
    elif keyPressedInt==8:
      inputItem2 = inputItem2[:-1]
      drawWlanPassword()
    elif 32 <= key < 127:
      inputItem2 = inputItem2 + keyPressedString
      wlanPasswordTitle = wlanPickedNetwork
      drawWlanPassword()
  elif whichMenuIam=='clockSetup':
    # 10/13 enter, 96 esc, 8 backspace, digits and / or :
    separator = '/' if clockField == 'date' else ':'
    if keyPressedInt==10 or keyPressedInt==13:
      result = checkClockInput(inputItem1)
      if isinstance(result, str):
        clockSetupMessage = result
        drawClockSetup(False)
      else:
        setClock(*result)
        lastSavedHour = localTime()[3]
        closeClockSetup()
    elif keyPressedInt==96:
      closeClockSetup()
    elif keyPressedInt==8:
      inputItem1 = inputItem1[:-1]
      clockSetupMessage = ''
      drawClockSetup(False)
    elif keyPressedString and keyPressedString in '0123456789' + separator and len(inputItem1) < (10 if clockField == 'date' else 5):
      inputItem1 = inputItem1 + keyPressedString
      clockSetupMessage = ''
      drawClockSetup(False)
  elif whichMenuIam=='mainMenu':
    # 59 up, 46 down, 96 esc, 10 enter
    if keyPressedInt==59:
      menuUpKey()
    elif keyPressedInt==46:
      menuDownKey()
    elif keyPressedInt==96:
      menuIndex = 0
      drawMainMenu()
    elif keyPressedInt==10:
      # 0 apps, 1 tools, 2 settings
      if menuIndex==0:
        pass
        whichMenuIam = 'menuApps'
      elif menuIndex==1:
        whichMenuIam = 'menuTools'
      elif menuIndex==2:
        whichMenuIam = 'menuSettings'
      elif menuIndex==3 and HAS_GUEST_SLOT:
        guestApp = settings.load().get('guestApp', '')
        if guestApp:
          # guest app: Open / Rename / Delete, like a file in the File Manager
          import lib_GuestApp
          choice = lib_UI.menu(guestAppLabel(guestApp), GUEST_APP_OPTIONS)
          if choice == 0:
            # runs until power off/on (its own restarts keep it running)
            try:
              lib_GuestApp.boot()             # resets into the app, does not return
            except OSError:                   # slot empty or damaged: drop the menu entry
              settings.update(guestApp='')
          elif choice == 1:
            # only the name shown in the menu changes
            newName = lib_UI.textEntry('Rename', guestApp)
            if newName and newName.strip():
              settings.update(guestApp=newName.strip())
          elif choice == 2:
            if lib_UI.confirmBox('Delete ' + guestAppLabel(guestApp) + '?', 'App and its saved data'):
              settings.update(guestApp='')
              lib_GuestApp.remove()
        else:
          # 'Install firmware': pick a .bin in the File Manager
          setAppToLaunchNextBoot("toolsFileManager")
      else:
        pass
      menuIndex = 0
      drawMainMenu()
    else:
      pass
  elif whichMenuIam=='menuApps':
      # 59 up, 46 down, 96 esc, 10 enter
      if keyPressedInt==59:
        menuUpKey()
      elif keyPressedInt==46:
        menuDownKey()
      elif keyPressedInt==96:
        menuIndex = 0
        whichMenuIam = 'mainMenu'
        drawMainMenu()
      elif keyPressedInt==10:
        setAppToLaunchNextBoot(APPS_MENU[menuIndex][2])
      else:
        pass
  elif whichMenuIam=='menuTools':
    # 59 up, 46 down, 96 esc, 10 enter
    if keyPressedInt==59:
      menuUpKey()
    elif keyPressedInt==46:
      menuDownKey()
    elif keyPressedInt==96:
      menuIndex = 0
      whichMenuIam = 'mainMenu'
      drawMainMenu()
    elif keyPressedInt==10:
      setAppToLaunchNextBoot(TOOLS_MENU[menuIndex][2])
    else:
      pass
  elif whichMenuIam=='menuSettings':
    # 59 up, 46 down, 44 left, 47 right, 96 esc, 10 enter, 59 up, 46 down
    if keyPressedInt==59:
      menuUpKey()
    elif keyPressedInt==46:
      menuDownKey()
    elif keyPressedInt==96:
      menuIndex = 0
      saveSettingsMenu()
      whichMenuIam = 'mainMenu'
      drawMainMenu()
    elif keyPressedInt==44 or keyPressedInt==47:
      # 0 WLAN, 1 WLAN Setup, 2 Brightness, 3 Auto off, 4 Display size, 5 Theme, 6 Date, 7 Time, 8 Timezone, 9 Storage, 10 OTA Update, 11 Restore previous, 12 Backup sett., 13 Version (shown only)
      step = -1 if keyPressedInt==44 else 1
      if menuIndex==0:
        wlanSwitch()
        drawMainMenu()
      elif menuIndex==1:
        wlanScanOpen('menuSettings')
      elif menuIndex==2:
        displayBrightness = max(0, min(100, displayBrightness + step * 10))
        drawMainMenu()
      elif menuIndex==3:
        # minutes without a key press before powering off, 0 = OFF (left from 1); saved on Esc
        lib_UI.autoOffMinutes = max(0, min(AUTO_OFF_MAX, lib_UI.autoOffMinutes + step))
        drawMainMenu()
      elif menuIndex==5:
        theme = (settings.themeIndex(theme) + step) % len(settings.THEMES)
        themeSwitch(theme)
        drawMainMenu()
      elif menuIndex==8:
        timezone = (timezone + 12 + step) % 25 - 12   # -12 .. 12 (circular), saved on Esc
        timezoneName = ''
        isTimezoneChanged = True
        lastUpdatedStatusBar = -10000
        drawMainMenu()
    elif keyPressedInt==10:
      if menuIndex==0:
        wlanSwitch()
        drawMainMenu()
      elif menuIndex==1:
        wlanScanOpen('menuSettings')
      elif menuIndex==6:
        openClockSetup('date')
      elif menuIndex==7:
        openClockSetup('time')
      elif menuIndex==10:
        if otaLoad():
          if ota.start():
            whichMenuIam = 'otaUpdate'
          else:
            otaUnload()
      elif menuIndex==11:
        if otaLoad():
          ota.restore()
          otaUnload()
      elif menuIndex==12:
        # settings -> /sd/cyberdeck/settings.json (used at boot when the flash ones are the defaults)
        saveSettingsMenu()            # the values changed in this menu are only saved on Esc
        try:
          if not lib_Files.mountSd():
            raise OSError('no SD card')
          settings.backup()
          lib_UI.showMessage('Settings saved to ' + settings.BACKUP_PATH, 'Backup')
        except OSError as e:
          lib_UI.showMessage('Could not save: ' + str(e), 'Backup')
        M5.Display.fillScreen(colorBackground)
        lastUpdatedStatusBar = -10000   # status bar drawn again on next loop
        drawMainMenu()
  elif whichMenuIam=='otaUpdate':
    if keyPressedInt==96 and ota:
      ota.stop()
      otaUnload()
  else:
    pass

AUTO_OFF_MAX = 60

def saveSettingsMenu():
  # saves what the Settings menu changes in memory (on Esc, and before a backup)
  global isTimezoneChanged
  settings.updateTheme(theme)
  settings.update(brightness=displayBrightness,
              autoOffMinutes=lib_UI.autoOffMinutes,
              theme=theme,
              wlanSSID=wlanSSID or '',
              wlanPassword=wlanPassword or '')
  if isTimezoneChanged:
    settings.update(timezone=timezone)
    isTimezoneChanged = False
    if isClockSet():
      saveClock()                 # the saved local time follows the new timezone

def autoOffText():
  return 'OFF' if lib_UI.autoOffMinutes <= 0 else str(lib_UI.autoOffMinutes) + ' min'

def getColors():
  return colorText, colorBackground

def otaBackToMenu():
  global whichMenuIam, lastUpdatedStatusBar
  M5.Display.fillScreen(colorBackground)
  whichMenuIam = 'menuSettings'
  lastUpdatedStatusBar = -6000          # forces a status bar redraw on next loop
  drawMainMenu()

def wakeKeyboardColumns(keyboard):
  # Cardputer ADV: after power-on the keyboard chip (TCA8418) leaves columns C4-C7 undriven until
  # its first scan, so their keys (1, q, ; . Enter, space...) do nothing until a key on C0-C3
  # (` a Tab...) is pressed. Driving those columns low for a moment as plain outputs, then
  # putting them back in keypad mode, gives them their idle state at once.
  i2c = getattr(getattr(keyboard, '_keyboard', None), '_i2c', None)
  if i2c is None:
    return                                   # Cardputer (matrix keyboard): nothing to do
  try:
    # GPIO_DAT_OUT2 = 0, GPIO_DIR2 = C4-C7 out, KP_GPIO2 = C0-C3 only
    for reg, val in ((0x18, 0x00), (0x24, 0xF0), (0x1E, 0x0F)):
      i2c.writeto_mem(0x34, reg, bytes([val]))
    time.sleep_ms(20)
    # KP_GPIO2 = all columns, GPIO_DIR2 = inputs, clear the interrupt flags
    for reg, val in ((0x1E, 0xFF), (0x24, 0x00), (0x02, 0x1F)):
      i2c.writeto_mem(0x34, reg, bytes([val]))
  except OSError as e:
    print('could not wake the keyboard columns:', e)

def setup():
  global kb, whichMenuIam, displayBrightness, menuIndex, lastConnectionAttempt, lastUpdatedStatusBar, displayHeight, displayWidth, theme, wlan_ap, wlan_sta, isWlanOn, wlanSSID, wlanPassword, firstTimeRun
  global timezone, timezoneName
  M5.begin()
  Widgets.setRotation(0)
  Widgets.fillScreen(0x000000)
  if not lib_Files.mountSd():                # also sets the LoRa cap CS high (shared SPI bus)
    print('SD card not mounted')             # the OS keeps working without the SD card
  time.timezone('GMT0')

  #settings file: never set up (e.g. after flashing) -> the backup on the SD card, if there is one
  if settings.restoreFromSd():
    print('settings restored from', settings.BACKUP_PATH)
  settings.ensure()
  cfg = settings.load()
  # the firmware named in the settings (from a backup, or before a reflash) must still be in the slot
  if cfg['guestApp'] and not (HAS_GUEST_SLOT and guestSlotHasApp()):
    cfg = settings.update(guestApp='')
  displayBrightness = cfg['brightness']
  theme = cfg['theme']
  wlanSSID = cfg['wlanSSID']
  wlanPassword = cfg['wlanPassword']
  timezone = readTimezone(cfg['timezone'])
  if timezone is None:                       # a name from appsCalendar, kept until changed here
    timezoneName = str(cfg['timezone'])
    timezone = 0
  else:
    timezone = max(-12, min(12, timezone))
  # clock lost (power off): start from the last saved local time, NTP or Settings > Date/Time fix it
  if not isClockSet() and cfg['year'] >= MINIMUM_VALID_YEAR:
    try:
      setClock(cfg['year'], cfg['month'], cfg['day'], cfg['hour'], cfg['minute'])
    except Exception as e:
      print('could not set clock from settings', e)

  kb = MatrixKeyboard()
  wakeKeyboardColumns(kb)
  lib_UI.kb = kb                             # lib_UI.confirmBox (guest app) reads keys with lib_UI.getKey
  lib_UI.startAutoOff(kb)                    # power off after the 'Auto off' minutes without a key (all apps)
  lastUpdatedStatusBar = -6000
  displayHeight = 135
  displayWidth = 240
  lib_UI.setDisplaySize(displayWidth, displayHeight)
  Speaker.setVolumePercentage(0.5)
  

  # wlan
  wlan_sta = lib_WiFi.getSta()            # kept here too, lib_OTA gets them
  wlan_ap = lib_WiFi.getAp()            # only lib_OTA uses the AP (it starts it itself)
  lib_WiFi.off()
  isWlanOn = False
  lastConnectionAttempt = None  


  themeSwitch(theme)
  lib_UI.flushKeys(kb)

  if cfg['firstTimeRun'] == 1:
    whichMenuIam = 'initialSetup'
  else:
    whichMenuIam = 'mainMenu'
    firstTimeRun = False
  drawMainMenu()



def loop():
  global lastUpdatedStatusBar, whichMenuIam
  M5.update()
  if whichMenuIam == 'otaUpdate':
    lib_UI.stayAwake()                 # no auto off during an OTA upload (it has its own timeout)
    if ota:
      ota.poll()
      if whichMenuIam != 'otaUpdate':   # poll ended the session (timeout)
        otaUnload()
  lib_UI.pollKeys(kb, kb_pressed_event)
  if whichMenuIam == 'otaUpdate':
    return
  if (time.ticks_diff((time.ticks_ms()), lastUpdatedStatusBar)) >= 10000 and whichMenuIam not in ('initialSetup', 'wlanScan', 'wlanPassword', 'clockSetup'):
    updateStatusBar()



# runs as /flash/main.py (__main__) or when main.py does "import main_cyberdeck"
# (apps are started by main.py, before this file is loaded)
if __name__ in ('__main__', 'main_cyberdeck'):
  try:
    setup()
    while True:
      loop()
  except (Exception, KeyboardInterrupt) as e:
    lib_UI.showError(e)              # UIFlow's print_error_msg needs Montserrat fonts (left out of the build)

