from minigalaxy import Platform
from minigalaxy.translation import _

SUPPORTED_DOWNLOAD_LANGUAGES = [
    ["br", _("Brazilian Portuguese")],
    ["cn", _("Chinese")],
    ["da", _("Danish")],
    ["nl", _("Dutch")],
    ["en", _("English")],
    ["fi", _("Finnish")],
    ["fr", _("French")],
    ["de", _("German")],
    ["hu", _("Hungarian")],
    ["it", _("Italian")],
    ["jp", _("Japanese")],
    ["ko", _("Korean")],
    ["no", _("Norwegian")],
    ["pl", _("Polish")],
    ["pt", _("Portuguese")],
    ["ru", _("Russian")],
    ["es", _("Spanish")],
    ["sv", _("Swedish")],
    ["tr", _("Turkish")],
    ["ro", _("Romanian")],
]

# match locale ids to special language names used by some installers
# mapping supports 1:n so we can add more than one per language if needed later
GAME_LANGUAGE_IDS = {
    "br": ["brazilian"],
    "cn": ["chinese"],
    "da": ["danish"],
    "nl": ["dutch"],
    "en": ["english"],
    "fi": ["finnish"],
    "fr": ["french"],
    "de": ["german"],
    "hu": ["hungarian"],
    "it": ["italian"],
    "jp": ["japanese"],
    "ko": ["korean"],
    "no": ["norwegian"],
    "pl": ["polish"],
    "pt": ["portuguese"],
    "ru": ["russian"],
    "es": ["spanish"],
    "sv": ["swedish"],
    "tr": ["turkish"],
    "ro": ["romanian"]
}

SUPPORTED_LOCALES = [
    ["", _("System default")],
    ["pt_BR", _("Brazilian Portuguese")],
    ["cs_CZ", _("Czech")],
    ["nl", _("Dutch")],
    ["en_US", _("English")],
    ["fi", _("Finnish")],
    ["fr", _("French")],
    ["de", _("German")],
    ["it_IT", _("Italian")],
    ["nb_NO", _("Norwegian Bokmål")],
    ["nn_NO", _("Norwegian Nynorsk")],
    ["pl", _("Polish")],
    ["pt_PT", _("Portuguese")],
    ["ru_RU", _("Russian")],
    ["zh_CN", _("Simplified Chinese")],
    ["es", _("Spanish")],
    ["es_ES", _("Spanish (Spain)")],
    ["sv_SE", _("Swedish")],
    ["zh_TW", _("Traditional Chinese")],
    ["tr", _("Turkish")],
    ["uk", _("Ukrainian")],
    ["el", _("Greek")],
    ["ro", _("Romanian")],
]

VIEWS = [
    ["grid", _("Grid")],
    ["list", _("List")],
]


# Legacy UI choice retained until preferences move to the compatibility runtime selector.
# WINDOWS is the only supported target; Linux values are no longer selectable.
PLATFORM_MODE = [
    [Platform.WINDOWS, _("Windows only")]
]

# Game IDs to ignore when received by the API
IGNORE_GAME_IDS = [
    1424856371,  # Hotline Miami 2: Wrong Number - Digital Comics
    1980301910,  # The Witcher Goodies Collection
    2005648906,  # Spring Sale Goodies Collection #1
    1486144755,  # Cyberpunk 2077 Goodies Collection
    1581684020,  # A Plague Tale Digital Goodies Pack
    1185685769,  # CDPR Goodie Pack Content
]

DOWNLOAD_CHUNK_SIZE = 1024 * 1024  # 1 MB

# This is the file size needed for the download manager to consider resuming worthwhile
MINIMUM_RESUME_SIZE = 20 * 1024**2  # 20 MB

# Socket timeouts, in seconds. requests' timeout is per socket operation, not a
# deadline for the whole transfer, so a stalled stream also needs the watchdog
# below to be detected.
DOWNLOAD_CONNECT_TIMEOUT = 15
DOWNLOAD_READ_TIMEOUT = 30

# Abort a transfer that has not made meaningful progress for this many seconds.
# Checked against a byte-rate window, so a server trickling a few bytes at a
# time cannot keep a download alive forever.
DOWNLOAD_STALL_TIMEOUT = 120
DOWNLOAD_STALL_MIN_BYTES = 512 * 1024

DOWNLOAD_ATTEMPTS = 3
DOWNLOAD_RETRY_DELAY = 3

# Metadata requests. Without these a hung GOG request pins a game in QUEUED
# forever, with no download row and no way to cancel it.
API_CONNECT_TIMEOUT = 15
API_READ_TIMEOUT = 30

# After a transport failure, further metadata requests fail immediately for this long
# instead of each retrying a dead network. A single request is let through once it
# elapses, so a restored connection is picked up without user action.
API_OFFLINE_BACKOFF_SECONDS = 30

# A launch is probed for this many seconds before it is considered started. Wrappers
# such as umu-run need much longer than this to map a window, so this only catches
# failures that happen immediately.
STARTUP_GRACE_SECONDS = 3.0

# A game process that exits with an error before this many seconds is reported as a
# failed launch. After it, a non-zero exit is treated as the game ending on its own
# terms and only logged, so quitting a game normally never triggers an error dialog.
STARTUP_WINDOW_SECONDS = 60.0

# How many trailing output lines to keep for reporting a failed launch.
GAME_OUTPUT_TAIL_LINES = 40

# Windows executables to not consider when launching
BINARY_NAMES_TO_IGNORE = [
    # Standard uninstaller
    "unins000.exe",
    # Common extra binaries that the user wouldn't want to use
    "UnityCrashHandler64.exe",
]
