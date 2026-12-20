import os, sys, io
import gc
import math
import M5
from M5 import *
from hardware import MatrixKeyboard
from cap import GPSCap
import time
import requests2
import settings
import lib_UI
import lib_Files
import lib_WiFi


lastTimeUpdated = time.ticks_ms()
lastHourUpdated = -1000000


colorBackground = 0x000000
colorText = 0xFFFFFF
colorAccent = 0xFF0000
displayHeight = 135
displayWidth = 240

timestamp = [0, 0, 0, 0, 0]
timezone = 0
timeSleep = 100

latitude = 0.0
longitude = 0.0
altitude = 0.0
GPSCAP = 1
GPSMODE = 7
cap_lora1262_gps = None

# how often the position is read and the map redrawn
GPS_UPDATE_OPTIONS = (10, 30, 60, 90, 120)       # seconds
gpsUpdateSeconds = 60

# ---------- map ----------
# map tiles (256x256 PNG, OpenStreetMap "slippy map" layout) must be on the SD card as
#   MAP_TILES_FOLDER/<zoom>/<x>/<y>.png     e.g. /sd/tiles/15/15562/12425.png
SD_MOUNT = '/sd'
MAP_TILES_FOLDER = '/sd/cyberdeck/map'
MAP_ZOOM = 15                                    # zoom level the map starts with (and Backspace goes back to)
MAP_MIN_ZOOM = 3
MAP_MAX_ZOOM = 18
MAP_PAN_STEP = 60                                # pixels moved per arrow key press
mapZoom = MAP_ZOOM                               # current zoom (- / + keys)
mapOffsetX = 0                                   # how far the view is moved from your position (pixels)
mapOffsetY = 0
mapNeedsRedraw = False                           # set by the map keys, the redraw happens in loop()
isDrawingMap = False                             # True while tiles are being drawn: map keys are ignored
TILE_SIZE = 256
COLOR_MISSING_TILE = 0x333333
mapTopBarHeight = 15                             # strip at the top with the coordinates
ATTRIBUTION_TEXT = '(c) OpenStreetMap contributors'   # required by the OSM licence;
sdMounted = False

# ---------- go to coordinates (G key) ----------
# G on the map opens a screen to type a latitude / longitude. The point is drawn as a red cross;
# when it is outside the screen a red arrow on the edge points to it (8 directions).
COORD_ALLOWED_CHARACTERS = '0123456789-.'        # ',' is accepted too and typed as '.'
COORD_MAX_LENGTH = 11                            # e.g. -179.123456
COORD_LABELS = ('Latitude  (-85 .. 85)', 'Longitude  (-180 .. 180)')
COORD_FIELD_Y = (18, 54)                         # screen y of each field's label
COORD_MESSAGE_Y = 118                            # error message line
COLOR_TARGET = 0xFF0000                          # red cross / arrow
COLOR_TARGET_OUTLINE = 0xFFFFFF                  # white outline so it shows on any map colour
TARGET_ARROW_SIZE = 10                           # arrow length from its middle to the tip (pixels)
targetLatitude = None                            # None = no target
targetLongitude = None
coordMenuOpen = False
coordFieldIndex = 0                              # 0 latitude, 1 longitude
coordTexts = ['', '']                            # what has been typed in each field
coordMessage = ''                                # error shown under the fields

# ---------- downloading missing tiles over WiFi ----------
MAP_SOURCE_OPTIONS = ('SD only', 'SD+WiFi')
mapSource = 0                                    # index in MAP_SOURCE_OPTIONS
TILE_SERVER_URL = 'https://tile.openstreetmap.org/%d/%d/%d.png'
TILE_USER_AGENT = 'CardputerCyberDeck-GPS/1.0'       # OSM blocks requests without an app-specific User-Agent
WIFI_RETRY_SECONDS = 60                          # after a failed connection / failed tile: wait 1 minute (battery)
WIFI_IDLE_OFF_OPTIONS = (1, 2, 5, 10, 15, 30)    # minutes, chosen in the start menu
wifiIdleOffMinutes = 10                          # WiFi stays connected this long after the last download
lastWifiUse = None                               # ticks_ms of the last successful connection / download
lastWifiFailed = False                           # True when the last connection attempt failed
failedTiles = {}                                 # (zoom, x, y) -> ticks_ms of a failed download: retried after 1 min
WIFI_CONNECT_TIMEOUT_SECONDS = 15
wlanSSID = ''                                    # read from settings
wlanPassword = ''
lastWifiAttempt = None                           # ticks_ms of the last attempt, None = never tried
missingTiles = []                                # (zoom, x, y) of visible tiles that are not on the SD card

menuIndex = 0
menuItemVisible = 5
menuTop = 0
paddingTop = 15
lineHeight = 22
MENU_ITEM_COUNT = 7
MENU_APPLY_INDEX = 6
menuWarningHeight = 32                           # space under the menu for the SD path warning


