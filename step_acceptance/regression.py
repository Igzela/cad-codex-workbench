"""Compare occupied STEP volumes in the authored world frame."""

from __future__ import annotations

import hashlib
from importlib.metadata import version
import json
import math
from pathlib import Path

from build123d import Compound, GeomType, Solid
from build123d.topology import downcast
from OCP.BOPAlgo import BOPAlgo_CellsBuilder
from OCP.Message import Message_Fail, Message_Warning
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.collections import List_TopoDS_Shape

from step_acceptance.verify import StepGeometry, bounds_mm


class PartitionUncertain(Exception):
    """A native partition produced insufficient evidence."""

    def __init__(self, reason: str, detail=None):
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


def _check_partition(operation: BOPAlgo_CellsBuilder) -> None:
    if operation.HasErrors() or operation.HasWarnings():
        report = operation.GetReport()
        alerts = sorted({
            alert.GetMessageKey()
            for gravity in (Message_Fail, Message_Warning)
            for alert in report.GetAlerts(gravity)
        })
        raise PartitionUncertain("kernel_reported_partition_alerts", alerts)


def _shape_list(shapes) -> List_TopoDS_Shape:
    listing = List_TopoDS_Shape()
    for shape in shapes:
        listing.Append(shape)
    return listing


def _region(operation: BOPAlgo_CellsBuilder, take: tuple, avoid: tuple) -> dict:
    operation.RemoveAllFromResult()
    operation.AddToResult(_shape_list(take), _shape_list(avoid))
    _check_partition(operation)
    selected = operation.Shape()
    if selected.IsNull():
        raise PartitionUncertain("null_partition_result")

    solids = []
    members = TopExp_Explorer(selected, TopAbs_SOLID)
    while members.More():
        solids.append(Solid(downcast(members.Current())))
        members.Next()
    volumes = [solid.volume for solid in solids]
    if any(not math.isfinite(volume) or volume <= 0 for volume in volumes) or any(
        not solid.is_valid for solid in solids
    ):
        raise PartitionUncertain("invalid_partition_solids")
    bounds = [bounds_mm(solid.wrapped) for solid in solids]
    return {
        "volume_mm3": math.fsum(volumes),
        "bounds_mm": {
            "min_mm": tuple(min(box["min_mm"][i] for box in bounds) for i in range(3)),
            "max_mm": tuple(max(box["max_mm"][i] for box in bounds) for i in range(3)),
        } if bounds else None,
    }


def _balance(expected: float, measured: float, label: str) -> None:
    # Allow numerical integration noise independently of the acceptance budget.
    if not math.isclose(expected, measured, rel_tol=1e-9, abs_tol=1e-7):
        raise PartitionUncertain("volume_balance_failed", {
            "region": label, "expected_mm3": expected, "measured_mm3": measured,
        })


def partition_solids(reference: Solid, candidate: Solid, allowed: Solid | None = None, limits: dict | None = None) -> dict:
    before, after = reference.wrapped, candidate.wrapped
    operation = BOPAlgo_CellsBuilder()
    operation.SetNonDestructive(True)
    operation.AddArgument(before)
    operation.AddArgument(after)
    if allowed is not None:
        operation.AddArgument(allowed.wrapped)
    operation.Perform()
    _check_partition(operation)

    common = _region(operation, (before, after), ())
    shared = common["volume_mm3"]
    evidence = {"shared_mm3": shared, "shared_bounds_mm": common["bounds_mm"], "whole_model": {}}
    if allowed is not None:
        evidence["outside_allowed_box"] = {}
    initial, final = reference.volume, candidate.volume
    for label, source, other, volume in (
        ("removed", before, after, initial),
        ("added", after, before, final),
    ):
        whole = _region(operation, (source,), (other,))
        evidence["whole_model"][label] = whole
        _balance(volume, math.fsum((shared, whole["volume_mm3"])), label)
        if allowed is not None:
            inside = _region(operation, (source, allowed.wrapped), (other,))
            outside = _region(operation, (source,), (other, allowed.wrapped))
            _balance(whole["volume_mm3"], math.fsum((inside["volume_mm3"], outside["volume_mm3"])), label)
            bounds = inside["bounds_mm"]
            if bounds is not None and any(
                outer_lo - lo > 1e-6 or hi - outer_hi > 1e-6
                for lo, hi, outer_lo, outer_hi in zip(
                    bounds["min_mm"], bounds["max_mm"], limits["min_mm"], limits["max_mm"],
                )
            ):
                raise PartitionUncertain("partition_cell_outside_allowed_box", {"direction": label, "bounds_mm": bounds})
            evidence["outside_allowed_box"][label] = outside
    # Stock-sized relative tolerances can hide a missing thin cell. The
    # shared region cancels when subtracting the two volume identities.
    removed = evidence["whole_model"]["removed"]["volume_mm3"]
    added = evidence["whole_model"]["added"]["volume_mm3"]
    stock_delta = final - initial
    cell_delta = added - removed
    noise = max(1e-7, 1e-9 * max(added, removed),
                64 * max(math.ulp(initial), math.ulp(final)))
    if abs(stock_delta - cell_delta) > noise:
        raise PartitionUncertain("signed_volume_balance_failed", {
            "stock_delta_mm3": stock_delta, "cell_delta_mm3": cell_delta,
            "removed_mm3": removed, "added_mm3": added, "noise_mm3": noise,
        })
    return evidence


