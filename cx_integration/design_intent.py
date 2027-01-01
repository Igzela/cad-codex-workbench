"""Module 06a: design_intent — Hierarchical Design Intent Tree & Tamper-Evident Guardrails.

Provides:
- OperatingMode: MODE_A_OPEN vs MODE_B_FROZEN_TUBESHEET
- HardInvariant (always relaxable=False), SoftPreference, ParameterBound, IntentNode, IntentRelation
- DesignIntentTree with tamper-evident canonical SHA-256 intent_hash
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Mapping

from .core import sha256_canonical


class OperatingMode(str, Enum):
    MODE_A_OPEN = "MODE_A_OPEN"
    MODE_B_FROZEN_TUBESHEET = "MODE_B_FROZEN_TUBESHEET"


@dataclass(frozen=True)
class HardInvariant:
    invariant_id: str
    node_id: str
    field_name: str
    operator: Literal["==", "!=", ">=", "<=", ">", "<", "frozen"]
    expected: Any
    tolerance: float = 0.0
    relaxable: Literal[False] = False
    frozen_in_modes: tuple[OperatingMode, ...] = ()

    def __post_init__(self) -> None:
        if self.relaxable is not False:
            raise ValueError("HardInvariant.relaxable MUST remain False")

    def to_dict(self) -> dict[str, Any]:
        return {
            "invariant_id": self.invariant_id,
            "node_id": self.node_id,
            "field_name": self.field_name,
            "operator": self.operator,
            "expected": self.expected,
            "tolerance": self.tolerance,
            "relaxable": False,
            "frozen_in_modes": [m.value for m in self.frozen_in_modes],
        }


@dataclass(frozen=True)
class SoftPreference:
    pref_id: str
    node_id: str
    metric: str
    weight: float = 1.0
    direction: Literal["min", "max"] = "min"

    def to_dict(self) -> dict[str, Any]:
        return {
            "pref_id": self.pref_id,
            "node_id": self.node_id,
            "metric": self.metric,
            "weight": self.weight,
            "direction": self.direction,
        }


@dataclass(frozen=True)
class ParameterBound:
    name: str
    node_id: str
    candidates: tuple[float, ...]
    coupled_group: str | None = None
    frozen_in_modes: tuple[OperatingMode, ...] = ()
    editable: bool = True

    def is_editable_in(self, mode: OperatingMode) -> bool:
        return self.editable and (mode not in self.frozen_in_modes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "node_id": self.node_id,
            "candidates": list(self.candidates),
            "coupled_group": self.coupled_group,
            "frozen_in_modes": [m.value for m in self.frozen_in_modes],
            "editable": self.editable,
        }


@dataclass(frozen=True)
class IntentNode:
    node_id: str
    kind: Literal["assembly", "part", "feature_group"]
    children: tuple["IntentNode", ...] = ()
    owned_params: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "kind": self.kind,
            "children": [c.to_dict() for c in self.children],
            "owned_params": list(self.owned_params),
        }


@dataclass(frozen=True)
class IntentRelation:
    relation_id: str
    kind: str
    participants: tuple[str, ...]
    invariant_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "relation_id": self.relation_id,
            "kind": self.kind,
            "participants": list(self.participants),
            "invariant_id": self.invariant_id,
        }


@dataclass(frozen=True)
class DesignIntentTree:
    intent_id: str
    version: str = "1.0"
    unit: Literal["mm"] = "mm"
    mode: OperatingMode = OperatingMode.MODE_A_OPEN
    root: IntentNode = field(default_factory=lambda: IntentNode("root", "assembly"))
    invariants: tuple[HardInvariant, ...] = ()
    preferences: tuple[SoftPreference, ...] = ()
    relations: tuple[IntentRelation, ...] = ()
    editable_bounds: Mapping[str, ParameterBound] = field(default_factory=dict)
    acceptance_tolerances: Mapping[str, float] = field(default_factory=dict)

    def intent_hash(self) -> str:
        """Tamper-evident hash over immutable invariants, bounds, preferences, relations, root, tolerances, unit, and mode."""
        return sha256_canonical(
            {
                "intent_id": self.intent_id,
                "version": self.version,
                "unit": self.unit,
                "mode": self.mode.value,
                "root": self.root.to_dict(),
                "invariants": [inv.to_dict() for inv in self.invariants],
                "preferences": [pref.to_dict() for pref in self.preferences],
                "relations": [rel.to_dict() for rel in self.relations],
                "editable_bounds": {k: v.to_dict() for k, v in sorted(self.editable_bounds.items())},
                "acceptance_tolerances": dict(self.acceptance_tolerances),
            }
        )

    def editable_params_for_mode(self) -> set[str]:
        return {k for k, b in self.editable_bounds.items() if b.is_editable_in(self.mode)}

    def frozen_params_for_mode(self) -> set[str]:
        return {k for k, b in self.editable_bounds.items() if not b.is_editable_in(self.mode)}


def build_bem_four_pass_intent(
    mode: OperatingMode = OperatingMode.MODE_A_OPEN,
    pitch_candidates: tuple[float, ...] = (31.8, 32.0, 32.1, 32.2, 32.3, 32.4),
) -> DesignIntentTree:
    """Canonical CX07 / BEM four-pass DesignIntentTree with Mode B frozen tubesheet guard."""
    return DesignIntentTree(
        intent_id="bem_four_pass_intent",
        mode=mode,
        invariants=(
            HardInvariant("inv_unit_mm", "root", "unit", "==", "mm"),
            HardInvariant("inv_tube_count_392", "tubesheet", "tubes", "==", 392),
            HardInvariant("inv_quadrant_98", "tubesheet", "available_per_quadrant", ">=", 98),
        ),
        editable_bounds={
            "pitch": ParameterBound(
                name="pitch",
                node_id="tubesheet",
                candidates=pitch_candidates,
                coupled_group="tubesheet_layout",
                frozen_in_modes=(OperatingMode.MODE_B_FROZEN_TUBESHEET,),
            ),
            "edge_web": ParameterBound(
                name="edge_web",
                node_id="tubesheet",
                candidates=(10.0, 11.0, 12.0, 13.0, 14.0),
                coupled_group="tubesheet_layout",
                frozen_in_modes=(OperatingMode.MODE_B_FROZEN_TUBESHEET,),
                editable=False,
            ),
        },
        acceptance_tolerances={"position_mm": 0.02, "volume_rel": 1e-3},
    )


def build_bc07_flange_intent(
    bcd_candidates: tuple[float, ...] = (145.0, 147.0, 149.0, 151.0, 153.0),
) -> DesignIntentTree:
    """Canonical CX07 bc-07 circular flange DesignIntentTree."""
    return DesignIntentTree(
        intent_id="bc07_flange_intent",
        mode=OperatingMode.MODE_A_OPEN,
        invariants=(
            HardInvariant("inv_unit_mm", "root", "unit", "==", "mm"),
            HardInvariant("inv_flange_web", "flange", "flange_valid", "==", True),
        ),
        editable_bounds={
            "bcd": ParameterBound(
                name="bcd",
                node_id="flange",
                candidates=bcd_candidates,
                coupled_group="bolt_circle",
            )
        },
        acceptance_tolerances={"web_min_mm": 0.5, "volume_rel": 1e-3},
    )
