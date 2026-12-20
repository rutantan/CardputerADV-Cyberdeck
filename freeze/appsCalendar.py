# appsCalendar.py - Calendar app for CyberDeck (M5Stack Cardputer ADV, UIFlow2 MicroPython)
#
# Launched from the launcher with setAppToLaunchNextBoot("appsCalendar"); the launcher imports
# this file and calls main(). When main() returns, the launcher resets the device.
#
# Flow: ask range -> connect to Wi-Fi -> download .ics (SD or flash) -> parse in a single
# pass reading one line at a time -> show agenda. Offline: uses the saved calendar.ics.

import os, sys, time, gc, socket
import machine
import M5
from M5 import *
from hardware import MatrixKeyboard
import settings
import lib_UI
import lib_Files
import lib_WiFi
try:
    import ssl
except ImportError:
    import ussl as ssl


# ------------------------------------------------------------------------------------------
# Things you may want to change
# ------------------------------------------------------------------------------------------
MAX_EVENTS = 150                       # events kept in RAM; the earliest ones win
EVENT_WINDOW_DAYS = 30                 # length of the "next days" range
EVENT_TITLE_MAX_CHARS = 60
DEFAULT_TIMEZONE = 'Europe/Lisbon'     # used when "timezone" is missing or not understood
WLAN_CONNECT_TIMEOUT_MS = 15000
SOCKET_TIMEOUT_SECONDS = 15
MAX_FLASH_CALENDAR_BYTES = 500 * 1024  # on flash the calendar must be smaller than this
FLASH_FREE_SPACE_MARGIN_BYTES = 16 * 1024
DOWNLOAD_BUFFER_SIZE = 1024
MAX_HEADER_BYTES = 4096
MAX_REDIRECTS = 3
MINIMUM_VALID_YEAR = 2025              # anything older means the clock was never set
MAX_RECURRING_EVENT_LOOKBACK_DAYS = 7  # multi-day recurring events that started before the window
MAX_RECURRENCE_SCAN_DAYS = 3660        # safety limit when a rule has COUNT
MAX_PROPERTY_VALUE_CHARS = 300
PARSE_PROGRESS_LINE_INTERVAL = 400

SD_FOLDER_PATH = '/sd/cyberdeck'
SD_CALENDAR_PATH = '/sd/cyberdeck/calendar.ics'
FLASH_CALENDAR_PATH = '/flash/calendar.ics'
TEMPORARY_FILE_SUFFIX = '.tmp'

MONTH_NAMES = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')
WEEKDAY_NAMES = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')      # Monday = 0
WEEKDAY_CODES = ('MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU')
# Named time zones: (standard UTC offset in minutes, daylight saving rule: NONE, EU or US)
TIMEZONE_TABLE = {
    'UTC': (0, 'NONE'), 'GMT': (0, 'NONE'),
    'EUROPE/LISBON': (0, 'EU'), 'EUROPE/LONDON': (0, 'EU'), 'EUROPE/DUBLIN': (0, 'EU'),
    'ATLANTIC/AZORES': (-60, 'EU'),
    'EUROPE/MADRID': (60, 'EU'), 'EUROPE/PARIS': (60, 'EU'), 'EUROPE/BERLIN': (60, 'EU'),
    'EUROPE/ROME': (60, 'EU'), 'EUROPE/AMSTERDAM': (60, 'EU'), 'EUROPE/BRUSSELS': (60, 'EU'),
    'EUROPE/VIENNA': (60, 'EU'), 'EUROPE/ZURICH': (60, 'EU'),
    'EUROPE/ATHENS': (120, 'EU'), 'EUROPE/HELSINKI': (120, 'EU'),
    'EUROPE/MOSCOW': (180, 'NONE'),
    'AMERICA/SAO_PAULO': (-180, 'NONE'), 'AMERICA/ARGENTINA/BUENOS_AIRES': (-180, 'NONE'),
    'AMERICA/NEW_YORK': (-300, 'US'), 'AMERICA/TORONTO': (-300, 'US'),
    'AMERICA/CHICAGO': (-360, 'US'), 'AMERICA/DENVER': (-420, 'US'),
    'AMERICA/LOS_ANGELES': (-480, 'US'),
    'ASIA/DUBAI': (240, 'NONE'), 'ASIA/KOLKATA': (330, 'NONE'),
    'ASIA/SHANGHAI': (480, 'NONE'), 'ASIA/TOKYO': (540, 'NONE'),
}
WANTED_PROPERTY_NAMES = ('BEGIN', 'END', 'DTSTART', 'DTEND', 'DURATION', 'SUMMARY', 'RRULE',
                         'EXDATE', 'RECURRENCE-ID', 'UID', 'STATUS')

ROW_KIND_INFO = 0
ROW_KIND_DAY_HEADER = 1
ROW_KIND_EVENT = 2

RANGE_NEXT_DAYS = 0
RANGE_THIS_MONTH = 1


# ------------------------------------------------------------------------------------------
# State (same names as the launcher where it makes sense)
# ------------------------------------------------------------------------------------------
kb = None
whichScreenIam = None                  # chooseRange, loading, agenda, message
isExitRequested = False
isCancelRequested = False
keyPressedInt = None
keyPressedString = None

# display
displayWidth = 240
displayHeight = 135
displayBrightness = 50
paddingTop = 15
lineHeight = 22
menuTop = 0
menuIndex = 0
menuItemVisible = 5
menuFont = None
agendaFont = None
agendaLineHeight = 16
agendaFirstRowY = 18
agendaVisibleRows = 7
agendaTop = 0

# theme and colors (read from the settings JSON)
colorText = 0xffffff
colorBackground = 0x000000
colorBasic = 0x999999
colorAccent = 0x6600cc

# wlan and storage
wlanSSID = ''
wlanPassword = ''
calendarUrl = ''
isSdCardAvailable = False
isShowingOfflineData = False
selectedRange = RANGE_NEXT_DAYS

# time window being shown (minutes since 2000-01-01, local wall-clock time)
windowStartMinutes = 0
windowEndMinutes = 0
todayDayNumber = 0
windowDayInfo = []

# parse results
calendarEvents = []                    # (startMinutes, endMinutes, isAllDay, title, occurrenceKey)
overriddenOccurrenceKeys = set()
wasEventListTruncated = False
statusNotes = []
agendaRows = []                        # (rowKind, primaryText, secondaryText, isHighlighted)

# the event currently being read from the file
isInsideEvent = False
currentStartMinutes = None
currentEndMinutes = None
currentDurationMinutes = None
currentIsAllDay = False
currentTitle = ''
currentRecurrenceRule = ''
currentExcludedDays = []
currentRecurrenceIdDay = None
currentUid = ''
currentIsCancelled = False

