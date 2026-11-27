"""Check the unit assignments OCCT will use for STEP shape representations."""

import math

from OCP.StepBasic import (
    StepBasic_ConversionBasedUnit,
    StepBasic_ConversionBasedUnitAndLengthUnit,
    StepBasic_ConversionBasedUnitAndPlaneAngleUnit,
    StepBasic_LengthMeasureWithUnit,
    StepBasic_LengthUnit,
    StepBasic_MeasureWithUnit,
    StepBasic_PlaneAngleMeasureWithUnit,
    StepBasic_PlaneAngleUnit,
    StepBasic_SiUnitAndLengthUnit,
    StepBasic_SiUnitAndPlaneAngleUnit,
    StepBasic_sunMetre,
    StepBasic_sunRadian,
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
UNIT_REQUIREMENTS = (
    ("length", (StepBasic_SiUnitAndLengthUnit, StepBasic_ConversionBasedUnitAndLengthUnit, StepBasic_LengthUnit),
     StepBasic_SiUnitAndLengthUnit, StepBasic_sunMetre, STEPConstruct_UnitContext.LengthFactor,
     StepBasic_LengthMeasureWithUnit, "LENGTH_MEASURE", 1),
    ("plane angle",
     (StepBasic_SiUnitAndPlaneAngleUnit, StepBasic_ConversionBasedUnitAndPlaneAngleUnit, StepBasic_PlaneAngleUnit),
     StepBasic_SiUnitAndPlaneAngleUnit, StepBasic_sunRadian, STEPConstruct_UnitContext.PlaneAngleFactor,
     StepBasic_PlaneAngleMeasureWithUnit, "PLANE_ANGLE_MEASURE", 0),
)


def _conversion_dimensions_match(unit, measure, measure_type, measure_name, length_exponent) -> bool:
    dimensions = unit.Dimensions()
    if dimensions is None or dimensions.LengthExponent() != length_exponent or any((
        dimensions.MassExponent(), dimensions.TimeExponent(), dimensions.ElectricCurrentExponent(),
        dimensions.ThermodynamicTemperatureExponent(), dimensions.AmountOfSubstanceExponent(),
        dimensions.LuminousIntensityExponent(),
    )):
        return False
    specialized = isinstance(measure, measure_type)
    if not specialized and type(measure) is not StepBasic_MeasureWithUnit:
        return False
    value = measure.ValueComponentMember()
    if value is None:
        return False
    name = value.Name()
    # Some OCCT exports leave the value untyped inside a specialized entity.
    return name in (measure_name, f"POSITIVE_{measure_name}") or (not name and specialized)


def _supported_unit(unit, si_type, si_name, get_factor, measure_type, measure_name, length_exponent) -> bool:
    base = unit
    if isinstance(unit, StepBasic_ConversionBasedUnit):
        measure = unit.ConversionFactor()
        if isinstance(measure, StepRepr_ReprItemAndMeasureWithUnit):
            measure = measure.GetMeasureWithUnit()
        if measure is None or not _conversion_dimensions_match(
            unit, measure, measure_type, measure_name, length_exponent,
        ):
            return False
        base = measure.UnitComponent().NamedUnit()
    if not isinstance(base, si_type) or base.Name() != si_name:
        return False
    conversion = STEPConstruct_UnitContext()
    status = conversion.ComputeFactors(unit, StepData_Factors())
    factor = get_factor(conversion)
    return status == 0 and math.isfinite(factor) and factor > 0


def validate_shape_units(model) -> None:
    """Require unambiguous length and plane-angle units in every shape context."""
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
        # Some OCP builds return zero when asking for the index of a linked
        # handle. Use the index at which we visited its shape representation.
        location = f"STEP unit context of shape representation at model index {index}"
        units = [context.UnitsValue(slot) for slot in range(1, context.NbUnits() + 1)]
        for name, unit_types, *support in UNIT_REQUIREMENTS:
            found = [unit for unit in units if isinstance(unit, unit_types)]
            if len(found) != 1:
                raise ValueError(
                    f"{location} must assign exactly one {name} unit "
                    f"(found {len(found)})"
                )
            if not _supported_unit(found[0], *support):
                raise ValueError(f"{location} has an unsupported or invalid {name} unit")
        checked.add(context)
