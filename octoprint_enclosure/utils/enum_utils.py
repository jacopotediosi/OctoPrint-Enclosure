from __future__ import annotations

from dataclasses import dataclass, fields
from enum import Enum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

    from typing_extensions import Self


@dataclass(frozen=True)
class LabeledValue:
    """A value with its label."""

    value: Any
    """The value."""

    label: str
    """The label of the value."""


class LabeledEnum(Enum):
    """An enumeration whose members have a label, besides their value.

    A member written with a subclass of LabeledValue also gets the other fields of the subclass as attributes.

    Examples:
        >>> class Edge(LabeledEnum):
        ...     RISE = LabeledValue(value="rise", label="Rise")
        ...     FALL = LabeledValue(value="fall", label="Fall")
        >>> Edge("fall")
        <Edge.FALL: 'fall'>
        >>> Edge.FALL.label
        'Fall'

    """

    _value_: str

    label: str
    """The label of the member."""

    def __new__(cls, labeled_value: LabeledValue) -> Self:
        """Create a member.

        Args:
            labeled_value (LabeledValue): The value and the label of the member, and the other fields of a subclass.

        Returns:
            Self: The member.

        """
        member = object.__new__(cls)
        member._value_ = labeled_value.value
        for field in fields(labeled_value):
            if field.name != "value":
                setattr(member, field.name, getattr(labeled_value, field.name))
        return member


def check_all_members_mapped(mapping: Mapping[Any, Any], enum_class: type[Enum]) -> None:
    """Check that a mapping has an entry for every member of an enumeration.

    Args:
        mapping (Mapping[Any, Any]): The mapping, with the members of the enumeration as keys.
        enum_class (type[Enum]): The enumeration.

    Raises:
        TypeError: If some members of the enumeration have no entry in the mapping.

    """
    missing_names = [member.name for member in enum_class if member not in mapping]
    if missing_names:
        msg = f"Members of {enum_class.__name__} with no entry: {', '.join(missing_names)}"
        raise TypeError(msg)
