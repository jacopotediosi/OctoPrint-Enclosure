from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from typing_extensions import override

from octoprint_enclosure.requirements import GpioChipRequirement
from octoprint_enclosure.utils import N_, MeasurementType

from .base import PinSensor, PinSensorConfig, Reading, SensorError

WORKER_PATH = Path(__file__).with_name("dht_worker.py")
WORKER_TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class DhtConfig(PinSensorConfig):
    """The configuration of a DHT sensor."""

    help_text = N_("Keep the wires short when the sensor is powered from 3.3V, at most 1 m.")

    requirements = (*PinSensorConfig.requirements, GpioChipRequirement())


class _DhtSensor(PinSensor[DhtConfig]):
    """A DHT temperature and humidity sensor."""

    config_class = DhtConfig
    measurement_types = frozenset({MeasurementType.TEMPERATURE, MeasurementType.HUMIDITY})

    _model: ClassVar[str]
    """The model of the sensor."""

    @override
    def read(self) -> Reading:
        command = [sys.executable, str(WORKER_PATH), self._model, str(self.config.gpio_pin)]

        # Read the sensor
        try:
            result = subprocess.run(  # noqa: S603 - no shell, and the only value from the settings is an integer
                command,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=WORKER_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            msg = f"The sensor didn't answer within {WORKER_TIMEOUT_SECONDS} s"
            raise SensorError(msg) from None

        # Check for errors
        if result.returncode != 0:
            self._logger.debug("The DHT worker failed:\n%s", result.stderr.strip())
            lines = result.stderr.strip().splitlines()
            raise SensorError(lines[-1] if lines else f"The DHT worker exited with code {result.returncode}")

        # The worker prints the temperature and the humidity, separated by a space
        temperature, humidity = (float(value) for value in result.stdout.split())

        return Reading(temperature=round(temperature, 1), humidity=round(humidity, 1))


class Dht11Sensor(_DhtSensor):
    """A DHT11 temperature and humidity sensor."""

    _model = "DHT11"


class Dht22Sensor(_DhtSensor):
    """A DHT22 (or AM2302) temperature and humidity sensor."""

    _model = "DHT22"
