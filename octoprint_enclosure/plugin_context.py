from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import logging

    from octoprint.printer import PrinterInterface

    from octoprint_enclosure.actions import Actions
    from octoprint_enclosure.automations import Automations
    from octoprint_enclosure.engine import ControlLoop, OutputExecutor, RequirementChecker, Scheduler, SensorTester
    from octoprint_enclosure.frontend import Frontend
    from octoprint_enclosure.hardware import GpioBackend, I2cBackend
    from octoprint_enclosure.inputs import GpioInputs, SensorPoller, Sensors
    from octoprint_enclosure.integrations import Mqtt
    from octoprint_enclosure.notifications import Notifications
    from octoprint_enclosure.outputs import Outputs
    from octoprint_enclosure.settings import Settings


@dataclass(frozen=True)
class PluginContext:
    """Everything a plugin's component needs to do its work."""

    # Plugin general components
    identifier: str
    basefolder: str
    development_mode: bool
    logger: logging.Logger
    settings: Settings
    frontend: Frontend

    # OctoPrint interfaces
    printer: PrinterInterface

    # Hardware
    gpio: GpioBackend
    i2c: I2cBackend

    # Inputs, outputs, actions and automations
    sensors: Sensors
    gpio_inputs: GpioInputs
    outputs: Outputs
    actions: Actions
    automations: Automations

    # Threads
    sensor_poller: SensorPoller
    scheduler: Scheduler
    output_executor: OutputExecutor
    control_loop: ControlLoop
    sensor_tester: SensorTester

    # Requirements
    requirement_checker: RequirementChecker

    # Notifications
    notifications: Notifications

    # Integrations
    mqtt: Mqtt
