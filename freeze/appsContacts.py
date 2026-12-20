import M5
from M5 import *
from hardware import MatrixKeyboard
import time
import lib_Contacts

def setup():
    kb = MatrixKeyboard()
    location = lib_Contacts.createContactsFile()
    if location == 'SD':
        lib_Contacts.main('/sd/cyberdeck/contacts.vcf', kb, True)
    elif location == 'FLASH':
        lib_Contacts.main('/flash/contacts.vcf', kb, True)


def loop():
    M5.update()
    sleep_ms(30)


# ---------- main ----------
def main():
    setup()
    while True:
        loop()


if __name__ == '__main__':
    setup()
    while True:
        loop()
