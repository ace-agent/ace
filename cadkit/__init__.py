"""cadkit - deterministic CAD geometry & topology utilities.

This package contains *only* deterministic geometry code built on CadQuery/OCP.
It must not import ACE, LLM clients or any network code: it is meant to run
inside a sandboxed CAD subprocess as well as in unit tests.

Public modules:
    geometry_inspector : shape validity, solid counts, mass properties, topology stats
    step_io            : STEP export/import and round-trip consistency checks
    validator          : compare a geometry report against task constraints
    evidence           : report schema, normalisation and (de)serialisation
"""

from .geometry_inspector import (
    inspect_workplane,
    inspect_shape,
    inspect,
    kernels,
    coerce_shape,
)
from . import evidence, geometry_inspector, step_io, validator  # noqa: F401

__all__ = [
    "inspect_workplane",
    "inspect_shape",
    "inspect",
    "kernels",
    "coerce_shape",
    "evidence",
    "geometry_inspector",
    "step_io",
    "validator",
]

__version__ = "0.1.0"
