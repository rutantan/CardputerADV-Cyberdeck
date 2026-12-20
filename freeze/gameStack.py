import random
import M5
from M5 import *
from hardware import MatrixKeyboard
import time
import lib_UI

displayWidth = 240
displayHeight = 135
topPadding = 18
sidePadding = 3
currentRow = 0
direction = None
kb = None
btnPressed = False
blockSize = 5
colorBlack = 0x000000
score = 0
lastColor = 0
scoreMax = 0

maxBlockHeight = int((displayHeight - topPadding) / blockSize)   # 24
maxBlockWidth = int((displayWidth - 2 * sidePadding) / blockSize) # 46
startingStackWidth = int(maxBlockWidth / 3)               # 15

matrix = [[0 for x in range(maxBlockWidth)] for y in range(maxBlockHeight)]


def moveMatrixDown():
    global currentRow
    # erase last five rows
    for i in range(5):
        for j in range(maxBlockWidth):
            matrix[maxBlockHeight-1-i][j] = 0
    # move down rows
    for i in range(maxBlockHeight-5):
        for j in range(maxBlockWidth):
            matrix[maxBlockHeight-1-i][j] = matrix[maxBlockHeight-1-i-5][j]
    # clear the top five rows
    for i in range(5):
        for j in range(maxBlockWidth):
            matrix[i][j] = 0
    currentRow = 5

def drawMatrix():
    if currentRow != 0:
        #update only current row
        # the row is read once: the y position and the cells always come from the same row
        # (with the old kb callback a key could change currentRow halfway, and the new block was drawn over the old row)
        row = matrix[currentRow]
        M5.Display.fillRect(0, (currentRow*blockSize)+topPadding, displayWidth, blockSize, colorBlack)
        y = topPadding + currentRow * 5
        for j in range(maxBlockWidth):
            if row[j] == 'Red':
                M5.Display.fillRect(sidePadding + j * 5, y, blockSize, blockSize, 0xff0000)
            elif row[j] == 'Green':
                M5.Display.fillRect(sidePadding + j * 5, y, blockSize, blockSize, 0x00ff00)
            elif row[j] == 'Yellow':
                M5.Display.fillRect(sidePadding + j * 5, y, blockSize, blockSize, 0xffff00)
            elif row[j] == 'Blue':
                M5.Display.fillRect(sidePadding + j * 5, y, blockSize, blockSize, 0x0000ff)
            else:
                M5.Display.fillRect(sidePadding + j * 5, y, blockSize, blockSize, colorBlack)
    else:
        #update everything
        moveMatrixDown()
        M5.Display.fillRect(0, topPadding, displayWidth, displayHeight, colorBlack)
        for i in range(maxBlockHeight):
            for j in range(maxBlockWidth):
                if matrix[i][j] == 'Red':
                    M5.Display.fillRect(sidePadding + j * 5, topPadding + i * 5, blockSize, blockSize, 0xff0000)
                elif matrix[i][j] == 'Green':
                    M5.Display.fillRect(sidePadding + j * 5, topPadding + i * 5, blockSize, blockSize, 0x00ff00)
                elif matrix[i][j] == 'Yellow':
                    M5.Display.fillRect(sidePadding + j * 5, topPadding + i * 5, blockSize, blockSize, 0xffff00)
                elif matrix[i][j] == 'Blue':
                    M5.Display.fillRect(sidePadding + j * 5, topPadding + i * 5, blockSize, blockSize, 0x0000ff)
                else:
                    M5.Display.fillRect(sidePadding + j * 5, topPadding + i * 5, blockSize, blockSize, colorBlack)

def newGame():
    global scoreMax, score, btnPressed, matrix, currentRow, startingStackWidth
    scoreMax = score
    startingStackWidth = int(maxBlockWidth / 3)   
    score = 0
    btnPressed = True
    matrix = [[0 for x in range(maxBlockWidth)] for y in range(maxBlockHeight)]
    currentRow = 0
    drawMatrix()
    currentRow = maxBlockHeight - 1
    displayScore()
    newBlockStack()