kb = None

waitingForInput = True
infoMenuOpen = False                             # Tab shows/hides the GPS info menu over the map
INFO_MENU_ITEM_COUNT = 12
KEY_GOTO = 103                                   # 'g' opens the "go to coordinates" screen
KEY_GOTO_SHIFT = 71                              # 'G'
KEY_TAB = 43                                    # the Cardputer keyboard sends 0x2B (not ASCII 9) for Tab
KEY_MINUS = 45                                   # '-' zoom out
KEY_PLUS = 61                                    # '=' key, the one with '+' on it: zoom in
                                                 # (Shift+= sends 43, the same code as Tab, so the key is used unshifted)
KEY_BACKSPACE = 8                                # back to your position at the starting zoom
KEY_FN_UP = 181                                  # Fn + arrow keys: the keyboard driver sends these codes
KEY_FN_DOWN = 182
KEY_FN_LEFT = 180
KEY_FN_RIGHT = 183


def gpsmodeToStr(x):
    # satellite systems used by the GPS module (PCAS04 work modes)
    if x == 1:
        return 'GPS'
    elif x == 2:
        return 'BDS'
    elif x == 3:
        return 'GPS+BDS'
    elif x == 4:
        return 'GLO'
    elif x == 5:
        return 'GPS+GLO'
    elif x == 6:
        return 'BDS+GLO'
    elif x == 7:
        return 'GPS+BDS+GLO'
    return str(x)


def drawMenu(options, options2, bottomReserved=0, previousIndex=None):
    # bottomReserved: pixels kept free under the menu (e.g. for a warning text)
    # previousIndex: selection before the key; then only the rows that change are drawn
    # list drawing is in lib_UI (same one the launcher and the other apps use)
    global menuIndex, menuTop
    if menuIndex is None:
        menuIndex = 0
    menuTop = lib_UI.drawList(options, options2, menuIndex, menuTop, bottomReserved, None, previousIndex)


def drawSettingsMenu(previousIndex=None):
    # previousIndex: selection before the key (same as menuIndex when only its value changed);
    # then only the rows that change are drawn, not the whole menu and the warning under it
    options = ['GPS cap ID', 'GPS Mode', 'Timezone', 'Update (s)', 'Map source', 'WiFi idle off', 'Apply']
    options2 = [str(GPSCAP), gpsmodeToStr(GPSMODE), str(timezone), str(gpsUpdateSeconds),
                MAP_SOURCE_OPTIONS[mapSource], str(wifiIdleOffMinutes) + ' min', '']
    drawMenu(options, options2, menuWarningHeight, previousIndex)
    if previousIndex is None:
        drawMapFolderWarning()


def drawMapFolderWarning():
    # warning under the menu with the folder where the map tiles must be
    y = displayHeight - menuWarningHeight
    M5.Display.fillRect(0, y, displayWidth, menuWarningHeight, colorBackground)
    M5.Display.drawLine(0, y, displayWidth, y, colorAccent)
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(4, y + 3)
    M5.Display.print('Map tiles on SD card in:', colorText)
    M5.Display.setCursor(4, y + 17)
    M5.Display.print(MAP_TILES_FOLDER + '/zoom/x/y.png', colorText)


def menuUpKey():
    global menuIndex
    previousIndex = menuIndex
    menuIndex = (menuIndex - 1) % MENU_ITEM_COUNT
    drawSettingsMenu(previousIndex)


def menuDownKey():
    global menuIndex
    previousIndex = menuIndex
    menuIndex = (menuIndex + 1) % MENU_ITEM_COUNT
    drawSettingsMenu(previousIndex)


def changeSelectedValue(step):
    # step is -1 (left key) or +1 (right key)
    global GPSCAP, GPSMODE, timezone, gpsUpdateSeconds, mapSource, wifiIdleOffMinutes
    if menuIndex == 0:
        GPSCAP = (GPSCAP + step) % 3                  # UART id 0, 1, 2 (circular)
    elif menuIndex == 1:
        GPSMODE = (GPSMODE - 1 + step) % 7 + 1        # 1 .. 7 (circular)
    elif menuIndex == 2:
        timezone = (timezone + 12 + step) % 25 - 12   # -12 .. 12 (circular)
    elif menuIndex == 3:                              # 10, 30, 60, 90, 120 (circular)
        position = GPS_UPDATE_OPTIONS.index(gpsUpdateSeconds)
        gpsUpdateSeconds = GPS_UPDATE_OPTIONS[(position + step) % len(GPS_UPDATE_OPTIONS)]
    elif menuIndex == 4:                              # SD only <-> SD+WiFi (toggle)
        mapSource = (mapSource + step) % len(MAP_SOURCE_OPTIONS)
    elif menuIndex == 5:                              # 1, 2, 5, 10, 15, 30 minutes (circular)
        position = WIFI_IDLE_OFF_OPTIONS.index(wifiIdleOffMinutes)
        wifiIdleOffMinutes = WIFI_IDLE_OFF_OPTIONS[(position + step) % len(WIFI_IDLE_OFF_OPTIONS)]
    drawSettingsMenu(menuIndex)         # only the selected row's value changed


