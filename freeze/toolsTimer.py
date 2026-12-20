import M5
from M5 import *
from hardware import MatrixKeyboard
from hardware import Button
import time
import machine
import settings
import lib_UI

kb = None
Btn15 = None
Btn2 = None

toolsTimerCurrent = None
toolsTimerElapsed = None
toolsTimerDefault = None
toolsTimerNextTurn = None
toolsTimerLast = None
toolsTimerRunning = None
toolsTimerUpdateDisplay = None
keyPressedInt = None
timerDigits = None            # digits typed for the time (MMSS, filled from the right), None = not typing
TIMER_MAX = 23 * 60 + 59      # 23:59
TIMER_STEP = 5 * 60           # up/down: 5 minutes
TIMER_MIN = -10 * 60          # after zero it counts down to -10:00, then stops (auto off starts counting)
keyPressedString = None
displayWidth = None
displayHeight = None
lastUpdatedStatusBar = None
isFirstTimeRun = None
colorBackground = 0x000000
colorText = 0xffffff

drawTextCenteredfont = lib_UI.drawTextCentered   # same one as the launcher

def updateStatusBar():
  global lastUpdatedStatusBar
  lib_UI.drawStatusBar('Timer')         # volume, title and battery, theme colors
  lastUpdatedStatusBar = time.ticks_ms()

