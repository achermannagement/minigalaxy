#!/bin/env bash

# This script creates an appimage of minigalaxy by amending an already existing manylinux-python appimage as base.
#
# Basic steps:
# 1. Download the image, utils and dependencies
# 2. Unpack the base image
# 3. Build a wheel for MG
# 4. Install the pinned runtime dependencies from uv.lock and minigalaxy
# 5. add/patch/override appimage specific files
# 6. Repack
# 7. Enjoy
#
# This procedure is the result of weeks of trial and error with different ways to utilize 
# 'python_appimage', 'auditwheel', the gtk-plugin for linuxdeploy and some others

# vorgehensweise:
# yum
# basis-appimage extrahieren
# runtime as extract als basis nutzen
# deps installieren
# MG bauen
# mg installieren mit --force-install --no-deps
# requirements installieren (mit festgenagelten versionen)
# AppRun patchen: LD_LIBRARY_PATH+=APPDIR/usr/lib
# verpacken mit linuxdeploy

# when not in docker, check if docker command exists
if ! [ -e /mnt/minigalaxy ]; then
  if ! command -v docker; then
    echo "'docker' is required" >&2
    exit 1
  fi
fi

set -e

export SCRIPT_DIR=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
export REPO_ROOT=$(realpath "${SCRIPT_DIR}/..")

WORK_DIR="${REPO_ROOT}/build-appimage"
OUTPUT_DIR="${WORK_DIR}/output"
APPIMAGE_SOURCES="${REPO_ROOT}/appimage-recipe"

# This is a convenience helper for self-bootstrapping the build file in a local environment
if ! [ -e /mnt/minigalaxy ]; then
  # Prefer docker without sudo when the daemon is already reachable
  if docker info >/dev/null 2>&1; then
    DOCKER=(docker)
  else
    DOCKER=(sudo docker)
  fi

  # Only allocate a tty when there is one, so this also works from CI
  DOCKER_FLAGS=(--rm -v "${REPO_ROOT}:/mnt/minigalaxy")
  if [ -t 0 ]; then DOCKER_FLAGS+=(-i); fi
  if [ -t 0 ] && [ -t 1 ]; then DOCKER_FLAGS+=(-t); fi

  # 'docker run' propagates the container's exit status, no separate wait needed
  "${DOCKER[@]}" run "${DOCKER_FLAGS[@]}" \
    quay.io/pypa/manylinux_2_34_x86_64 \
    "/mnt/minigalaxy/scripts/$(basename "${BASH_SOURCE[0]}")"
  exit $?
fi

cd /mnt/minigalaxy
mkdir -p "${WORK_DIR}" "${OUTPUT_DIR}"
rm -rf "${WORK_DIR}"/*

# pass a variable whose name matches '(.*)_URL', which points to a file to download
# 1. Extract filename from URL
# 2. Download the the file into $WORK_DIR, if it doesn't exist'
# 3. The absolute path to the downloaded file is placed in another variable, named like the input,
#    But without _URL.
# Example: 
#   PYTHON_URL=https://some.domain/sub/pythonabc-3.48.tgz
#   download_if_required PYTHON_URL
#   -> download: $WORK_DIR/pythonabc-3.48.tgz
#   -> define: PYTHON=$WORK_DIR/pythonabc-3.48.tgz
function download_if_required {
  local -n url="$1"
  local filename="${WORK_DIR}/$(basename "${url}")"
  if ! [ -f "${filename}" ]; then
    wget "${url}" -O "${filename}"
  fi
  declare -g "${1%_URL}=${filename}"
}

# No 'yum update': the base image is already current, and upgrading packages
# under the pinned manylinux base makes builds non-reproducible.
# WebKitGTK 6.0 is not packaged for EL9 (only webkit2gtk3, which provides the
# WebKit2 4.0 namespace), so no webkit package is requested here. The WebKit 6.0
# typelib is resolved from the host at runtime, like the rest of the GTK stack.
yum -y install \
  wget \
  cairo-gobject-devel \
  gobject-introspection-devel \
  cairo-devel \
  gtk4-devel \
  libadwaita-devel \
  python3-gobject

LINUXDEPLOY_URL="https://github.com/linuxdeploy/linuxdeploy/releases/download/1-alpha-20250213-2/linuxdeploy-x86_64.AppImage"
download_if_required LINUXDEPLOY_URL

# Define a batch of helper functions for easier python commands to manipulate the AppDir's instance.'
PYEXE="${WORK_DIR}/AppDir/AppRun"
function python { "${PYEXE}" "$@"; }
function py-m { python -m "$@"; }
function pip { py-m pip "$@"; }

cd "${WORK_DIR}"
chmod +x *.AppImage

# build a python appimage
# Reason: The prepackaged does not have a fixed version URL to wget 
# It shifts all the time when the docker container is updated.
# Since we're already running in a manylinux docker, we can as well just extract the runtime directly
python3.15 -m pip install python_appimage
python3.15 -m python_appimage build local
mv python*AppImage python.AppImage
BASEIMG="$(pwd)/python.AppImage"
"${BASEIMG}" --appimage-extract
mv squashfs-root AppDir

# appimage-recipe/AppRun hardcodes the base image's interpreter path. Fail here
# rather than shipping an AppImage that cannot start.
RECIPE_PY=$(grep -oE 'opt/python[0-9.]+/bin/python[0-9.]+' "${APPIMAGE_SOURCES}/AppRun" | head -1)
if ! [ -x "AppDir/${RECIPE_PY}" ]; then
  echo "ERROR: appimage-recipe/AppRun expects '${RECIPE_PY}', not provided by this base image." >&2
  echo "Interpreters available in the base image:" >&2
  ls -d AppDir/opt/python*/ >&2 || true
  exit 1
