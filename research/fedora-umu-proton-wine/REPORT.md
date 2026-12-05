# Complete Fedora 45 dependency set for the UMU + Proton/Wine win32 compatibility layers (Minigalaxy 2.0.0 frontend)

> Generated 2026-12-03 · depth: standard · 28 sources + live system verification · workspace: `research/fedora-umu-proton-wine/`

## Executive summary

- **The stack is three layers, and only one of them needs host packages.** `umu-run` → a downloaded *Steam Linux Runtime* container (`steamrt3`/`steamrt4`) → a downloaded Proton build (`UMU-Proton`, `GE-Proton`). Wine itself, DXVK, VKD3D-Proton, Wine-Mono, Gecko, D7VK and protonfixes all live *inside* the Proton build; the container supplies ~300 i386/x86_64 libraries; **the host supplies only the graphics driver stack, the dynamic loader, and audio/pulse plumbing** [9][13][5].
- **umu-launcher is not packaged in Fedora, RPM Fusion, or any maintained COPR**, and upstream shipped 1.4.4 RPMs for **fc43/fc44 only** — an `fc44` RPM is hard-pinned to `python(abi) = 3.14` and fails on Fedora 45's Python 3.15 with `ModuleNotFoundError: No module named 'umu'` [21][4][17][3]. Three working routes exist (Terra repo, upstream zipapp, source build), all verified below.
- **The only route that resolves today with a single command** is the third-party Terra repo: `umu-launcher-1.4.4-2.fc45.x86_64` pulls exactly one dependency, `python3-xlib` — verified by a dry-run transaction on Fedora 45 [6][5].
- **win32 games need a real 32-bit host graphics stack.** Proton 11 is *not* WoW64-only (`PROTON_USE_WOW64=1` is opt-in; the build emits `i386-unix` + `x86_64-unix`) [14][13], and Valve requires "both 32-bit and 64-bit graphics drivers" on the host [9]. GE's maintainer states it flatly: "You need to make sure the 32 bit mesa drivers are installed on the system" [15].
- **The i686 list is short and does not include audio.** The container ships 316 i386 libraries including `libasound`, `libpulse`, `libcrypt.so.1`, `libGL`, `libvulkan` and `libstdc++` [5][10], so `alsa-lib.i686` / `pulseaudio-libs.i686` / `libxcrypt-compat.i686` are **not** needed. What the host must add is `glibc.i686`, `libstdc++.i686`, `systemd-libs.i686`, the i686 Mesa/GLVND/Vulkan/kernel-driver stack, and your GPU vendor's 32-bit userspace.
- **i686 packages need no repo surgery on Fedora 45.** The F44 "Drop i686 support" Change was *withdrawn* [22], and 10,340 i686 packages resolve from the ordinary `fedora`/`updates` repos via dnf5's `NAME.ARCH` form [22][23][5].
- **A great deal of the folklore is wrong.** You do **not** need Steam, the distro `wine`, `dxvk`/`vkd3d` RPMs, `wine-mono`/`wine-gecko` RPMs, `bubblewrap`, `fuse3`, `fuse-overlayfs`, `squashfs-tools`, or `gir1.2-*` packages [1][11][12][10][5]. Installing them ranges from useless to actively confusing.
- **`PROTONPATH=Wine-GE` is broken in umu 1.4.4** — verified: it fails with `FileNotFoundError: PROTONPATH 'Wine-GE' is not valid, toolmanifest.vdf not found`. The complete set of accepted keywords is `GE-Proton`, `GE-Latest`, `UMU-Proton`, `UMU-Latest`, `umu-scout`, `umu-soldier`, `umu-sniper`, `umu-steamrt4` — Wine-GE is absent [25][5]. Wine-GE is also an abandoned project whose README says "THIS REPO IS DEAD. UMU-LAUNCHER IS ITS SUCCESSOR" [12]. **Select GE-Proton, not Wine-GE.**
- **Minigalaxy 2.0.0 itself cannot be installed from Fedora packages** — Fedora 45 ships minigalaxy 1.4.1, and the 2.0.0 pyproject pins `textual>=7,<8` while Fedora ships `python3-textual` 8.1.1; it must be run from source with a venv [5].
- **End-to-end verification on Fedora 45 produced a working 32-bit Windows process**: `umu-run 'C:\windows\syswow64\cmd.exe' /c ver` → `Microsoft Windows 10.0.19045`, with a prefix containing 854 syswow64 DLLs [5].