def calculateStack():
    global matrix, score, startingStackWidth
    count = 0
    if currentRow != maxBlockHeight - 1:
        for j in range(maxBlockWidth):
            if matrix[currentRow][j] != 0 and matrix[currentRow+1][j] != 0:
                count = count + 1
            if matrix[currentRow][j] != 0 and matrix[currentRow+1][j] == 0:
                matrix[currentRow][j] = 0
        if count > 0:
            score = score + 1
            startingStackWidth = count
            displayScore()
            drawMatrix()
            return count
        else:
            return 'gameover'
    return count


def newBlockStack():
    global direction, btnPressed, lastColor, direction
    direction = 'movingRight'
    block = lastColor
    #make sure the new color is different from previous one
    while (lastColor == block):
        s = random.randint(0, 3)
        if s == 0:
            block = 'Red'
        elif s == 1:
            block = 'Green'
        elif s == 2:
            block = 'Yellow'
        else:
            block = 'Blue'
    lastColor = block
    randomPlace = random.randint(0, maxBlockWidth - startingStackWidth)
    for i in range(startingStackWidth):
        matrix[currentRow][i+randomPlace] = block
    btnPressed = False

def kb_pressed_event(key):
    global kb, btnPressed, currentRow
    #get both key input number and string value
    keyPressedInt = lib_UI.plainKey(key)
    if keyPressedInt == 10:
        btnPressed = not btnPressed
        if btnPressed:
            width = (lib_UI.textWidth('Pause', lib_UI.FONT_16)) / 2
            M5.Display.setCursor(int((displayWidth/2)-width),0)
            M5.Display.print('Pause', 0xff0000)
        else:
            displayScore()
    elif keyPressedInt == 96:
        import machine
        machine.reset()
    elif keyPressedInt != 96:
        btnPressed = True
        count = calculateStack()
        if count != 'gameover':
            currentRow = currentRow - 1
            newBlockStack()
        else:
            newGame()
    else:
        pass

def displayScore():
    M5.Display.fillRect(0, 0, displayWidth, topPadding, colorBlack)
    M5.Display.setCursor(0,0)
    M5.Display.print('Max: '+ str(scoreMax), 0xffffff)
    width = (lib_UI.textWidth('Score: '+ str(score), lib_UI.FONT_16))
    M5.Display.setCursor(int(displayWidth-width-5),0)
    M5.Display.print('Score:'+ str(score), 0xffffff)
    

def setup():
    global currentRow, kb
    M5.begin()
    M5.Display.fillScreen(0x000000)
    currentRow = maxBlockHeight - 1
    kb = MatrixKeyboard()
    lib_UI.loadSettings(kb)             # brightness from settings.py (the game keeps its own colors)
    lib_UI.flushKeys(kb)                # keys from before the start (lib_UI.pollKeys)
    lib_UI.setFont(lib_UI.FONT_16)
    
    displayScore()
    newBlockStack()
    drawMatrix()


def loop():
    global direction
    M5.update()
    lib_UI.pollKeys(kb, kb_pressed_event)   # before the block moves: it stops where it was when the key was pressed
    if not btnPressed:
        if direction == 'movingRight':
            for i in range(maxBlockWidth - 2, -1, -1):
                matrix[currentRow][i + 1] = matrix[currentRow][i]
            matrix[currentRow][0] = 0
            if matrix[currentRow][maxBlockWidth - 1] != 0:
                direction = 'movingLeft'
        elif direction == 'movingLeft':
            for i in range(maxBlockWidth - 1):
                matrix[currentRow][i] = matrix[currentRow][i + 1]
            matrix[currentRow][maxBlockWidth - 1] = 0
            if matrix[currentRow][0] != 0:
                direction = 'movingRight'

        drawMatrix()
        time.sleep_ms(80)


def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    setup()
    while True:
        loop()