from __future__ import annotations

import threading
from typing import TYPE_CHECKING, TypeVar

from typing_extensions import override

from octoprint_enclosure.inputs.config import InputType

from .base import Sensor, SensorError, SensorInputConfig, SensorInputError
from .dummy import DummySensor
from .registry import SENSORS

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable

    from octoprint_enclosure.hardware import GpioBackend

    from .base import Reading

_SensorT = TypeVar("_SensorT", bound=Sensor)


class _InvalidSensor(Sensor[SensorInputConfig]):
    """An invalid sensor."""

    config_class = SensorInputConfig

    reason: str
    """Why the sensor is invalid."""

    def __init__(self, reason: str, config: SensorInputConfig, gpio: GpioBackend, logger: logging.Logger) -> None:
        super().__init__(config, gpio, logger)
        self.reason = reason

    @override
    def read(self) -> Reading:
        raise SensorError(self.reason)


class Sensors:
    """The sensors of the inputs."""

    config_class = SensorInputConfig
    """The dataclass of the configuration shared by all the sensor inputs."""

    variant_classes = SENSORS
    """The class implementing each type of sensor."""

    _gpio: GpioBackend
    """The GPIO backend."""

    _logger: logging.Logger

    _dummy: bool
    """Whether every sensor is replaced by the dummy sensor."""

    _sensors: dict[int, Sensor]
    """The sensor of each input, by the id of the input."""

    _lock: threading.Lock
    """Held by every access to the sensors."""

    def __init__(self, gpio: GpioBackend, logger: logging.Logger, *, dummy: bool) -> None:
        """Create the sensors of the inputs, with none until some settings are loaded.

        Args:
            gpio (GpioBackend): The GPIO backend, with the API of RPi.GPIO.
            logger (logging.Logger): The logger to write to.
            dummy (bool): Whether every sensor is replaced by the dummy sensor.

        """
        self._gpio = gpio
        self._logger = logger.getChild("Sensors")
        self._dummy = dummy
        self._sensors = {}
        self._lock = threading.Lock()

    def load(self, inputs_settings: Iterable[dict]) -> None:
        """Load the sensors of some inputs from their settings.

        An input whose settings didn't change keeps its sensor as it is, with its state.

        Args:
            inputs_settings (Iterable[dict]): The settings of the inputs.

        """
        sensors: dict[int, Sensor] = {}

        for input_settings in inputs_settings:
            if input_settings.get("input_type") != InputType.SENSOR.value:
                continue

            try:
                input_config = SensorInputConfig.from_settings(input_settings)
            except ValueError as error:
                self._logger.warning("Invalid settings for a sensor input: %s", error)
                continue

            sensor_class = DummySensor if self._dummy else SENSORS[input_config.temp_sensor_type]
            sensors[input_config.index_id] = self._create_sensor(sensor_class, input_config, input_settings)

        with self._lock:
            self._sensors = sensors

    def get_all(self) -> list[Sensor]:
        """Get the valid sensors of the inputs.

        Returns:
            list[Sensor]: The sensors.

        """
        with self._lock:
            return [sensor for sensor in self._sensors.values() if not isinstance(sensor, _InvalidSensor)]

    def get_ids(self) -> set[int]:
        """Get the ids of the sensor inputs.

        Returns:
            set[int]: The id of each sensor input.

        """
        with self._lock:
            return set(self._sensors)

    def get(self, index_id: int) -> Sensor:
        """Get the valid sensor of an input.

        Args:
            index_id (int): The id of the input.

        Returns:
            Sensor: The sensor of the input.

        Raises:
            SensorInputError: If no sensor input has that id, or it is invalid.

        """
        with self._lock:
            sensor = self._sensors.get(index_id)

        if isinstance(sensor, _InvalidSensor):
            raise SensorInputError(sensor.reason)
        if sensor is not None:
            return sensor

        msg = "No sensor input has that id"
        raise SensorInputError(msg)

    def get_dummy(self, index_id: int) -> DummySensor:
        """Get the valid dummy sensor of an input.

        Args:
            index_id (int): The id of the input.

        Returns:
            DummySensor: The dummy sensor of the input.

        Raises:
            SensorInputError: If no sensor input has that id, or it is invalid, or it has no dummy sensor.

        """
        sensor = self.get(index_id)
        if isinstance(sensor, DummySensor):
            return sensor

        msg = "The sensor input has no dummy sensor"
        raise SensorInputError(msg)

    def create_unloaded(self, input_settings: dict) -> Sensor:
        """Create the sensor of an input from its settings, without loading it.

        Args:
            input_settings (dict): The settings of the input.

        Returns:
            Sensor: A new sensor, apart from the loaded ones: call its setup() before reading it.

        Raises:
            ValueError: If the input is not a sensor input, or its settings are not valid.

        """
        if input_settings.get("input_type") != InputType.SENSOR.value:
            msg = "the input is not a sensor input"
            raise ValueError(msg)

        input_config = SensorInputConfig.from_settings(input_settings)
        sensor_class = DummySensor if self._dummy else SENSORS[input_config.temp_sensor_type]
        sensor_config = sensor_class.config_class.from_settings(input_settings)
        return sensor_class(sensor_config, self._gpio, self._get_sensor_logger(sensor_class, input_config.index_id))

    def setup_pins(self) -> None:
        """Set up the pins of the sensors."""
        for sensor in self.get_all():
            try:
                sensor.setup()
            except Exception:
                self._logger.exception("Error setting up the pins of sensor %s", sensor.config.index_id)

    def release_pins(self) -> None:
        """Release the pins of the sensors."""
        for pin in dict.fromkeys(pin for sensor in self.get_all() for pin in sensor.claimed_pins):
            try:
                self._gpio.cleanup(pin)
            except Exception:
                self._logger.exception("Error releasing pin %s", pin)

    def _create_sensor(
        self,
        sensor_class: type[_SensorT],
        input_config: SensorInputConfig,
        input_settings: dict,
    ) -> _SensorT | _InvalidSensor:
        try:
            sensor_config = sensor_class.config_class.from_settings(input_settings)
        except ValueError as error:
            return self._create_invalid_sensor(input_config, f"Invalid settings: {error}")

        # An input whose settings didn't change keeps its sensor, with its state
        sensor = self._sensors.get(input_config.index_id)
        if isinstance(sensor, sensor_class) and sensor.config == sensor_config:
            sensor.config = sensor_config
            return sensor

        logger = self._get_sensor_logger(sensor_class, input_config.index_id)
        return sensor_class(sensor_config, self._gpio, logger)

    def _create_invalid_sensor(self, input_config: SensorInputConfig, reason: str) -> _InvalidSensor:
        logger = self._get_sensor_logger(_InvalidSensor, input_config.index_id)
        logger.warning("%s", reason)
        return _InvalidSensor(reason, input_config, self._gpio, logger)

    def _get_sensor_logger(self, sensor_class: type[Sensor], index_id: int) -> logging.Logger:
        return self._logger.getChild(f"{sensor_class.__name__}.{index_id}")