## Method and confidence

Three evidence classes were used, and they are marked apart throughout:

1. **Primary upstream sources** — umu-launcher's README, `pyproject.toml`, RPM spec, Makefile, `umu_runtime.py`/`umu_proton.py`; Valve's `steam-runtime` and `steam-runtime-tools` documentation; GE-Proton/UMU-Proton READMEs and toolmanifests [1]–[20][25]–[28].
2. **Live repository metadata** — `dnf` queries, Fedora dist-git/Bugzilla APIs, the Terra repo [5][6][21]–[24].
3. **Live system testing on this Fedora 45 Workstation** (RTX 3080, Wayland, umu 1.4.4 zipapp, Python 3.15.2) — ELF inspection of the downloaded Proton build, container inventory, and actual `umu-run` executions [5]. Where a claim rests only on documentation and could not be exercised (notably 32-bit *graphics* initialisation, which would need a real game), that is stated inline.

## How the stack actually fits together

```
umu-run  (Python, host)                       ← needs: python3, python3-xlib, urllib3
  └─ unpacks Steam Linux Runtime             ← ~/.local/share/umu/steamrt3|steamrt4
       └─ pressure-vessel (binds host libs)  ← needs: 32/64-bit GPU drivers + ld-linux + glibc
            └─ Proton build                  ← ~/.local/share/umu/compatibilitytools/…
                 └─ wine + DXVK + VKD3D + mono + Gecko + protonfixes  (all bundled)
                      └─ game.exe (win32 or win64)
```

Measured on the reference machine [5]:

| Layer | What it contributes | Host packages needed |
|---|---|---|
| `umu-run` | launcher, downloads, prefix setup | Python + `python-xlib` + `urllib3` |
| Steam Runtime (`steamrt3` = sniper 3.0.x; `steamrt4` = SLR 4.0) | 316 i386 + matching x86_64 libs in sniper: `libasound`, `libpulse`, `libGL`, `libvulkan`, `libcrypt.so.1`, `libstdc++`, `libudev` | **none of those** — they come from the container |
| pressure-vessel | swaps `/usr`, binds host drivers in | `glibc`(+`.i686`), GLVND + Mesa/Vulkan driver libs for **both** ABIs |
| Proton build (`UMU-Proton-10.0-4`) | true 32-bit `wine` ELF + 35 `i386-unix/*.so` + 854 syswow64 DLLs | 32-bit host GPU drivers |

The runtime choice follows the *Proton build*, not umu: umu reads `require_tool_appid` from the build's `toolmanifest.vdf` — Proton 8–10 → SLR 3.0 "sniper" (app 1628350), Proton 11+ → SLR 4.0 (app 4183110) [7][18][13]. Current `GE-Proton11-16` and `UMU-Proton-11.0-2e` both pin 4183110, so selecting the latest GE-Proton will download `steamrt4` on first launch [13][18][7].

## Tier 0 — the launcher itself

There is no `dnf install umu-launcher` on Fedora. Upstream's README documents exactly one Fedora-family repository, and it is **Nobara**, not Fedora [1][21]; the single plain-Fedora COPR (`zhangyaoan/umu-launcher`) is explicitly marked UNMAINTAINED [17]. Pick one of:

### Route A — Terra repo (verified, fewest moving parts)

```bash
# add Terra's repo (third-party; the .repo definition ships in terra-release)
sudo dnf install --nogpgcheck --repofrompath 'terra,https://repos.fyralabs.com/terra$releasever' terra-release
sudo dnf install umu-launcher
```

Verified dry-run output on Fedora 45 [5][6]: `umu-launcher 0:1.4.4-2.fc45` + `python3-xlib 0:0.33-20.fc45` — **2 packages, 759 KiB download**. The Terra build installs `/usr/bin/umu-run` and `/usr/lib/python3.15/site-packages/umu`, i.e. it is a genuine F45 rebuild, not the fc44 artifact. It is third-party packaging, so treat it as a convenience route: the recipe's source is Nobara's spec [17].

### Route B — upstream zipapp (no Python dependency resolution at all)

```bash
curl -LO https://github.com/Open-Wine-Components/umu-launcher/releases/download/1.4.4/umu-launcher-1.4.4-zipapp.tar
tar -xf umu-launcher-1.4.4-zipapp.tar && install -Dm755 umu-run ~/.local/bin/umu-run
```

