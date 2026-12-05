"""Module parameters: values the analyst supplies for one run.

Proposed addition to contract v1 (see kalink0/crush-forensics#221). A module
declares the parameters it accepts in `ModuleInfo.parameters`; the CLI
takes them as repeatable `--param KEY=VALUE`, checks them against that
declaration before the module runs, and the runner records the values it
used under `run.parameters` in the result, so a result always shows what
it was computed with.

Motivating case: Corrobora's program-execution corroboration needs a
correlation window. There is no validated default for it, so the module
must not invent one: the analyst has to choose it, and the result has to
say which value was used.

A required parameter has no default. An optional one may have a default,
which is then recorded like any supplied value. Unknown keys, missing
required keys, and values that don't parse as the declared type are CLI
errors (exit 2, no JSON written), like an unknown module id.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

PARAMETER_TYPES = ("string", "int", "float", "bool")

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ParameterError(ValueError):
    """A `--param` value is missing, unknown, or not of the declared type."""


@dataclass(frozen=True)
class Parameter:
    """One parameter a module accepts.

    `type` is one of `PARAMETER_TYPES`. `minimum` applies to int and float
    only. `default` is ignored when `required` is true.
    """

    key: str
    label: str
    type: str
    description: str = ""
    required: bool = False
    default: Any = None
    minimum: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "type": self.type,
            "description": self.description,
            "required": self.required,
            "default": None if self.required else self.default,
            "minimum": self.minimum,
        }


def parse_parameters(declared: Sequence[Parameter], raw: Sequence[str]) -> dict[str, Any]:
    """Turn `--param KEY=VALUE` strings into typed values.

    Returns every declared parameter that has a value (supplied, or the
    default of an optional one), in declaration order.

    Raises:
        ParameterError: On a malformed, unknown, duplicate, missing
            required, or wrongly typed parameter.
    """
    by_key = {parameter.key: parameter for parameter in declared}
    supplied: dict[str, str] = {}
    for item in raw:
        key, sep, value = item.partition("=")
        key = key.strip()
        if not sep or not key:
            raise ParameterError(f"--param must be KEY=VALUE, got {item!r}")
        if key not in by_key:
            known = ", ".join(sorted(by_key)) or "none"
            raise ParameterError(f"unknown parameter {key!r} (this module accepts: {known})")
        if key in supplied:
            raise ParameterError(f"parameter {key!r} given more than once")
        supplied[key] = value

    values: dict[str, Any] = {}
    for parameter in declared:
        if parameter.key in supplied:
            values[parameter.key] = _convert(parameter, supplied[parameter.key])
        elif parameter.required:
            raise ParameterError(
                f"missing required parameter {parameter.key!r} ({parameter.label})"
            )
        elif parameter.default is not None:
            values[parameter.key] = parameter.default
    return values


def _convert(parameter: Parameter, text: str) -> Any:
    value: Any
    try:
        if parameter.type == "int":
            value = int(text)
        elif parameter.type == "float":
            value = float(text)
        elif parameter.type == "bool":
            lowered = text.strip().lower()
            if lowered not in _TRUE | _FALSE:
                raise ValueError(text)
            value = lowered in _TRUE
        else:
            value = text
    except ValueError:
        raise ParameterError(
            f"parameter {parameter.key!r} must be {parameter.type}, got {text!r}"
        ) from None
    if (
        parameter.minimum is not None
        and isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value < parameter.minimum
    ):
        raise ParameterError(
            f"parameter {parameter.key!r} must be at least {parameter.minimum:g}, got {text!r}"
        )
    return value
