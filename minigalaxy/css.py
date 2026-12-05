"""Libadwaita-compatible application CSS."""

from minigalaxy.ui.gtk import Gdk, Gtk

APPLICATION_CSS = b"""
.game-title {
  font-weight: bold;
}
.game-state {
  opacity: 0.75;
}
.error {
  color: @error_color;
}
"""

_CSS_PROVIDER = Gtk.CssProvider()
_CSS_PROVIDER.load_from_data(APPLICATION_CSS)


def load_css() -> bool:
    """Register application CSS on the current display, if one exists."""
    display = Gdk.Display.get_default()
    if display is None:
        return False
    Gtk.StyleContext.add_provider_for_display(
        display, _CSS_PROVIDER, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    return True
