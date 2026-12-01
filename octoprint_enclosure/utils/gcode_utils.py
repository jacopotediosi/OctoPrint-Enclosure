from __future__ import annotations

from typing import TYPE_CHECKING, Dict

if TYPE_CHECKING:
    from typing import NoReturn


class GcodeParams(Dict[str, str]):
    """The parameters of a G-code line, by their letter."""

    def __missing__(self, letter: str) -> NoReturn:
        """Refuse to read a parameter that the G-code line doesn't contain.

        Args:
            letter (str): The letter of the parameter.

        Raises:
            ValueError: Always.

        """
        msg = f"the {letter} parameter is missing"
        raise ValueError(msg)


def parse_gcode_params(gcode_line: str) -> GcodeParams:
    """Read the parameters of a G-code line.

    Args:
        gcode_line (str): The G-code line, e.g. "ENC O1 S1".

    Returns:
        GcodeParams: The value of each parameter, by its letter in uppercase.

    Examples:
        >>> params = parse_gcode_params("ENC O1 s255 ; a comment")
        >>> params
        {'O': '1', 'S': '255'}
        >>> params["W"]
        Traceback (most recent call last):
            ...
        ValueError: the W parameter is missing

    """
    without_comment = gcode_line.split(";", 1)[0]
    return GcodeParams((token[0].upper(), token[1:]) for token in without_comment.split()[1:])
