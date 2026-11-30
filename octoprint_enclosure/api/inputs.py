from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, ClassVar

from flask import jsonify, make_response

from octoprint_enclosure.engine import SensorTestRefusedError
from octoprint_enclosure.inputs import GpioInputError, InputType, PullResistor, Reading, SensorInputError
from octoprint_enclosure.inputs.sensors.base import SensorType
from octoprint_enclosure.permissions import PluginPermission

from .base import BaseApi
from .bodies import Body
from .responses import ItemResponse, error_response, item_response, list_response
from .routes import route

if TYPE_CHECKING:
    from collections.abc import Mapping

    from flask import Response

    from octoprint_enclosure.engine import SensorTester
    from octoprint_enclosure.inputs import GpioInputs, SensorPoller, Sensors
    from octoprint_enclosure.inputs.gpio.gpio_input import GpioInput
    from octoprint_enclosure.inputs.sensors.base import Sensor
    from octoprint_enclosure.plugin_context import PluginContext

_SENSOR_INPUT_COMMON_SETTINGS_EXAMPLE = {
    "index_id": 1,
    "label": "Enclosure",
    "input_type": InputType.TEMPERATURE_SENSOR.value,
    "temp_sensor_navbar": True,
    "show_graph_temp": False,
    "show_graph_humidity": False,
}
"""The settings that every input with a temperature sensor has, for the examples of the OpenAPI documentation."""


@dataclass(frozen=True)
class InputResponse(ItemResponse):
    """An input, and its state."""

    @classmethod
    def from_inputs(
        cls,
        sensors: Sensors,
        gpio_inputs: GpioInputs,
        readings: Mapping[int, Reading],
    ) -> list[InputResponse]:
        """Describe every input, reading the pins of the GPIO inputs.

        Args:
            sensors (Sensors): The temperature sensors.
            gpio_inputs (GpioInputs): The GPIO inputs.
            readings (Mapping[int, Reading]): The last reading of each sensor, by the id of its input.

        Returns:
            list[InputResponse]: The inputs with their state, each as the response of its type.

        """
        inputs: list[InputResponse] = [
            SensorInputResponse.from_sensor(sensor, readings.get(sensor.config.index_id, Reading()))
            for sensor in sensors.get_all()
        ]
        inputs += [GpioInputResponse.from_gpio_input(gpio_input) for gpio_input in gpio_inputs.get_all()]
        return inputs


@dataclass(frozen=True)
class SensorInputResponse(InputResponse):
    """An input with a temperature sensor, and its last reading."""

    type: str = field(metadata={"enum": [InputType.TEMPERATURE_SENSOR.value]})

    temperature: float | None = field(metadata={"examples": [21.5]})
    """The temperature in Celsius, or null if the sensor has none."""

    humidity: float | None = field(metadata={"examples": [40.2]})
    """The relative humidity in percent, or null if the sensor has none."""

    air_quality: float | None
    """The air quality index, or null if the sensor has none."""

    @classmethod
    def from_sensor(cls, sensor: Sensor, reading: Reading) -> SensorInputResponse:
        """Describe an input with a temperature sensor.

        Args:
            sensor (Sensor): The sensor of the input.
            reading (Reading): The last reading of the sensor.

        Returns:
            SensorInputResponse: The input, with its last reading.

        """
        config = sensor.config
        return cls(
            id=config.index_id,
            type=config.input_type.value,
            label=config.label,
            temperature=reading.temperature,
            humidity=reading.humidity,
            air_quality=reading.airquality,
        )


@dataclass(frozen=True)
class GpioInputResponse(InputResponse):
    """An input on a GPIO pin, and its state."""

    type: str = field(metadata={"enum": [InputType.GPIO.value]})

    active: bool | None
    """Whether the input is active, or null if its pin can't be read."""

    @classmethod
    def from_gpio_input(cls, gpio_input: GpioInput) -> GpioInputResponse:
        """Describe an input on a GPIO pin, reading its pin.

        Args:
            gpio_input (GpioInput): The input.

        Returns:
            GpioInputResponse: The input, with its state.

        """
        config = gpio_input.config
        return cls(
            id=config.index_id,
            type=config.input_type.value,
            label=config.label,
            active=gpio_input.is_active(),
        )


@dataclass(frozen=True)
class SensorTestBody(Body):
    """The input whose sensor to test."""

    examples: ClassVar[dict] = {
        "Test a DHT22 sensor on GPIO 4": {
            "settings": {
                **_SENSOR_INPUT_COMMON_SETTINGS_EXAMPLE,
                "temp_sensor_type": SensorType.DHT22.value,
                "gpio_pin": 4,
                "input_pull_resistor": PullResistor.UP.value,
            },
        },
        "Test a BME280 sensor at the I2C address 0x76": {
            "settings": {
                **_SENSOR_INPUT_COMMON_SETTINGS_EXAMPLE,
                "temp_sensor_type": SensorType.BME280.value,
                "temp_sensor_i2cbus": 1,
                "temp_sensor_address": "0x76",
            },
        },
        "Test a DS18B20 sensor": {
            "settings": {
                **_SENSOR_INPUT_COMMON_SETTINGS_EXAMPLE,
                "temp_sensor_type": SensorType.DS18B20.value,
                "gpio_pin": 4,
                "input_pull_resistor": PullResistor.OFF.value,
                "ds18b20_serial": "28-0123456789ab",
            },
        },
        "Test the CPU sensor of the Raspberry Pi": {
            "settings": {**_SENSOR_INPUT_COMMON_SETTINGS_EXAMPLE, "temp_sensor_type": SensorType.RPI_CPU.value},
        },
    }

    settings: dict = field(
        metadata={
            "properties": {
                "index_id": {"type": "integer"},
                "label": {"type": "string"},
                "input_type": {"const": InputType.TEMPERATURE_SENSOR.value},
                "temp_sensor_type": {"enum": [sensor_type.value for sensor_type in SensorType]},
                "temp_sensor_navbar": {"type": "boolean"},
                "show_graph_temp": {"type": "boolean"},
                "show_graph_humidity": {"type": "boolean"},
            },
            "required": [
                "index_id",
                "label",
                "input_type",
                "temp_sensor_type",
                "temp_sensor_navbar",
                "show_graph_temp",
                "show_graph_humidity",
            ],
        },
    )
    """The settings of the input to test the sensor with: an item of `plugins.enclosure.rpi_inputs` in
    the OctoPrint settings (`GET /api/settings`). The other fields depend on `temp_sensor_type`."""


