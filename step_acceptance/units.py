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


def validate_unit_context(context, index: int) -> None:
    """Require unambiguous length and plane-angle units in a STEP shape context."""
    location = f"STEP unit context of shape representation at model index {index}"
    if not isinstance(context, UNIT_CONTEXTS):
        raise ValueError(f"{location} is missing or unsupported")
    units = [context.UnitsValue(slot) for slot in range(1, context.NbUnits() + 1)]
    for name, unit_types, *support in UNIT_REQUIREMENTS:
        found = [unit for unit in units if isinstance(unit, unit_types)]
        if len(found) != 1:
            raise ValueError(f"{location} must assign exactly one {name} unit (found {len(found)})")
        if not _supported_unit(found[0], *support):
            raise ValueError(f"{location} has an unsupported or invalid {name} unit")


def _length_factor(unit) -> float:
    conversion = STEPConstruct_UnitContext()
    if conversion.ComputeFactors(unit, StepData_Factors()) != 0:
        raise ValueError("STEP length uncertainty unit conversion failed")
    return conversion.LengthFactor()


def length_uncertainty(context) -> float | None:
    """Convert declared distance accuracy to native representation coordinates."""
    if not isinstance(context, StepGeom_GeomRepContextAndGlobUnitAssCtxAndGlobUncertaintyAssCtx):
        return None
    units = (context.UnitsValue(i) for i in range(1, context.NbUnits() + 1))
    unit = next(item for item in units if isinstance(item, UNIT_REQUIREMENTS[0][1]))
    values = []
    for i in range(1, context.NbUncertainty() + 1):
        measure = context.UncertaintyValue(i)
        source = measure.UnitComponent().NamedUnit()
        is_length = isinstance(source, UNIT_REQUIREMENTS[0][1])
        if measure.ValueComponentMember().Name() not in ("LENGTH_MEASURE", "POSITIVE_LENGTH_MEASURE"):
            if is_length:
                raise ValueError("STEP length uncertainty has an inconsistent measure type")
            continue
        if not is_length:
            raise ValueError("STEP length uncertainty requires a length unit")
        value = measure.ValueComponent()
        if source != unit:
            if not _supported_unit(source, *UNIT_REQUIREMENTS[0][2:]):
                raise ValueError("STEP length uncertainty has an unsupported length unit")
            value *= _length_factor(source) / _length_factor(unit)
        if not math.isfinite(value) or value < 0:
            raise ValueError("STEP length uncertainty must be finite and non-negative")
        values.append(value)
    return min(values, default=None)