def kb_pressed_event(key):
    global waitingForInput
    # keyPressedString: the typed character, keyPressedInt: the key (Fn+arrows as the arrows)
    keyPressedString = chr(key)
    keyPressedInt = lib_UI.plainKey(key)
    # 59 up, 46 down, 96 esc, 10 enter, 44 left, 47 right, 43 tab
    if coordMenuOpen:
        # typing coordinates: every key goes there ('.' types a dot instead of moving, Esc cancels)
        coordMenuKey(keyPressedString, keyPressedInt)
        return
    if keyPressedInt == KEY_TAB and not waitingForInput:
        if infoMenuOpen:
            closeInfoMenu()
        else:
            openInfoMenu()
        return
    if keyPressedInt == 96:
        if infoMenuOpen:            # Esc closes the info menu first
            closeInfoMenu()
            return
        import machine
        machine.reset()
    if infoMenuOpen:
        if keyPressedInt == 59:
            infoMenuMove(-1)
        elif keyPressedInt == 46:
            infoMenuMove(1)
        return
    if not waitingForInput:
        if keyPressedInt in (KEY_GOTO, KEY_GOTO_SHIFT):
            openCoordMenu()     # G: type coordinates to show on the map
            return
        mapKey(keyPressedInt)   # map screen: arrows move, - / + zoom, Backspace re-centres
        return
    if keyPressedInt == 59:
        menuUpKey()
    elif keyPressedInt == 46:
        menuDownKey()
    elif keyPressedInt == 10:
        if menuIndex == MENU_APPLY_INDEX:
            waitingForInput = False
    elif keyPressedInt == 44:
        changeSelectedValue(-1)
    elif keyPressedInt == 47:
        changeSelectedValue(1)


# ---------- map ----------
def mapKey(key):
    # 59 up, 46 down, 44 left, 47 right: move the map; 45 '-' zoom out, 61 '=' (+) zoom in
    # Fn + arrows (181 up, 182 down, 180 left, 183 right): move twice as far
    # 8 backspace: back to your position at the starting zoom
    global mapOffsetX, mapOffsetY, mapZoom, mapNeedsRedraw
    if not hasFix():
        return                  # no position yet: nothing to move
    if isDrawingMap:
        return                  # still drawing tiles: ignore the key so moves don't pile up
    if key == 59:
        mapOffsetY -= MAP_PAN_STEP
    elif key == 46:
        mapOffsetY += MAP_PAN_STEP
    elif key == 44:
        mapOffsetX -= MAP_PAN_STEP
    elif key == 47:
        mapOffsetX += MAP_PAN_STEP
    elif key == KEY_FN_UP:
        mapOffsetY -= MAP_PAN_STEP * 2
    elif key == KEY_FN_DOWN:
        mapOffsetY += MAP_PAN_STEP * 2
    elif key == KEY_FN_LEFT:
        mapOffsetX -= MAP_PAN_STEP * 2
    elif key == KEY_FN_RIGHT:
        mapOffsetX += MAP_PAN_STEP * 2
    elif key == KEY_MINUS and mapZoom > MAP_MIN_ZOOM:
        mapZoom -= 1
        mapOffsetX //= 2        # keep looking at the same place
        mapOffsetY //= 2
    elif key == KEY_PLUS and mapZoom < MAP_MAX_ZOOM:
        mapZoom += 1
        mapOffsetX *= 2
        mapOffsetY *= 2
    elif key == KEY_BACKSPACE:
        mapOffsetX = 0
        mapOffsetY = 0
        mapZoom = MAP_ZOOM
    else:
        return
    # no drawing here: the key handler stays fast (no "schedule queue full");
    # loop() redraws on its next pass. Keys pressed during a redraw are combined into one redraw.
    mapNeedsRedraw = True


def mapVisible():
    # True when the map is on screen (not covered by the Tab menu or the coordinates screen)
    return not infoMenuOpen and not coordMenuOpen


# ---------- go to coordinates (G) ----------
def openCoordMenu():
    global coordMenuOpen, coordFieldIndex, coordTexts, coordMessage
    coordMenuOpen = True
    coordFieldIndex = 0
    coordMessage = ''
    if targetLatitude is None:
        coordTexts = ['', '']
    else:                                   # start with the current target so it can be edited
        coordTexts = ['%.6f' % targetLatitude, '%.6f' % targetLongitude]
    drawCoordMenu()


