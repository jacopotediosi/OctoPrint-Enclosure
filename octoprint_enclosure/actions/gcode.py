from __future__ import annotations

from dataclasses import dataclass

from typing_extensions import override

from octoprint_enclosure.config import config_field
from octoprint_enclosure.utils import N_

from .base import Action, ActionConfig


@dataclass(frozen=True)
class GcodeConfig(ActionConfig):
    """The configuration of an action that sends G-code to the printer."""

    gcode: str = config_field(optional=True, label=N_("G-code"), widget="textarea")
    """The G-code to send."""


class GcodeAction(Action[GcodeConfig]):
    """An action that sends G-code to the printer."""

    config_class = GcodeConfig

    @override
    def run(self) -> None:
        """Send the G-code to the printer.

        Raises:
            Exception: If the G-code can't be sent.

        """
        gcode_lines = [gcode_line.strip() for gcode_line in self.config.gcode.split("\n") if gcode_line.strip()]
        self._logger.info("Sending G-code action %s to the printer", self.config.index_id)
        self._printer.commands(gcode_lines)
