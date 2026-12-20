import os, sys, io
import M5
from M5 import *
from hardware import MatrixKeyboard
import machine
import lib_UI

kb = None
lastOperation = None
lastOperationResult = None
lastOperation1 = None
lastOperationResult1 = None
allowed = "0123456789+-/*%^"
textInput = '0'
displayWidth = 240
displayHeight = 135
displayBrightness = None
colorBackground = 0x000000
colorText = 0xFFFFFF

def kb_pressed_event(key):
    global textInput, lastOperation, lastOperationResult, lastOperation1, lastOperationResult1
    keyPressedString = chr(key)
    keyPressedInt = lib_UI.plainKey(key)
    #esc
    if keyPressedInt==96: 
        machine.reset()
    #backspace
    if keyPressedInt==8:
        textInput = textInput[:-1]
        if textInput == '':
            textInput = '0'
        displayText(textInput)
    
    if any(char in allowed for char in keyPressedString):
        if textInput == '0':
            textInput = ''
        textInput = textInput + keyPressedString
        displayText(textInput)
    if keyPressedString == 'x':
            textInput = textInput + '*'
            displayText(textInput)
    if keyPressedString == '_':
                textInput = textInput + '-'
                displayText(textInput)
    # = or enter
    if keyPressedInt in (61, 10) and textInput != '':
        textInput.replace("^", "**")
        try:
            last = textInput
            if lastOperation:
                lastOperation1 = lastOperation
                lastOperationResult1 = lastOperationResult
            lastOperation = str(textInput)
            lastOperationResult = str(eval(textInput))
            textInput = str(eval(textInput))
            displayText(last)
        except Exception as e:
            print('ERROR', e)


def displayText(text):
    M5.Display.startWrite()
    M5.Display.fillRect(0, 15, displayWidth, displayHeight-15, colorBackground)
    lib_UI.setFont(lib_UI.FONT_16)
    h = lib_UI.fontHeight(lib_UI.FONT_16)

    #show last result 1
    if lastOperation1:
        w = lib_UI.textWidth(lastOperation1 + '  =  ' + lastOperationResult1, lib_UI.FONT_16)
        M5.Display.setCursor(displayWidth-w-2,displayHeight - h*4)
        M5.Display.print(lastOperation1 + '  =  ' + lastOperationResult1, colorText)
        

    #show last result
    if lastOperation:
        w = lib_UI.textWidth(lastOperation + '  =  ' + lastOperationResult, lib_UI.FONT_16)
        M5.Display.setCursor(displayWidth-w-2,displayHeight - h*3)
        M5.Display.print(lastOperation + '  =  ' + lastOperationResult, colorText)
        updateStatusBar()
        
    #current value
    w = lib_UI.textWidth(str(textInput), lib_UI.FONT_16)        
    M5.Display.setCursor(displayWidth-w-2,displayHeight - h)
    M5.Display.print(str(textInput), colorText)

drawTextCenteredfont = lib_UI.drawTextCentered   # same one as the launcher

def updateStatusBar():
    lib_UI.drawStatusBar('Calculator')   # volume, title and battery, theme colors

def loop():
    M5.update()
    lib_UI.pollKeys(kb, kb_pressed_event)

def setup():
    global kb, colorBackground, colorText, displayWidth, displayHeight
    M5.begin()
    kb = MatrixKeyboard()
    Widgets.setRotation(0)
    lib_UI.loadSettings(kb)             # brightness, colors and display size from settings.py
    lib_UI.flushKeys(kb)                # keys from before the start (lib_UI.pollKeys)
    colorBackground = lib_UI.colorBackground
    colorText = lib_UI.colorText
    displayWidth = lib_UI.displayWidth
    displayHeight = lib_UI.displayHeight
    Widgets.fillScreen(colorBackground)
    displayText(textInput)
    updateStatusBar()
    while(True):
        loop()

#for running with the launcher
def main():
    setup()


#for running as standalone
if __name__ == '__main__':
    setup()