def closeCoordMenu():
    global coordMenuOpen, mapNeedsRedraw
    coordMenuOpen = False
    mapNeedsRedraw = True                   # loop() redraws the map (no drawing in the key handler)


def drawCoordMenu():
    Widgets.fillScreen(colorBackground)
    M5.Display.fillRect(0, 0, displayWidth, mapTopBarHeight, colorAccent)
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(4, 1)
    M5.Display.print('Go to coordinates (decimal)', colorText)
    M5.Display.setCursor(4, 91)
    M5.Display.print('Enter: next / show   Tab: field', colorText)
    M5.Display.setCursor(4, 104)
    M5.Display.print('Empty + Enter: no target   Esc: back', colorText)
    drawCoordFields()


def drawCoordFields():
    # only the fields and the message are redrawn on each key: less flicker than the whole screen
    for index in (0, 1):
        y = COORD_FIELD_Y[index]
        selected = index == coordFieldIndex
        M5.Display.fillRect(0, y, displayWidth, 34, colorBackground)
        lib_UI.setFont(lib_UI.FONT_12)
        M5.Display.setCursor(4, y)
        M5.Display.print(COORD_LABELS[index], colorAccent if selected else colorText)
        M5.Display.drawRect(4, y + 13, displayWidth - 8, 20, colorAccent if selected else colorText)
        lib_UI.setFont(lib_UI.FONT_12)
        M5.Display.setCursor(8, y + 16)
        M5.Display.print(coordTexts[index] + ('_' if selected else ''), colorText)
    M5.Display.fillRect(0, COORD_MESSAGE_Y, displayWidth, displayHeight - COORD_MESSAGE_Y, colorBackground)
    if coordMessage:
        lib_UI.setFont(lib_UI.FONT_12)
        M5.Display.setCursor(4, COORD_MESSAGE_Y)
        M5.Display.print(coordMessage, COLOR_TARGET)


def coordMenuKey(keyString, key):
    # digits, '-', '.' (or ','): type; Backspace: delete; Enter: next field / show; Tab: field; Esc: back
    global coordFieldIndex, coordMessage
    coordMessage = ''
    text = coordTexts[coordFieldIndex]
    if key == 96:
        closeCoordMenu()                    # Esc: back to the map, target unchanged
        return
    elif key == KEY_TAB:
        coordFieldIndex = 1 - coordFieldIndex   # Tab: other field (same as the other apps)
    elif key in (10, 13):
        if coordFieldIndex == 0:
            coordFieldIndex = 1
        else:
            applyCoordinates()
            if not coordMenuOpen:
                return                      # accepted: the map is redrawn by loop()
    elif key == KEY_BACKSPACE:
        coordTexts[coordFieldIndex] = text[:-1]
    elif key and (keyString == ',' or keyString in COORD_ALLOWED_CHARACTERS):
        character = '.' if keyString == ',' else keyString
        if character == '-':                # '-' anywhere switches the sign
            coordTexts[coordFieldIndex] = text[1:] if text.startswith('-') else '-' + text
        elif character == '.' and '.' in text:
            return                          # only one decimal point
        elif len(text) < COORD_MAX_LENGTH:
            coordTexts[coordFieldIndex] = text + character
    else:
        return                              # any other key: nothing to redraw
    drawCoordFields()


def applyCoordinates():
    # checks both fields; on success stores the target and closes the screen, otherwise shows why not
    global targetLatitude, targetLongitude, coordMessage, coordFieldIndex
    latitudeText, longitudeText = coordTexts
    if not latitudeText and not longitudeText:
        targetLatitude = targetLongitude = None     # both empty: remove the target
        closeCoordMenu()
        return
    try:
        newLatitude = float(latitudeText)
    except ValueError:
        coordFieldIndex = 0
        coordMessage = 'Latitude is not a number'
        return
    try:
        newLongitude = float(longitudeText)
    except ValueError:
        coordFieldIndex = 1
        coordMessage = 'Longitude is not a number'
        return
    if not -85.0 <= newLatitude <= 85.0:            # the OSM map (Web Mercator) ends at about 85
        coordFieldIndex = 0
        coordMessage = 'Latitude must be -85 .. 85'
        return
    if not -180.0 <= newLongitude <= 180.0:
        coordFieldIndex = 1
        coordMessage = 'Longitude must be -180 .. 180'
        return
    targetLatitude = newLatitude
    targetLongitude = newLongitude
    closeCoordMenu()


def distanceText(lat1, lon1, lat2, lon2):
    # distance along the earth's surface (haversine), e.g. "850 m" or "12.4 km"
    toRadians = math.pi / 180.0
    deltaLat = (lat2 - lat1) * toRadians
    deltaLon = (lon2 - lon1) * toRadians
    a = math.sin(deltaLat / 2) ** 2 + \
        math.cos(lat1 * toRadians) * math.cos(lat2 * toRadians) * math.sin(deltaLon / 2) ** 2
    meters = 6371000 * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    if meters < 1000:
        return '%d m' % meters
    if meters < 100000:
        return '%.1f km' % (meters / 1000)
    return '%d km' % (meters / 1000)


