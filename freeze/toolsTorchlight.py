
import machine
import M5
from M5 import *
from hardware import MatrixKeyboard
import time
import lib_UI

def setup():
    M5.begin()
    kb = MatrixKeyboard()
    lib_UI.kb = kb
    lib_UI.startAutoOff(kb)      # no loadSettings here (own colors and brightness)
    lib_UI.flushKeys(kb)
    M5.Display.fillScreen(0xFFFFFF)
    M5.Display.setBrightness(255)



def loop():
    global menuIndex
    key = lib_UI.getKey()
    if key in lib_UI.KEY_ESC:
        machine.reset()
    time.sleep_ms(300)
    


def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    main()
