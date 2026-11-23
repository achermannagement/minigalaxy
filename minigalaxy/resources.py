from importlib.resources import files
from importlib.resources.abc import Traversable


def get_data_file(file_name: str) -> Traversable:
    """A packaged data file."""
    return files("minigalaxy.data").joinpath(file_name)


def get_ui_data_file(file_name: str) -> Traversable:
    """A packaged GTK UI template."""
    return files("minigalaxy.ui.data").joinpath(file_name)
