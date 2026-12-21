# main.py - starts the app chosen in the menu, otherwise the OS (main_cyberdeck)
# The app is started before the OS is loaded, so the OS uses no RAM while the app runs.
import os

# A guest firmware (ota_0) started by the menu runs until power off/on; the bootloader boots
# it again on software resets while otadata still names it. Forget it before anything resets.
try:
    import lib_GuestApp
    lib_GuestApp.clear_boot()
    del lib_GuestApp
except Exception as e:
    print('could not clear the guest app boot choice:', e)

MARKER = '/flash/next_app.txt'      # written by setAppToLaunchNextBoot() in main_cyberdeck

try:
    with open(MARKER) as f:
        appName = f.read().strip()
    os.remove(MARKER)               # removed before the app starts: the next reboot always goes back to the OS
except OSError:
    appName = None

if appName:
    import sys, time, machine
    try:
        __import__(appName).main()
    except Exception as e:
        sys.print_exception(e)
        time.sleep(3)
    machine.reset()                 # back to the OS
else:
    import main_cyberdeck