def drawTargetMarker(x, y):
    # red cross with a white ring: the typed point, when it is on screen
    M5.Display.drawCircle(x, y, 8, COLOR_TARGET_OUTLINE)
    M5.Display.fillRect(x - 1, y - 6, 3, 13, COLOR_TARGET)
    M5.Display.fillRect(x - 6, y - 1, 13, 3, COLOR_TARGET)


def drawTargetArrow(targetX, targetY):
    # targetX / targetY: the point's screen position, somewhere outside the map area.
    # Direction: left / right of the screen and above / below it -> 8 possibilities
    # (only one side outside = straight arrow, two sides = diagonal arrow in that corner).
    directionX = -1 if targetX < 0 else (1 if targetX >= displayWidth else 0)
    directionY = -1 if targetY < mapTopBarHeight else (1 if targetY >= displayHeight else 0)
    # arrow sits on that edge, as close to the point as the screen allows
    margin = TARGET_ARROW_SIZE + 2
    arrowX = min(max(targetX, margin), displayWidth - 1 - margin)
    arrowY = min(max(targetY, mapTopBarHeight + margin), displayHeight - 1 - margin)
    if directionX and directionY:
        unitX = directionX * 0.7071         # diagonal: same length as the straight arrows
        unitY = directionY * 0.7071
    else:
        unitX = directionX
        unitY = directionY
    length = TARGET_ARROW_SIZE
    width = length * 0.7                    # half the width of the arrow's back
    tipX = arrowX + unitX * length
    tipY = arrowY + unitY * length
    backX = arrowX - unitX * length * 0.5
    backY = arrowY - unitY * length * 0.5
    # the two back corners are at right angles to the direction (-unitY, unitX)
    corner1X = backX - unitY * width
    corner1Y = backY + unitX * width
    corner2X = backX + unitY * width
    corner2Y = backY - unitX * width
    points = (int(tipX), int(tipY), int(corner1X), int(corner1Y), int(corner2X), int(corner2Y))
    M5.Display.fillTriangle(*points, COLOR_TARGET)
    M5.Display.drawTriangle(*points, COLOR_TARGET_OUTLINE)


def drawTarget(left, top, zoom):
    # left / top: world pixel at the map's top-left corner (from drawMap)
    if targetLatitude is None:
        return
    worldX, worldY = latLonToPixel(targetLatitude, targetLongitude, zoom)
    screenX = worldX - left
    screenY = worldY - top + mapTopBarHeight
    if 0 <= screenX < displayWidth and mapTopBarHeight <= screenY < displayHeight:
        drawTargetMarker(screenX, screenY)
    else:
        drawTargetArrow(screenX, screenY)


# ---------- WiFi tile download ----------
def wifiWait():
    # called while lib_WiFi.connect() waits: keys still work
    M5.update()
    lib_UI.pollKeys(kb, kb_pressed_event)
    return False


def wifiConnect():
    # turns WiFi on and waits for the connection
    return lib_WiFi.connect(wlanSSID, wlanPassword, WIFI_CONNECT_TIMEOUT_SECONDS * 1000, wifiWait)


def wifiOff():
    # WiFi is the biggest battery user: switch the radio off after every download round
    lib_WiFi.off()


def downloadTile(zoom, tileX, tileY):
    # downloads one tile into MAP_TILES_FOLDER/zoom/x/y.png; returns True when saved
    folder = '%s/%d/%d' % (MAP_TILES_FOLDER, zoom, tileX)
    lib_Files.makeFolders(folder)
    path = '%s/%d.png' % (folder, tileY)
    temporaryPath = path + '.tmp'      # a half-downloaded tile never ends up as a broken .png
    response = requests2.get(TILE_SERVER_URL % (zoom, tileX, tileY),
                             headers={'User-Agent': TILE_USER_AGENT})
    try:
        if response.status_code != 200:
            print('tile', zoom, tileX, tileY, 'HTTP', response.status_code)
            return False
        with open(temporaryPath, 'wb') as f:
            while True:
                chunk = response.raw.read(1024)  # small chunks: the tile is never fully in RAM
                if not chunk:
                    break
                f.write(chunk)
    except Exception as e:
        sys.print_exception(e)          # full traceback: shows which line failed (e.g. EPERM)
        try:
            os.remove(temporaryPath)
        except OSError:
            pass
        return False
    finally:
        response.close()
    try:
        os.remove(path)
    except OSError:
        pass
    os.rename(temporaryPath, path)
    return True


