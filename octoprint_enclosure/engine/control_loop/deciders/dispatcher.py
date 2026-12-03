from __future__ import annotations

import contextlib
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import octoprint.util
from octoprint.events import Events

from octoprint_enclosure.automations import (
    Automation,
    AutomationError,
    ConditionsState,
    GpioEdgeEvent,
    OctoprintEvent,
    ReadingEvent,
)
from octoprint_enclosure.engine.control_loop.messages import (
    ControlOutput,
    NewReading,
    RunRuleReactions,
    SensorFailed,
    SetAutomationEnabled,
    SettingsLoaded,
    Started,
    SwitchOnOffCycleOutput,
    Tick,
    UpdateUi,
)
from octoprint_enclosure.inputs import Reading, SensorInputError
from octoprint_enclosure.notifications import NotificationType

from .filament_runout import FilamentRunoutDecider
from .on_off_cycle import OnOffCycleDecider
from .output_control import OutputControl
from .pwm_temperature_linked import PwmTemperatureLinkedDecider
from .rule import RuleDecider
from .thermostat import ThermostatDecider

if TYPE_CHECKING:
    import logging
    from collections.abc import Callable

    from octoprint.printer import PrinterInterface

    from octoprint_enclosure.actions import Actions
    from octoprint_enclosure.automations import AutomationEvent, Automations
    from octoprint_enclosure.engine.control_loop.messages import Message
    from octoprint_enclosure.engine.control_loop.thermostats import Thermostats
    from octoprint_enclosure.engine.output_executor import OutputExecutor
    from octoprint_enclosure.engine.scheduler import Scheduler
    from octoprint_enclosure.frontend import Frontend
    from octoprint_enclosure.inputs import GpioInputs, SensorPoller, Sensors
    from octoprint_enclosure.integrations import Mqtt
    from octoprint_enclosure.notifications import Notifications
    from octoprint_enclosure.outputs import Outputs
    from octoprint_enclosure.settings import Settings

    from .base import Decider