@dataclass(frozen=True)
class SensorTestResponse:
    """A sensor test that started."""

    test_id: str = field(metadata={"format": "uuid", "examples": ["3f2b9c1e-8d4a-4f6b-9e0c-7a5d2b1f8e6c"]})
    """The id of the test that started."""


@dataclass(frozen=True)
class SensorTestOutcomeResponse:
    """The outcome of a sensor test."""

    test_id: str = field(metadata={"format": "uuid"})
    """The id of the test."""

    temperature: float | None = field(metadata={"examples": [21.5]})
    """The temperature in Celsius, or null if the sensor has none or couldn't be read."""

    humidity: float | None = field(metadata={"examples": [40.2]})
    """The relative humidity in percent, or null if the sensor has none or couldn't be read."""

    air_quality: float | None
    """The air quality index, or null if the sensor has none or couldn't be read."""

    error: str | None
    """Why the sensor couldn't be read, or null if it was read."""

    @classmethod
    def from_outcome(cls, test_id: str, reading: Reading | None, error: str | None) -> SensorTestOutcomeResponse:
        """Describe the outcome of a sensor test.

        Args:
            test_id (str): The id of the test.
            reading (Reading | None): The values read, or None if the sensor couldn't be read.
            error (str | None): Why the sensor couldn't be read, or None if it was read.

        Returns:
            SensorTestOutcomeResponse: The sensor test outcome.

        """
        reading = reading or Reading()
        return cls(
            test_id=test_id,
            temperature=reading.temperature,
            humidity=reading.humidity,
            air_quality=reading.airquality,
            error=error,
        )


class InputsApi(BaseApi):
    """The HTTP API of the inputs."""

    _sensors: Sensors
    _gpio_inputs: GpioInputs
    _sensor_poller: SensorPoller
    _sensor_tester: SensorTester

    def __init__(self, plugin_context: PluginContext) -> None:
        """Set up the API.

        Args:
            plugin_context (PluginContext): The plugin context.

        """
        super().__init__(plugin_context)
        self._sensors = plugin_context.sensors
        self._gpio_inputs = plugin_context.gpio_inputs
        self._sensor_poller = plugin_context.sensor_poller
        self._sensor_tester = plugin_context.sensor_tester

    @route("GET", "/inputs", permission=PluginPermission.STATUS, responses={200: [InputResponse]})
    def get_inputs(self) -> Response:
        """List the inputs, ordered by id, with their state."""
        readings = self._sensor_poller.get_readings()
        return list_response(InputResponse.from_inputs(self._sensors, self._gpio_inputs, readings))

    @route(
        "GET",
        "/inputs/<int:input_id>",
        permission=PluginPermission.STATUS,
        responses={200: InputResponse},
        errors={404: "No input is set up with that id."},
    )
    def get_input(self, input_id: int) -> Response:
        """Get an input, with its state."""
        try:
            sensor = self._sensors.get(input_id)
        except SensorInputError:
            pass
        else:
            reading = self._sensor_poller.get_readings().get(input_id, Reading())
            return item_response(SensorInputResponse.from_sensor(sensor, reading))

        try:
            gpio_input = self._gpio_inputs.get(input_id)
        except GpioInputError:
            return error_response(404, f"No input is set up with id {input_id}.")

        return item_response(GpioInputResponse.from_gpio_input(gpio_input))

    @route(
        "POST",
        "/inputs/sensor-test",
        permission=PluginPermission.SENSORS_TEST,
        body=SensorTestBody,
        responses={202: SensorTestResponse},
        errors={
            409: "A sensor test is already running, or the sensor uses a GPIO pin of another input or of an output.",
            422: "The body is not a JSON object, or its attributes are unknown, missing or not valid, or the settings "
            "are not valid for an input with a temperature sensor.",
        },
    )
    def test_sensor(self, body: SensorTestBody) -> Response:
        """Test the sensor of an input.

        The sensor is read once, in the background, with the settings received in the request body.
        The outcome arrives as the push message `sensor_test`, with the id of the test. One test runs at a time.
        """  # noqa: DOC201 - the OpenAPI documentation is built from this docstring
        try:
            test_id = self._sensor_tester.start(body.settings)
        except ValueError as error:
            return error_response(422, f"Invalid settings: {error}.")
        except SensorTestRefusedError as error:
            return error_response(409, *(f"{message}." for message in error.args))

        return make_response(jsonify(asdict(SensorTestResponse(test_id))), 202)