def drawSmallStatus(text):
    # one line of tiny text just under the top bar, on the left (e.g. WiFi status)
    lib_UI.setFont(Widgets.FONTS.ASCII7)
    w = lib_UI.textWidth(text, Widgets.FONTS.ASCII7) + 4
    M5.Display.fillRect(0, mapTopBarHeight, w, 9, colorBackground)
    M5.Display.setCursor(2, mapTopBarHeight + 1)
    M5.Display.print(text, colorText)


def downloadMissingTiles():
    # only with "SD+WiFi" and when visible tiles are missing.
    # WiFi stays connected between downloads and is switched off by wifiIdleCheck() after
    # wifiIdleOffMinutes without downloads. After a failed connection it waits WIFI_RETRY_SECONDS.
    global lastWifiAttempt, lastWifiFailed, lastWifiUse
    if mapSource != 1 or not missingTiles or not sdMounted or not wlanSSID:
        return
    now = time.ticks_ms()
    # tiles that failed less than 1 minute ago are skipped, so they are not retried on every loop pass
    tilesToDownload = [tile for tile in missingTiles
                       if tile not in failedTiles
                       or time.ticks_diff(now, failedTiles[tile]) >= WIFI_RETRY_SECONDS * 1000]
    if not tilesToDownload:
        return
    wifiConnected = lib_WiFi.isConnected()
    if not wifiConnected:
        if lastWifiFailed and lastWifiAttempt is not None and \
                time.ticks_diff(now, lastWifiAttempt) < WIFI_RETRY_SECONDS * 1000:
            return                       # no WiFi around last time: try again only after 1 minute
        lastWifiAttempt = now
        if mapVisible():
            drawSmallStatus('WiFi: connecting...')
        if not wifiConnect():
            lastWifiFailed = True
            wifiOff()
            if mapVisible():
                drawSmallStatus('WiFi: no connection')
            return
        lastWifiFailed = False
    downloaded = 0
    for tile in tilesToDownload:
        zoom, tileX, tileY = tile
        gc.collect()                                   # free as much RAM as possible before each HTTPS request
        if mapVisible():
            drawSmallStatus('WiFi: tile %d/%d' % (downloaded + 1, len(tilesToDownload)))
        try:
            if downloadTile(zoom, tileX, tileY):
                downloaded += 1
                failedTiles.pop(tile, None)
            else:
                failedTiles[tile] = time.ticks_ms()
        except Exception as e:
            sys.print_exception(e)
            failedTiles[tile] = time.ticks_ms()
    lastWifiUse = time.ticks_ms()        # WiFi stays on: wifiIdleCheck() switches it off later
    if downloaded and mapVisible() and hasFix():
        drawGpsScreen()                  # show the new tiles


def wifiIdleCheck():
    # switches WiFi off after wifiIdleOffMinutes without downloads (battery)
    global lastWifiUse
    if lastWifiUse is None or not lib_WiFi.isActive():
        return
    if time.ticks_diff(time.ticks_ms(), lastWifiUse) >= wifiIdleOffMinutes * 60000:
        wifiOff()
        lastWifiUse = None
        print('WiFi off after', wifiIdleOffMinutes, 'min without downloads')


def drawAttribution():
    # OpenStreetMap licence attribution, shown on the "Initializing..." screen (~10 s).
    # OSM guidelines: attribution shown at application startup does not have to be shown every time,
    # so the small map screen stays free. It is also in the Tab info menu ("Map data").
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(0, displayHeight - 30)
    M5.Display.print('Map data:', colorText)
    M5.Display.setCursor(0, displayHeight - 15)
    M5.Display.print(ATTRIBUTION_TEXT, colorText)
    

def latLonToPixel(lat, lon, zoom):
    # position in pixels on the whole world map at this zoom level
    worldSize = TILE_SIZE * (2 ** zoom)
    x = (lon + 180.0) / 360.0 * worldSize
    latRadians = lat * math.pi / 180.0
    y = (1 - math.log(math.tan(latRadians) + 1 / math.cos(latRadians)) / math.pi) / 2 * worldSize
    return int(x), int(y)


