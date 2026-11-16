# Day-1 Minimum Loop

One command compiles a requirement, then runs the loop:

```bash
python scripts/run_requirement.py requirements/examples/housing_v1.yaml
```

The requirement names one existing family and the construction fields that family already accepts. The compiler writes the YAML spec and calls `run_loop` in `scripts/run_loop.py` on that spec.

An unknown family, a missing field, or an extra field is rejected before a generator runs.

Every spec under `specs/` has a requirement file that compiles to it, including the benchmark parts and the assemblies. GitHub Actions runs `python scripts/run_requirement.py` on each of those files. A non-zero exit fails the job.

A pass prints the checks that ran, the tolerance, and the spec path. It is a geometry check, not a shop release.

A failure writes `outputs/<spec>-repair.md`. The note comes from the loop. It names the spec and the failed check. The next edit is the spec or the generator. The loop command does not edit the CAD.

Start the next edit from that note:

```bash
python scripts/next_edit.py outputs/<spec>-repair.md
```

The command prints the spec path, the failed checks, and the allowed next edit. The allowed next edit is the spec or the generator. It refuses to run when the note is missing or does not name a spec. It does not edit the CAD or the spec.

After someone changes the spec or the generator, running `python scripts/run_requirement.py` or `python scripts/run_loop.py` again is how the failure is cleared.
