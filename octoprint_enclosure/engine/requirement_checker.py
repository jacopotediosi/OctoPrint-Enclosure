from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from octoprint_enclosure.actions.base import ActionConfig
from octoprint_enclosure.actions.registry import ACTIONS
from octoprint_enclosure.automations.base import AutomationConfig
from octoprint_enclosure.automations.registry import AUTOMATIONS
from octoprint_enclosure.inputs.config import InputConfig
from octoprint_enclosure.inputs.registry import INPUTS
from octoprint_enclosure.outputs.config import OutputConfig
from octoprint_enclosure.outputs.registry import OUTPUTS

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable, Mapping

    from octoprint_enclosure.config import BaseConfig
    from octoprint_enclosure.requirements import UnmetRequirement
    from octoprint_enclosure.settings import Settings

CHECKED_SETTINGS_LISTS: dict[str, tuple[type[BaseConfig], Mapping[Any, Any]]] = {
    "rpi_inputs": (InputConfig, INPUTS),
    "rpi_outputs": (OutputConfig, OUTPUTS),
    "actions": (ActionConfig, ACTIONS),
    "automations": (AutomationConfig, AUTOMATIONS),
}
"""The settings lists whose requirements are checked, each with the configuration shared by its settings items and
the class implementing each of their types."""


@dataclass(frozen=True)
class RequirementsCheckOutcome:
    """The outcome of checking the requirements of a settings item."""

    settings_list: str
    """The name of the settings list of the settings item, e.g. "rpi_inputs"."""

    index_id: int
    """The id of the settings item."""

    type_field_name: str
    """The name of the field that chose the type with the requirements, e.g. `temp_sensor_type` for a sensor."""

    unmet: list[UnmetRequirement]
    """The requirements that the system doesn't meet."""


class RequirementChecker:
    """Checks the requirements of settings items: what the system must provide for them to work."""

    _logger: logging.Logger

    def __init__(self, logger: logging.Logger) -> None:
        """Create the requirement checker.

        Args:
            logger (logging.Logger): The logger to write to.

        """
        self._logger = logger.getChild("RequirementChecker")

    def check_settings_items(
        self,
        settings_list: str,
        settings_items: Iterable[dict],
    ) -> list[RequirementsCheckOutcome]:
        """Check the requirements of some settings items of a settings list.

        Args:
            settings_list (str): The name of the settings list, e.g. "rpi_inputs".
            settings_items (Iterable[dict]): The settings of the settings items.

        Returns:
            list[RequirementsCheckOutcome]: The outcomes of the requirements checks for the settings items with
                requirements that the system doesn't meet.

        Raises:
            KeyError: If the settings list is not one of `CHECKED_SETTINGS_LISTS`.

        """
        base_config_class, base_variant_classes = CHECKED_SETTINGS_LISTS[settings_list]
        outcomes = []

        for settings_item in settings_items:
            # Find the configuration class of the settings item, following the fields that choose its variant, e.g.
            # `input_type` and then `temp_sensor_type` for a sensor
            config_class: Any = base_config_class
            type_field_name = config_class.variant_field_name
            variant_classes = base_variant_classes
            while config_class is not None and variant_classes:
                type_field_name = config_class.variant_field_name
                variant_value = settings_item.get(type_field_name)
                variant_member = next((member for member in variant_classes if member.value == variant_value), None)
                variant_class = variant_classes.get(variant_member)
                config_class = getattr(variant_class, "config_class", None)
                variant_classes = getattr(variant_class, "variant_classes", {})
            if config_class is None:
                continue

            # Check the requirements of the configuration
            try:
                config = config_class.from_settings(settings_item)
            except ValueError:
                continue
            unmet = []
            for requirement in config.requirements:
                try:
                    unmet_requirement = requirement.check(config, self._logger)
                except Exception:
                    self._logger.debug("Error checking the requirement %r", requirement, exc_info=True)
                    continue
                if unmet_requirement is not None:
                    unmet.append(unmet_requirement)
            if unmet:
                outcomes.append(RequirementsCheckOutcome(settings_list, config.index_id, type_field_name, unmet))

        return outcomes

    def check_saved_settings_items(self, settings: Settings) -> list[RequirementsCheckOutcome]:
        """Check the requirements of the saved settings items of every settings list.

        Args:
            settings (Settings): The settings of the plugin.

        Returns:
            list[RequirementsCheckOutcome]: The outcomes of the requirements checks for the saved settings items
                with requirements that the system doesn't meet.

        """
        return [
            outcome
            for settings_list in CHECKED_SETTINGS_LISTS
            for outcome in self.check_settings_items(settings_list, getattr(settings, settings_list))
        ]
