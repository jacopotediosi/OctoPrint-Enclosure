from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Generic, TypeVar

from typing_extensions import override

from octoprint_enclosure.config import HexInt, config_field
from octoprint_enclosure.inputs.config import InputConfig, PullResistor
from octoprint_enclosure.requirements import (
    GpioMemoryRequirement,
    I2cBusRequirement,
    OneWireRequirement,
)
from octoprint_enclosure.utils import N_, LabeledEnum, LabeledValue

if TYPE_CHECKING:
    import logging

    from octoprint_enclosure.hardware import GpioBackend
    from octoprint_enclosure.utils import MeasurementType


##########
### All sensors
##########


@dataclass(frozen=True)
class Reading:
    """A reading of a sensor."""

    temperature: float | None = None
    """The temperature, in Celsius."""

    humidity: float | None = None
    """The relative humidity, in percent."""

    air_quality: float | None = None
    """The air quality index."""

    def __post_init__(self) -> None:
        """Round the values to one decimal."""
        for name in ("temperature", "humidity", "air_quality"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, round(float(value), 1))


class SensorError(Exception):
    """Raised when a sensor can't be read, with the reason as message."""


class SensorInputError(Exception):
    """Raised when a sensor input can't be used, with the reason as message."""


class SensorType(LabeledEnum):
    """The type of a sensor."""

    AHT10 = LabeledValue(value="aht10", label="AHT10")
    AM2302 = LabeledValue(value="2302", label="AM2302")
    AM2320 = LabeledValue(value="am2320", label="AM2320")
    BME280 = LabeledValue(value="bme280", label="BME280")
    BME680 = LabeledValue(value="bme680", label="BME680")
    CPU = LabeledValue(value="cpu", label="CPU")
    DHT11 = LabeledValue(value="11", label="DHT11")
    DHT20 = LabeledValue(value="20", label="DHT20")
    DHT22 = LabeledValue(value="22", label="DHT22")
    DS18B20 = LabeledValue(value="18b20", label="DS18B20")
    MAX31855 = LabeledValue(value="max31855", label="MAX31855")
    MCP9808 = LabeledValue(value="mcp9808", label="MCP9808")
    RAW_I2C_HUMIDITY = LabeledValue(value="hum_raw_i2c", label=N_("Raw I2C (humidity first)"))
    RAW_I2C_TEMPERATURE = LabeledValue(value="temp_raw_i2c", label=N_("Raw I2C (temperature first)"))
    SI7021 = LabeledValue(value="si7021", label="SI7021")
    TMP102 = LabeledValue(value="tmp102", label="TMP102")


@dataclass(frozen=True)
class SensorInputConfig(InputConfig):
    """The configuration shared by all the sensor inputs."""

    variant_field_name = "temp_sensor_type"

    temp_sensor_type: SensorType = config_field(label=N_("Sensor Type"), in_summary=True)
    """The type of the sensor."""

    temp_sensor_navbar: bool = config_field(default=True, label=N_("Show in navbar"), compare=False)
    """Whether the sensor input is shown in the navbar."""

    show_graph_temp: bool = config_field(
        default=False,
        label=N_("Show temperature in OctoPrint graph"),
        help_text=N_(
            "Requires a graph plugin like "
            '<a href="https://github.com/jneilliii/OctoPrint-PlotlyTempGraph" target="_blank">PlotlyTempGraph</a>.',
        ),
        compare=False,
    )
    """Whether the temperature is shown in the temperature graph."""

    show_graph_humidity: bool = config_field(
        default=False,
        label=N_("Show humidity in OctoPrint graph"),
        help_text=N_(
            "Requires a graph plugin like "
            '<a href="https://github.com/jneilliii/OctoPrint-PlotlyTempGraph" target="_blank">PlotlyTempGraph</a>.',
        ),
        compare=False,
    )
    """Whether the humidity is shown in the temperature graph."""


_ConfigT = TypeVar("_ConfigT", bound=SensorInputConfig)


class Sensor(ABC, Generic[_ConfigT]):
    """A sensor, generic over the type of its configuration."""

    config_class: type[_ConfigT]
    """The dataclass of the configuration, whose fields are named like the keys of the settings of the input."""

    measurement_types: ClassVar[frozenset[MeasurementType]]
    """What the sensor measures."""

    can_share_pin: ClassVar[bool] = False
    """Whether sensors of this type can share their GPIO pin with each other, e.g. on a 1-Wire bus."""

    config: _ConfigT
    """The configuration of the sensor."""

    _gpio: GpioBackend
    """The GPIO backend."""

    _logger: logging.Logger

    def __init__(self, config: _ConfigT, gpio: GpioBackend, logger: logging.Logger) -> None:
        """Create the sensor.

        Args:
            config (_ConfigT): The configuration of the sensor.
            gpio (GpioBackend): The GPIO backend.
            logger (logging.Logger): The logger to write to.

        """
        self.config = config
        self._gpio = gpio
        self._logger = logger

    @property
    def claimed_pins(self) -> frozenset[int]:
        """The GPIO pins the sensor sets up and releases."""
        return frozenset()

    def setup(self) -> None:
        """Set up the pins of the sensor.

        Raises:
            Exception: If the pins can't be set up.

        """

    @abstractmethod
    def read(self) -> Reading:
        """Read the sensor.

        Returns:
            Reading: The values read.

        Raises:
            Exception: If the sensor can't be read.

        """


