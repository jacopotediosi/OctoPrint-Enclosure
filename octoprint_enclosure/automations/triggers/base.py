from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Generic, TypeVar

from octoprint_enclosure.config import BaseConfig
from octoprint_enclosure.utils import N_, LabeledEnum, LabeledValue

if TYPE_CHECKING:
    from typing_extensions import Self

    from octoprint_enclosure.automations.events import AutomationEvent


class TriggerType(LabeledEnum):
    """The type of an automation trigger."""

    GPIO_INPUT = LabeledValue(value="gpio_input", label=N_("GPIO Input"))
    TEMPERATURE = LabeledValue(value="temperature", label=N_("Temperature"))
    OCTOPRINT_EVENT = LabeledValue(value="octoprint_event", label=N_("OctoPrint Event"))


_ConfigT = TypeVar("_ConfigT", bound=BaseConfig)


class Trigger(ABC, Generic[_ConfigT]):
    """The trigger of an automation, generic over the type of its configuration."""

    config_class: type[_ConfigT]
    """The dataclass of the configuration, whose fields are named like the keys of the settings of the automation."""

    config: _ConfigT
    """The configuration of the automation trigger."""

    def __init__(self, config: _ConfigT) -> None:
        """Create the trigger.

        Args:
            config (_ConfigT): The configuration of the automation trigger.

        """
        self.config = config

    @classmethod
    def from_settings(cls, settings: dict) -> Self:
        """Create the trigger from the settings of its automation.

        Args:
            settings (dict): The settings of the automation.

        Returns:
            Self: The automation trigger.

        Raises:
            ValueError: If the settings are not valid.

        """
        return cls(cls.config_class.from_settings(settings))

    @abstractmethod
    def fires_on(self, event: AutomationEvent) -> bool:
        """Check whether the trigger fires on an event.

        Args:
            event (AutomationEvent): What happened.

        Returns:
            bool: Whether the trigger fires on the event.

        """
