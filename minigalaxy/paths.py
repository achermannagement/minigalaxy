import os
import sys

from minigalaxy import xdg

LAUNCH_DIR = os.path.abspath(os.path.dirname(sys.argv[0]))
if LAUNCH_DIR == "/bin" or LAUNCH_DIR == "/sbin":
    LAUNCH_DIR = "/usr" + LAUNCH_DIR

CONFIG_DIR = str(xdg.config_dir())
CONFIG_FILE_PATH = str(xdg.config_dir() / "config.json")
CONFIG_GAMES_DIR = str(xdg.game_state_dir())
CACHE_DIR = str(xdg.cache_dir())
DOWNLOAD_DIR = str(xdg.download_dir())
LOG_DIR = str(xdg.log_file().parent)
LOG_FILE_PATH = str(xdg.log_file())

THUMBNAIL_DIR = str(xdg.cache_dir() / "thumbnails")
COVER_DIR = str(xdg.cache_dir() / "covers")
ICON_DIR = str(xdg.cache_dir() / "icons")
CATEGORIES_FILE_PATH = str(xdg.categories_file())
APPLICATIONS_DIR = str(xdg.applications_dir())
DEFAULT_INSTALL_DIR = str(xdg.default_install_dir())

LOCALE_DIR = os.path.abspath(os.path.join(LAUNCH_DIR, "../data/mo"))
if not os.path.exists(LOCALE_DIR):
    LOCALE_DIR = os.path.abspath(os.path.join(LAUNCH_DIR, "../share/minigalaxy/translations"))
if not os.path.exists(LOCALE_DIR):
    # for installation in non-standard python runtimes, like in AppImages
    LOCALE_DIR = os.path.abspath(os.path.join(sys.base_prefix, "share/minigalaxy/translations"))
