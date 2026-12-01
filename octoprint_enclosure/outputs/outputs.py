from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar, overload

from typing_extensions import override

from octoprint_enclosure.config import SensorInputId
from octoprint_enclosure.inputs import SensorInputError

from .base import Output, OutputError
from .config import OutputConfig
from .registry import OUTPUTS
from .setpoint import Setpoint
from .thermostat import ThermostatDeviceType, ThermostatOutput

if TYPE_CHECKING:
    import logging
    from collections.abc import Iterable

    from octoprint_enclosure.hardware import GpioBackend, I2cBackend
    from octoprint_enclosure.inputs import Sensors

    from .registry import AnyOutput

_OutputT = TypeVar("_OutputT", bound=Output)


class _InvalidOutput(Output[OutputConfig, Setpoint]):
    """An invalid output."""

    config_class = OutputConfig
    setpoint_class = Setpoint

    reason: str
    """Why the output is invalid."""

    def __init__(
        self,
        reason: str,
        config: OutputConfig,
        gpio: GpioBackend,
        i2c: I2cBackend,
        logger: logging.Logger,
    ) -> None:
        super().__init__(config, gpio, i2c, logger)
        self.reason = reason

    @override
    def _is_on(self) -> bool:
        raise OutputError(self.reason)

    @override
    def turn_off(self) -> None:
        raise OutputError(self.reason)


