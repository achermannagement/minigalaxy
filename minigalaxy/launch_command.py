from dataclasses import dataclass
import shlex

from minigalaxy.game import Game
from minigalaxy.game import InfoKey


def _is_env_assignment(token: str) -> bool:
    name, separator, _value = token.partition("=")
    return bool(separator) and name.isidentifier()


def parse_variables(text: str) -> list[str]:
    """Split extra environment variables into `NAME=value` assignments.

    The launch command is prefixed with `env`, so a token that is not an assignment
    would be executed as a program instead of being exported.
    """
    tokens = shlex.split(text)
    if tokens and tokens[0] == "env":
        tokens = tokens[1:]
    invalid = [token for token in tokens if not _is_env_assignment(token)]
    if invalid:
        raise ValueError(
            "Expected space separated NAME=value assignments, found \"{}\"".format(invalid[0])
        )
    return tokens


@dataclass
class LaunchCommand:
    name: str
    command: list[str]
    working_dir: str = ""
    # The game executable, kept apart from `command` because that list gets prefixed
    # with runners and `env` assignments by apply_game_launch_config.
    executable: str = ""

    def apply_game_launch_config(self, game: Game) -> None:
        if game.get_info(InfoKey.GAMEMODE) is True:
            self.command.insert(0, "gamemoderun")
        if game.get_info(InfoKey.MANGOHUD) is True:
            self.command.insert(0, "mangohud")

        var_list = shlex.split(game.get_info(InfoKey.VARIABLES))
        command_list = shlex.split(game.get_info(InfoKey.COMMAND))
        assignments = [token for token in command_list if _is_env_assignment(token)]
        command_list = [token for token in command_list if not _is_env_assignment(token)]
        var_list.extend(assignments)

        if var_list:
            if var_list[0] not in ["env"]:
                var_list.insert(0, "env")
            if 'env' == self.command[0]:
                self.command = self.command[1:]

        self.command = var_list + self.command + command_list