def timeText(seconds):
  # MM:SS, rounded up so 00:00 shows only at the end; after the end it counts on as -MM:SS
  if seconds > 0:
    seconds = int(seconds + 0.999)
    sign = ''
  else:
    seconds = int(-seconds)
    sign = '-' if seconds else ''     # needs '-' in FONT_48_DIGITS
  return sign + '%02d:%02d' % (seconds // 60, seconds % 60)

def digitsText():
  digits = ('0000' + timerDigits)[-4:]
  return digits[:2] + ':' + digits[2:]

def digitsSeconds(digits):
  digits = ('0000' + digits)[-4:]
  return min(TIMER_MAX, int(digits[:2]) * 60 + int(digits[2:]))

# Describe this function...
def toolsTimer():
  global toolsTimerCurrent, toolsTimerElapsed, toolsTimerDefault, toolsTimerNextTurn, displayWidth, displayHeight, toolsTimerLast, toolsTimerRunning, toolsTimerUpdateDisplay, isFirstTimeRun
  toolsTimerElapsed = time.ticks_diff((time.ticks_ms()), toolsTimerLast)
  toolsTimerElapsed = toolsTimerElapsed / 1000
  if toolsTimerRunning and toolsTimerElapsed > 0.5:
    lib_UI.stayAwake()                  # no auto off while the timer runs
    toolsTimerUpdateDisplay = True
    before = toolsTimerCurrent
    toolsTimerCurrent = toolsTimerCurrent - toolsTimerElapsed
    toolsTimerLast = time.ticks_ms()
    if toolsTimerCurrent <= TIMER_MIN:
      toolsTimerRunning = False         # as if Enter was pressed: shows the set time again
      toolsTimerCurrent = toolsTimerDefault
      toolsTimerNextTurn = False
    elif before >= 1 > toolsTimerCurrent:   # reached zero (a slow loop can jump past 0..1)
      Speaker.tone(1300, 200)
      time.sleep_ms(200)
      Speaker.tone(1000, 200)
      time.sleep_ms(200)
      Speaker.tone(800, 200)
      time.sleep_ms(400)
      toolsTimerNextTurn = True
    else:
      if toolsTimerCurrent <= 5 and toolsTimerCurrent > 1:
        Speaker.tone(800, 200)
        time.sleep_ms(500)
        
  if toolsTimerNextTurn:
    Speaker.tone(500, 200)
    time.sleep_ms(200)
    Speaker.tone(700, 200)
    time.sleep_ms(200)
    toolsTimerNextTurn = False
  M5.Display.startWrite()
  if isFirstTimeRun:
    M5.Display.fillRect(0, 15, displayWidth, displayHeight - 15, colorBackground)
    lib_UI.setFont(lib_UI.FONT_12)
    M5.Display.setCursor(10, displayHeight - 12)
    M5.Display.print('Up/Down 5 min | Left/Right volume', colorText)
    M5.Display.setCursor(10, displayHeight - 27)
    M5.Display.print('0-9 type time | Bksp | Enter start', colorText)
    M5.Display.setCursor(displayWidth - 20, displayHeight - 10)
    M5.Display.setCursor(10, displayHeight - 42)
    M5.Display.print('Btn G15/G2 pull GND - restart', colorText)
    isFirstTimeRun = False
  if toolsTimerUpdateDisplay:
    M5.Display.fillRect(0, 15, displayWidth, displayHeight - 55, colorBackground)
    if toolsTimerRunning:
      text = timeText(toolsTimerCurrent)
    elif timerDigits is not None:
      text = digitsText()             # as typed, e.g. 00:90 before it becomes 01:30
    else:
      text = timeText(toolsTimerDefault)
    drawTextCenteredfont(text, displayWidth / 2, displayHeight / 2 - 10, colorText,  lib_UI.FONT_48_DIGITS)
    toolsTimerUpdateDisplay = False
  M5.Display.endWrite()

def buttonRestart():
  # G15/G2 (pulled to GND): start the countdown again from the set time, also when it was stopped
  global toolsTimerCurrent, toolsTimerNextTurn, toolsTimerLast, toolsTimerRunning, toolsTimerUpdateDisplay, timerDigits
  lib_UI.stayAwake()                    # G15/G2 count as key presses for auto off
  timerDigits = None
  toolsTimerRunning = True
  toolsTimerCurrent = toolsTimerDefault
  toolsTimerLast = time.ticks_ms()
  toolsTimerNextTurn = True
  toolsTimerUpdateDisplay = True

def btn15_wasPressed_event(state):
  buttonRestart()

def btn2_wasPressed_event(state):
  buttonRestart()

def kb_pressed_event(key):
  global kb, keyPressedInt, keyPressedString, toolsTimerCurrent, toolsTimerDefault, toolsTimerNextTurn, toolsTimerLast, toolsTimerRunning, toolsTimerUpdateDisplay, timerDigits  # get both key input number and string value
  keyPressedString = chr(key)
  keyPressedInt = lib_UI.plainKey(key)
  # 44 left, 47 right, 96 esc, 10 enter, 59 up, 46 down
  Volume = Speaker.getVolumePercentage() * 100
  Volume = round(Volume, -1)  #get the closest multiple of 10
  if keyPressedInt == 44:
    if Volume - 10 <= 0:
      Speaker.setVolumePercentage(0)
    else:
      Speaker.setVolumePercentage((Volume-10)/100)
    updateStatusBar()
  elif keyPressedInt == 47:
    if Volume +10 >= 100:
        Speaker.setVolumePercentage(1)
    else:
        Speaker.setVolumePercentage((Volume+10)/100)
    updateStatusBar()
  elif keyPressedInt == 96:
      settings.update(volume=Volume)
      machine.reset()
  elif keyPressedInt == 10:
    timerDigits = None
    toolsTimerRunning = not toolsTimerRunning
    if toolsTimerRunning:
      toolsTimerNextTurn = True
    else:
      toolsTimerNextTurn = False
    toolsTimerCurrent = toolsTimerDefault
    toolsTimerLast = time.ticks_ms()
    toolsTimerUpdateDisplay = True
  elif keyPressedInt == 59:
    timerDigits = None
    toolsTimerDefault = min(TIMER_MAX, toolsTimerDefault + TIMER_STEP)
    toolsTimerUpdateDisplay = True
  elif keyPressedInt == 46:
    timerDigits = None
    toolsTimerDefault = max(0, toolsTimerDefault - TIMER_STEP)
    toolsTimerUpdateDisplay = True
  elif 48 <= key <= 57 and not toolsTimerRunning:
    # type the time like on a microwave: 1 2 3 0 = 12:30 (the first digit starts a new time)
    if timerDigits is None:
      timerDigits = ''
    typed = (timerDigits + chr(key)).lstrip('0')
    if len(typed) <= 4 and int(('0000' + typed)[-4:-2]) <= TIMER_MAX // 60:   # minutes up to 23
      timerDigits = typed
      toolsTimerDefault = digitsSeconds(timerDigits)
      toolsTimerUpdateDisplay = True
  elif key == 8 and not toolsTimerRunning:
    # Backspace: removes the last digit (12:30 -> 01:23)
    if timerDigits is None:
      timerDigits = ('%02d%02d' % (toolsTimerDefault // 60, toolsTimerDefault % 60)).lstrip('0')
    timerDigits = timerDigits[:-1]
    toolsTimerDefault = digitsSeconds(timerDigits)
    toolsTimerUpdateDisplay = True
  else:
    pass


def setup():
  global kb, Btn15, Btn2, displayWidth, displayHeight, colorBackground, colorText, lastUpdatedStatusBar, isFirstTimeRun, toolsTimerDefault, toolsTimerRunning, toolsTimerLast, toolsTimerCurrent, toolsTimerUpdateDisplay
  M5.begin()
  Widgets.setRotation(0)
  time.timezone('GMT0')
  kb = MatrixKeyboard()
  lib_UI.loadSettings(kb)               # brightness, colors and display size from settings.py
  lib_UI.flushKeys(kb)                  # keys from before the start (lib_UI.pollKeys)
  colorBackground = lib_UI.colorBackground
  colorText = lib_UI.colorText
  displayHeight = lib_UI.displayHeight
  displayWidth = lib_UI.displayWidth
  Widgets.fillScreen(colorBackground)
  lastUpdatedStatusBar = -60000
  Btn15 = Button(15, active_low=True, pullup_active=True)
  Btn15.setCallback(type=Btn15.CB_TYPE.WAS_PRESSED, cb=btn15_wasPressed_event)
  Btn2 = Button(2, active_low=True, pullup_active=True)
  Btn2.setCallback(type=Btn2.CB_TYPE.WAS_PRESSED, cb=btn2_wasPressed_event)
  try:
    Speaker.setVolumePercentage(int(settings.load().get('volume', 50)) / 100)   # saved on Esc
  except Exception:
    Speaker.setVolumePercentage(0.5)
  isFirstTimeRun = True
  toolsTimerDefault = 60
  toolsTimerRunning = False
  toolsTimerLast = 0
  toolsTimerCurrent = 60
  toolsTimerUpdateDisplay = True


def loop():
  global lastUpdatedStatusBar
  M5.update()
  lib_UI.pollKeys(kb, kb_pressed_event)
  if (time.ticks_diff((time.ticks_ms()), lastUpdatedStatusBar)) >= 60000:
    updateStatusBar()
  toolsTimer()
  Btn15.tick(None)
  Btn2.tick(None)

#for running with the launcher
def main():
  try:
    setup()
    while True:
      loop()
  except (Exception, KeyboardInterrupt) as e:
    lib_UI.showError(e)              # UIFlow's print_error_msg needs Montserrat fonts (left out of the build)


#for running as standalone
if __name__ == '__main__':
  try:
    setup()
    while True:
      loop()
  except (Exception, KeyboardInterrupt) as e:
    lib_UI.showError(e)              # UIFlow's print_error_msg needs Montserrat fonts (left out of the build)