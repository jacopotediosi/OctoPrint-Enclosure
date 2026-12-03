from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from octoprint.access.permissions import Permissions

from octoprint_enclosure.api import (
    AutomationResponse,
    InputResponse,
    OutputResponse,
    SensorTestOutcomeResponse,
    SettingsItemIdResponse,
)
from octoprint_enclosure.permissions import PluginPermission

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable, Mapping

    from octoprint.access.permissions import OctoPrintPermission
    from octoprint.plugin.core import PluginManager
    from typing_extensions import Literal

    from octoprint_enclosure.api.responses import SettingsItemResponse
    from octoprint_enclosure.automations import Automations
    from octoprint_enclosure.engine.requirement_checker import RequirementsCheckOutcome
    from octoprint_enclosure.inputs import GpioInputs, Reading, SensorPoller, Sensors
    from octoprint_enclosure.outputs import Outputs, Thermostat


class Frontend:
    """The plugin's frontend handler."""

    _plugin_manager: PluginManager
    _plugin_identifier: str
    _sensors: Sensors
    _gpio_inputs: GpioInputs
    _sensor_poller: SensorPoller
    _outputs: Outputs
    _automations: Automations
    _logger: logging.Logger

    _thermostats: Mapping[int, Thermostat]
    """The thermostats, by the id of their output."""

    def __init__(
        self,
        plugin_manager: PluginManager,
        plugin_identifier: str,
        sensors: Sensors,
        gpio_inputs: GpioInputs,
        sensor_poller: SensorPoller,
        outputs: Outputs,
        automations: Automations,
        logger: logging.Logger,
    ) -> None:
        """Create the frontend handler.

        Args:
            plugin_manager (PluginManager): The OctoPrint plugin manager.
            plugin_identifier (str): The identifier the messages are sent under.
            sensors (Sensors): The sensors.
            gpio_inputs (GpioInputs): The GPIO inputs.
            sensor_poller (SensorPoller): The poller of the sensors.
            outputs (Outputs): The outputs.
            automations (Automations): The automations.
            logger (logging.Logger): The logger to write to.

        """
        self._plugin_manager = plugin_manager
        self._plugin_identifier = plugin_identifier
        self._sensors = sensors
        self._gpio_inputs = gpio_inputs
        self._sensor_poller = sensor_poller
        self._outputs = outputs
        self._automations = automations
        self._logger = logger.getChild("Frontend")

        self._thermostats = {}

    def set_thermostats(self, thermostats: Mapping[int, Thermostat]) -> None:
        """Set the thermostats the outputs are sent with.

        Args:
            thermostats (Mapping[int, Thermostat]): The thermostats, by the id of their output.

        """
        self._thermostats = thermostats

    def update_inputs(self) -> None:
        """Update the inputs."""
        readings = self._sensor_poller.get_readings()
        inputs = InputResponse.from_inputs(self._sensors, self._gpio_inputs, readings)
        self._send_settings_items("inputs", inputs)

    def update_outputs(self) -> None:
        """Update the outputs."""
        outputs = OutputResponse.from_outputs(self._outputs, self._thermostats)
        self._send_settings_items("outputs", outputs)

    def update_automations(self) -> None:
        """Update the automations."""
        self._send_settings_items("automations", AutomationResponse.from_automations(self._automations))

    def update_unmet_requirements(self, requirements_check_outcomes: Iterable[RequirementsCheckOutcome]) -> None:
        """Update the saved settings items with unmet requirements.

        Args:
            requirements_check_outcomes (Iterable[RequirementsCheckOutcome]): The outcomes of the requirements checks
                for the saved settings items.

        """
        settings_item_ids = [
            SettingsItemIdResponse(
                settings_list=requirements_check_outcome.settings_list,
                id=requirements_check_outcome.index_id,
            )
            for requirements_check_outcome in requirements_check_outcomes
            if requirements_check_outcome.unmet
        ]
        self._send(
            {"unmet_requirements": [asdict(settings_item_id) for settings_item_id in settings_item_ids]},
            PluginPermission.STATUS,
        )

    def show_message(self, message: str, message_type: Literal["success", "error"]) -> None:
        """Show a popup message."""
        self._send({"is_msg": True, "msg": message, "msg_type": message_type}, PluginPermission.STATUS)

    def show_sensor_test(self, test_id: str, reading: Reading | None, error: str | None) -> None:
        """Show the outcome of a sensor test to the users who can change the settings."""
        outcome = SensorTestOutcomeResponse.from_outcome(test_id, reading, error)
        self._send({"sensor_test": asdict(outcome)}, Permissions.SETTINGS)

    def _send_settings_items(self, key: str, settings_items: Iterable[SettingsItemResponse]) -> None:
        sorted_settings_items = sorted(settings_items, key=lambda settings_item: settings_item.id)
        self._send({key: [asdict(settings_item) for settings_item in sorted_settings_items]}, PluginPermission.STATUS)

    def _send(self, data: dict, permission: PluginPermission | OctoPrintPermission) -> None:
        octoprint_permission = permission.to_octoprint() if isinstance(permission, PluginPermission) else permission
        try:
            self._plugin_manager.send_plugin_message(
                self._plugin_identifier,
                data,
                permissions=[octoprint_permission],
            )
        except Exception:
            self._logger.exception("Error sending a message to the UI")
