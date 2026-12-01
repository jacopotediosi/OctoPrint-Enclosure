from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import threading

    from octoprint_enclosure.automations import (
        AutomationEvent,
        OnOffCycleAutomation,
        RuleAutomation,
    )
    from octoprint_enclosure.outputs import OutputSetState, Setpoint


class Message:
    """A message to the Control Loop thread."""


##########
### Something has happened
##########


@dataclass(frozen=True)
class Started(Message):
    """The Control Loop started."""


@dataclass(frozen=True)
class NewReading(Message):
    """A sensor has a new reading."""

    sensor_id: int
    """The id of the input of the sensor."""


@dataclass(frozen=True)
class SensorFailed(Message):
    """A sensor stopped working."""

    sensor_id: int
    """The id of the input of the sensor."""


@dataclass(frozen=True)
class SettingsLoaded(Message):
    """New settings were loaded."""


##########
### Something must be done
##########


@dataclass(frozen=True)
class Tick(Message):
    """Time to take all the decisions again."""


@dataclass(frozen=True)
class Stop(Message):
    """The Control Loop must stop."""


@dataclass(frozen=True)
class ControlOutput(Message):
    """An output must be turned on or off, or toggled."""

    index_id: int
    """The id of the output."""

    set_state: OutputSetState
    """What to do with the output."""

    setpoint: Setpoint | None
    """The setpoint the output must be turned on to, of the class of the output, or None if it must be turned off."""

    origin: str
    """Who asks for it, e.g. "API", "ENC", etc."""

    resume_print_at_target: bool = False
    """Whether the print must be resumed once the thermostat of the output reaches its target."""

    done: threading.Event | None = None
    """Set once the output is controlled, or None if nobody waits for it."""


@dataclass(frozen=True)
class SetAutomationEnabled(Message):
    """An automation must be enabled or disabled."""

    index_id: int
    """The id of the automation."""

    enabled: bool
    """Whether to enable the automation, or to disable it."""

    done: threading.Event | None = None
    """Set once the automation is enabled or disabled, or None if nobody waits for it."""


@dataclass(frozen=True)
class RunRuleReactions(Message):
    """An automation rule must run its reactions."""

    rule: RuleAutomation
    """The rule whose reactions must be run."""

    event: AutomationEvent
    """The event the trigger of the rule fired on."""


@dataclass(frozen=True)
class SwitchOnOffCycleOutput(Message):
    """The output of an on/off cycle automation must be turned on or off."""

    automation: OnOffCycleAutomation
    """The on/off cycle automation."""

    turn_on: bool
    """Whether to turn the output on now, or off."""


@dataclass(frozen=True)
class UpdateUi(Message):
    """The UI has to be updated."""
