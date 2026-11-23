---
feature: modernization/gtk4-frontend
status: delivered
updated: 2026-11-23
source: feature/modernize
---

# GTK4 / libadwaita Frontend with WebKitGTK 6

## Report

**What was built** — A GTK 4/libadwaita `GtkFrontend` renders core snapshots and dispatches commands; all six builder templates were rewritten for GTK4 and validated. Login uses WebKitGTK 6 through `Frontend.request_login`, notifications use `Gio.Notification`, links use `Gio.AppInfo`, and no widget imports core services. `LoginRequired` is handled as an informational event after review found duplicate prompting.

**Verification** — 22 UI tests PASS (GI stubs, event→widget updates, command dispatch, template loading with real `Gtk.Builder`); full suite 199 tests OK; activate/quit smoke PASS under `GDK_BACKEND=wayland` and `GDK_BACKEND=x11`; real WebKit6 WebView construction/code extraction checked; lint clean. Live GOG login was not exercised.

## [S1] Problem
The GTK3 frontend used deprecated widgets and dialogs, a `Gtk.ApplicationWindow` without a `Gtk.Application`, `libnotify`, and WebKit2GTK 4.0/4.1. It ran on X11-era assumptions, embedded all application logic in widgets, and would not compile against the modern GTK stack or Wayland-first session.

## [S2] Design

### S2.1 Toolkit migration
- `minigalaxy/ui/` is rebuilt against GTK 4.0 + libadwaita 1: `Adw.Application` with `Adw.MainWindow`, `Adw.ViewStack`/`Adw.NavigationView`, `Adw.PreferencesDialog`, `Adw.StatusPage`, `Adw.ToastOverlay`, `Adw.SwitchRow` and `Gio.ListStore`.
- All `ui/data/*.ui` templates are converted to GTK4 syntax (no `Gtk.Dialog.new` flags, no `Gtk.Container.add`, no `Gtk.Grid` attach APIs removed in GTK4). `Gtk.Template` classes remain where useful.
- Notifications use `Gio.Notification`/`Gio.Application.send_notification()` instead of `libnotify`; external links use `Gio.AppInfo.launch_default_for_uri()` instead of `webbrowser`/`xdg-open` shell calls.
- CSS moves to libadwaita-compatible selectors; system theme and dark mode follow the desktop rather than a custom toggle.
- `Adw.Application` provides single-instance registration and `activate` handling on both Wayland and X11; no special-case desktop-environment detection.

### S2.2 Login browser
- New `ui/browser.py` uses `gi.require_version("WebKit", "6.0")` and `WebKit.WebView`, replacing `WebKit2` 4.x.
- Popups via WebKit's `create` signal using related views; auth completion detected from navigation to the redirect URL; TLS certificate details via WebKit 6 TLS APIs or removed from the UI if unavailable.
- The login widget implements `Frontend.request_login()` by returning the extracted auth code to the core auth service; it contains no token exchange logic.

### S2.3 Frontend boundary
- `GtkFrontend` implements the `Frontend` protocol: subscribes to `EventBus`, marshals events with `GLib.idle_add`, renders `ApplicationStore` snapshots, and translates user actions into `MinigalaxyApplication` command calls.
- No widget class imports `api`, `installer`, `download_manager`, `launcher` or `migration` directly; no network or filesystem work in widgets.
- Core-facing view models (`GameView`, `DownloadView`) are immutable snapshots defined in core, not UI objects.

### S2.4 Verification
- Tests with stubbed GI modules cover event→widget updates and command dispatch without a display.
- Manual smoke check on Wayland and X11 sessions if available; if not, document that interactive DE verification was not possible.
- `gtk4-builder-tool validate` (or equivalent) passes on every `.ui` file.

## [S3] Out of Scope
- Qt/KDE-specific native theming or platform integration beyond freedesktop/GTK4 conventions.
- Reintroducing Linux game icons/platform switch UI.
- Rewriting the GOG authentication protocol.

## Tasks
- [x] T5.1: Adw.Application skeleton, single instance, shutdown, notifications — acceptance: starts on Wayland/X11 with no DE-specific code
- [x] T5.2: Convert all Glade templates and widgets to GTK4/libadwaita, remove business logic — acceptance: templates validate, widgets only render events/dispatch commands
- [x] T5.3: Port embedded login to WebKitGTK 6 — acceptance: auth code reaches core service, popup and TLS behaviour handled
- [x] T5.4: Wire compatibility runtime controls and migration report display — acceptance: UI matches core capabilities

## Journey log
Independent review found that GTK also handled `LoginRequired` by prompting and resubmitting the code, duplicating the core's prompt. The frontend now treats the event as informational and returns; a regression test asserts no prompt or submission occurs from the event alone.
