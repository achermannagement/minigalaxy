"""Adwaita dialogs used by the frontend. They only present text, never act."""

from gettext import gettext as _

from minigalaxy.ui.gtk import Adw, GLib, load_builder


def _alert(heading: str, body: str = "", title: str = "") -> object:
    dialog = Adw.AlertDialog()
    dialog.set_title(title or _("Minigalaxy"))
    dialog.set_heading(heading)
    if body:
        dialog.set_body(body)
    dialog.add_response("close", _("Close"))
    dialog.set_default_response("close")
    dialog.set_close_response("close")
    return dialog


def show_error(parent, message: str, detail: str = "") -> None:
    _alert(message, detail, _("Error")).present(parent)


def show_info(parent, heading: str, body: str) -> None:
    _alert(heading, body).present(parent)


def show_about(parent) -> None:
    builder = load_builder("about.ui")
    builder.get_object("about_dialog").present(parent)


def ask_question(parent, message: str) -> bool:
    dialog = Adw.AlertDialog()
    dialog.set_title(_("Confirm"))
    dialog.set_heading(message)
    dialog.add_response("cancel", _("Cancel"))
    dialog.add_response("accept", _("OK"))
    dialog.set_default_response("accept")
    dialog.set_close_response("cancel")
    answers = []
    loop = GLib.MainLoop()

    def chosen(_dialog, response):
        answers.append(response == "accept")
        loop.quit()

    dialog.connect("response", chosen)
    dialog.present(parent)
    loop.run()
    return bool(answers and answers[0])
