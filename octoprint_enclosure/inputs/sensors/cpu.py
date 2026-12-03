from __future__ import annotations

from dataclasses import dataclass

import psutil
from typing_extensions import override

from octoprint_enclosure.utils import MeasurementType

from .base import Reading, Sensor, SensorError, SensorInputConfig

CPU_SENSOR_LABELS: dict[str, tuple[str, ...]] = {
    "cpu_thermal": (),  # Raspberry Pi
    "cpu-thermal": (),  # Raspberry Pi, when psutil reads the thermal zones because no hwmon device has temperatures
    "coretemp": ("Package id 0",),  # Intel
    "k10temp": ("Tdie", "Tctl"),  # AMD
}
"""The CPU temperature sensors by their psutil name, in order of preference, each with the labels of its readings in
order of preference. A sensor with none of these labels gives its first reading."""


@dataclass(frozen=True)
class CpuConfig(SensorInputConfig):
    """The configuration of a CPU temperature sensor."""


class CpuSensor(Sensor[CpuConfig]):
    """The temperature sensor of the CPU."""

    config_class = CpuConfig
    measurement_types = frozenset({MeasurementType.TEMPERATURE})

    @override
    def read(self) -> Reading:
        temperatures = psutil.sensors_temperatures() if hasattr(psutil, "sensors_temperatures") else {}

        for name, labels in CPU_SENSOR_LABELS.items():
            readings = temperatures.get(name)
            if readings:
                readings_by_label = {reading.label: reading for reading in readings}
                reading = next(
                    (readings_by_label[label] for label in labels if label in readings_by_label),
                    readings[0],
                )
                return Reading(temperature=round(reading.current, 1))

        msg = f"No known CPU temperature sensor. Temperature sensors found: {', '.join(temperatures) or 'none'}"
        raise SensorError(msg)