The zipapp vendors `python-xlib`, `urllib3` and `truststore` into a single file with a `#!/usr/bin/env python3` shebang, which sidesteps the `python(abi)` pin entirely [28][1]. This is exactly what is deployed on the reference machine (version 1.4.4 on Python 3.15.2) [5]. `~/.local/bin` must be on `PATH` — Minigalaxy locates `umu-run` with `shutil.which`, so a PATH miss produces the "was not found in PATH" error.

### Route C — build from source

```bash
sudo dnf install git make scdoc gcc-c++ cargo rust python3-devel python3-pip \
     python3-build python3-installer python3-hatchling python3-hatch-vcs python3-wheel \
     libzstd-devel python3-pyzstd python3-xlib python3-urllib3
git clone --recurse-submodules https://github.com/Open-Wine-Components/umu-launcher
cd umu-launcher && ./configure.sh --user-install && make && make install
```

Build requirements are authoritative from the RPM spec and README: `bash`, `make`, `scdoc`, the Python build toolchain, **cargo** (the `umu_delta` Rust extension, MSRV 1.85) and `libzstd-devel` because the vendored `pyzstd` links zstd dynamically [1][3][28]. Runtime requires are only `python3`, `python3-xlib`, `python3-pyzstd`, `python3-urllib3`; recommends `python3-cbor2`, `python3-xxhash`, `libzstd` — and the delta-update optimisations silently degrade to full downloads without `cbor2`/`xxhash` [3][1][25].

At runtime umu shells out to **nothing** by default: `zenity` and `curl` are used only when `UMU_ZENITY=1` is set [27]. No `bubblewrap`, `7z`, `git`, `unzip` is required by umu itself.

## Tier 1 — 64-bit host prerequisites (all preinstalled on Fedora Workstation)

A Fedora 45 Workstation already satisfies this tier; it is listed so the dependency set is complete and so that a minimal/server install can be brought up to par. Nothing here is exotic: the 64-bit graphics stack is the same one the desktop session uses [5][9].

| Purpose | Packages | Notes |
|---|---|---|
| Interpreter for umu | `python3` (3.15.2 on F45) | upstream floor is 3.10 [2] |
| umu Python deps (Terra RPM route) | `python3-xlib`, `python3-urllib3` | `python3-pyzstd` only for upstream's own spec [3][6] |
| Dynamic loader / C++ runtime | `glibc`, `libstdc++`, `libgcc`, `systemd-libs` (libudev) | required by pressure-vessel's own binary, which links `libgio`, `libglib`, `libjson-glib`, `libelf`, `libXau` [5][9] |
| Vulkan loader + ICDs | `vulkan-loader`, `mesa-vulkan-drivers` | DXVK/VKD3D target Vulkan [9][11] |
| GL/EGL/gbm/DRI | `mesa-dri-drivers`, `mesa-libGL`, `mesa-libEGL`, `mesa-libgbm`, `libglvnd-glx`, `libglvnd-egl`, `libdrm`, `libglvnd` | host must supply `libGL.so.1`, `libEGL.so.1`, `libgbm.so.1`, `libdrm.so.2` [9] |
| NVIDIA only | `akmod-nvidia` (or `xorg-x11-drv-nvidia`), plus see Tier 2 for `.i686` | 390.x is documented as incompatible with the container [8] |
| Audio | `pipewire`, `pipewire-pulseaudio`, `wireplumber` (or `pulseaudio`) | ALSA dmix / JACK / OSS are explicitly unsupported inside the runtime [9] |

`vulkan-tools` (`vulkaninfo`) is not required but is the fastest way to confirm the ICD stack is healthy.

## Tier 2 — win32 / 32-bit layer (the part people get wrong)

### Why 32-bit host libraries are mandatory

Three independent confirmations, because this is the single most common cause of "the game won't start":

1. The downloaded Proton build is **true multiarch**, not WoW64 — `UMU-Proton-10.0-4` ships `files/bin/wine` as `ELF 32-bit LSB pie executable, Intel i386`, with `lib/wine/i386-unix/` (35 shared objects) and `lib/wine/i386-windows/`, and its `proton` script only switches to `files/bin-wow64/` when `PROTON_USE_WOW64=1` or the tree is WoW64-only [5][13].
2. Proton 11 release notes confirm WoW64 is opt-in ("32bit OpenXR (requires `PROTON_USE_WOW64=1` on x86)"), and the build system emits `i386-windows x86_64-windows` **and** `i386-unix x86_64-unix` [14][13].
3. Valve's distro assumptions require "both 32-bit and 64-bit graphics drivers", and GE's maintainer says "You need to make sure the 32 bit mesa drivers are installed on the system" [9][15].

