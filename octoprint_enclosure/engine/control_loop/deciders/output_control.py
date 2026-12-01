from __future__ import annotations

import logging
from dataclasses import fields
from typing import TYPE_CHECKING

from octoprint_enclosure.outputs import (
    OutputError,
    OutputSetpointConfig,
    OutputSetState,
    ThermostatOutput,
    ThermostatSetpoint,
)

if TYPE_CHECKING:
    from octoprint_enclosure.engine.control_loop.thermostats import Thermostats
    from octoprint_enclosure.engine.output_executor import OutputExecutor
    from octoprint_enclosure.outputs import Outputs, Setpoint

    from .thermostat import ThermostatDecider


class OutputControl:
    """Turns the outputs on and off, each with the setpoint of its type."""

    _outputs: Outputs
    _output_executor: OutputExecutor
    _thermostats: Thermostats
    _thermostat_decider: ThermostatDecider
    _logger: logging.Logger

    def __init__(
        self,
        outputs: Outputs,
        output_executor: OutputExecutor,
        thermostats: Thermostats,
        thermostat_decider: ThermostatDecider,
        logger: logging.Logger,
    ) -> None:
        """Create the control of the outputs.

        Args:
            outputs (Outputs): The outputs.
            output_executor (OutputExecutor): The executor of the commands to the outputs.
            thermostats (Thermostats): The thermostats.
            thermostat_decider (ThermostatDecider): The decider regarding the thermostats.
            logger (logging.Logger): The logger to write to.

        """
        self._outputs = outputs
        self._output_executor = output_executor
        self._thermostats = thermostats
        self._thermostat_decider = thermostat_decider
        self._logger = logger

    def control(
        self,
        index_id: int,
        set_state: OutputSetState,
        setpoint: Setpoint | OutputSetpointConfig | None,
        origin: str,
        *,
        log_level: int = logging.INFO,
    ) -> bool:
        """Turn an output on or off, or toggle it.

        Args:
            index_id (int): The id of the output.
            set_state (OutputSetState): What to do with the output.
            setpoint (Setpoint | OutputSetpointConfig | None): The setpoint the output is turned on to, or an
                OutputSetpointConfig to read it from; None if it is turned off.
            origin (str): Who asks for it, e.g. "API", "automation 40", etc.
            log_level (int): The level at which the change of the output is logged.

        Returns:
            bool: Whether the output can be controlled: False if no output has that id or it is invalid, or if it
                is a thermostat turned on without a target.

        """
        try:
            output = self._outputs.get(index_id)
        except OutputError:
            return False

        # Read the setpoint of the output from the setpoint fields of an automation
        if isinstance(setpoint, OutputSetpointConfig):
            setpoint_class = output.setpoint_class
            setpoint_values = {field.name: getattr(setpoint, field.name) for field in fields(setpoint_class)}
            setpoint = None if set_state is OutputSetState.OFF else setpoint_class(**setpoint_values)

        if isinstance(output, ThermostatOutput):
            thermostat = self._thermostats.get(index_id)
            if thermostat is None:
                return False

            if set_state is OutputSetState.OFF or (set_state is OutputSetState.TOGGLE and thermostat.is_on()):
                self._thermostat_decider.set_target(index_id, None, origin, log_level=log_level)
            elif isinstance(setpoint, ThermostatSetpoint):
                self._thermostat_decider.set_target(index_id, setpoint.target, origin, log_level=log_level)
            else:
                return False
        else:
            self._output_executor.control(index_id, set_state, setpoint, origin=origin, log_level=log_level)

        return True
