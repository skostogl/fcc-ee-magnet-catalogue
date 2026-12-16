"""Write the catalogue tables.

CSV and TFS are the *primary* outputs, and they are tables
usable from code. Excel workbooks and the text catalogues are views built from
these tables, never the other way round, and the formatting code never computes
physics. (The Excel and text views are rebuilt in step 6 of the work plan; this
module currently writes the primary tables only.)

Each table is written as an ``xt.Table`` carrying scalar metadata — ``table``,
``version``, ``configuration``, ``line``, ``beam``, ``rules_hash`` and
``timestamp`` — via ``to_tfs()`` and ``to_csv()``, in the style of the survey
tables acc-models publishes alongside the lattice.

``rules_hash`` is what makes an output interpretable later: a table is only
meaningful together with the rules that produced it.
"""

from __future__ import annotations

import datetime
import hashlib
import subprocess
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

#: Column order of the magnets table. Unknown columns are appended, so a
#: new quantity does not silently disappear from the output.
MAGNET_COLUMNS = [
    "name", "new_name", "family", "element_type", "region", "circuit_region",
    "cell", "side", "sector", "circuit", "additional_circuit",
    "s", "length", "angle",
    "k0", "k1", "k2", "bfield", "qgrad", "qfield", "sgrad", "sfield",
    "betx", "bety", "survey_X", "survey_Y", "survey_Z",
    "partner_beam", "partner_name", "partner_source", "partner_status",
    "sep_h", "sep_v", "sep_3d",
    "description", "comment",
]

DEVICE_COLUMNS = [
    "name", "new_name", "family", "device_type", "region", "s", "length",
    "cell", "side", "sector", "cell_attribution", "associated_quad",
    "quad_distance", "circuit", "k0l", "k0sl", "comment",
]

MULTIPOLE_COLUMNS = [
    "name", "new_name", "family", "multipole_type", "region", "s", "length",
    "circuit", "k3l", "k4l", "comment",
]

CIRCUIT_COLUMNS = [
    "circuit", "kind", "arc", "from_ds", "to_ds", "n_members",
    "length_total", "angle_total", "bfield_mean", "bfield_median",
]


def rules_hash(rules_dir: Path) -> str:
    """Short digest identifying the rule files that produced an output.

    Prefers the git hash of ``catalogue_rules/`` so an output can be traced to a
    reviewed commit; falls back to hashing the file contents when the
    directory is not in a clean git tree, which is the case while editing rules.
    """
    rules_dir = Path(rules_dir)
    if rules_dir.is_dir():
        try:
            result = subprocess.run(
                ["git", "log", "-1", "--format=%h", "--", str(rules_dir)],
                cwd=rules_dir.parent,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            committed = result.stdout.strip()
            dirty = subprocess.run(
                ["git", "status", "--porcelain", "--", str(rules_dir)],
                cwd=rules_dir.parent,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout.strip()
            if committed and not dirty:
                return committed
        except (OSError, subprocess.SubprocessError):
            pass

        digest = hashlib.sha256()
        for path in sorted(rules_dir.rglob("*")):
            if path.is_file():
                digest.update(path.name.encode())
                digest.update(path.read_bytes())
        return f"sha256:{digest.hexdigest()[:12]}"

    return "no-rules-dir"


def order_columns(frame: pd.DataFrame, preferred: Sequence[str]) -> pd.DataFrame:
    """Preferred columns first, in order; anything else appended, sorted."""
    present = [c for c in preferred if c in frame.columns]
    extra = sorted(c for c in frame.columns if c not in preferred)
    return frame[present + extra]


def to_table(frame: pd.DataFrame, metadata: dict[str, Any]) -> Any:
    """Wrap a frame as an ``xt.Table`` with scalar metadata.

    ``col_names`` must list only the real columns: an ``xt.Table`` treats every
    remaining key as a scalar attribute, and including a scalar among the
    columns fails the equal-length check with "Column `table` is not a numpy
    array". Scalar metadata is exactly what the acc-models TFS files carry in
    their header, so the distinction matters.

    Object columns become numpy string arrays, which is what ``to_tfs()`` needs
    to emit a typed header.
    """
    import xtrack as xt

    columns = list(frame.columns)
    data: dict[str, Any] = {}
    for column in columns:
        values = frame[column].to_numpy()
        if values.dtype == object:
            values = np.array(["" if v is None else str(v) for v in values])
        data[column] = values
    data.update(metadata)

    return xt.Table(
        data=data,
        col_names=columns,
        index="name" if "name" in columns else None,
    )


def write_table(
    frame: pd.DataFrame,
    output_dir: Path,
    stem: str,
    metadata: dict[str, Any],
    *,
    formats: Sequence[str] = ("csv", "tfs"),
) -> list[Path]:
    """Write one table in each requested format. Returns the paths written."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    if "csv" in formats:
        path = output_dir / f"{stem}.csv"
        # Metadata goes in a comment header so the CSV stays a plain table.
        with path.open("w") as handle:
            for key, value in metadata.items():
                handle.write(f"# {key} = {value}\n")
            frame.to_csv(handle, index=False)
        written.append(path)

    if "tfs" in formats:
        path = output_dir / f"{stem}.tfs"
        try:
            to_table(frame, metadata).to_tfs(str(path))
            written.append(path)
        except Exception as error:  # pragma: no cover - depends on xtrack build
            # A TFS writer failure must not lose the CSV that already succeeded.
            print(f"    warning: TFS export of {stem} failed: {error}")

    return written


def build_metadata(
    *,
    table: str,
    version: str,
    configuration: str,
    line: str,
    beam: int,
    rules: str,
) -> dict[str, Any]:
    return {
        "table": table,
        "version": version,
        "configuration": configuration,
        "line": line,
        "beam": beam,
        "rules_hash": rules,
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(
            timespec="seconds"
        ),
    }


def circuit_summary(
    rows: Sequence[dict[str, Any]], circuit_of: dict[str, str]
) -> pd.DataFrame:
    """One row per circuit: membership and the totals a powering study needs."""
    by_circuit: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        circuit = circuit_of.get(row["name"])
        if circuit is None:
            continue
        by_circuit.setdefault(circuit, []).append(row)

    records = []
    for circuit, members in sorted(by_circuit.items()):
        fields = np.array([m["bfield"] for m in members], dtype=float)
        kind = (
            "dipole"
            if all(m["element_type"] == "RBend" for m in members)
            else "quadrupole"
            if all(m["element_type"] == "Quadrupole" for m in members)
            else "sextupole"
            if all(m["element_type"] == "Sextupole" for m in members)
            else "mixed"
        )
        records.append(
            {
                "circuit": circuit,
                "kind": kind,
                "n_members": len(members),
                "length_total": sum(m["length"] for m in members),
                "angle_total": sum(m["angle"] for m in members),
                "bfield_mean": float(np.mean(fields)) if len(fields) else float("nan"),
                "bfield_median": float(np.median(fields)) if len(fields) else float("nan"),
            }
        )
    return order_columns(pd.DataFrame(records), CIRCUIT_COLUMNS)