### What the container already provides (so you can skip it)

Measured inside the downloaded runtimes: **316 i386 libraries** in `sniper`, **189** in `steamrt4` — including `libasound.so.2`, `libpulse.so.0`, `libcrypt.so.1`, `libGL.so.1`, `libGLX_*.so.0`, `libvulkan.so.1`, `libstdc++.so.6`, `libudev.so.1`, `libva.so.2` [5][10]. Consequently these are **not** host prerequisites, even though a naive reading of Valve's list suggests them:

- `alsa-lib.i686`, `pulseaudio-libs.i686` — the 32-bit Wine ALSA/Pulse drivers `dlopen` the *container's* libraries
- `libxcrypt-compat.i686` — `libcrypt.so.1` comes from the container. Stronger evidence: this host has **no** `libcrypt.so.1` on *either* ABI (`/usr/lib`, `/usr/lib64` both missing; `libxcrypt-compat` not installed) and the full 32-bit Wine chain still ran, so Valve's "host must provide `libcrypt.so.1`" is a theoretical rather than blocking requirement here
- `libva.i686` family — hardware video decode inside 32-bit games only; container supplies the loader

### What the host must provide

```bash
# 32-bit base + graphics: the actual required set (all names verified on Fedora 45)
sudo dnf install \
  glibc.i686 libstdc++.i686 systemd-libs.i686 libdrm.i686 \
  mesa-libgbm.i686 mesa-dri-drivers.i686 mesa-vulkan-drivers.i686 \
  mesa-libGL.i686 mesa-libEGL.i686 \
  libglvnd-glx.i686 libglvnd-egl.i686 libglvnd-gles.i686 \
  vulkan-loader.i686

# GPU vendor userspace, 32-bit
sudo dnf install xorg-x11-drv-nvidia-libs.i686      # NVIDIA
# AMD/Intel: nothing extra beyond mesa-*.i686 above; add for HW video decode in 32-bit games:
sudo dnf install mesa-va-drivers-freeworld.i686     # RPM Fusion, H.264/HEVC-enabled
```

That block is exactly the reference machine's 32-bit set, and every name resolves in one transaction [5]. Note the arch-suffix mechanics: Fedora 45 has no separate i686 repository — dnf5 requests 32-bit builds with the `NAME.ARCH` package-spec form, and only packages in the multilib subset have i686 builds at all [22][23][5].

`gamemode.i686`, `mangohud.i686` and `vkBasalt.i686` are **not** dragged in by their 64-bit counterparts; if you use them with 32-bit games you must name them explicitly (see Tier 5) [5].

## Tier 3 — the Minigalaxy 2.0.0 application stack

Fedora naming differs sharply from Debian's, and this is where a copied `apt` line fails outright [5]:

| Debian (`debian/control`) | Fedora 45 package | Verified |
|---|---|---|
| `python3 (>= 3.15)` | `python3` 3.15.2 | ✅ satisfies `requires-python>=3.15` [5] |
| `python3-gi` + `python3-gi-cairo` | `python3-gobject` (pulls `python3-gobject-base` + `python3-cairo`) | ✅ 3.58.1 ≥ required 3.58 [5] |
| `gir1.2-gtk-4.0` | `gtk4` | ✅ ships `Gtk-4.0.typelib` [5] |
| `gir1.2-adw-1` | `libadwaita` | ✅ 1.10.0, ships `Adw-1.typelib` [5] |
| `gir1.2-webkit-6.0` | `webkitgtk6.0` | ✅ 2.54.3, ships `WebKit-6.0.typelib` [5] |
| `gettext` (build) | `gettext` | ✅ |
| `unzip`, `xdg-utils` | `unzip`, `xdg-utils` | ✅ |
| `unrar-free \| unrar` | `unrar-free` (fedora) or `unrar` (rpmfusion-nonfree) | ✅ both exist [5] |
| `innoextract` (Suggests) | `innoextract` 1.9 | ✅ recommended — see below |

```bash
sudo dnf install python3-gobject gtk4 libadwaita webkitgtk6.0 gettext unzip xdg-utils unrar-free innoextract
```

Two important qualifications:

