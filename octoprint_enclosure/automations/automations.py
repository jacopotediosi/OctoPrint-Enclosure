from __future__ import annotations

from typing import TYPE_CHECKING, Any, TypeVar

from octoprint_enclosure.config import ActionId, GpioInputId, OutputId, SensorInputId

from .base import Automation, AutomationConfig, AutomationError
from .registry import AUTOMATIONS
from .triggers import GpioInputTrigger

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable, Mapping

    from octoprint_enclosure.actions import Actions
    from octoprint_enclosure.inputs import Edge, GpioInputs, Sensors
    from octoprint_enclosure.outputs import Outputs, Setpoint

    from .events import AutomationEvent

_AutomationT = TypeVar("_AutomationT", bound=Automation)


class _InvalidAutomation(Automation[AutomationConfig]):
    """An invalid automation."""

    config_class = AutomationConfig

    reason: str
    """Why the automation is invalid."""

    def __init__(self, config: AutomationConfig, reason: str, logger: logging.Logger) -> None:
        super().__init__(config, logger)
        self.reason = reason


class Automations:
    """The automations."""

    _logger: logging.Logger

    _automations: dict[int, Automation]
    """The automation with each id."""

    def __init__(self, logger: logging.Logger) -> None:
        """Create the automations, with none until some settings are loaded.

        Args:
            logger (logging.Logger): The logger to write to.

        """
        self._logger = logger.getChild("Automations")
        self._automations = {}

    def load(self, automations_settings: Iterable[dict], outputs: Outputs) -> None:
        """Load some automations from their settings.

        An automation whose settings didn't change is kept as it is, with its state.

        Args:
            automations_settings (Iterable[dict]): The settings of the automations.
            outputs (Outputs): The outputs, already loaded.

        """
        setpoint_classes = outputs.get_setpoint_classes()
        automations: dict[int, Automation] = {}

        for automation_settings in automations_settings:
            try:
                automation_config = AutomationConfig.from_settings(automation_settings)
            except ValueError as error:
                self._logger.warning("Invalid settings for an automation: %s", error)
                continue

            automations[automation_config.index_id] = self._create_automation(
                AUTOMATIONS[automation_config.automation_type],
                automation_config,
                automation_settings,
                setpoint_classes,
            )

        self._automations = automations

    def check_links(self, sensors: Sensors, gpio_inputs: GpioInputs, outputs: Outputs, actions: Actions) -> None:
        """Check the links of the automations to the other settings items, and log a warning for each missing one.

        Args:
            sensors (Sensors): The sensors.
            gpio_inputs (GpioInputs): The GPIO inputs.
            outputs (Outputs): The outputs.
            actions (Actions): The actions.

        """
        # The name and the known ids of the settings items of each type an automation can be linked to
        known_ids: dict[Any, tuple[str, set[int]]] = {
            SensorInputId: ("sensor input", sensors.get_ids()),
            GpioInputId: ("GPIO input", gpio_inputs.get_ids()),
            OutputId: ("output", outputs.get_ids()),
            ActionId: ("action", actions.get_ids()),
        }

        for index_id, automation in self._automations.items():
            for id_type, (name, ids) in known_ids.items():
                linked_ids = {
                    linked_id for config in automation.configs for linked_id in config.get_linked_ids(id_type)
                }
                for linked_id in sorted(linked_ids - ids):
                    self._logger.warning(
                        "Automation %s is linked to %s %s, which doesn't exist",
                        index_id,
                        name,
                        linked_id,
                    )

    def get(self, index_id: int, automation_class: type[_AutomationT]) -> _AutomationT:
        """Get a valid automation, enabled or not.

        Args:
            index_id (int): The id of the automation.
            automation_class (type[_AutomationT]): The class the automation must be an instance of.

        Returns:
            _AutomationT: The automation.

        Raises:
            AutomationError: If no automation has that id, or it is invalid, or it isn't of that class.

        """
        automation = self._automations.get(index_id)

        if isinstance(automation, _InvalidAutomation):
            raise AutomationError(automation.reason)
        if isinstance(automation, automation_class):
            return automation

        msg = "No automation has that id" if automation is None else "The automation is of another type"
        raise AutomationError(msg)

    def get_all(self, automation_class: type[_AutomationT]) -> list[_AutomationT]:
        """Get the valid automations having a certain class, enabled or not.

        Args:
            automation_class (type[_AutomationT]): The class the automations must be an instance of.

        Returns:
            list[_AutomationT]: The automations.

        """
        return [
            automation
            for automation in self._automations.values()
            if not isinstance(automation, _InvalidAutomation) and isinstance(automation, automation_class)
        ]

    def get_enabled(self, automation_class: type[_AutomationT]) -> list[_AutomationT]:
        """Get the valid and enabled automations having a certain class.

        Args:
            automation_class (type[_AutomationT]): The class the automations must be an instance of.

        Returns:
            list[_AutomationT]: The enabled automations.

        """
        return [automation for automation in self.get_all(automation_class) if automation.enabled]

    def get_triggered(self, event: AutomationEvent, automation_class: type[_AutomationT]) -> list[_AutomationT]:
        """Get the valid and enabled automations having a certain class whose trigger fires on an event.

        Args:
            event (AutomationEvent): What happened.
            automation_class (type[_AutomationT]): The class the automations must be an instance of.

        Returns:
            list[_AutomationT]: The automations.

        """
        return [
            automation
            for automation in self.get_enabled(automation_class)
            if automation.trigger is not None and automation.trigger.fires_on(event)
        ]

    def get_gpio_input_edges(self) -> dict[int, set[Edge]]:
        """Get the edges of the GPIO inputs on which the triggers of the automations fire.

        Returns:
            dict[int, set[Edge]]: The edges of each input, by the id of the input.

        """
        input_edges: dict[int, set[Edge]] = {}
        for automation in self._automations.values():
            trigger = automation.trigger
            if isinstance(trigger, GpioInputTrigger):
                input_edges.setdefault(trigger.config.input, set()).add(trigger.config.edge)
        return input_edges

    def _create_automation(
        self,
        automation_class: type[_AutomationT],
        automation_config: AutomationConfig,
        automation_settings: dict,
        setpoint_classes: Mapping[int, type[Setpoint]],
    ) -> _AutomationT | _InvalidAutomation:
        index_id = automation_config.index_id
        try:
            automation = automation_class.from_settings(
                automation_settings,
                self._get_automation_logger(automation_class, index_id),
                setpoint_classes,
            )
        except ValueError as error:
            return self._create_invalid_automation(automation_config, f"Invalid settings: {error}")

        # An automation whose settings didn't change is kept, with its state
        old_automation = self._automations.get(index_id)
        if isinstance(old_automation, automation_class) and old_automation.has_same_config(automation):
            old_automation.config = automation.config
            old_automation.enabled = automation.enabled
            return old_automation

        return automation

    def _create_invalid_automation(self, automation_config: AutomationConfig, reason: str) -> _InvalidAutomation:
        logger = self._get_automation_logger(_InvalidAutomation, automation_config.index_id)
        logger.warning("%s", reason)
        return _InvalidAutomation(automation_config, reason, logger)

    def _get_automation_logger(self, automation_class: type[Automation], index_id: int) -> logging.Logger:
        return self._logger.getChild(f"{automation_class.__name__}.{index_id}")
