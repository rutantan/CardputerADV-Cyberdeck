# WiFi shared by main_cyberdeck, appsGPS and appsCalendar
#   connect()  turns STA on and waits for the connection (apps that download something)
#   tick()     keeps STA connected without waiting, call it now and then (the launcher)
#   scan()     networks around, for the network picker
#   off()      radio off (WiFi is the biggest battery user)

import time
import network

CONNECTING_TIMEOUT_MS = 15000      # tick(): give up a connection attempt after this
RETRY_MS = 60000                   # tick(): wait this long before trying again

sta = None
ap = None
lastConnectionAttempt = None       # ticks_ms of the last tick() attempt, None = never


def getSta():
    global sta
    if sta is None:
        sta = network.WLAN(network.STA_IF)
    return sta


def getAp():
    global ap
    if ap is None:
        ap = network.WLAN(network.AP_IF)
    return ap


def isConnected():
    return sta is not None and sta.isconnected()


def isActive():
    return (sta is not None and sta.active()) or (ap is not None and ap.active())


def connect(ssid, password, timeoutMs=10000, onWait=None):
    # turns STA on and waits for the connection; returns True when connected
    # onWait() is called every 200 ms while waiting (M5.update, kb.tick...), if it returns True the wait is cancelled
    # password '' = open network
    if not ssid:
        return False
    wlan = getSta()
    wlan.active(True)
    if wlan.isconnected():
        return True
    try:
        wlan.connect(ssid, password or None)
    except Exception as e:
        print('wifi connect error:', e)
        return False
    start = time.ticks_ms()
    while not wlan.isconnected():
        if time.ticks_diff(time.ticks_ms(), start) > timeoutMs:
            return False
        if onWait and onWait():
            return False
        time.sleep_ms(200)
    return True


def off():
    global lastConnectionAttempt
    if sta is not None:
        try:
            sta.disconnect()
        except Exception:
            pass
        sta.active(False)
    if ap is not None:
        ap.active(False)
    lastConnectionAttempt = None


def startSta():
    # STA on, AP off; tick() does the connecting
    global lastConnectionAttempt
    if ap is not None:
        ap.active(False)
    wlan = getSta()
    wlan.active(True)
    try:
        wlan.disconnect()
    except OSError:
        pass
    lastConnectionAttempt = None


def scan():
    # networks around as [(ssid, rssi, isOpen)], strongest first, one entry per name, hidden ones left out
    # turns STA on (blocks ~2-3 s while it scans)
    wlan = getSta()
    wlan.active(True)
    try:
        results = wlan.scan()
    except Exception as e:
        print('wifi scan error', e)
        return []
    best = {}
    for result in results:
        try:
            ssid = result[0].decode()
        except Exception:
            continue
        if not ssid:
            continue
        rssi = result[3]
        if ssid not in best or rssi > best[ssid][1]:
            best[ssid] = (ssid, rssi, result[4] == 0)    # authmode 0 = open
    networks = list(best.values())
    networks.sort(key=lambda network: -network[1])
    return networks


def signalPercent(rssi):
    # -100 dBm = 0 %, -50 dBm or better = 100 %
    return max(0, min(100, 2 * (rssi + 100)))


def tick(ssid, password):
    # keeps STA connected without blocking: stops an attempt after CONNECTING_TIMEOUT_MS,
    # tries again every RETRY_MS
    global lastConnectionAttempt
    if sta is None or not sta.active() or sta.isconnected():
        return
    now = time.ticks_ms()
    if sta.status() == network.STAT_CONNECTING:
        if lastConnectionAttempt is None:
            lastConnectionAttempt = now
        elif time.ticks_diff(now, lastConnectionAttempt) > CONNECTING_TIMEOUT_MS:
            sta.disconnect()
        return
    if not ssid:                       # password '' = open network
        return
    if lastConnectionAttempt is None or time.ticks_diff(now, lastConnectionAttempt) >= RETRY_MS:
        try:
            sta.connect(ssid, password or None)
        except Exception as e:
            print('wifi connect error', e)
        lastConnectionAttempt = now


def iconState(isOn):
    # state for lib_UI.drawWifiIcon
    if not isOn:
        return 'off'
    if isConnected():
        return 'connected'
    return 'notConnected'
