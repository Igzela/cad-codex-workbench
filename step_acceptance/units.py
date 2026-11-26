"""Check the unit assignments OCCT will use for STEP shape representations."""

import math

from OCP.StepBasic import (
    StepBasic_ConversionBasedUnitAndLengthUnit,
    StepBasic_LengthUnit,
    StepBasic_SiUnitAndLengthUnit,
    StepBasic_sunMetre,
)
from OCP.StepData import StepData_Factors
from OCP.StepGeom import (
    StepGeom_GeometricRepresentationContextAndGlobalUnitAssignedContext,
    StepGeom_GeomRepContextAndGlobUnitAssCtxAndGlobUncertaintyAssCtx,
)
from OCP.StepRepr import StepRepr_ReprItemAndMeasureWithUnit
from OCP.StepShape import StepShape_ShapeRepresentation
from OCP.STEPConstruct import STEPConstruct_UnitContext


UNIT_CONTEXTS = (
    StepGeom_GeometricRepresentationContextAndGlobalUnitAssignedContext,
    StepGeom_GeomRepContextAndGlobUnitAssCtxAndGlobUncertaintyAssCtx,
)
LENGTH_UNITS = (
    StepBasic_SiUnitAndLengthUnit,
    StepBasic_ConversionBasedUnitAndLengthUnit,
    StepBasic_LengthUnit,
)


def _supported_length_unit(unit) -> bool:
    base = unit
    if isinstance(unit, StepBasic_ConversionBasedUnitAndLengthUnit):
        measure = unit.ConversionFactor()
        if isinstance(measure, StepRepr_ReprItemAndMeasureWithUnit):
            measure = measure.GetMeasureWithUnit()
        if measure is None:
            return False
        base = measure.UnitComponent().NamedUnit()
    if not isinstance(base, StepBasic_SiUnitAndLengthUnit) or base.Name() != StepBasic_sunMetre:
        return False
    conversion = STEPConstruct_UnitContext()
    status = conversion.ComputeFactors(unit, StepData_Factors())
    factor = conversion.LengthFactor()
    return status == 0 and math.isfinite(factor) and factor > 0


def validate_length_units(model) -> None:
    """Require one supported length unit per shape context, including assembly children."""
    checked = set()
    for index in range(1, model.NbEntities() + 1):
        representation = model.Value(index)
        if not isinstance(representation, StepShape_ShapeRepresentation):
            continue
        context = representation.ContextOfItems()
        if not isinstance(context, UNIT_CONTEXTS):
            raise ValueError(f"STEP shape representation {index} has no supported unit context")
        if context in checked:
            continue
        context_index = model.Number(context)
        units = [context.UnitsValue(slot) for slot in range(1, context.NbUnits() + 1)]
        lengths = [unit for unit in units if isinstance(unit, LENGTH_UNITS)]
        if len(lengths) != 1:
            raise ValueError(
                f"STEP unit context {context_index} must assign exactly one length unit "
                f"(found {len(lengths)})"
            )
        if not _supported_length_unit(lengths[0]):
            raise ValueError(f"STEP unit context {context_index} has an unsupported or invalid length unit")
        checked.add(context)