##########
### Sensors on a GPIO pin
##########


@dataclass(frozen=True)
class PinSensorConfig(SensorInputConfig):
    """The configuration shared by the sensors with a data line on a GPIO pin."""

    requirements = (GpioMemoryRequirement(),)

    gpio_pin: int = config_field(
        label=N_("GPIO"),
        help_text=N_("GPIO the data line of the sensor is connected to (the GPIO number, not the physical pin)."),
        min_value=0,
    )
    """The GPIO pin of the data line."""

    input_pull_resistor: PullResistor = config_field(
        default=PullResistor.UP,
        label=N_("Pull Resistor"),
        help_text=N_(
            "A sensor on a board usually has the resistor it needs already: choose None. A bare sensor needs one: "
            "choose Input Pullup, or add a 4.7K to 10K resistor between its data pin and 3.3V. If in doubt, Input "
            "Pullup does no harm.",
        ),
        choices=[PullResistor.OFF, PullResistor.UP],
    )
    """The internal pull resistor of the data line."""


_PinConfigT = TypeVar("_PinConfigT", bound=PinSensorConfig)


class PinSensor(Sensor[_PinConfigT]):
    """A sensor with a data line on a GPIO pin."""

    @property
    @override
    def claimed_pins(self) -> frozenset[int]:
        if self.config.input_pull_resistor is PullResistor.OFF:
            return frozenset()
        return frozenset({self.config.gpio_pin})

    @override
    def setup(self) -> None:
        config = self.config

        if config.input_pull_resistor is PullResistor.OFF:
            return

        pull_resistors = {PullResistor.UP: self._gpio.PUD_UP, PullResistor.DOWN: self._gpio.PUD_DOWN}
        pull_resistor = pull_resistors[config.input_pull_resistor]
        self._logger.debug(
            "Setting GPIO pin %s as INPUT with pull resistor: %s",
            config.gpio_pin,
            config.input_pull_resistor.name,
        )
        self._gpio.setup(config.gpio_pin, self._gpio.IN, pull_up_down=pull_resistor)


##########
### Sensors on the 1-Wire bus
##########


@dataclass(frozen=True)
class OneWireSensorConfig(PinSensorConfig):
    """The configuration shared by the sensors on the 1-Wire bus."""

    requirements = (
        *PinSensorConfig.requirements,
        OneWireRequirement(get_gpio=lambda config: config.gpio_pin),
    )

    gpio_pin: int = config_field(
        label=N_("GPIO"),
        help_text=N_(
            "GPIO the data line is connected to (the GPIO number, not the physical pin), usually 4 unless you changed "
            "the 1-Wire overlay.",
        ),
        min_value=0,
    )
    """The GPIO pin of the data line."""

    input_pull_resistor: PullResistor = config_field(
        default=PullResistor.OFF,
        label=N_("Pull Resistor"),
        help_text=N_(
            "Choose None. 1-Wire needs a 4.7K resistor between the data line and 3.3V, and the internal pull-up is too "
            "weak to replace it: use a module that has it, or add it.",
        ),
        choices=[PullResistor.OFF, PullResistor.UP],
    )
    """The internal pull resistor of the data line."""

    one_wire_serial: str = config_field(
        optional=True,
        label=N_("Serial Number"),
        help_text=N_(
            "Serial number of the sensor, needed when there is more than one. Find it by running "
            "<code>ls /sys/bus/w1/devices</code> on your Raspberry Pi: it looks like <code>xx-xxxxxxxxxxxx</code>.",
        ),
    )
    """The serial number of the sensor."""


##########
### Sensors on the I2C bus
##########


@dataclass(frozen=True)
class I2cSensorConfig(SensorInputConfig):
    """The configuration shared by the sensors on the I2C bus."""

    requirements = (
        I2cBusRequirement(
            get_bus=lambda config: config.temp_sensor_i2cbus,
            get_address=lambda config: config.temp_sensor_address,
        ),
    )

    temp_sensor_i2cbus: int = config_field(
        default=1,
        label=N_("I2C Bus"),
        help_text=N_(
            "1 is the bus of GPIO 2 (SDA) and 3 (SCL). For a sensor on another bus, use its number, e.g. 3 for the "
            "bus made by adding <code>dtoverlay=i2c-gpio,bus=3</code> to <code>config.txt</code>, which is on GPIO 23 "
            "(SDA) and 24 (SCL). To use other GPIOs, set them on that line, e.g. "
            "<code>dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=5,i2c_gpio_scl=6</code> for GPIO 5 (SDA) and 6 (SCL).",
        ),
        min_value=0,
    )
    """The number of the I2C bus."""

    temp_sensor_address: HexInt = config_field(
        label=N_("I2C Address"),
        help_text=N_(
            "Address of the sensor, in hexadecimal. Find it by running <code>i2cdetect -y &lt;bus&gt;</code>, e.g. "
            "<code>i2cdetect -y 1</code>, after installing it with <code>sudo apt install i2c-tools</code>.",
        ),
        min_value=0,
        max_value=127,
    )
    """The I2C address of the sensor."""