- **`gir1.2-*` does not exist on Fedora.** Typelibs live inside the owning library package and nothing `Provides` a `gir1.2-*` capability, so `dnf install gir1.2-webkit-6.0` fails with no match [5]. The `-devel` subpackages (`webkitgtk6.0-devel`, …) are build-time only and unnecessary at runtime.
- **`innoextract` is what makes GOG language selection work.** `minigalaxy/installer/core.py:404` shells out to `innoextract <installer> --list-languages` and falls back to `en-US` when it is absent — so it is "recommended", not "required", but without it every Installer-language choice collapses to US English [5].

Python-level deps (`requests>=2.34,<3`, `textual>=7,<8`, `PyGObject>=3.58`) come from `pyproject.toml`; `requirements.txt` pins the full closure for a reproducible venv. **Do not** try to satisfy `textual` from dnf: Fedora 45 ships `python3-textual` 8.1.1, which violates the `<8` upper bound [5]. Run Minigalaxy from its own venv/uv environment; only `python3-gobject`, `gtk4`, `libadwaita`, `webkitgtk6.0` must be system packages (PyGObject cannot be pip-installed without the devel stack).

## Tier 4 — recommended (not required to launch a game)

| Package | Why |
|---|---|
| `steam-devices` | Valve's udev rules: `0660` + `uaccess` on `hidraw*` for Valve, Sony, Nintendo, 8BitDo, HORI, Razer, Thrustmaster, plus a `uinput` rule — without it, controllers can be invisible or unreadable [20]. In the **fedora** repo, not RPM Fusion [5] |
| `ntsync-autoload` | Autoloads the in-tree `ntsync.ko` (Fedora 45 ships the module but not `/dev/ntsync` by default), which Wine/Proton use for NT synchronisation — protonfixes in UMU-Proton can `disable_ntsync()` via `WINENTSYNC`, i.e. it is a real, supported path [5][24] |
| `pipewire-pulseaudio`, `wireplumber` | The runtime requires PulseAudio semantics; PipeWire with the pulse service is the supported Fedora arrangement [9] |
| `liberation-fonts-all`, `dejavu-fonts-all`, `google-carlito-fonts`, `google-crosextra-caladea-fonts` | Metric-compatible substitutes for Arial/Times/Courier and Calibri/Cambria. There is **no** `mscorefonts`/`corefonts` RPM in Fedora or RPM Fusion [5] |
| `cabextract` | Only if you intend to fetch real MS core fonts through winetricks-style extraction; otherwise skip [5] |
| `vulkan-tools` | `vulkaninfo` for diagnosing the ICD stack; `vkcube` for a smoke test |
| `zenity` | Only if you want umu's GUI download progress (`UMU_ZENITY=1`) [27] |

## Tier 5 — optional: performance, overlays and capture

All of these are in the **fedora** repo (not RPM Fusion, contrary to common belief) [5]:

```bash
sudo dnf install gamemode gamemode.i686 mangohud mangohud.i686 vkBasalt vkBasalt.i686 gamescope
```

- `gamemode` + `gamemode.i686` — CPU governor / priority; usable as `gamemoderun umu-run …`
- `mangohud` + `mangohud.i686` — Vulkan layer; **the `.i686` variant is required for 32-bit titles**, it is not auto-pulled [5]
- `vkBasalt` + `vkBasalt.i686` — post-processing (same i686 caveat)
- `gamescope` — **x86_64 only**, no i686 build exists in Fedora 45 [5]; useful as a nested compositor for HDR/scaling

## Tier 6 — explicitly NOT needed (and why)

| Don't install | Reason |
|---|---|
| `steam` (any repo) | umu is a Steam-free reimplementation; upstream README: "you don't even have to have Steam installed" [1][12] |
| `wine`, `wine-core`, `wine-core.i686`, `wine-dxvk`, `wine-mono`, `wine-gecko` | UMU does not use the distro Wine at all — its RPM spec's Requires contain no wine package, and Wine/Mono/Gecko/DXVK/VKD3D all ship inside the Proton build [3][11][12][5]. Fedora 45's own `wine` 11.2x is for standalone Wine use |
| `dxvk`, `vkd3d`, `protonup-qt` | No such RPMs exist in Fedora/RPM Fusion; DXVK and VKD3D-Proton are bundled in every GE-Proton/UMU-Proton release and updated per release [11][16][5] |
| `bubblewrap` | pressure-vessel bundles its own `srt-bwrap`; a system `bwrap` is only consulted on distros needing a setuid bwrap (Valve documentation [10]; not independently verified here — `bubblewrap` is installed on the reference machine as a Flatpak dependency) |
| `fuse3`, `fuse-overlayfs`, `squashfs-tools` | pressure-vessel's root is a **tmpfs** with the runtime bind-mounted over `/usr` — no squashfs, no FUSE [10]. (Steam the client needs these; UMU does not.) |
| `gir1.2-*`, `python3-gi`, `python3-gi-cairo` | Debian-only names, zero matches on Fedora [5] |
| `python3-textual` (from dnf) | 8.1.1 violates Minigalaxy's `textual>=7,<8` pin [5] |
| `libva.i686`, `alsa-lib.i686`, `pulseaudio-libs.i686`, `libxcrypt-compat.i686` | Provided by the Steam Runtime container for the 32-bit side [5] |

