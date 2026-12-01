from __future__ import annotations

from typing import TYPE_CHECKING

from octoprint_enclosure.utils import check_all_members_mapped

from .base import AutomationType
from .filament_runout import FilamentRunoutAutomation
from .on_off_cycle import OnOffCycleAutomation
from .pwm_temperature_linked import PwmTemperatureLinkedAutomation
from .rule import RuleAutomation

if TYPE_CHECKING:
    from .base import Automation

AUTOMATIONS: dict[AutomationType, type[Automation]] = {
    AutomationType.RULE: RuleAutomation,
    AutomationType.FILAMENT_RUNOUT: FilamentRunoutAutomation,
    AutomationType.PWM_TEMPERATURE_LINKED: PwmTemperatureLinkedAutomation,
    AutomationType.ON_OFF_CYCLE: OnOffCycleAutomation,
}
"""The class implementing each type of automation."""

# Check that AUTOMATIONS contains every type of automation
check_all_members_mapped(AUTOMATIONS, AutomationType)