def _allowed_solid(allowed_box: tuple[float, ...] | None) -> tuple[Solid | None, dict | None]:
    if allowed_box is None:
        return None, None
    if len(allowed_box) != 6 or not all(math.isfinite(value) for value in allowed_box):
        raise ValueError("allowed box needs six finite millimetre coordinates")
    low, high = allowed_box[:3], allowed_box[3:]
    size = [end - start for start, end in zip(low, high)]
    if any(not math.isfinite(length) or length <= 0 for length in size):
        raise ValueError("allowed box maximum must exceed its minimum on each axis")
    from build123d import Plane

    return Solid.make_box(*size, plane=Plane(origin=low)), {"min_mm": low, "max_mm": high}


def unresolved_extrema(reference: dict, candidate: dict, limits: dict | None = None) -> list[dict]:
    """Return measurable changes in bounds unexplained by a zero Boolean difference."""
    # A repair window that misses both envelopes cannot explain any
    # motion, even when its projection contains the changed coordinate.
    if limits is not None and all(
        any(box["max_mm"][i] < limits["min_mm"][i] or
            box["min_mm"][i] > limits["max_mm"][i] for i in range(3))
        for box in (reference, candidate)
    ):
        limits = None
    changes = []
    for key, direction in (("min_mm", -1), ("max_mm", 1)):
        for axis, (before, after) in enumerate(zip(reference[key], candidate[key])):
            noise_mm = max(1e-9, 8 * math.ulp(before), 8 * math.ulp(after))
            change = after - before
            if abs(change) <= noise_mm:
                continue
            if limits is not None:
                outermost = max(direction * before, direction * after)
                if outermost <= direction * limits[key][axis] + noise_mm:
                    continue
            changes.append({"extremum": key, "axis": "xyz"[axis], "deviation_mm": change})
    return changes


def unresolved_cylinders(reference: Solid, candidate: Solid, limits: dict | None = None) -> list[dict]:
    """Check the combined analytic cylinder envelope without matching face indices."""
    envelopes = []
    for solid in (reference, candidate):
        faces = solid.faces().filter_by(GeomType.CYLINDER)
        if not faces:
            return []
        envelopes.append(bounds_mm(Compound(faces).wrapped))
    return [{"scope": "cylindrical_faces", **change}
            for change in unresolved_extrema(*envelopes, limits)]


def compare_steps(
    reference: Path, candidate: Path, tolerance_mm3: float, allowed_box: tuple[float, ...] | None = None,
) -> dict:
    inputs = {
        role: {"path": str(path), "status": "NOT_TESTED"}
        for role, path in (("reference", reference), ("candidate", candidate))
    }
    report = {
        "report_version": 1, "method": "OCCT B-rep occupied-volume partition",
        "frame": "step_world", "inputs": inputs,
    }
    try:
        if not math.isfinite(tolerance_mm3) or tolerance_mm3 < 0:
            raise ValueError("volume tolerance must be finite and non-negative")
        allowed, limits = _allowed_solid(allowed_box)
        report.update(tolerance_mm3=tolerance_mm3, allowed_box_mm=limits, engine={
            "build123d": version("build123d"), "cadquery-ocp-novtk": version("cadquery-ocp-novtk"),
        })
    except Exception as exc:
        return {**report, "status": "EXECUTION_ERROR", "reason": "invalid_comparison_settings", "detail": str(exc)}

    solids = []
    for role, entry in inputs.items():
        try:
            content = Path(entry["path"]).read_bytes()
            entry["sha256"] = hashlib.sha256(content).hexdigest()
            model = StepGeometry(content)
            integrity = model.validity
            entry["integrity"] = integrity
            entry["status"] = integrity["status"]
            if integrity["status"] != "PASS":
                return {**report, "status": integrity["status"], "reason": "artifact_integrity_gate", "input": role}
            if len(model.solids) != 1:
                entry["status"] = "UNSUPPORTED"
                return {**report, "status": "UNSUPPORTED", "reason": "comparison_requires_one_solid", "input": role}
            solid = model.solids[0]
            volume = solid.volume
            if not math.isfinite(volume) or volume <= 0:
                entry["status"] = "UNKNOWN"
                return {**report, "status": "UNKNOWN", "reason": "invalid_input_volume", "input": role}
            entry["volume_mm3"] = volume
            entry["bounds_mm"] = bounds_mm(solid.wrapped)
            json.dumps(entry["bounds_mm"], allow_nan=False)
            solids.append(solid)
        except Exception as exc:
            entry["status"] = "EXECUTION_ERROR"
            return {**report, "status": "EXECUTION_ERROR", "reason": "step_input_failed", "input": role, "detail": str(exc)}

    try:
        evidence = partition_solids(*solids, allowed, limits)
        graded_scope = "whole_model" if allowed is None else "outside_allowed_box"
        graded_volume = math.fsum(region["volume_mm3"] for region in evidence[graded_scope].values())
        json.dumps(evidence, allow_nan=False)
        comparison = {**report, "graded_scope": graded_scope, "graded_volume_mm3": graded_volume, "changes": evidence}
        if graded_volume == 0:
            extrema = unresolved_extrema(
                inputs["reference"]["bounds_mm"], inputs["candidate"]["bounds_mm"], limits
            ) or unresolved_cylinders(*solids, limits)
            if extrema:
                return {**comparison, "status": "UNKNOWN", "reason": "zero_partition_with_changed_extrema",
                        "bounds_changes": extrema}
        return {**comparison, "status": "PASS" if graded_volume <= tolerance_mm3 else "FAIL"}
    except PartitionUncertain as exc:
        return {**report, "status": "UNKNOWN", "reason": exc.reason, "detail": exc.detail}
    except Exception as exc:
        return {**report, "status": "EXECUTION_ERROR", "reason": "comparison_failed", "detail": str(exc)}
