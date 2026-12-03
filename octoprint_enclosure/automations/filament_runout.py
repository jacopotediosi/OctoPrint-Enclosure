from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from typing_extensions import override

from octoprint_enclosure.config import ActionId, config_field
from octoprint_enclosure.utils import N_

from .base import Automation, AutomationConfig
from .events import GpioEdgeEvent
from .triggers import GpioInputTrigger, GpioInputTriggerConfig

if TYPE_CHECKING:
    import logging
    from collections.abc import Mapping

    from typing_extensions import Self

    from octoprint_enclosure.outputs import Setpoint


MIN_PRESENCE_SECONDS = 90
"""The seconds the filament has to be present before its end counts."""


@dataclass(frozen=True)
class FilamentRunoutConfig(AutomationConfig, GpioInputTriggerConfig):
    """The configuration of an automation that runs an action when a sensor detects the end of the filament."""

    help_text = N_(
        "Runs the selected action when the sensor detects the end of the "
        "filament during a print, for example a G-code action that changes the filament or a printer action that "
        "pauses the print. It runs again only after the filament has been in place for %(seconds)s seconds.",
    )
    help_text_values: ClassVar[dict] = {"seconds": MIN_PRESENCE_SECONDS}

    action: ActionId = config_field(
        label=N_("Action"),
        help_text=N_("Action to run when the sensor detects the end of the filament. Configured in the Actions tab."),
    )
    """The id of the action run when the filament ends."""


class FilamentRunoutAutomation(Automation[FilamentRunoutConfig]):
    """An automation that runs an action when a sensor detects the end of the filament."""

    config_class = FilamentRunoutConfig

    nested_item_lists = ()

    _trigger: GpioInputTrigger
    """The GPIO input of the sensor, with the edge that means that the filament is missing."""

    _present_since: float | None
    """When the filament was last found present, as a time.monotonic() timestamp, or None while it is missing."""

    def __init__(self, config: FilamentRunoutConfig, trigger: GpioInputTrigger, logger: logging.Logger) -> None:
        """Create the filament runout automation.

        Args:
            config (FilamentRunoutConfig): The configuration of the automation.
            trigger (GpioInputTrigger): The GPIO input of the sensor, with the edge that means that the filament is
                missing.
            logger (logging.Logger): The logger to write to.

        """
        super().__init__(config, logger)
        self._trigger = trigger
        self._present_since = None

    @property
    @override
    def trigger(self) -> GpioInputTrigger:
        """The GPIO input of the filament sensor, with the edge that means that the filament is missing."""
        return self._trigger

    @classmethod
    @override
    def from_settings(
        cls,
        settings: dict,
        logger: logging.Logger,
        setpoint_classes: Mapping[int, type[Setpoint]],
    ) -> Self:
        config = FilamentRunoutConfig.from_settings(settings)
        return cls(config, GpioInputTrigger(config), logger)

    def is_filament_missing(self, level: int) -> bool:
        """Check whether a level of the input of the sensor means that the filament is missing.

        Args:
            level (int): The level of the input, 1 if high or 0 if low.

        Returns:
            bool: Whether the filament is missing.

        """
        return self.trigger.fires_on(GpioEdgeEvent(self.trigger.config.input, level))

    def update_filament_presence(self, level: int) -> None:
        """Update since when the filament is present from a level of the input of the sensor.

        Args:
            level (int): The level of the input, 1 if high or 0 if low.

        """
        if self.is_filament_missing(level):
            self._present_since = None
        elif self._present_since is None:
            self._present_since = time.monotonic()

    def detect_filament_end(self, *, printing: bool) -> bool:
        """Check whether the filament ended, when the input of the sensor has the edge that means that it is missing.

        Args:
            printing (bool): Whether OctoPrint is printing, and not paused.

        Returns:
            bool: Whether the filament ended: only while printing, and only if the filament was present for
                MIN_PRESENCE_SECONDS, otherwise a change of the filament is still going on.

        """
        present_since = self._present_since
        self._present_since = None
        if not printing or present_since is None:
            return False

        if time.monotonic() - present_since < MIN_PRESENCE_SECONDS:
            self._logger.info(
                "Ignored the end of the filament: it was present for less than %s seconds.",
                MIN_PRESENCE_SECONDS,
            )
            return False

        self._logger.info("Detected end of filament.")
        return True
