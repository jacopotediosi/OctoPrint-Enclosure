from __future__ import annotations

from dataclasses import fields
from typing import Union

from octoprint_enclosure.utils import check_all_members_mapped

from .color import ColorOutput
from .config import OutputType
from .ledstrip import LedstripOutput
from .neopixel_direct import NeopixelDirectOutput
from .neopixel_indirect import NeopixelIndirectOutput
from .pwm import PwmOutput
from .setpoint import OutputSetpointConfig
from .switch_output import SwitchOutput
from .thermostat import ThermostatOutput

AnyOutput = Union[SwitchOutput, PwmOutput, ColorOutput, ThermostatOutput]
"""Any output kind."""

OUTPUTS: dict[OutputType, type[AnyOutput]] = {
    OutputType.SWITCH: SwitchOutput,
    OutputType.PWM: PwmOutput,
    OutputType.NEOPIXEL_INDIRECT: NeopixelIndirectOutput,
    OutputType.NEOPIXEL_DIRECT: NeopixelDirectOutput,
    OutputType.LEDSTRIP: LedstripOutput,
    OutputType.THERMOSTAT: ThermostatOutput,
}
"""The class implementing each type of output."""

# Check that OUTPUTS contains every type of output
check_all_members_mapped(OUTPUTS, OutputType)

# Check that OutputSetpointConfig contains every field of every output setpoint
_output_setpoint_config_fields = {field.name for field in fields(OutputSetpointConfig)}
for _output_class in OUTPUTS.values():
    for _field in fields(_output_class.setpoint_class):
        if _field.name not in _output_setpoint_config_fields:
            msg = f"OutputSetpointConfig lacks the field {_field.name} of {_output_class.setpoint_class.__name__}"
            raise TypeError(msg)
