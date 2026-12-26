"""Batch method x basis Benchmark Matrix generator & live status scanner."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from .cluster_parsers import diagnose_qm_log


@dataclass
class MatrixCell:
    molecule: str
    method_basis: str
    status: str  # "MISSING" | "RUNNING" | "CONVERGED" | "WARNING" | "ERROR"
    energy: str = ""
    log_path: str = ""


def sanitize_tag(text: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in text).strip("_")


def generate_orca_input(xyz_text: str, method: str, basis: str, job_type: str = "Opt", nprocs: int = 4) -> str:
    """Generate a clean ORCA input file from XYZ coordinates."""
    lines = [ln.strip() for ln in xyz_text.strip().splitlines() if ln.strip()]
    coord_lines = lines[2:] if len(lines) >= 3 and lines[0].isdigit() else lines
    header = [
        f"! {method} {basis} {job_type}",
        f"%pal nprocs {nprocs} end",
        "%maxcore 2000",
        "* xyz 0 1",
    ]
    return "\n".join(header + coord_lines + ["*", ""])


def generate_slurm_script(job_name: str, inp_filename: str, nprocs: int = 4, walltime: str = "24:00:00") -> str:
    return "\n".join(
        [
            "#!/bin/bash",
            f"#SBATCH --job-name={job_name}",
            f"#SBATCH --ntasks={nprocs}",
            f"#SBATCH --time={walltime}",
            f"#SBATCH --output={job_name}.slurm.out",
            "",
            'ORCA_BIN="$(command -v orca || echo orca)"',
            f'"$ORCA_BIN" "{inp_filename}" > "{Path(inp_filename).stem}.out"',
            "",
        ]
    )


def create_benchmark_campaign(
    out_root: Path,
    xyz_files: list[Path],
    method_basis_pairs: list[tuple[str, str]],
    job_type: str = "Opt",
    nprocs: int = 4,
) -> list[Path]:
    """Create a structured `molecule/method_basis/` campaign directory with inputs and SLURM scripts."""
    out_root = Path(out_root)
    created: list[Path] = []
    for xyz in xyz_files:
        xyz_p = Path(xyz)
        mol_name = sanitize_tag(xyz_p.stem)
        xyz_text = xyz_p.read_text(encoding="utf-8", errors="replace")
        for method, basis in method_basis_pairs:
            mb_tag = sanitize_tag(f"{method}_{basis}")
            job_dir = out_root / mol_name / mb_tag
            job_dir.mkdir(parents=True, exist_ok=True)
            inp_name = f"{mol_name}_{mb_tag}.inp"
            inp_path = job_dir / inp_name
            inp_path.write_text(
                generate_orca_input(xyz_text, method, basis, job_type=job_type, nprocs=nprocs),
                encoding="utf-8",
            )
            slurm_path = job_dir / "submit.slurm"
            slurm_path.write_text(
                generate_slurm_script(f"{mol_name}_{mb_tag}", inp_name, nprocs=nprocs),
                encoding="utf-8",
            )
            created.append(inp_path)
    return created


def scan_benchmark_campaign(campaign_root: Path) -> tuple[list[str], list[str], dict[tuple[str, str], MatrixCell]]:
    """Scan a campaign directory tree and evaluate convergence/energy for every cell."""
    root = Path(campaign_root)
    molecules: list[str] = []
    methods_set: set[str] = set()
    cells: dict[tuple[str, str], MatrixCell] = {}
    if not root.is_dir():
        return ([], [], {})

    for mol_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        mol_name = mol_dir.name
        molecules.append(mol_name)
        for mb_dir in sorted(p for p in mol_dir.iterdir() if p.is_dir()):
            mb_name = mb_dir.name
            methods_set.add(mb_name)
            logs = sorted(
                [p for p in mb_dir.glob("*.out") if not p.name.endswith(".slurm.out")]
                + list(mb_dir.glob("*.log"))
            )
            if not logs:
                cells[(mol_name, mb_name)] = MatrixCell(mol_name, mb_name, "MISSING")
                continue
            log_file = logs[-1]
            text = log_file.read_text(encoding="utf-8", errors="replace")
            rep = diagnose_qm_log(text)
            cells[(mol_name, mb_name)] = MatrixCell(
                molecule=mol_name,
                method_basis=mb_name,
                status=rep.status,
                energy=rep.last_energy,
                log_path=str(log_file),
            )
    return (molecules, sorted(methods_set), cells)


def export_matrix_csv(
    molecules: list[str],
    methods: list[str],
    cells: dict[tuple[str, str], MatrixCell],
) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Molecule"] + methods)
    for mol in molecules:
        row = [mol]
        for mb in methods:
            c = cells.get((mol, mb))
            if not c:
                row.append("")
            elif c.energy:
                row.append(f"{c.energy} ({c.status})")
            else:
                row.append(c.status)
        writer.writerow(row)
    return buf.getvalue()
