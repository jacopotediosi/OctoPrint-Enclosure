from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from typing_extensions import override

from octoprint_enclosure.automations import PwmTemperatureLinkedAutomation, ReadingEvent
from octoprint_enclosure.outputs import OutputSetState, PwmSetpoint

from .base import Decider

if TYPE_CHECKING:
    from collections.abc import Mapping

    from octoprint_enclosure.automations import AutomationEvent, Automations, ConditionsState
    from octoprint_enclosure.inputs import Reading

    from .output_control import OutputControl


class PwmTemperatureLinkedDecider(Decider):
    """Takes the decisions regarding the PWM outputs linked to a temperature.

    Each automation sets the duty cycle of a PWM output based on a temperature read by a sensor.
    """

    _automations: Automations
    _output_control: OutputControl
    _logger: logging.Logger

    def __init__(self, automations: Automations, output_control: OutputControl, logger: logging.Logger) -> None:
        """Create the decider regarding the PWM linked to temperature automations.

        Args:
            automations (Automations): The automations.
            output_control (OutputControl): The control of the outputs.
            logger (logging.Logger): The logger to write to.

        """
        self._automations = automations
        self._output_control = output_control
        self._logger = logger

    @override
    def decide(self, readings: Mapping[int, Reading], conditions_state: ConditionsState) -> None:
        self._set_duty_cycles(readings, None, conditions_state)

    @override
    def handle_automation_event(self, event: AutomationEvent, conditions_state: ConditionsState) -> None:
        if isinstance(event, ReadingEvent):
            self._set_duty_cycles({event.index_id: event.reading}, event.index_id, conditions_state)

    def _set_duty_cycles(
        self,
        readings: Mapping[int, Reading],
        sensor_id: int | None,
        conditions_state: ConditionsState,
    ) -> None:
        for automation in self._automations.get_enabled(PwmTemperatureLinkedAutomation):
            # An automation drives the PWM only while its conditions are satisfied
            if not automation.conditions_satisfied(conditions_state):
                if automation.is_running:
                    self._stop_and_turn_off(automation)
                continue

            # Skip the automations that are not linked to the sensor with the new reading
            if sensor_id is not None and automation.config.linked_temp_sensor != sensor_id:
                continue

            # Get the automation output
            output_id = automation.config.output

            # Get the reading of the linked sensor
            linked_reading = readings.get(automation.config.linked_temp_sensor)
            temperature = None if linked_reading is None else linked_reading.temperature

            # Calculate the new duty cycle
            duty_cycle = automation.get_duty_cycle(temperature)

            # Write the new duty cycle to the output
            index_id = automation.config.index_id
            if not automation.is_running:
                self._logger.info("Automation %s started controlling output %s", index_id, output_id)
            self._output_control.control(
                output_id,
                OutputSetState.ON,
                PwmSetpoint(duty_cycle),
                f"automation {index_id}",
                log_level=logging.DEBUG,
            )
            automation.start()

    def _stop_and_turn_off(self, automation: PwmTemperatureLinkedAutomation) -> None:
        index_id = automation.config.index_id
        output_id = automation.config.output

        self._logger.info("Automation %s stopped controlling output %s: turning it off", index_id, output_id)
        self._output_control.control(
            output_id,
            OutputSetState.OFF,
            None,
            f"automation {index_id}",
            log_level=logging.DEBUG,
        )
        automation.stop()
