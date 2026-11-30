from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING

from octoprint_enclosure.inputs.sensors.base import PinSensorConfig, SensorError, SensorInputError

if TYPE_CHECKING:
    import logging

    from octoprint_enclosure.frontend import Frontend
    from octoprint_enclosure.hardware import GpioBackend
    from octoprint_enclosure.inputs import GpioInputs, Reading, SensorPoller, Sensors
    from octoprint_enclosure.inputs.sensors.base import Sensor
    from octoprint_enclosure.outputs import Outputs


class SensorTestRefusedError(Exception):
    """Raised when a sensor test can't start, with the problems found as arguments."""


class SensorTester:
    """Tests sensors with the settings it receives: reads each one once, on a thread of its own."""

    _sensors: Sensors
    _sensor_poller: SensorPoller
    _gpio_inputs: GpioInputs
    _outputs: Outputs
    _frontend: Frontend
    _gpio: GpioBackend
    _logger: logging.Logger

    _test_lock: threading.Lock
    """Held while a test runs."""

    def __init__(
        self,
        sensors: Sensors,
        sensor_poller: SensorPoller,
        gpio_inputs: GpioInputs,
        outputs: Outputs,
        frontend: Frontend,
        gpio: GpioBackend,
        logger: logging.Logger,
    ) -> None:
        """Set up the sensor tester.

        Args:
            sensors (Sensors): The temperature sensors.
            sensor_poller (SensorPoller): The poller of the temperature sensors.
            gpio_inputs (GpioInputs): The GPIO inputs.
            outputs (Outputs): The outputs.
            frontend (Frontend): The frontend handler.
            gpio (GpioBackend): The GPIO backend, with the API of RPi.GPIO.
            logger (logging.Logger): The logger to write to.

        """
        self._sensors = sensors
        self._sensor_poller = sensor_poller
        self._gpio_inputs = gpio_inputs
        self._outputs = outputs
        self._frontend = frontend
        self._gpio = gpio
        self._logger = logger.getChild("SensorTester")

        self._test_lock = threading.Lock()

    def start(self, input_settings: dict) -> str:
        """Start testing the sensor of an input: read it once in the background, then show the outcome in the frontend.

        Args:
            input_settings (dict): The settings of the input to test with.

        Returns:
            str: The id of the test, which the outcome shown in the frontend carries.

        Raises:
            ValueError: If the input has no temperature sensor, or its settings are not valid.
            SensorTestRefusedError: If a test is already running, or the sensor uses a GPIO pin of another input or of
                an output.

        """
        sensor = self._sensors.create_unloaded(input_settings)

        if isinstance(sensor.config, PinSensorConfig):
            index_id = sensor.config.index_id
            pin = sensor.config.gpio_pin

            # Refuse the GPIO pin of the input itself while it is saved as another type of input
            input_ids = self._get_ids_of_inputs_using_pin(pin)
            if index_id in input_ids and index_id not in self._sensors.get_ids():
                msg = (
                    f"GPIO {pin} is used by input {index_id}, which is saved as another type of input: save it as "
                    "a temperature sensor first"
                )
                raise SensorTestRefusedError(msg)

            # Refuse a GPIO pin used by another input or by an output, except by sensors that can share it
            sensors_sharing_pin_ids = {
                loaded_sensor.config.index_id
                for loaded_sensor in self._sensors.get_all()
                if sensor.can_share_pin and type(loaded_sensor) is type(sensor)
            }
            pin_users = [
                f"input {input_id}"
                for input_id in input_ids
                if input_id != index_id and input_id not in sensors_sharing_pin_ids
            ]
            pin_users += [f"output {output_id}" for output_id in self._get_ids_of_outputs_using_pin(pin)]
            if pin_users:
                msg = f"GPIO pins used by other inputs or outputs: {pin} ({', '.join(pin_users)})"
                raise SensorTestRefusedError(msg)

        # Run one test at a time
        if not self._test_lock.acquire(blocking=False):
            msg = "A sensor test is already running"
            raise SensorTestRefusedError(msg)

        test_id = str(uuid.uuid4())
        thread = threading.Thread(target=self._run_test, args=(test_id, sensor), name="EnclosureSensorTest")
        thread.daemon = True
        try:
            thread.start()
        except Exception:
            self._test_lock.release()
            raise
        return test_id

    def _get_ids_of_inputs_using_pin(self, pin: int) -> list[int]:
        # GPIO inputs
        input_ids = [
            gpio_input.config.index_id
            for gpio_input in self._gpio_inputs.get_all()
            if gpio_input.config.gpio_pin == pin
        ]
        # Sensors
        input_ids += [
            sensor.config.index_id
            for sensor in self._sensors.get_all()
            if isinstance(sensor.config, PinSensorConfig) and sensor.config.gpio_pin == pin
        ]

        return input_ids

    def _get_ids_of_outputs_using_pin(self, pin: int) -> list[int]:
        return [output.config.index_id for output in self._outputs.get_all() if pin in output.gpio_pins]

    def _run_test(self, test_id: str, sensor: Sensor) -> None:
        index_id = sensor.config.index_id
        reading: Reading | None = None
        error: Exception | None = None

        try:
            # Use the already loaded sensor, if the settings match those of the test
            try:
                loaded_sensor = self._sensors.get(index_id)
            except SensorInputError:
                loaded_sensor = None
            uses_loaded_sensor = loaded_sensor is not None and loaded_sensor.config == sensor.config
            if uses_loaded_sensor:
                sensor = loaded_sensor

            # Read the sensor
            try:
                with self._sensor_poller.pause(index_id):
                    try:
                        if not uses_loaded_sensor:
                            sensor.setup()
                        reading = sensor.read()
                    finally:
                        if not uses_loaded_sensor:
                            self._release_pins(sensor)
            except Exception as read_error:  # noqa: BLE001 - the error is the outcome of the test
                error = read_error

            # Log and send the outcome to the frontend
            if error is None:
                self._logger.info("Tested the sensor of input %s: %s", index_id, reading)
            else:
                self._logger.info(
                    "Tested the sensor of input %s, which can't be read: %s",
                    index_id,
                    error,
                    exc_info=None if isinstance(error, SensorError) else error,
                )
            self._frontend.show_sensor_test(test_id, reading, None if error is None else str(error) or repr(error))
        except Exception:
            self._logger.exception("Error testing the sensor of input %s", index_id)
        finally:
            self._test_lock.release()

    def _release_pins(self, sensor: Sensor) -> None:
        try:
            for pin in sensor.gpio_pins:
                # Leave the pin to the inputs of another type and to the outputs that use it
                other_input_ids = set(self._get_ids_of_inputs_using_pin(pin)) - self._sensors.get_ids()
                if other_input_ids or self._get_ids_of_outputs_using_pin(pin):
                    continue

                # Set up the pin again for the loaded sensors that use it, or release it if none does
                loaded_sensors = [
                    loaded_sensor for loaded_sensor in self._sensors.get_all() if pin in loaded_sensor.gpio_pins
                ]
                for loaded_sensor in loaded_sensors:
                    loaded_sensor.setup()
                if not loaded_sensors:
                    self._gpio.cleanup(pin)
        except Exception:
            self._logger.exception("Error releasing the pins of the sensor test of input %s", sensor.config.index_id)
