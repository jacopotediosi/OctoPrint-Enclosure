from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from octoprint_enclosure.utils import TemperatureUnit

if TYPE_CHECKING:
    from octoprint.plugin import PluginSettings


class Settings:
    """The plugin settings."""

    def __init__(self, plugin_settings: PluginSettings) -> None:
        """Create the plugin settings.

        Args:
            plugin_settings (PluginSettings): The OctoPrint settings accessor of this plugin.

        """
        self._plugin_settings = plugin_settings
        self.write_lock = threading.RLock()

    def save(self) -> None:
        """Write the settings changed so far to disk."""
        with self.write_lock:
            self._plugin_settings.save()

    ##########
    ### Inputs
    ##########

    @property
    def rpi_inputs(self) -> list[dict]:
        """The configured inputs."""
        return self._plugin_settings.get(["rpi_inputs"])

    @rpi_inputs.setter
    def rpi_inputs(self, value: list[dict]) -> None:
        with self.write_lock:
            self._plugin_settings.set(["rpi_inputs"], value)

    ##########
    ### Outputs
    ##########

    @property
    def rpi_outputs(self) -> list[dict]:
        """The configured outputs."""
        return self._plugin_settings.get(["rpi_outputs"])

    @rpi_outputs.setter
    def rpi_outputs(self, value: list[dict]) -> None:
        with self.write_lock:
            self._plugin_settings.set(["rpi_outputs"], value)

    ##########
    ### Actions
    ##########

    @property
    def actions(self) -> list[dict]:
        """The configured actions, such as G-code and shell scripts."""
        return self._plugin_settings.get(["actions"])

    ##########
    ### Automations
    ##########

    @property
    def automations(self) -> list[dict]:
        """The configured automations."""
        return self._plugin_settings.get(["automations"])

    @automations.setter
    def automations(self, value: list[dict]) -> None:
        with self.write_lock:
            self._plugin_settings.set(["automations"], value)

    def set_automation_enabled(self, index_id: int, *, enabled: bool) -> bool:
        """Enable or disable an automation, and write it to disk.

        Args:
            index_id (int): The id of the automation.
            enabled (bool): Whether the automation is enabled.

        Returns:
            bool: Whether an automation has that id.

        """
        with self.write_lock:
            automations = self.automations
            automation = next(
                (automation for automation in automations if automation.get("index_id") == index_id),
                None,
            )
            if automation is None:
                return False
            automation["enabled"] = enabled
            self.automations = automations
            self.save()
        return True

    ##########
    ### Temperature unit
    ##########

    @property
    def temperature_unit(self) -> TemperatureUnit:
        """The unit the temperatures are shown and entered in."""
        try:
            return TemperatureUnit(self._plugin_settings.get(["temperature_unit"]))
        except ValueError:
            return TemperatureUnit.CELSIUS

    ##########
    ### G-code commands
    ##########

    @property
    def gcode_control(self) -> bool:
        """Whether the outputs can be controlled through the ENC G-code command."""
        return bool(self._plugin_settings.get_boolean(["gcode_control"]))

    ##########
    ### Notifications
    ##########

    def is_notification_enabled(self, notification_type: str) -> bool:
        """Tell whether a type of notification is enabled.

        Args:
            notification_type (str): The type of notification.

        Returns:
            bool: Whether the notifications of that type are enabled.

        """
        notifications = self._plugin_settings.get(["notifications"]) or []
        return any(notification.get(notification_type) for notification in notifications)

    @property
    def notification_provider(self) -> str:
        """The service the notifications are sent through."""
        return self._plugin_settings.get(["notification_provider"]) or ""

    @property
    def notification_api_key(self) -> str:
        """The IFTTT API key."""
        return self._plugin_settings.get(["notification_api_key"]) or ""

    @property
    def notification_event_name(self) -> str:
        """The IFTTT event the notifications trigger."""
        return self._plugin_settings.get(["notification_event_name"]) or ""

    ##########
    ### Development
    ##########

    @property
    def development_mode(self) -> bool:
        """Whether the plugin runs in development mode."""
        return bool(self._plugin_settings.get_boolean(["development_mode"]))