daylightSavingBoundaryCache = {}

# local time zone, read from the settings JSON
localStandardOffsetMinutes = 0
localDaylightSavingRule = 'NONE'
timezoneProblemNote = ''

# last known date/time from the settings JSON (local time), used when the clock is not set
savedClockYear = 2000
savedClockMonth = 1
savedClockDay = 1
savedClockHour = 0
savedClockMinute = 0


# ------------------------------------------------------------------------------------------
# Date helpers. All times are "minutes since 2000-01-01 00:00" in local wall-clock time.
# ------------------------------------------------------------------------------------------
def daysFromCivil(year, month, day):
    # days since 2000-01-01 for a calendar date
    if month <= 2:
        year -= 1
    era = year // 400
    yearOfEra = year - era * 400
    monthFromMarch = (month + 9) % 12
    dayOfYear = (153 * monthFromMarch + 2) // 5 + day - 1
    dayOfEra = yearOfEra * 365 + yearOfEra // 4 - yearOfEra // 100 + dayOfYear
    return era * 146097 + dayOfEra - 730425

def civilFromDays(dayNumber):
    # inverse of daysFromCivil: returns (year, month, day)
    shifted = dayNumber + 730425
    era = shifted // 146097
    dayOfEra = shifted - era * 146097
    yearOfEra = (dayOfEra - dayOfEra // 1460 + dayOfEra // 36524 - dayOfEra // 146096) // 365
    dayOfYear = dayOfEra - (365 * yearOfEra + yearOfEra // 4 - yearOfEra // 100)
    monthFromMarch = (5 * dayOfYear + 2) // 153
    day = dayOfYear - (153 * monthFromMarch + 2) // 5 + 1
    month = monthFromMarch + 3 if monthFromMarch < 10 else monthFromMarch - 9
    year = yearOfEra + era * 400
    if month <= 2:
        year += 1
    return year, month, day

def getWeekday(dayNumber):
    # Monday = 0 ... Sunday = 6 (2000-01-01 was a Saturday)
    return (dayNumber + 5) % 7

def isLeapYear(year):
    return (year % 4 == 0 and year % 100 != 0) or year % 400 == 0

def getDaysInMonth(year, month):
    if month == 2:
        return 29 if isLeapYear(year) else 28
    if month in (4, 6, 9, 11):
        return 30
    return 31

def getDayInfo(dayNumber):
    year, month, dayOfMonth = civilFromDays(dayNumber)
    return (dayNumber, year, month, dayOfMonth, getWeekday(dayNumber))

def getLastSundayDayNumber(year, month):
    lastDayOfMonth = daysFromCivil(year, month, getDaysInMonth(year, month))
    return lastDayOfMonth - (getWeekday(lastDayOfMonth) + 1) % 7

def getNthSundayDayNumber(year, month, occurrence):
    firstDayOfMonth = daysFromCivil(year, month, 1)
    firstSunday = firstDayOfMonth + (6 - getWeekday(firstDayOfMonth)) % 7
    return firstSunday + 7 * (occurrence - 1)

def getDaylightSavingBoundaries(standardOffsetMinutes, rule, year):
    # returns (start, end) of summer time as UTC minutes
    cacheKey = (rule, standardOffsetMinutes, year)
    if cacheKey not in daylightSavingBoundaryCache:
        if rule == 'EU':
            # last Sunday of March to last Sunday of October, 01:00 UTC
            boundaries = (getLastSundayDayNumber(year, 3) * 1440 + 60,
                          getLastSundayDayNumber(year, 10) * 1440 + 60)
        else:
            # US: second Sunday of March to first Sunday of November, 02:00 local time
            boundaries = (getNthSundayDayNumber(year, 3, 2) * 1440 + 120 - standardOffsetMinutes,
                          getNthSundayDayNumber(year, 11, 1) * 1440 + 120 - (standardOffsetMinutes + 60))
        daylightSavingBoundaryCache[cacheKey] = boundaries
    return daylightSavingBoundaryCache[cacheKey]

def getUtcOffsetMinutes(standardOffsetMinutes, rule, utcMinutes):
    if rule == 'NONE':
        return standardOffsetMinutes
    year = civilFromDays(utcMinutes // 1440)[0]
    startMinutes, endMinutes = getDaylightSavingBoundaries(standardOffsetMinutes, rule, year)
    if startMinutes <= utcMinutes < endMinutes:
        return standardOffsetMinutes + 60
    return standardOffsetMinutes

def convertUtcMinutesToLocal(utcMinutes):
    return utcMinutes + getUtcOffsetMinutes(localStandardOffsetMinutes, localDaylightSavingRule, utcMinutes)

def convertZoneMinutesToUtc(zoneWallMinutes, zone):
    standardOffsetMinutes, rule = zone
    utcMinutes = zoneWallMinutes - standardOffsetMinutes
    if getUtcOffsetMinutes(standardOffsetMinutes, rule, utcMinutes) != standardOffsetMinutes:
        utcMinutes = zoneWallMinutes - (standardOffsetMinutes + 60)
    return utcMinutes

def convertZoneMinutesToLocal(zoneWallMinutes, zone):
    # an event written in another known time zone (TZID) -> local wall-clock minutes
    return convertUtcMinutesToLocal(convertZoneMinutesToUtc(zoneWallMinutes, zone))

def convertLocalMinutesToUtc(localWallMinutes):
    return convertZoneMinutesToUtc(localWallMinutes, (localStandardOffsetMinutes, localDaylightSavingRule))

def getCurrentLocalMinutes():
    utcNow = time.gmtime()
    utcMinutes = daysFromCivil(utcNow[0], utcNow[1], utcNow[2]) * 1440 + utcNow[3] * 60 + utcNow[4]
    return convertUtcMinutesToLocal(utcMinutes)

def parseTimezoneSetting(settingValue):
    # returns (standardOffsetMinutes, daylightSavingRule), or None when not understood
    if isinstance(settingValue, (int, float)):
        return (int(round(settingValue * 60)), 'NONE')
    text = str(settingValue).strip().upper().replace(' ', '')
    if text in TIMEZONE_TABLE:
        return TIMEZONE_TABLE[text]
    if text.startswith('UTC') or text.startswith('GMT'):
        text = text[3:]
    if text and text[0] in '+-':
        sign = -1 if text[0] == '-' else 1
        body = text[1:]
        try:
            if ':' in body:
                hoursText, minutesText = body.split(':')
                totalMinutes = int(hoursText) * 60 + int(minutesText)
            else:
                totalMinutes = int(round(float(body) * 60))
            return (sign * totalMinutes, 'NONE')
        except ValueError:
            return None
    return None

def readTimezoneIdFromParams(params):
    tzidStart = params.find('TZID=')
    if tzidStart < 0:
        return ''
    tzidText = params[tzidStart + 5:]
    semicolonIndex = tzidText.find(';')
    if semicolonIndex >= 0:
        tzidText = tzidText[:semicolonIndex]
    return tzidText.strip('"')

def formatDayMonth(dayNumber):
    year, month, dayOfMonth = civilFromDays(dayNumber)
    return '%02d %s' % (dayOfMonth, MONTH_NAMES[month - 1])

def formatWeekdayDayMonth(dayNumber):
    return WEEKDAY_NAMES[getWeekday(dayNumber)] + ' ' + formatDayMonth(dayNumber)

def formatHoursMinutes(minutesSinceMidnight):
    return '%02d:%02d' % (minutesSinceMidnight // 60, minutesSinceMidnight % 60)

colorFromSetting = lib_UI.toColor    # the JSON can hold '0x6600cc' (text) or a plain number

# ------------------------------------------------------------------------------------------
# Reading the .ics file
# ------------------------------------------------------------------------------------------
def parseIcalDateTime(value, params):
    # returns (minutes, isAllDay); (None, False) when the value cannot be read
    value = value.strip()
    try:
        dayNumber = daysFromCivil(int(value[0:4]), int(value[4:6]), int(value[6:8]))
        if len(value) >= 13 and value[8] == 'T':
            minutes = dayNumber * 1440 + int(value[9:11]) * 60 + int(value[11:13])
            if value.endswith('Z'):
                minutes = convertUtcMinutesToLocal(minutes)
            else:
                # a TZID of another known zone is converted; an unknown TZID or a
                # "floating" time is taken as already being local time
                eventZone = TIMEZONE_TABLE.get(readTimezoneIdFromParams(params))
                if eventZone is not None and eventZone != (localStandardOffsetMinutes, localDaylightSavingRule):
                    minutes = convertZoneMinutesToLocal(minutes, eventZone)
            return minutes, False
        return dayNumber * 1440, True
    except (ValueError, IndexError):
        return None, False

def parseIcalDuration(value):
    # PT1H30M, P1D, P1W, P1DT2H ... -> minutes
    totalMinutes = 0
    numberText = ''
    isInTimePart = False
    for character in value:
        if character == 'T':
            isInTimePart = True
        elif character.isdigit():
            numberText += character
        else:
            if numberText:
                number = int(numberText)
                if character == 'W':
                    totalMinutes += number * 10080
                elif character == 'D':
                    totalMinutes += number * 1440
                elif character == 'H':
                    totalMinutes += number * 60
                elif character == 'M' and isInTimePart:
                    totalMinutes += number
            numberText = ''
    return totalMinutes

def unescapeIcalText(text):
    text = text.replace('\\n', ' ').replace('\\N', ' ')
    return text.replace('\\,', ',').replace('\\;', ';').replace('\\\\', '\\')

def readWantedProperty(line):
    # returns [name, params, value] for the few properties we need, None for everything else
    colonIndex = line.find(':')
    if colonIndex <= 0:
        return None
    head = line[:colonIndex]
    semicolonIndex = head.find(';')
    if semicolonIndex < 0:
        propertyName = head.upper()
        propertyParams = ''
    else:
        propertyName = head[:semicolonIndex].upper()
        propertyParams = head[semicolonIndex + 1:].upper()
    if propertyName not in WANTED_PROPERTY_NAMES:
        return None
    return [propertyName, propertyParams, line[colonIndex + 1:]]

def parseRecurrenceRule(ruleText):
    rule = {'FREQ': '', 'INTERVAL': 1, 'COUNT': 0, 'UNTIL': None,
            'BYDAY': [], 'BYMONTHDAY': [], 'BYMONTH': []}
    for part in ruleText.split(';'):
        if '=' not in part:
            continue
        key, value = part.split('=', 1)
        key = key.upper()
        try:
            if key == 'FREQ':
                rule['FREQ'] = value.upper()
            elif key == 'INTERVAL':
                rule['INTERVAL'] = max(1, int(value))
            elif key == 'COUNT':
                rule['COUNT'] = int(value)
            elif key == 'UNTIL':
                untilMinutes, isDateOnly = parseIcalDateTime(value, '')
                if untilMinutes is not None:
                    rule['UNTIL'] = untilMinutes + 1439 if isDateOnly else untilMinutes
            elif key == 'BYDAY':
                for entry in value.upper().split(','):
                    ordinalText = entry[:-2]
                    ordinal = int(ordinalText) if ordinalText else 0
                    rule['BYDAY'].append((ordinal, WEEKDAY_CODES.index(entry[-2:])))
            elif key == 'BYMONTHDAY':
                rule['BYMONTHDAY'] = [int(item) for item in value.split(',')]
            elif key == 'BYMONTH':
                rule['BYMONTH'] = [int(item) for item in value.split(',')]
        except ValueError:
            pass
    return rule

def doesDayMatchMonthlyPattern(rule, defaultDayOfMonth, dayInfo):
    dayNumber, year, month, dayOfMonth, weekday = dayInfo
    if rule['BYMONTHDAY']:
        daysInMonth = getDaysInMonth(year, month)
        for entry in rule['BYMONTHDAY']:
            targetDay = entry if entry > 0 else daysInMonth + entry + 1
            if targetDay == dayOfMonth:
                return True
        return False
    if rule['BYDAY']:
        for ordinal, weekdayIndex in rule['BYDAY']:
            if weekdayIndex != weekday:
                continue
            if ordinal == 0:
                return True
            if ordinal > 0 and (dayOfMonth - 1) // 7 + 1 == ordinal:
                return True
            if ordinal < 0 and (getDaysInMonth(year, month) - dayOfMonth) // 7 + 1 == -ordinal:
                return True
        return False
    return dayOfMonth == defaultDayOfMonth

def doesRecurrenceMatchDay(rule, startInfo, dayInfo):
    # does an event that starts on startInfo and repeats by rule occur on dayInfo?
    startDay, startYear, startMonth, startDayOfMonth, startWeekday = startInfo
    dayNumber, year, month, dayOfMonth, weekday = dayInfo
    interval = rule['INTERVAL']
    frequency = rule['FREQ']
    if frequency == 'DAILY':
        return (dayNumber - startDay) % interval == 0
    if frequency == 'WEEKLY':
        weeksBetween = ((dayNumber - weekday) - (startDay - startWeekday)) // 7
        if weeksBetween % interval != 0:
            return False
        if rule['BYDAY']:
            for ordinal, weekdayIndex in rule['BYDAY']:
                if weekdayIndex == weekday:
                    return True
            return False
        return weekday == startWeekday
    if frequency == 'MONTHLY':
        monthsBetween = (year * 12 + month) - (startYear * 12 + startMonth)
        if monthsBetween % interval != 0:
            return False
        return doesDayMatchMonthlyPattern(rule, startDayOfMonth, dayInfo)
    if frequency == 'YEARLY':
        if (year - startYear) % interval != 0:
            return False
        allowedMonths = rule['BYMONTH'] or [startMonth]
        if month not in allowedMonths:
            return False
        return doesDayMatchMonthlyPattern(rule, startDayOfMonth, dayInfo)
    return False

def makeOccurrenceKey(uid, dayNumber):
    return hash(uid + ':' + str(dayNumber))

def doesEventOverlapWindow(startMinutes, endMinutes):
    if startMinutes >= windowEndMinutes:
        return False
    return max(endMinutes, startMinutes + 1) > windowStartMinutes

def addEventToList(startMinutes, endMinutes, isAllDay, title, occurrenceKey):
    # keeps at most MAX_EVENTS events; when full, the latest-starting one is dropped
    global calendarEvents, wasEventListTruncated
    newEvent = (startMinutes, endMinutes, isAllDay, title, occurrenceKey)
    if len(calendarEvents) < MAX_EVENTS:
        calendarEvents.append(newEvent)
        return
    wasEventListTruncated = True
    latestEventIndex = 0
    for index in range(1, len(calendarEvents)):
        if calendarEvents[index][0] > calendarEvents[latestEventIndex][0]:
            latestEventIndex = index
    if startMinutes < calendarEvents[latestEventIndex][0]:
        calendarEvents[latestEventIndex] = newEvent

def addRecurrenceOccurrence(dayNumber, timeOfDayMinutes, durationMinutes, isAllDay, title, rule):
    occurrenceStart = dayNumber * 1440 + timeOfDayMinutes
    if rule['UNTIL'] is not None and occurrenceStart > rule['UNTIL']:
        return
    if dayNumber in currentExcludedDays:
        return
    occurrenceEnd = occurrenceStart + durationMinutes
    if not doesEventOverlapWindow(occurrenceStart, occurrenceEnd):
        return
    occurrenceKey = makeOccurrenceKey(currentUid, dayNumber) if currentUid else None
    addEventToList(occurrenceStart, occurrenceEnd, isAllDay, title, occurrenceKey)

def expandRecurringEvent(startMinutes, durationMinutes, isAllDay, title):
    rule = parseRecurrenceRule(currentRecurrenceRule)
    startDay = startMinutes // 1440
    timeOfDayMinutes = startMinutes % 1440
    startInfo = getDayInfo(startDay)
    if rule['COUNT'] > 0:
        # COUNT needs every occurrence since the start to be counted, so walk day by day
        countedOccurrences = 0
        dayNumber = startDay
        lastDayToScan = min(windowEndMinutes // 1440, startDay + MAX_RECURRENCE_SCAN_DAYS)
        while dayNumber < lastDayToScan and countedOccurrences < rule['COUNT']:
            dayInfo = getDayInfo(dayNumber)
            if doesRecurrenceMatchDay(rule, startInfo, dayInfo):
                if rule['UNTIL'] is not None and dayNumber * 1440 + timeOfDayMinutes > rule['UNTIL']:
                    break
                countedOccurrences += 1
                addRecurrenceOccurrence(dayNumber, timeOfDayMinutes, durationMinutes, isAllDay, title, rule)
            dayNumber += 1
    else:
        for dayInfo in windowDayInfo:
            if dayInfo[0] < startDay:
                continue
            if doesRecurrenceMatchDay(rule, startInfo, dayInfo):
                addRecurrenceOccurrence(dayInfo[0], timeOfDayMinutes, durationMinutes, isAllDay, title, rule)

def resetCurrentEvent():
    global currentStartMinutes, currentEndMinutes, currentDurationMinutes, currentIsAllDay
    global currentTitle, currentRecurrenceRule, currentExcludedDays, currentRecurrenceIdDay
    global currentUid, currentIsCancelled
    currentStartMinutes = None
    currentEndMinutes = None
    currentDurationMinutes = None
    currentIsAllDay = False
    currentTitle = ''
    currentRecurrenceRule = ''
    currentExcludedDays = []
    currentRecurrenceIdDay = None
    currentUid = ''
    currentIsCancelled = False

def finishCurrentEvent():
    if currentStartMinutes is None:
        return
    startMinutes = currentStartMinutes
    if currentEndMinutes is not None:
        endMinutes = currentEndMinutes
    elif currentDurationMinutes is not None:
        endMinutes = startMinutes + currentDurationMinutes
    elif currentIsAllDay:
        endMinutes = startMinutes + 1440
    else:
        endMinutes = startMinutes
    durationMinutes = max(0, endMinutes - startMinutes)
    title = currentTitle or '(no title)'
    # an edited occurrence replaces the generated one on that day
    if currentRecurrenceIdDay is not None and currentUid:
        overriddenOccurrenceKeys.add(makeOccurrenceKey(currentUid, currentRecurrenceIdDay))
    if currentIsCancelled:
        return
    if currentRecurrenceRule and currentRecurrenceIdDay is None:
        expandRecurringEvent(startMinutes, durationMinutes, currentIsAllDay, title)
    elif doesEventOverlapWindow(startMinutes, endMinutes):
        addEventToList(startMinutes, endMinutes, currentIsAllDay, title, None)

def handleProperty(propertyName, propertyParams, propertyValue):
    global isInsideEvent, currentStartMinutes, currentEndMinutes, currentDurationMinutes
    global currentIsAllDay, currentTitle, currentRecurrenceRule, currentRecurrenceIdDay
    global currentUid, currentIsCancelled
    if propertyName == 'BEGIN':
        if propertyValue == 'VEVENT':
            resetCurrentEvent()
            isInsideEvent = True
        return
    if propertyName == 'END':
        if propertyValue == 'VEVENT' and isInsideEvent:
            finishCurrentEvent()
            isInsideEvent = False
        return
    if not isInsideEvent:
        return                                   # e.g. DTSTART inside VTIMEZONE
    if propertyName == 'DTSTART':
        currentStartMinutes, currentIsAllDay = parseIcalDateTime(propertyValue, propertyParams)
    elif propertyName == 'DTEND':
        currentEndMinutes = parseIcalDateTime(propertyValue, propertyParams)[0]
    elif propertyName == 'DURATION':
        currentDurationMinutes = parseIcalDuration(propertyValue)
    elif propertyName == 'SUMMARY':
        # accents are kept (the fonts draw them); emoji and other characters they lack are dropped
        currentTitle = lib_UI.displayText(unescapeIcalText(propertyValue))[:EVENT_TITLE_MAX_CHARS]
    elif propertyName == 'RRULE':
        currentRecurrenceRule = propertyValue
    elif propertyName == 'EXDATE':
        for part in propertyValue.split(','):
            excludedMinutes = parseIcalDateTime(part, propertyParams)[0]
            if excludedMinutes is not None:
                currentExcludedDays.append(excludedMinutes // 1440)
    elif propertyName == 'RECURRENCE-ID':
        recurrenceIdMinutes = parseIcalDateTime(propertyValue, propertyParams)[0]
        if recurrenceIdMinutes is not None:
            currentRecurrenceIdDay = recurrenceIdMinutes // 1440
    elif propertyName == 'UID':
        currentUid = propertyValue
    elif propertyName == 'STATUS':
        currentIsCancelled = propertyValue.strip().upper() == 'CANCELLED'

def parseCalendarFile(calendarPath):
    # reads one line at a time, so RAM use does not depend on the size of the file
    global calendarEvents, overriddenOccurrenceKeys, wasEventListTruncated, isInsideEvent
    calendarEvents = []
    overriddenOccurrenceKeys = set()
    wasEventListTruncated = False
    isInsideEvent = False
    resetCurrentEvent()
    fileSizeBytes = max(1, os.stat(calendarPath)[6])
    charactersRead = 0
    lineCounter = 0
    pendingProperty = None
    with open(calendarPath) as calendarFile:
        while True:
            rawLine = calendarFile.readline()
            if not rawLine:
                break
            charactersRead += len(rawLine)
            lineCounter += 1
            if lineCounter % PARSE_PROGRESS_LINE_INTERVAL == 0:
                drawStatusScreen('Reading calendar', str(min(99, charactersRead * 100 // fileSizeBytes)) + '%', '')
                gc.collect()
            line = rawLine.rstrip('\r\n')
            if line[:1] == ' ' or line[:1] == '\t':      # folded line: continues the previous one
                if pendingProperty is not None and len(pendingProperty[2]) < MAX_PROPERTY_VALUE_CHARS:
                    pendingProperty[2] += line[1:]
                continue
            if pendingProperty is not None:
                handleProperty(pendingProperty[0], pendingProperty[1], pendingProperty[2])
            pendingProperty = readWantedProperty(line)
    if pendingProperty is not None:
        handleProperty(pendingProperty[0], pendingProperty[1], pendingProperty[2])
    # drop generated occurrences that were replaced by an edited occurrence
    calendarEvents = [event for event in calendarEvents
                      if event[4] is None or event[4] not in overriddenOccurrenceKeys]
    calendarEvents.sort(key=getEventSortKey)
    gc.collect()

def getEventSortKey(event):
    return event[0]


# ------------------------------------------------------------------------------------------
# Wi-Fi and download
# ------------------------------------------------------------------------------------------
def waitForWlan():
    # called while lib_WiFi.connect() waits; returning True cancels (Esc sets isCancelRequested)
    M5.update()
    lib_UI.pollKeys(kb, kbPressedEvent)          # Esc cancels
    return isCancelRequested

def connectToWlan():
    global isCancelRequested
    isCancelRequested = False
    isConnected = lib_WiFi.connect(wlanSSID, wlanPassword, WLAN_CONNECT_TIMEOUT_MS, waitForWlan)
    isCancelRequested = False
    return isConnected

def makeSureClockIsSet():
    if time.gmtime()[0] >= MINIMUM_VALID_YEAR:
        return True
    try:
        import ntptime
        ntptime.settime()
    except Exception as error:
        print('ntp error', error)
    return time.gmtime()[0] >= MINIMUM_VALID_YEAR

def saveCurrentTimeToSettings():
    # remembers the last known local date/time, used later when offline with no clock
    localMinutes = getCurrentLocalMinutes()
    year, month, dayOfMonth = civilFromDays(localMinutes // 1440)
    minutesOfDay = localMinutes % 1440
    try:
        settings.update(year=year, month=month, day=dayOfMonth,
                        hour=minutesOfDay // 60, minute=minutesOfDay % 60)
    except OSError as error:
        print('could not save time', error)

def applySavedTimeToClock():
    # sets the device clock from the saved local date/time
    # returns the date as text (dd/mm/yyyy) when it worked, '' when it did not
    try:
        if savedClockYear < MINIMUM_VALID_YEAR or not (1 <= savedClockMonth <= 12):
            return ''
        if not (1 <= savedClockDay <= getDaysInMonth(savedClockYear, savedClockMonth)):
            return ''
        localMinutes = (daysFromCivil(savedClockYear, savedClockMonth, savedClockDay) * 1440
                        + savedClockHour * 60 + savedClockMinute)
        utcMinutes = convertLocalMinutesToUtc(localMinutes)
        utcDayNumber = utcMinutes // 1440
        year, month, dayOfMonth = civilFromDays(utcDayNumber)
        minutesOfDay = utcMinutes % 1440
        machine.RTC().datetime((year, month, dayOfMonth, getWeekday(utcDayNumber),
                                minutesOfDay // 60, minutesOfDay % 60, 0, 0))
    except Exception as error:
        print('could not set clock from saved time', error)
        return ''
    if time.gmtime()[0] < MINIMUM_VALID_YEAR:
        return ''
    return '%02d/%02d/%04d' % (savedClockDay, savedClockMonth, savedClockYear)

def splitUrl(url):
    if url.startswith('https://'):
        isHttps = True
        remainder = url[8:]
        port = 443
    elif url.startswith('http://'):
        isHttps = False
        remainder = url[7:]
        port = 80
    else:
        raise ValueError('URL must start with http:// or https://')
    slashIndex = remainder.find('/')
    if slashIndex < 0:
        hostPart = remainder
        path = '/'
    else:
        hostPart = remainder[:slashIndex]
        path = remainder[slashIndex:]
    if ':' in hostPart:
        hostName, portText = hostPart.split(':', 1)
        port = int(portText)
    else:
        hostName = hostPart
    return isHttps, hostName, port, path

def wrapSocketWithTls(rawSocket, hostName):
    # no certificate bundle on the device, so the server certificate is not verified
    try:
        tlsContext = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        tlsContext.verify_mode = ssl.CERT_NONE
        return tlsContext.wrap_socket(rawSocket, server_hostname=hostName)
    except AttributeError:
        return ssl.wrap_socket(rawSocket, server_hostname=hostName)

def readHeaderValue(headerText, headerName):
    lowerHeaderText = headerText.lower()
    headerStart = lowerHeaderText.find('\r\n' + headerName.lower() + ':')
    if headerStart < 0:
        return None
    valueStart = headerStart + 2 + len(headerName) + 1
    valueEnd = headerText.find('\r\n', valueStart)
    if valueEnd < 0:
        valueEnd = len(headerText)
    return headerText[valueStart:valueEnd].strip()

def openHttpConnection(url):
    # sends the GET request and reads the response headers
    # returns (stream, statusCode, headerText, firstBodyBytes)
    isHttps, hostName, port, path = splitUrl(url)
    address = socket.getaddrinfo(hostName, port)[0][-1]
    rawSocket = socket.socket()
    rawSocket.settimeout(SOCKET_TIMEOUT_SECONDS)
    stream = rawSocket
    try:
        rawSocket.connect(address)
        if isHttps:
            stream = wrapSocketWithTls(rawSocket, hostName)
        # HTTP/1.0 and no Accept-Encoding: the server will not use chunked or gzip bodies
        request = ('GET ' + path + ' HTTP/1.0\r\nHost: ' + hostName +
                   '\r\nUser-Agent: CardputerCyberDeck/1.0\r\nConnection: close\r\n\r\n')
        stream.write(request.encode())
        receivedBytes = b''
        while b'\r\n\r\n' not in receivedBytes:
            chunk = stream.read(512)
            if not chunk:
                break
            receivedBytes += chunk
            if len(receivedBytes) > MAX_HEADER_BYTES:
                raise OSError('response headers too long')
    except Exception:
        stream.close()
        raise
    separatorIndex = receivedBytes.find(b'\r\n\r\n')
    if separatorIndex < 0:
        stream.close()
        raise OSError('no response')
    headerText = receivedBytes[:separatorIndex].decode()
    firstBodyBytes = receivedBytes[separatorIndex + 4:]
    statusCode = int(headerText.split('\r\n')[0].split(' ')[1])
    return stream, statusCode, headerText, firstBodyBytes

def openHttpConnectionWithRetry(url):
    # the TLS handshake needs a big free block of RAM, so clean the heap first;
    # if it still fails with ENOMEM (errno 12), clean again and try one more time
    for attemptNumber in range(2):
        gc.collect()
        print('free RAM before connecting:', gc.mem_free())
        try:
            return openHttpConnection(url)
        except OSError as error:
            isOutOfMemory = len(error.args) > 0 and error.args[0] == 12
            if attemptNumber == 0 and isOutOfMemory:
                time.sleep_ms(300)
                continue
            raise

def removeFileIfExists(path):
    try:
        os.remove(path)
    except OSError:
        pass

def doesFileExist(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False

def doesFileLookLikeCalendar(path):
    try:
        with open(path) as checkedFile:
            return checkedFile.read(15) == 'BEGIN:VCALENDAR'
    except OSError:
        return False

def getFlashDownloadLimitBytes():
    limitBytes = MAX_FLASH_CALENDAR_BYTES
    try:
        stats = os.statvfs('/flash')
        freeBytes = stats[0] * stats[3]
        limitBytes = min(limitBytes, freeBytes - FLASH_FREE_SPACE_MARGIN_BYTES)
    except OSError:
        pass
    return limitBytes

def downloadCalendar(url, destinationPath, maximumBytes):
    # downloads to destinationPath + '.tmp' and only replaces the old file when it is complete
    # returns (True, '') or (False, reason)
    temporaryPath = destinationPath + TEMPORARY_FILE_SUFFIX
    currentUrl = url
    stream = None
    try:
        for redirectCount in range(MAX_REDIRECTS + 1):
            stream, statusCode, headerText, firstBodyBytes = openHttpConnectionWithRetry(currentUrl)
            if statusCode in (301, 302, 303, 307, 308):
                stream.close()
                stream = None
                currentUrl = readHeaderValue(headerText, 'location')
                if not currentUrl:
                    return False, 'Bad redirect'
                continue
            break
        else:
            return False, 'Too many redirects'
        if statusCode != 200:
            return False, 'HTTP error ' + str(statusCode)
        if 'chunked' in (readHeaderValue(headerText, 'transfer-encoding') or '').lower():
            return False, 'Server sent chunked data'
        contentLengthText = readHeaderValue(headerText, 'content-length')
        if maximumBytes and contentLengthText and int(contentLengthText) > maximumBytes:
            return False, 'Too big for flash (use SD)'
        isTooBig = False
        totalBytes = len(firstBodyBytes)
        downloadBuffer = bytearray(DOWNLOAD_BUFFER_SIZE)
        with open(temporaryPath, 'wb') as temporaryFile:
            temporaryFile.write(firstBodyBytes)
            while True:
                readCount = stream.readinto(downloadBuffer)
                if not readCount:
                    break
                totalBytes += readCount
                if maximumBytes and totalBytes > maximumBytes:
                    isTooBig = True
                    break
                temporaryFile.write(memoryview(downloadBuffer)[:readCount])
        if isTooBig:
            removeFileIfExists(temporaryPath)
            return False, 'Too big for flash (use SD)'
        if not doesFileLookLikeCalendar(temporaryPath):
            removeFileIfExists(temporaryPath)
            return False, 'Not a calendar (check URL)'
        removeFileIfExists(destinationPath)
        os.rename(temporaryPath, destinationPath)
        return True, ''
    except Exception as error:
        sys.print_exception(error)
        removeFileIfExists(temporaryPath)
        gc.collect()
        if isinstance(error, OSError) and len(error.args) > 0 and error.args[0] == 12:
            return False, 'Not enough RAM (' + str(gc.mem_free() // 1024) + ' KB free)'
        return False, 'Download failed'
    finally:
        if stream is not None:
            stream.close()
        gc.collect()

def findOfflineCalendarPath():
    if isSdCardAvailable and doesFileExist(SD_CALENDAR_PATH):
        return SD_CALENDAR_PATH
    if doesFileExist(FLASH_CALENDAR_PATH):
        return FLASH_CALENDAR_PATH
    return None

def getFileSavedDateText(path):
    try:
        savedTime = time.gmtime(os.stat(path)[8])
        if savedTime[0] >= MINIMUM_VALID_YEAR:
            return '%02d/%02d' % (savedTime[2], savedTime[1])
    except Exception:
        pass
    return ''


# ------------------------------------------------------------------------------------------
# Time window
# ------------------------------------------------------------------------------------------
def setEventWindow(startDay, endDay, today):
    global windowStartMinutes, windowEndMinutes, todayDayNumber, windowDayInfo
    windowStartMinutes = startDay * 1440
    windowEndMinutes = endDay * 1440
    todayDayNumber = today
    windowDayInfo = [getDayInfo(dayNumber)
                     for dayNumber in range(startDay - MAX_RECURRING_EVENT_LOOKBACK_DAYS, endDay)]

def prepareEventWindow(rangeChoice):
    today = getCurrentLocalMinutes() // 1440
    if rangeChoice == RANGE_NEXT_DAYS:
        setEventWindow(today, today + EVENT_WINDOW_DAYS, today)
    else:
        year, month, dayOfMonth = civilFromDays(today)
        nextMonthYear = year + 1 if month == 12 else year
        nextMonth = 1 if month == 12 else month + 1
        setEventWindow(daysFromCivil(year, month, 1), daysFromCivil(nextMonthYear, nextMonth, 1), today)


# ------------------------------------------------------------------------------------------
# Drawing (same look as the launcher)
# ------------------------------------------------------------------------------------------
drawTextCentered = lib_UI.drawTextCentered   # same one as the launcher

def fitTextToWidth(text, maximumWidth, font):
    while len(text) > 1 and lib_UI.textWidth(text, font) > maximumWidth:
        text = text[:-1]
    return text

def drawMenu(options, options2, previousIndex=None):
    # same menu drawing as the launcher, it is in lib_UI
    # previousIndex: selection before the key, only the rows that change are drawn
    global menuIndex, menuTop
    menuTop = lib_UI.drawList(options, options2, menuIndex, menuTop, 0, None, previousIndex)

def drawRangeMenu(previousIndex=None):
    # previousIndex: selection before the key; then only the two rows that change are drawn
    global whichScreenIam
    whichScreenIam = 'chooseRange'
    M5.Display.startWrite()
    if previousIndex is None:
        M5.Display.fillScreen(colorBackground)
        drawTextCentered('Calendar', displayWidth / 2, 8, colorText, menuFont)
    drawMenu(['Next ' + str(EVENT_WINDOW_DAYS) + ' days', 'This month'],
             ['from today', 'whole month'], previousIndex)
    M5.Display.endWrite()

def drawStatusScreen(title, detail, hint):
    M5.Display.startWrite()
    M5.Display.fillScreen(colorBackground)
    drawTextCentered(title, displayWidth / 2, displayHeight / 2 - 12, colorText, menuFont)
    drawTextCentered(fitTextToWidth(detail, displayWidth - 10, agendaFont), displayWidth / 2,
                     displayHeight / 2 + 14, colorBasic, agendaFont)
    if hint:
        drawTextCentered(hint, displayWidth / 2, displayHeight - 10, colorBasic, agendaFont)
    M5.Display.endWrite()

def drawAgendaHeaderBar():
    M5.Display.fillRect(0, 0, displayWidth, 15, colorAccent)
    if isShowingOfflineData:
        drawTextCentered('OFFLINE', 28, 5, colorText, agendaFont)
    rangeText = formatDayMonth(windowStartMinutes // 1440) + ' - ' + formatDayMonth(windowEndMinutes // 1440 - 1)
    drawTextCentered(rangeText, displayWidth / 2, 5, colorText, agendaFont)
    lastVisibleRow = min(agendaTop + agendaVisibleRows, len(agendaRows))
    drawTextCentered(str(lastVisibleRow) + '/' + str(len(agendaRows)), displayWidth - 22, 5, colorText, agendaFont)

def drawAgenda():
    timeColumnWidth = 50
    M5.Display.startWrite()
    M5.Display.fillScreen(colorBackground)
    drawAgendaHeaderBar()
    lib_UI.setFont(agendaFont)
    for i in range(agendaVisibleRows):
        rowIndex = agendaTop + i
        if rowIndex >= len(agendaRows):
            break
        rowKind, primaryText, secondaryText, isHighlighted = agendaRows[rowIndex]
        y = agendaFirstRowY + i * agendaLineHeight
        if rowKind == ROW_KIND_DAY_HEADER:
            M5.Display.fillRect(0, y, displayWidth, agendaLineHeight, colorAccent)
            M5.Display.setCursor(4, y + 2)
            M5.Display.print(primaryText, colorText)
        elif rowKind == ROW_KIND_EVENT:
            M5.Display.setCursor(4, y + 2)
            M5.Display.print(primaryText, colorBasic)
            M5.Display.setCursor(timeColumnWidth, y + 2)
            M5.Display.print(fitTextToWidth(secondaryText, displayWidth - timeColumnWidth - 2, agendaFont), colorText)
        else:
            M5.Display.setCursor(4, y + 2)
            M5.Display.print(fitTextToWidth(primaryText, displayWidth - 8, agendaFont), colorBasic)
    M5.Display.endWrite()

def scrollAgenda(rowCount):
    global agendaTop
    maximumTop = max(0, len(agendaRows) - agendaVisibleRows)
    agendaTop = max(0, min(maximumTop, agendaTop + rowCount))
    drawAgenda()

def buildAgendaRows():
    # turns the sorted events into rows: info lines, day headers and event lines
    global agendaRows, agendaTop
    agendaRows = []
    for note in statusNotes:
        agendaRows.append((ROW_KIND_INFO, note, '', False))
    firstRowIndexFromToday = None
    lastDayNumber = None
    for startMinutes, endMinutes, isAllDay, title, occurrenceKey in calendarEvents:
        dayNumber = max(startMinutes, windowStartMinutes) // 1440
        if dayNumber != lastDayNumber:
            lastDayNumber = dayNumber
            if firstRowIndexFromToday is None and dayNumber >= todayDayNumber:
                firstRowIndexFromToday = len(agendaRows)
            agendaRows.append((ROW_KIND_DAY_HEADER, formatWeekdayDayMonth(dayNumber), '', dayNumber == todayDayNumber))
        timeText = 'All day' if isAllDay else formatHoursMinutes(startMinutes % 1440)
        agendaRows.append((ROW_KIND_EVENT, timeText, title, False))
    if not calendarEvents:
        agendaRows.append((ROW_KIND_INFO, 'No events in this period', '', False))
    if wasEventListTruncated:
        agendaRows.append((ROW_KIND_INFO, 'Showing first ' + str(MAX_EVENTS) + ' events', '', False))
    # start the list at today (matters for "This month")
    agendaTop = firstRowIndexFromToday if firstRowIndexFromToday is not None else 0
    agendaTop = max(0, min(agendaTop, len(agendaRows) - agendaVisibleRows))


# ------------------------------------------------------------------------------------------
# App flow
# ------------------------------------------------------------------------------------------
def loadCalendar():
    global whichScreenIam, isShowingOfflineData, statusNotes, isCancelRequested
    whichScreenIam = 'loading'
    isCancelRequested = False
    statusNotes = []
    if timezoneProblemNote:
        statusNotes.append(timezoneProblemNote)
    isShowingOfflineData = False

    drawStatusScreen('Connecting', wlanSSID if wlanSSID else 'no Wi-Fi saved', 'ESC - Skip (offline)')
    isOnline = connectToWlan()
    clockNote = ''
    isClockSet = makeSureClockIsSet() if isOnline else time.gmtime()[0] >= MINIMUM_VALID_YEAR
    if isClockSet:
        if isOnline:
            saveCurrentTimeToSettings()
    else:
        savedDateText = applySavedTimeToClock()
        if savedDateText:
            clockNote = 'Date from saved time ' + savedDateText
        else:
            clockNote = 'Clock not set - dates wrong'
    prepareEventWindow(selectedRange)

    calendarPath = None
    if isOnline and calendarUrl:
        drawStatusScreen('Downloading', 'calendar', '')
        if isSdCardAvailable:
            destinationPath = SD_CALENDAR_PATH
            maximumBytes = 0
        else:
            destinationPath = FLASH_CALENDAR_PATH
            maximumBytes = getFlashDownloadLimitBytes()
        isDownloaded, failureReason = downloadCalendar(calendarUrl, destinationPath, maximumBytes)
        if isDownloaded:
            calendarPath = destinationPath
        else:
            statusNotes.append(failureReason)
    elif isOnline:
        statusNotes.append('No calendarUrl in settings')
    else:
        statusNotes.append('No Wi-Fi connection')

    if calendarPath is None:
        calendarPath = findOfflineCalendarPath()
        isShowingOfflineData = True
        if calendarPath is not None:
            savedDateText = getFileSavedDateText(calendarPath)
            if savedDateText:
                statusNotes.append('Offline copy from ' + savedDateText)

    if calendarPath is None:
        whichScreenIam = 'message'
        reason = statusNotes[-1] if statusNotes else ''
        drawStatusScreen('No calendar', reason, 'ESC - Back')
        return

    if clockNote:
        statusNotes.append(clockNote)
    parseCalendarFile(calendarPath)
    buildAgendaRows()
    whichScreenIam = 'agenda'
    drawAgenda()

def kbPressedEvent(key):
    global keyPressedString, keyPressedInt, menuIndex, isExitRequested, isCancelRequested
    global whichScreenIam, selectedRange
    keyPressedString = chr(key)
    keyPressedInt = lib_UI.plainKey(key)
    # 59 up, 46 down, 44 left, 47 right, 96 esc, 10 enter
    if whichScreenIam == 'chooseRange':
        if keyPressedInt == 59:
            previousIndex = menuIndex
            menuIndex = (menuIndex - 1) % 2
            drawRangeMenu(previousIndex)
        elif keyPressedInt == 46:
            previousIndex = menuIndex
            menuIndex = (menuIndex + 1) % 2
            drawRangeMenu(previousIndex)
        elif keyPressedInt == 10:
            selectedRange = menuIndex
            whichScreenIam = 'loading'
        elif keyPressedInt == 96:
            isExitRequested = True
    elif whichScreenIam == 'loading':
        if keyPressedInt == 96:
            isCancelRequested = True
    elif whichScreenIam == 'agenda':
        if keyPressedInt == 59:
            scrollAgenda(-1)
        elif keyPressedInt == 46:
            scrollAgenda(1)
        elif keyPressedInt == 44:
            scrollAgenda(-agendaVisibleRows)
        elif keyPressedInt == 47:
            scrollAgenda(agendaVisibleRows)
        elif keyPressedInt == 96:
            isExitRequested = True
    elif whichScreenIam == 'message':
        if keyPressedInt == 96:
            isExitRequested = True

def mountSdCard():
    global isSdCardAvailable
    isSdCardAvailable = lib_Files.mountSd()
    if isSdCardAvailable:
        lib_Files.makeFolders(SD_FOLDER_PATH)

def loadSettings():
    global displayBrightness, displayWidth, displayHeight, wlanSSID, wlanPassword, calendarUrl
    global colorText, colorBackground, colorBasic, colorAccent, agendaVisibleRows
    global localStandardOffsetMinutes, localDaylightSavingRule, timezoneProblemNote
    global savedClockYear, savedClockMonth, savedClockDay, savedClockHour, savedClockMinute
    cfg = settings.load()
    savedClockYear = int(cfg.get('year', 2000))
    savedClockMonth = int(cfg.get('month', 1))
    savedClockDay = int(cfg.get('day', 1))
    savedClockHour = int(cfg.get('hour', 0))
    savedClockMinute = int(cfg.get('minute', 0))
    timezoneSetting = cfg.get('timezone', DEFAULT_TIMEZONE)
    parsedTimezone = parseTimezoneSetting(timezoneSetting)
    timezoneProblemNote = ''
    if parsedTimezone is None:
        timezoneProblemNote = 'Unknown timezone: ' + str(timezoneSetting)[:20]
        parsedTimezone = parseTimezoneSetting(DEFAULT_TIMEZONE)
    localStandardOffsetMinutes, localDaylightSavingRule = parsedTimezone
    displayBrightness = cfg['brightness']
    displayWidth = cfg['displayWidth']
    displayHeight = cfg['displayHeight']
    wlanSSID = cfg['wlanSSID']
    wlanPassword = cfg['wlanPassword']
    calendarUrl = cfg.get('calendarUrl', '')
    colorText = colorFromSetting(cfg['colorText'])
    colorBackground = colorFromSetting(cfg['colorBackground'])
    colorBasic = colorFromSetting(cfg['colorBasic'])
    colorAccent = colorFromSetting(cfg['colorAccent'])
    lib_UI.setColors(colorText, colorBackground, colorAccent)   # lib_UI draws the menus
    lib_UI.setDisplaySize(displayWidth, displayHeight)
    agendaVisibleRows = max(1, (displayHeight - agendaFirstRowY) // agendaLineHeight)

def initializeApp():
    global kb, menuFont, agendaFont, menuIndex
    M5.begin()
    Widgets.setRotation(0)
    Widgets.fillScreen(0x000000)
    menuFont = lib_UI.FONT_16
    agendaFont = lib_UI.FONT_12
    time.timezone('GMT0')
    settings.ensure()
    loadSettings()
    M5.Display.setBrightness(int(displayBrightness) * 255 // 100)
    mountSdCard()
    kb = MatrixKeyboard()
    lib_UI.flushKeys(kb)                         # keys from before the start (lib_UI.pollKeys)
    menuIndex = 0

def main():
    initializeApp()
    drawRangeMenu()                              # always ask first
    while not isExitRequested and whichScreenIam == 'chooseRange':
        M5.update()
        lib_UI.pollKeys(kb, kbPressedEvent)
        time.sleep_ms(20)
    if isExitRequested:
        return
    loadCalendar()
    while not isExitRequested:
        M5.update()
        lib_UI.pollKeys(kb, kbPressedEvent)
        time.sleep_ms(20)
    lib_WiFi.off()

if __name__ == '__main__':
    main()