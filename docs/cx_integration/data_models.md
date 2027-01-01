# CX-INTEGRATION-V1 Data Models

## Core Geometric & Verification Types (`core.py`)
- `GeometryMetrics`: `volume_mm3`, `area_mm2`, `bbox_min_mm`, `bbox_max_mm`, `com_mm`, `solid_count`, `face_count`, `edge_count`, `vertex_count`, `is_valid`, `is_closed`.
- `Frame3D`: Orthonormal local coordinate frame (`origin`, `x_axis`, `y_axis`, `z_axis`).
- `MaturityStage`: `SPEC_ONLY | DESIGN_TESTED | CAD_RUNTIME_TESTED | PENDING_RUNTIME`.

## Parametric IR (`cad_ir.py`)
- `ParamNode`: `param_id`, `kind` (`var | expr | const`), `value`, `unit`, `expr_op`, `deps`, `domain_min`, `domain_max`, `integer_only`.
- `FeatureOpNode`: `op_id`, `op_type`, `category`, `inputs` (`tuple[InputRef, ...]`), `params`.
- `BuildResult`: `plan_digest`, `outputs`, `metrics`, `cache_hits`, `rebuilt_nodes`, `failed_node`, `error`.

## Assembly & Clearance (`assembly_solver.py`)
- `Port`: `part_id`, `name`, `kind`, `origin`, `axis`, `x_dir`, `radius`, `depth`, `evidence_status`.
- `Mate`: `mate_id`, `mate_type` (`ground | coincident_axes | concentric | face_mate | face_gap | bolt_pattern_align`), `part_a`, `port_a`, `part_b`, `port_b`, `gap_mm`.
- `TubeBorePair` / `TubeBoreClearanceResult`: Dual-end-plane radial clearances (`clearance_z0_mm`, `clearance_z1_mm`, `min_clearance_mm`), eccentricities, `tilt_deg`, `axis_reversed`, and status (`PASS | INTERFERENCE | REVERSED_AXIS | TILT_EXCEEDED | MISSING_EVIDENCE`).

## Coordination & Repair (`agent_coordination.py`, `design_intent.py`, `agent_repair.py`)
- `SpecSnapshot`: `revision`, `params`, `snapshot_hash`.
- `MergeDecision`: `state` (`COMMITTED | MERGE_REJECTED`), `head_snapshot`, `diagnostics`, `individual_checks`, `merged_check`.
- `DesignIntentTree`: `intent_id`, `mode` (`MODE_A_OPEN | MODE_B_FROZEN_TUBESHEET`), `invariants`, `preferences`, `relations`, `editable_bounds`.
- `RepairAuditRecord`: `original_params`, `intent_hash_before`, `intent_hash_after`, `mode`, `localized_params`, `candidates_evaluated`, `selected_fix`, `repaired_params`, `final_status`.

## Review, Reverse Engineering & Sequence (`visual_review.py`, `reverse_engineering.py`, `assembly_sequence.py`)
- `DXFEvidence`: `file_path`, `sha256`, `dxf_version`, `insunits`, `circles`, `arcs`, `lines_count`, `dimensions`, `uncertainties`, `has_blocking_dim_mismatch`.
- `ReverseEngineeringResult`: `status`, `input_format`, `part_family`, `reconstructed_spec`, `residuals` (`ResidualReport`), `rejection_reason`, `diagnostics`.
- `SequenceReport`: `assemblable`, `termination_reason`, `disassembly_order`, `assembly_order`, `static_interferences`, `deadlock`, `checked_occurrences`.
