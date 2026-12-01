from __future__ import annotations

from typing import TYPE_CHECKING

from typing_extensions import assert_never

from octoprint_enclosure.outputs import (
    ColorOutput,
    ColorSetpoint,
    OutputError,
    OutputSetState,
    PwmOutput,
    PwmSetpoint,
    SwitchOutput,
    SwitchSetpoint,
    ThermostatOutput,
    ThermostatSetpoint,
)
from octoprint_enclosure.utils import MeasurementType, Rgb, format_hex_color, parse_float, parse_gcode_params

if TYPE_CHECKING:
    import logging

    from octoprint.printer import PrinterInterface

    from octoprint_enclosure.engine import ControlLoop
    from octoprint_enclosure.outputs import Outputs
    from octoprint_enclosure.plugin_context import PluginContext
    from octoprint_enclosure.settings import Settings


class EncHandler:
    """Handles the ENC G-code commands."""

    _settings: Settings
    _printer: PrinterInterface
    _outputs: Outputs
    _control_loop: ControlLoop
    _logger: logging.Logger

    def __init__(self, plugin_context: PluginContext) -> None:
        """Create the handler.

        Args:
            plugin_context (PluginContext): The plugin context.

        """
        self._settings = plugin_context.settings
        self._printer = plugin_context.printer
        self._outputs = plugin_context.outputs
        self._control_loop = plugin_context.control_loop
        self._logger = plugin_context.logger.getChild("EncHandler")

    def handle(self, gcode_line: str) -> None:
        """Run a G-code line, if it is an ENC command.

        Args:
            gcode_line (str): The G-code line.

        """
        if not gcode_line.strip().startswith("ENC"):
            return

        if not self._settings.gcode_control:
            self._logger.warning("Can't run ENC command %s: ENC commands are not enabled", gcode_line)
            return

        self._logger.info("Received ENC command: %s", gcode_line)
        params = parse_gcode_params(gcode_line)

        pause_print_until_target = False

        try:
            index_id = int(params["O"])
            output = self._outputs.get(index_id)

            # Read the parameters of the type of the output
            if isinstance(output, SwitchOutput):
                value = int(params["S"])
                if value not in (0, 1):
                    self._logger.warning("Can't run ENC command %s: S must be 0 or 1, not %s", gcode_line, value)
                    return
                on = value == 1
                set_state, setpoint = (OutputSetState.ON, SwitchSetpoint()) if on else (OutputSetState.OFF, None)
                value_text = "on" if on else "off"
            elif isinstance(output, PwmOutput):
                duty_cycle = int(params["S"])
                set_state, setpoint, value_text = OutputSetState.ON, PwmSetpoint(duty_cycle), f"{duty_cycle}%"
            elif isinstance(output, ColorOutput):
                color = Rgb(*(int(params[letter]) for letter in "RGB"))
                set_state, setpoint, value_text = OutputSetState.ON, ColorSetpoint(color), format_hex_color(color)
            elif isinstance(output, ThermostatOutput):
                value = parse_float(params["S"])

                wait = int(params.get("W", "0"))
                if wait not in (0, 1):
                    self._logger.warning("Can't run ENC command %s: W must be 0 or 1, not %s", gcode_line, wait)
                    return
                pause_print_until_target = wait == 1

                # S0 turns the thermostat off, in every unit
                if value == 0:
                    set_state, setpoint, value_text = OutputSetState.OFF, None, "off"
                else:
                    temperature_unit = self._settings.temperature_unit
                    if output.config.temp_ctr_type.measurement_type is MeasurementType.TEMPERATURE:
                        target, symbol = temperature_unit.to_celsius(value), temperature_unit.symbol
                    else:
                        target, symbol = value, "%"
                    set_state, setpoint, value_text = OutputSetState.ON, ThermostatSetpoint(target), f"{value}{symbol}"
            else:
                assert_never(output)
        except (OutputError, ValueError) as error:
            self._logger.warning("Can't run ENC command %s: %s", gcode_line, error)
            return

        # Pause the print if needed
        print_must_be_paused = pause_print_until_target and self._printer.is_printing()
        if print_must_be_paused:
            self._printer.pause_print()
            self._logger.info("Paused the print: waiting for output %s to reach its target", index_id)

        # Control the output
        self._control_loop.control_output(
            index_id,
            set_state,
            setpoint,
            origin="ENC",
            resume_print_at_target=print_must_be_paused,
        )

        # Print the command reply
        self._printer.log_lines(f"Setting output {index_id} to {value_text}")