class Dispatcher:
    """Passes each message of the Control Loop to the deciders.

    Each message of the Control Loop is handled here, on the Control Loop thread. This is the only place that says
    what is decided for each message, and in which order.
    """

    _sensors: Sensors
    _sensor_poller: SensorPoller
    _automations: Automations
    _output_executor: OutputExecutor
    _notifications: Notifications
    _mqtt: Mqtt
    _printer: PrinterInterface
    _frontend: Frontend
    _settings: Settings
    _thermostats: Thermostats
    _logger: logging.Logger

    _conditions_state: ConditionsState
    """The current state of the things that the automation conditions check."""

    _output_control: OutputControl
    _thermostat_decider: ThermostatDecider
    _pwm_temperature_linked_decider: PwmTemperatureLinkedDecider
    _on_off_cycle_decider: OnOffCycleDecider
    _filament_runout_decider: FilamentRunoutDecider
    _rule_decider: RuleDecider
    _deciders: tuple[Decider, ...]
    """The deciders, in the order in which they decide."""

    _handlers: dict[type, Callable[[Any], None]]
    """The methods that handle the control loop messages and the automation events, by their type."""

    def __init__(
        self,
        sensors: Sensors,
        gpio_inputs: GpioInputs,
        sensor_poller: SensorPoller,
        outputs: Outputs,
        actions: Actions,
        automations: Automations,
        output_executor: OutputExecutor,
        scheduler: Scheduler,
        notifications: Notifications,
        mqtt: Mqtt,
        printer: PrinterInterface,
        frontend: Frontend,
        settings: Settings,
        thermostats: Thermostats,
        put: Callable[[Message | AutomationEvent], object],
        logger: logging.Logger,
    ) -> None:
        """Create the dispatcher and the deciders.

        Args:
            sensors (Sensors): The sensors.
            gpio_inputs (GpioInputs): The GPIO inputs.
            sensor_poller (SensorPoller): The poller of the sensors.
            outputs (Outputs): The outputs.
            actions (Actions): The actions.
            automations (Automations): The automations.
            output_executor (OutputExecutor): The executor of the commands to the outputs.
            scheduler (Scheduler): The scheduler.
            notifications (Notifications): The notifications.
            mqtt (Mqtt): The MQTT broker.
            printer (PrinterInterface): The OctoPrint printer interface.
            frontend (Frontend): The frontend handler.
            settings (Settings): The plugin settings.
            thermostats (Thermostats): The thermostats.
            put (Callable[[Message | AutomationEvent], object]): The function that queues a message or an automation
                event for the Control Loop.
            logger (logging.Logger): The logger to write to.

        """
        self._sensors = sensors
        self._sensor_poller = sensor_poller
        self._automations = automations
        self._output_executor = output_executor
        self._notifications = notifications
        self._mqtt = mqtt
        self._printer = printer
        self._frontend = frontend
        self._settings = settings
        self._thermostats = thermostats
        self._logger = logger.getChild("Dispatcher")

        self._conditions_state = ConditionsState()

        self._thermostat_decider = ThermostatDecider(
            sensor_poller,
            output_executor,
            printer,
            thermostats,
            self._get_child_logger(ThermostatDecider),
        )
        self._output_control = OutputControl(
            outputs,
            output_executor,
            thermostats,
            self._thermostat_decider,
            self._get_child_logger(OutputControl),
        )
        self._pwm_temperature_linked_decider = PwmTemperatureLinkedDecider(
            automations,
            self._output_control,
            self._get_child_logger(PwmTemperatureLinkedDecider),
        )
        self._on_off_cycle_decider = OnOffCycleDecider(
            automations,
            scheduler,
            self._output_control,
            put,
            self._get_child_logger(OnOffCycleDecider),
        )
        self._filament_runout_decider = FilamentRunoutDecider(
            gpio_inputs,
            actions,
            automations,
            notifications,
            printer,
            self._get_child_logger(FilamentRunoutDecider),
        )
        self._rule_decider = RuleDecider(
            sensors,
            gpio_inputs,
            actions,
            automations,
            scheduler,
            notifications,
            settings,
            self._output_control,
            put,
            self._get_child_logger(RuleDecider),
        )
        self._deciders = (
            self._thermostat_decider,
            self._pwm_temperature_linked_decider,
            self._on_off_cycle_decider,
            self._filament_runout_decider,
            self._rule_decider,
        )

        self._handlers = {
            Started: self._handle_started,
            NewReading: self._handle_new_reading,
            SensorFailed: self._handle_sensor_failed,
            SettingsLoaded: self._handle_settings_loaded,
            GpioEdgeEvent: self._handle_automation_event,
            OctoprintEvent: self._handle_octoprint_event,
            Tick: self._handle_tick,
            ControlOutput: self._handle_control_output,
            SetAutomationEnabled: self._handle_set_automation_enabled,
            RunRuleReactions: self._handle_run_rule_reactions,
            SwitchOnOffCycleOutput: self._handle_switch_on_off_cycle_output,
            UpdateUi: self._handle_update_ui,
        }

    def handle(self, message: Message | AutomationEvent) -> None:
        """Take the decisions regarding a control loop message or an automation event.

        Args:
            message (Message | AutomationEvent): The message to the Control Loop thread, or the automation event,
                e.g. an edge on a GPIO input or an event of OctoPrint.

        """
        handler = self._handlers.get(type(message))
        if handler is None:
            self._logger.error("No handler for %s", message)
            return

        handler(message)

    def _handle_started(self, _message: Started) -> None:
        self._thermostats.load()

        self._conditions_state.print_job_running = bool(self._printer.is_printing() or self._printer.is_paused())
        self._decide()

        self._rule_decider.apply_gpio_input_levels(self._conditions_state)

    def _handle_new_reading(self, message: NewReading) -> None:
        # Get the reading of the sensor
        try:
            reading = self._sensor_poller.get_reading(message.sensor_id)
        except SensorInputError:
            reading = Reading()

        # Pass the reading to the deciders
        self._handle_automation_event(ReadingEvent(message.sensor_id, reading))

        # Update readings in the UI
        self._frontend.update_inputs()

        # Publish the reading on MQTT
        if reading.temperature is not None or reading.humidity is not None:
            with contextlib.suppress(SensorInputError):
                label = self._sensors.get(message.sensor_id).config.label
                temperature_unit = self._settings.temperature_unit
                temperature = (
                    None if reading.temperature is None else temperature_unit.from_celsius(reading.temperature)
                )
                self._mqtt.publish_sensor_reading(label, temperature, reading.humidity)

    def _handle_sensor_failed(self, message: SensorFailed) -> None:
        self._rule_decider.notify_sensor_failure(message.sensor_id)

    def _handle_settings_loaded(self, _message: SettingsLoaded) -> None:
        self._thermostats.load()
        self._decide()
        self._output_executor.update_ui_outputs()

    def _handle_octoprint_event(self, event: OctoprintEvent) -> None:
        # Update the conditions state
        previous_state = replace(self._conditions_state)
        if event.name == Events.PRINT_STARTED:
            self._conditions_state.print_job_running = True
        elif event.name in (
            Events.PRINT_DONE,
            Events.PRINT_CANCELLED,
            Events.PRINT_FAILED,
            Events.DISCONNECTED,
            Events.ERROR,
        ):
            self._conditions_state.print_job_running = False

        # Decide again if the state changed
        if self._conditions_state != previous_state:
            self._logger.info(
                "Print job %s (%s)",
                "started" if self._conditions_state.print_job_running else "ended",
                event.name,
            )
            self._decide()

        # Pass the event to the deciders
        self._handle_automation_event(event)

        # Notify the end of the print
        if event.name == Events.PRINT_DONE and event.payload is not None:
            file_name = Path(event.payload["path"]).name
            elapsed_time = octoprint.util.get_formatted_timedelta(timedelta(seconds=event.payload["time"]))
            self._notifications.send(
                NotificationType.PRINT_FINISH,
                f"Print job finished: {file_name} printed in {elapsed_time}",
            )

    def _handle_tick(self, _message: Tick) -> None:
        self._decide()

    def _handle_control_output(self, message: ControlOutput) -> None:
        try:
            self._output_control.control(message.index_id, message.set_state, message.setpoint, message.origin)
            if message.resume_print_at_target:
                self._thermostat_decider.wait_for_target(message.index_id)
        finally:
            if message.done is not None:
                self._output_executor.run_after_commands(message.done.set)

    def _handle_set_automation_enabled(self, message: SetAutomationEnabled) -> None:
        try:
            automation = self._automations.get(message.index_id, Automation)
        except AutomationError as error:
            self._logger.debug("Can't enable or disable automation %s: %s", message.index_id, error)
        else:
            automation.enabled = message.enabled
            self._logger.info("Automation %s %s", message.index_id, "enabled" if message.enabled else "disabled")
            self._frontend.update_automations()
        finally:
            if message.done is not None:
                message.done.set()
        self._decide()

    def _handle_run_rule_reactions(self, message: RunRuleReactions) -> None:
        self._rule_decider.run_reactions(message, self._conditions_state)

    def _handle_switch_on_off_cycle_output(self, message: SwitchOnOffCycleOutput) -> None:
        self._on_off_cycle_decider.switch_output(message, self._conditions_state)

    def _handle_update_ui(self, _message: UpdateUi) -> None:
        self._frontend.update_inputs()
        self._frontend.update_automations()
        self._output_executor.update_ui_outputs()

    def _decide(self) -> None:
        readings = self._sensor_poller.get_readings()

        for decider in self._deciders:
            try:
                decider.decide(readings, self._conditions_state)
            except Exception:
                self._logger.exception("Error in %s while deciding", type(decider).__name__)

    def _handle_automation_event(self, event: AutomationEvent) -> None:
        for decider in self._deciders:
            try:
                decider.handle_automation_event(event, self._conditions_state)
            except Exception:
                self._logger.exception("Error in %s while handling %s", type(decider).__name__, event)

    def _get_child_logger(self, child_class: type) -> logging.Logger:
        return self._logger.getChild(child_class.__name__)
