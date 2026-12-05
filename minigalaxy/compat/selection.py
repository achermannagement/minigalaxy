"""Turning runtime choices into picker entries, shared by both frontends."""

from gettext import gettext as _

CUSTOM_KEY = "custom"
GLOBAL_LABEL = _("Use the global default")
CUSTOM_LABEL = _("Custom path…")


def build_selections(choices):
    """Turn runtime choices into (key, path, label) triples for a picker.

    The first entry clears the override. Token runtimes carry no path; installed builds
    are addressed by their path under the "custom" key, which keeps resolution working
    unchanged. The free-text "custom path" entry always comes last.
    """
    selections = [("", "", GLOBAL_LABEL)]
    for runtime in choices:
        key = getattr(runtime, "key", "")
        path = getattr(runtime, "path", "")
        name = getattr(runtime, "name", str(runtime))
        if key == CUSTOM_KEY:
            if path:
                selections.append((CUSTOM_KEY, path, name))
            continue
        selections.append((key, "", name))
    selections.append((CUSTOM_KEY, "", CUSTOM_LABEL))
    return selections


def selection_index(selections, key: str, path: str) -> int:
    """Index to preselect for a stored (key, path), falling back to "global default"."""
    if not key and not path:
        return 0
    for index, (entry_key, entry_path, _label) in enumerate(selections):
        if entry_key == key and entry_path == path:
            return index
    if key == CUSTOM_KEY:
        # A hand-written path that is not an installed build: show it in the free text row.
        return len(selections) - 1
    return 0