## The complete install line

```bash
# 1. Enable RPM Fusion free + nonfree if you have not (needed only for the optional layer)
sudo dnf install \
  https://mirrors.rpmfusion.org/free/fedora/rpmfusion-free-release-$(rpm -E %fedora).noarch.rpm \
  https://mirrors.rpmfusion.org/nonfree/fedora/rpmfusion-nonfree-release-$(rpm -E %fedora).noarch.rpm

# 2. UMU launcher — choose ONE of Tier 0 routes A/B/C above.
#    Route A (Terra, verified on F45):
sudo dnf install --nogpgcheck --repofrompath 'terra,https://repos.fyralabs.com/terra$releasever' terra-release
sudo dnf install umu-launcher

# 3. 32-bit / win32 graphics stack (REQUIRED for win32 games)
sudo dnf install glibc.i686 libstdc++.i686 systemd-libs.i686 libdrm.i686 \
  mesa-libgbm.i686 mesa-dri-drivers.i686 mesa-vulkan-drivers.i686 \
  mesa-libGL.i686 mesa-libEGL.i686 libglvnd-glx.i686 libglvnd-egl.i686 \
  libglvnd-gles.i686 vulkan-loader.i686
sudo dnf install xorg-x11-drv-nvidia-libs.i686    # NVIDIA only

# 4. Minigalaxy app stack
sudo dnf install python3-gobject gtk4 libadwaita webkitgtk6.0 gettext \
  unzip xdg-utils unrar-free innoextract

# 5. Recommended
sudo dnf install steam-devices ntsync-autoload pipewire-pulseaudio wireplumber \
  liberation-fonts-all dejavu-fonts-all google-carlito-fonts \
  google-crosextra-caladea-fonts vulkan-tools

# 6. Optional
sudo dnf install gamemode gamemode.i686 mangohud mangohud.i686 \
  vkBasalt vkBasalt.i686 gamescope
```

Then run Minigalaxy from its venv/uv environment. Its preferences dialog has a runtime row (`GE-Proton (latest)`, `Wine-GE (latest)`, `Custom path`), and the config default is already `GE-Proton` — keep it. Do **not** pick `Wine-GE`: umu rejects it (see above).

## Verification

```bash
# launcher present and importable
umu-run --version                          # expect: umu-launcher version 1.4.4 (…)
which umu-run                              # must be on PATH (Minigalaxy uses shutil.which)

# 32-bit loader + GPU stack sanity
ls /usr/lib/ld-linux.so.2                  # glibc.i686 — the 32-bit ELF interpreter
ls /usr/lib/libvulkan_*.so | head -3       # 32-bit Mesa ICDs (AMD/Intel)
ls -l /usr/lib/libGLX_nvidia.so.0          # NVIDIA: 32-bit userspace present
vulkaninfo --summary | head -20            # 64-bit ICD healthy

# the definitive win32 test — runs the 32-bit cmd.exe inside the container
WINEPREFIX=~/Games/test GAMEID=0 STORE=gog PROTONPATH=GE-Proton \
  umu-run 'C:\windows\syswow64\cmd.exe' /c ver
# expected tail: "Microsoft Windows 10.0.19045"
```

That last test is what was executed here on Fedora 45 and it returned `Microsoft Windows 10.0.19045` from a `PE32 … Intel i386` binary, confirming the whole chain (umu → pressure-vessel/sniper → 32-bit Wine → 32-bit PE) [5]. First run is heavy by design: umu downloads the Steam Linux Runtime (hundreds of MB) plus the Proton build, and re-checks the runtime on every launch unless `UMU_RUNTIME_UPDATE=0` (which Minigalaxy sets) [26][5].