class Outputs:
    """The outputs that drive a device."""

    _gpio: GpioBackend
    """The GPIO backend."""

    _i2c: I2cBackend
    """The I2C backend."""

    _sensors: Sensors
    """The sensors of the inputs."""

    _logger: logging.Logger

    _outputs: dict[int, AnyOutput | _InvalidOutput]
    """The output with each id."""

    def __init__(self, gpio: GpioBackend, i2c: I2cBackend, sensors: Sensors, logger: logging.Logger) -> None:
        """Create the outputs, with none until some settings are loaded.

        Args:
            gpio (GpioBackend): The GPIO backend, with the API of RPi.GPIO.
            i2c (I2cBackend): The I2C backend, with the API of smbus2.
            sensors (Sensors): The sensors of the inputs.
            logger (logging.Logger): The logger to write to.

        """
        self._gpio = gpio
        self._i2c = i2c
        self._sensors = sensors
        self._logger = logger.getChild("Outputs")
        self._outputs = {}

    def load(self, outputs_settings: Iterable[dict]) -> None:
        """Load some outputs from their settings.

        An output whose settings didn't change is kept as it is, with its state and the hardware it drives.
        An output that is gone, or whose settings changed, is turned off and stopped, and its claimed pins are
        released unless another output claims them. A new or changed output is set up.

        Args:
            outputs_settings (Iterable[dict]): The settings of the outputs.

        """
        outputs_before = self._outputs
        outputs: dict[int, AnyOutput | _InvalidOutput] = {}

        # Create new outputs
        for output_settings in outputs_settings:
            try:
                output_config = OutputConfig.from_settings(output_settings)
            except ValueError as error:
                self._logger.warning("Invalid settings for an output: %s", error)
                continue

            output_class = OUTPUTS[output_config.output_type]
            outputs[output_config.index_id] = self._create_output(output_class, output_config, output_settings)

        # Turn off and stop the outputs that are gone or changed, and release the GPIO pins no output claims
        still_claimed_pins = {pin for output in outputs.values() for pin in output.claimed_pins}
        for index_id, output in outputs_before.items():
            if outputs.get(index_id) is output:
                continue

            try:
                output.turn_off()
            except OutputError as error:
                self._logger.debug("Can't turn off output %s: %s", index_id, error)
            except Exception:
                self._logger.exception("Error turning off output %s", index_id)
            else:
                self._logger.info("Output %s turned off by settings change", index_id)

            self._release_hardware(index_id, output, still_claimed_pins)

        # Set up the outputs that are new or changed
        for index_id, output in list(outputs.items()):
            if outputs_before.get(index_id) is output:
                continue

            try:
                output.setup()
            except Exception as error:
                self._logger.exception("Error setting up output %s", index_id)
                outputs[index_id] = _InvalidOutput(
                    f"Can't set up the output: {error}",
                    output.config,
                    self._gpio,
                    self._i2c,
                    self._get_output_logger(_InvalidOutput, index_id),
                )
                still_claimed_pins = {pin for other in outputs.values() for pin in other.claimed_pins}
                self._release_hardware(index_id, output, still_claimed_pins)

        self._outputs = outputs

        # Log a warning for each link of an output to a sensor input that doesn't exist
        self._check_links()

        # Make the readings of the dummy sensors follow the thermostats linked to them
        self._link_dummy_sensors()

    @overload
    def get(self, index_id: int) -> AnyOutput: ...

    @overload
    def get(self, index_id: int, output_class: type[_OutputT]) -> _OutputT: ...

    def get(self, index_id: int, output_class: type[Output] | None = None) -> Output:
        """Get a valid output.

        Args:
            index_id (int): The id of the output.
            output_class (type[Output] | None): The class the output must be an instance of, or None for any class.

        Returns:
            Output: The output.

        Raises:
            OutputError: If no output has that id, or it is invalid, or it isn't of that class.

        """
        output = self._outputs.get(index_id)

        if isinstance(output, _InvalidOutput):
            raise OutputError(output.reason)
        if output is not None and (output_class is None or isinstance(output, output_class)):
            return output

        msg = "No output has that id" if output is None else "The output is of another type"
        raise OutputError(msg)

    @overload
    def get_all(self) -> list[AnyOutput]: ...

    @overload
    def get_all(self, output_class: type[_OutputT]) -> list[_OutputT]: ...

    def get_all(self, output_class: type[Output] | None = None) -> list[Output]:
        """Get the valid outputs.

        Args:
            output_class (type[Output] | None): The class the outputs must be an instance of, or None for any class.

        Returns:
            list[Output]: The outputs.

        """
        return [
            output
            for output in self._outputs.values()
            if not isinstance(output, _InvalidOutput) and (output_class is None or isinstance(output, output_class))
        ]

    def get_ids(self) -> set[int]:
        """Get the ids of the outputs.

        Returns:
            set[int]: The id of each output.

        """
        return set(self._outputs)

    def get_setpoint_classes(self) -> dict[int, type[Setpoint]]:
        """Get the classes of the setpoints of the valid outputs.

        Returns:
            dict[int, type[Setpoint]]: The class of the setpoint of each valid output, by the id of the output.

        """
        return {
            index_id: output.setpoint_class
            for index_id, output in self._outputs.items()
            if not isinstance(output, _InvalidOutput)
        }

    def _create_output(
        self,
        output_class: type[_OutputT],
        output_config: OutputConfig,
        output_settings: dict,
    ) -> _OutputT | _InvalidOutput:
        try:
            config = output_class.config_class.from_settings(output_settings)
        except ValueError as error:
            return self._create_invalid_output(output_config, f"Invalid settings: {error}")

        # An output whose settings didn't change is kept, with its state and the hardware it drives
        output = self._outputs.get(output_config.index_id)
        if isinstance(output, output_class) and output.config == config:
            output.config = config
            return output

        logger = self._get_output_logger(output_class, output_config.index_id)
        return output_class(config, self._gpio, self._i2c, logger)

    def _create_invalid_output(self, output_config: OutputConfig, reason: str) -> _InvalidOutput:
        logger = self._get_output_logger(_InvalidOutput, output_config.index_id)
        logger.warning("%s", reason)
        return _InvalidOutput(reason, output_config, self._gpio, self._i2c, logger)

    def _release_hardware(self, index_id: int, output: Output, still_claimed_pins: set[int]) -> None:
        try:
            output.release()
            for pin in output.claimed_pins - still_claimed_pins:
                self._gpio.cleanup(pin)
        except Exception:
            self._logger.exception("Error releasing the hardware of output %s", index_id)

    def _check_links(self) -> None:
        sensor_ids = self._sensors.get_ids()

        for index_id, output in self._outputs.items():
            for sensor_id in output.config.get_linked_ids(SensorInputId):
                if sensor_id not in sensor_ids:
                    self._logger.warning(
                        "Output %s is linked to sensor input %s, which doesn't exist",
                        index_id,
                        sensor_id,
                    )

    def _link_dummy_sensors(self) -> None:
        # Unlink every dummy sensor
        for sensor_id in self._sensors.get_ids():
            try:
                dummy = self._sensors.get_dummy(sensor_id)
            except SensorInputError:
                continue

            dummy.is_heater_on = lambda: False
            dummy.is_cooler_on = lambda: False
            dummy.is_dehumidifier_on = lambda: False

        # Link each thermostat to its dummy sensor
        for thermostat in self.get_all(ThermostatOutput):
            try:
                dummy = self._sensors.get_dummy(thermostat.config.linked_temp_sensor)
            except SensorInputError:
                continue

            if thermostat.config.temp_ctr_type is ThermostatDeviceType.HEATER:
                dummy.is_heater_on = thermostat.is_on
            elif thermostat.config.temp_ctr_type is ThermostatDeviceType.COOLER:
                dummy.is_cooler_on = thermostat.is_on
            elif thermostat.config.temp_ctr_type is ThermostatDeviceType.DEHUMIDIFIER:
                dummy.is_dehumidifier_on = thermostat.is_on

    def _get_output_logger(self, output_class: type[Output], index_id: int) -> logging.Logger:
        return self._logger.getChild(f"{output_class.__name__}.{index_id}")