def drawMap(lat, lon, zoom):
    global missingTiles
    missingTiles = []
    mapHeight = displayHeight - mapTopBarHeight
    positionX, positionY = latLonToPixel(lat, lon, zoom)
    centerX = positionX + mapOffsetX                  # screen centre = your position + arrow key moves
    centerY = positionY + mapOffsetY
    left = centerX - displayWidth // 2                # world pixel at the map's top-left corner
    top = centerY - mapHeight // 2
    # tiles can spill over the top bar; drawTopBar() is drawn afterwards and covers that
    for tileX in range(left // TILE_SIZE, (left + displayWidth) // TILE_SIZE + 1):
        for tileY in range(top // TILE_SIZE, (top + mapHeight) // TILE_SIZE + 1):
            path = '%s/%d/%d/%d.png' % (MAP_TILES_FOLDER, zoom, tileX, tileY)
            screenX = tileX * TILE_SIZE - left
            screenY = tileY * TILE_SIZE - top + mapTopBarHeight
            try:
                os.stat(path)
                M5.Display.drawPng(path, screenX, screenY)
            except Exception:
                M5.Display.fillRect(screenX, screenY, TILE_SIZE, TILE_SIZE, COLOR_MISSING_TILE)
                missingTiles.append((zoom, tileX, tileY))   # downloaded later if SD+WiFi
    drawTarget(left, top, zoom)                       # typed coordinates (G): cross or edge arrow
    # you are here (only when your position is inside the view after moving the map)
    markerX = positionX - left
    markerY = positionY - top + mapTopBarHeight
    if 0 <= markerX < displayWidth and mapTopBarHeight <= markerY < displayHeight:
        M5.Display.fillCircle(markerX, markerY, 4, colorAccent)
        M5.Display.drawCircle(markerX, markerY, 6, colorText)


def drawTabHint():
    # small "TAB" box on the top left: Tab opens/closes the GPS info menu
    lib_UI.setFont(lib_UI.FONT_12)
    w = lib_UI.textWidth('TAB', lib_UI.FONT_12) + 6
    M5.Display.fillRect(0, 0, w, mapTopBarHeight, colorBackground)
    M5.Display.setCursor(3, 1)
    M5.Display.print('TAB', colorText)
    return w


def drawTopBar():
    M5.Display.fillRect(0, 0, displayWidth, mapTopBarHeight, colorAccent)
    tabWidth = drawTabHint()
    M5.Display.setCursor(tabWidth + 4, 1)
    M5.Display.print('%.5f, %.5f' % (latitude, longitude), colorText)
    # far right: current zoom level, e.g. "Z15"
    zoomText = 'Z' + str(mapZoom)
    zoomWidth = lib_UI.textWidth(zoomText, lib_UI.FONT_12)
    zoomX = displayWidth - zoomWidth - 2
    M5.Display.setCursor(zoomX, 1)
    M5.Display.print(zoomText, colorText)
    # altitude to the left of the zoom level
    text = str(altitude)
    w = lib_UI.textWidth(text, lib_UI.FONT_12)
    M5.Display.setCursor(zoomX - w - 6, 1)
    M5.Display.print(text, colorText)


def drawWaitingForFix():
    Widgets.fillScreen(colorBackground)
    lib_UI.setFont(lib_UI.FONT_16)
    M5.Display.setCursor(0, 0)
    M5.Display.print('Waiting for GPS fix...', colorText)
    M5.Display.setCursor(0, 22)
    M5.Display.print('Satellites: ' + str(cap_lora1262_gps.get_satellite_num()), colorText)
    M5.Display.setCursor(0, 44)
    M5.Display.print('Next try in ' + str(gpsUpdateSeconds) + ' s', colorText)


def hasFix():
    # before the first fix the driver returns strings like "0N" instead of numbers
    return isinstance(latitude, float) and isinstance(longitude, float)


def drawGpsScreen():
    # map with the top bar, or the waiting screen when there is no fix yet
    global isDrawingMap
    if hasFix():
        isDrawingMap = True                 # map keys are ignored until the tiles are drawn
        try:
            drawMap(latitude, longitude, mapZoom)
            drawTopBar()
        finally:
            isDrawingMap = False            # always released, even if drawing fails
    else:
        drawWaitingForFix()


# ---------- GPS info menu (Tab) ----------
def formatDate():
    year, month, day = timestamp[0], timestamp[1], timestamp[2]
    if int(year) < 2000:
        return '--/--/----'
    return '%02d/%02d/%04d' % (int(day), int(month), int(year))


def formatTime():
    if int(timestamp[0]) < 2000:
        return '--:--'
    return '%02d:%02d' % (int(timestamp[3]), int(timestamp[4]))


def drawInfoMenu():
    M5.Display.fillRect(0, 0, displayWidth, paddingTop, colorAccent)
    tabWidth = drawTabHint()
    M5.Display.setCursor(tabWidth + 4, 1)
    M5.Display.print('GPS info', colorText)
    if hasFix():
        latitudeText = '%.6f' % latitude
        longitudeText = '%.6f' % longitude
    else:
        latitudeText = longitudeText = 'no fix'
    if targetLatitude is None:
        targetText = 'none (G)'
    elif hasFix():
        targetText = distanceText(latitude, longitude, targetLatitude, targetLongitude)
    else:
        targetText = '%.4f, %.4f' % (targetLatitude, targetLongitude)
    options = ['Date', 'Time', 'Latitude', 'Longitude', 'Altitude', 'Target', 'Arrows', 'Fn+Arrows', '-/+',
               'Backspace', 'G', 'Map data']
    options2 = [formatDate(), formatTime(), latitudeText, longitudeText, str(altitude), targetText,
                'Movement', 'Move x2', 'Zoom', 'Re-center', 'Go to coords', 'OpenStreetMap']
    drawMenu(options, options2)


def openInfoMenu():
    global infoMenuOpen, menuIndex, menuTop
    infoMenuOpen = True
    menuIndex = 0
    menuTop = 0
    drawInfoMenu()


def closeInfoMenu():
    global infoMenuOpen
    infoMenuOpen = False
    Widgets.fillScreen(colorBackground)
    drawGpsScreen()


def infoMenuMove(step):
    global menuIndex
    menuIndex = (menuIndex + step) % INFO_MENU_ITEM_COUNT
    drawInfoMenu()


def setup():
    global colorBackground, colorText, colorAccent, displayHeight, displayWidth, cap_lora1262_gps, waitingForInput, kb, lastTimeUpdated
    global wlanSSID, wlanPassword, sdMounted

    M5.begin()
    Widgets.setRotation(0)
    lib_UI.loadSettings(None)           # brightness, colors and display size from settings.py
    colorBackground = lib_UI.colorBackground
    colorText = lib_UI.colorText
    colorAccent = lib_UI.colorAccent
    displayHeight = lib_UI.displayHeight
    displayWidth = lib_UI.displayWidth
    cfg = settings.load()
    wlanSSID = cfg.get('wlanSSID', '')
    wlanPassword = cfg.get('wlanPassword', '')
    Widgets.fillScreen(colorBackground)

    # settings menu: stays here until "Apply" is pressed
    kb = MatrixKeyboard()
    lib_UI.flushKeys(kb)                # keys from before the start (lib_UI.pollKeys)
    waitingForInput = True
    drawSettingsMenu()
    while waitingForInput:
        M5.update()
        lib_UI.pollKeys(kb, kb_pressed_event)
        time.sleep_ms(20)

    # start the GPS with the chosen settings (once)
    Widgets.fillScreen(colorBackground)
    M5.Display.setCursor(0, 0)
    lib_UI.setFont(lib_UI.FONT_16)
    M5.Display.print('Initializing...', colorText)
    sdMounted = lib_Files.mountSd()
    if not sdMounted:
        M5.Display.setCursor(0, 22)
        M5.Display.print('No SD card: no map', colorText)
    elif mapSource == 1 and not wlanSSID:
        M5.Display.setCursor(0, 22)
        M5.Display.print('No WiFi in settings', colorText)
    drawAttribution()                   # map credit while the GPS starts
    cap_lora1262_gps = GPSCap(id=GPSCAP)
    cap_lora1262_gps.set_time_zone(timezone)
    cap_lora1262_gps.set_work_mode(GPSMODE)
    time.sleep(9)
    lastTimeUpdated = time.ticks_ms() - gpsUpdateSeconds * 1000   # read the position right away


def loop():
    global lastTimeUpdated, lastHourUpdated, latitude, longitude, altitude, timestamp, mapNeedsRedraw
    M5.update()
    lib_UI.pollKeys(kb, kb_pressed_event)   # so Esc also works while showing GPS data
    if mapNeedsRedraw:
        mapNeedsRedraw = False
        if mapVisible():
            drawGpsScreen()     # one redraw at the final position
    if time.ticks_diff(time.ticks_ms(), lastTimeUpdated) > gpsUpdateSeconds * 1000:
        timestamp = cap_lora1262_gps.get_gps_date_time()
        latitude = cap_lora1262_gps.get_latitude()
        longitude = cap_lora1262_gps.get_longitude()
        altitude = cap_lora1262_gps.get_altitude()
        if infoMenuOpen:
            drawInfoMenu()          # refresh the values, the map is redrawn when the menu closes
        elif mapVisible() and not mapNeedsRedraw:    # while moving the map, wait for the final position
            drawGpsScreen()
        lastTimeUpdated = time.ticks_ms()
    if not mapNeedsRedraw and not coordMenuOpen:   # no downloads while typing: keys stay responsive
        downloadMissingTiles()      # returns at once unless SD+WiFi and visible tiles are missing
    wifiIdleCheck()                 # WiFi off after wifiIdleOffMinutes without downloads
    if int(timestamp[0]) > 2025 and time.ticks_diff(time.ticks_ms(), lastHourUpdated) > 3600000:
        settings.update(year=int(timestamp[0]), month=int(timestamp[1]), day=int(timestamp[2]),
                        hour=int(timestamp[3]), minute=int(timestamp[4]))
        lastHourUpdated = time.ticks_ms()
    time.sleep_ms(timeSleep)


# ---------- main ----------
def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    setup()
    while True:
        loop()