If the runtime download fails with a misleading `FileNotFoundError: …/umu/steamrt3/toolmanifest.vdf`, that is a known upstream bug: the CDN in front of `repo.steampowered.com` returns HTTP 403 to HTTP/1.1 clients [19]. Fetch the runtime tarball manually with `curl` (HTTP/2) and unpack it into `~/.local/share/umu/`, or retry via a different network path.

## Route comparison

| Route | Works on F45 today | dnf deps | Disk/network | Update path | Risk |
|---|---|---|---|---|---|
| Terra repo | ✅ verified (`1.4.4-2.fc45`) | `python3-xlib` only | 759 KiB | `dnf upgrade` | third-party packaging, Nobara-derived spec [6][17] |
| upstream zipapp | ✅ verified (in use here) | none (vendored) | ~1 file | re-download | manual updates, needs `~/.local/bin` on PATH [28][5] |
| source build | ✅ (spec's BuildRequires) | cargo, scdoc, python3-devel, libzstd-devel, … | build time | git pull + rebuild | slowest, but fully reproducible [1][3] |
| upstream `.fc44` RPM | ❌ | — | — | — | `python(abi)=3.14` vs F45's 3.15 → `ModuleNotFoundError: No module named 'umu'` [4][17] |

## Open questions

- **32-bit *graphics* initialisation was not exercised.** The win32 test proved the loader, Wine and prefix path, but no D3D/Vulkan device was created. The requirement for `.i686` Mesa/Vulkan is documentation-backed (three independent sources) plus the fact that the reference machine has exactly that set installed — not a measured frame. A quick `wine` D3D demo or a real 32-bit GOG game would close this.
- **`GE-Proton` selection and `steamrt4`.** Current GE-Proton/UMU-Proton builds pin SLR 4.0, but the installed `UMU-Proton-10.0-4` ran under `sniper`. Whether the first GE-Proton download on Fedora 45 cleanly fetches `steamrt4` (and whether the 403 CDN bug affects that endpoint too) was not tested end-to-end.
- **Terra's trustworthiness.** The package is real and resolves, but it is community packaging with no Fedora review; the COPR alternative is explicitly unmaintained. A future `umugate`/`faugus-launcher`-style acceptance could change the recommendation [17].
- **Minigalaxy's Wine-GE option is broken.** `PROTONPATH=Wine-GE` fails in umu 1.4.4 (verified). This is a code-level issue in the project, not a Fedora dependency question — the runtime list in `minigalaxy/compat/runtime.py` should probably drop Wine-GE or map it to a download keyword umu accepts [25][12][5].
- **`textual>=7,<8` vs Fedora's 8.1.1** — whether Minigalaxy 2.0.0 actually imports cleanly against 8.x is untested; the pin currently forces a venv.
- **NTSYNC** performance benefit on Fedora 45 with this Proton build was not measured; `ntsync-autoload` is recommended on the strength of Wine's support and protonfixes referencing `WINENTSYNC`, not on benchmark data [single source][5].

## Sources

[1] umu-launcher README (main) — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/README.md (accessed 2026-12-03)
[2] umu-launcher `pyproject.toml` — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/pyproject.toml (accessed 2026-12-03)
[3] umu-launcher RPM spec `packaging/rpm/umu-launcher.spec` — https://github.com/Open-Wine-Components/umu-launcher/blob/HEAD/packaging/rpm/umu-launcher.spec (v1.4.4, accessed 2026-12-03)
[4] umu-launcher release 1.4.4 assets (fc43/fc44 RPMs, zipapp, debs) — https://github.com/Open-Wine-Components/umu-launcher/releases/tag/1.4.4 (published 2026-07-25)
[5] Local verification on the reference Fedora 45 Workstation, 2026-12-03 — ELF/`objdump` inspection of `UMU-Proton-10.0-4`, container inventory of `steamrt3`/`steamrt4`, `dnf`/`rpm` queries, and live `umu-run` executions (this report's own measurements; commands reproduced in the Verification section)
[6] Terra repository for Fedora 45 — https://repos.fyralabs.com/terra45/ (repomd queried 2026-12-03; `umu-launcher-0:1.4.4-2.fc45.x86_64`, `terra-release-0:45-6.noarch`)
[7] Valve, `ValveSoftware/steam-runtime` README (runtime↔Proton mapping) — https://raw.githubusercontent.com/ValveSoftware/steam-runtime/master/README.md (accessed 2026-12-03)
[8] Valve, Steam Linux Runtime known issues — https://raw.githubusercontent.com/ValveSoftware/steam-runtime/master/doc/steamlinuxruntime-known-issues.md (accessed 2026-12-03)
[9] Valve/Collabora, `steam-runtime-tools` `docs/distro-assumptions.md` — https://raw.githubusercontent.com/xytovl/steam-runtime-tools/feat/openxr/docs/distro-assumptions.md (© 2022; mirror used because gitlab.steamos.cloud is bot-gated)
[10] Valve/Collabora, `steam-runtime-tools` `docs/pressure-vessel.md` — https://raw.githubusercontent.com/xytovl/steam-runtime-tools/feat/openxr/docs/pressure-vessel.md (© 2018–2022; mirror)
[11] GE-Proton README — https://github.com/GloriousEggroll/proton-ge-custom/blob/HEAD/README.md (accessed 2026-12-03)
[12] Wine-GE README ("THIS REPO IS DEAD") — https://github.com/GloriousEggroll/wine-ge-custom/blob/HEAD/README.md (accessed 2026-12-03)
[13] UMU-Proton `toolmanifest_x86_64.vdf` and `Makefile.in` (`require_tool_appid 4183110`, `i386-unix`) — https://github.com/Open-Wine-Components/umu-proton/blob/HEAD/toolmanifest_x86_64.vdf (2026-11-18)
[14] Valve, Proton `proton-11.0-3` release notes — https://github.com/ValveSoftware/Proton/releases/tag/proton-11.0-3 (published 2026-11-24)
[15] umu-launcher issue #268, GE maintainer on 32-bit Mesa drivers — https://github.com/Open-Wine-Components/umu-launcher/issues/268 (2024-11-06)
[16] GE-Proton11-14 release notes (D7VK default for 32-bit D3D7/6/5/3) — https://github.com/GloriousEggroll/proton-ge-custom/releases/tag/GE-Proton11-14 (published 2026-11-23)
[17] umu-launcher issue #738, "Fedora 45 … 3.15 instead of 3.14" (open) — https://github.com/Open-Wine-Components/umu-launcher/issues/738 (2026-11-03); also issue #558 on `ModuleNotFoundError: No module named 'umu'` — https://github.com/Open-Wine-Components/umu-launcher/issues/558 (2025-10-21)
[18] umu-launcher issue #693, `require_tool_appid` → steamrt4 mapping — https://github.com/Open-Wine-Components/umu-launcher/issues/693 (2026-07-12)
[19] umu-launcher issue #704, repo.steampowered.com HTTP 403 for HTTP/1.1 — https://github.com/Open-Wine-Components/umu-launcher/issues/704 (2026-07-24)
[20] Valve, `steam-devices` `60-steam-input.rules` — https://raw.githubusercontent.com/ValveSoftware/steam-devices/master/60-steam-input.rules (accessed 2026-12-03)
[21] Fedora dist-git API for `umu-launcher` ("Project not found") — https://src.fedoraproject.org/api/0/rpms/umu-launcher (queried 2026-12-03)
[22] Fedora Discussion, "Drop i686 support (system wide)" Change withdrawn — https://discussion.fedoraproject.org/t/156324 (2025-06-28)
[23] dnf5 package specs, `NAME.ARCH` form — https://dnf5.readthedocs.io/en/latest/misc/specs.7.html (accessed 2026-12-03)
[24] Fedora package DB, `wine-core` (11.22, `wine-wow64`, `ntsync-autoload`) — https://packages.fedoraproject.org/pkgs/wine/wine-core/ (accessed 2026-12-03)
[25] umu-launcher `umu/umu_proton.py` — valid `PROTONPATH` keywords and delta-update gating — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/umu/umu_proton.py (v1.4.4)
[26] umu-launcher `umu/umu_runtime.py` — runtime download/update from `repo.steampowered.com` — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/umu/umu_runtime.py (v1.4.4)
[27] umu-launcher `umu/umu_util.py` — `zenity`/`curl` only behind `UMU_ZENITY=1` — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/umu/umu_util.py (v1.4.4)
[28] umu-launcher `Makefile.in` — `make zipapp`, `libumu_delta.so`, `--dynamic-link-zstd` — https://raw.githubusercontent.com/Open-Wine-Components/umu-launcher/main/Makefile.in (v1.4.4)