fi

### Build and install MG + deps

# Install dependencies
pip install -r "${APPIMAGE_SOURCES}/requirements.txt"
# Build MG wheel against the dependencies.
# Theoretically, we could just use 'pip install' directly.
# But building the wheel first allows us to publish this independently as well
py-m build --no-isolation --wheel --outdir "${OUTPUT_DIR}" ..

# Now install the wheel of MG
pip install --no-build-isolation --no-deps "${OUTPUT_DIR}/"minigalaxy*.whl

### Patch/adjust the AppImage

# The 'AppRun'' in the image should be a link to AppDir/usr/bin/python... which is a wrapper script.
# we will copy and patch this to add LD_LIBRARY_PATH and change the python command line to MG instead
# Reason: This gives access to any variable and logic the script prepares for the AppImage already,
# without having to maintain duplications of that for ourselves
mv AppDir/AppRun AppDir/python.sh
# keep the path to the previous, real python exe because it might be needed after tampering with AppRun
PYEXE=$(realpath AppDir/python.sh)
cp -f "${APPIMAGE_SOURCES}/AppRun" AppDir/

# some logging for error debugging
echo "Diff python/AppRun <> mg/AppRun"
sdiff AppDir/python.sh AppDir/AppRun || true

# Desktop files and icons for MG
dfile="io.github.sharkwouter.Minigalaxy.desktop"
cp \
  "${REPO_ROOT}/data/${dfile}" \
  "${REPO_ROOT}/data/icons/192x192/io.github.sharkwouter.Minigalaxy.png" \
  AppDir/
rm AppDir/.DirIcon || true

echo \
"X-AppImage-Version=$(pip list | grep minigalaxy | cut -d' ' -s --output-delimiter='' -f2-)
X-AppImage-Arch=x86_64" \
  >>"AppDir/${dfile}"

# remove desktop, png and sh files for python itself
rm AppDir/python* AppDir/Python* || true

# Final step: Package it up again
# The base python image bundles its own copies of several libraries that the
# host's GTK4 / libadwaita / WebKit 6.0 stack also loads. Because AppRun puts
# usr/lib on LD_LIBRARY_PATH, those older copies shadow the host's, and the host
# libraries then resolve against a soname that is too old. Observed failures:
#   libgobject (host) vs bundled libglib  -> undefined symbol: g_dir_unref
#   libgtk-4   (host) vs bundled libpng   -> undefined symbol: png_get_cICP
# The GTK stack comes from the host anyway (EL9 packages no WebKitGTK 6.0), so
# drop these from the bundle and let the host supply one consistent set.
HOST_SHARED_LIBS=(
  'libglib-2.0.so*'
  'libgobject-2.0.so*'
  'libgio-2.0.so*'
  'libgmodule-2.0.so*'
  'libgirepository-1.0.so*'
  'libpng16.so*'
  'libxml2.so*'
  'libffi.so*'
  'libgraphite2.so*'
  'libbrotli*.so*'
  'libpcre.so*'
)
EXCLUDE_ARGS=()
for pattern in "${HOST_SHARED_LIBS[@]}"; do
  EXCLUDE_ARGS+=(--exclude-library "${pattern}")
  rm -f AppDir/usr/lib/${pattern}
done

# need to extract the AppImage in docker - fuse doesnt work there for various reasons
"${LINUXDEPLOY}" --appimage-extract-and-run \
  --appdir AppDir \
  "${EXCLUDE_ARGS[@]}" \
  --desktop-file "AppDir/${dfile}" \
  --icon-file "${REPO_ROOT}/data/icons/128x128/io.github.sharkwouter.Minigalaxy.png" \
  --output appimage

mv Minigalaxy*AppImage "${OUTPUT_DIR}/"

# The container runs as root and would otherwise leave root-owned files in the
# bind-mounted repo, which the host user cannot remove without sudo.
chown -R "$(stat -c '%u:%g' /mnt/minigalaxy)" "${WORK_DIR}"
