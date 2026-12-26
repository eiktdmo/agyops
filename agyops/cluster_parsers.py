"""SLURM/PBS/local job parsers, QC Doctor live log diagnostics, and Smart Rsync Harvester."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ClusterJob:
    cluster: str
    job_id: str
    name: str
    state: str  # "RUNNING" | "PENDING" | "COMPLETED" | "FAILED" | "TIMEOUT" | ...
    elapsed: str = ""
    partition: str = ""
    work_dir: str = ""
    engine: str = ""
    last_energy: str = ""
    doctor_status: str = "OK"


@dataclass
class DoctorReport:
    status: str  # "CONVERGED" | "RUNNING" | "WARNING" | "ERROR"
    engine: str
    summary: str
    last_energy: str = ""
    imag_freqs: int = 0
    suggestions: tuple[str, ...] = ()


# Lightweight valuable QM artifacts to harvest; heavy scratch files are excluded.
HARVEST_INCLUDE_PATTERNS = (
    "*/",
    "*.log",
    "*.out",
    "*.xyz",
    "*.allxyz",
    "*.trj",
    "*.prop",
    "*.molden.input",
    "*.molden",
    "*.inp",
    "*.gjf",
    "*.com",
    "*.hess",
    "*.engrad",
    "*.opt",
    "*.fchk",
    "*.csv",
    "*.json",
)

HARVEST_EXCLUDE_PATTERNS = (
    "*.gbw",
    "*.chk",
    "*.rwf",
    "*.tmp",
    "*.tmp.*",
    "*.densities",
    "*.scfp*",
    "*.scfr*",
    "*.pot",
    "*.int.tmp",
    "core.*",
)


def build_smart_harvest_rsync_cmd(
    ssh_target: str,
    remote_dir: str,
    local_dir: Path,
    port: int = 22,
    dry_run: bool = False,
) -> list[str]:
    """Build an rsync command that harvests lightweight QM outputs while skipping multi-GB scratch."""
    src = f"{ssh_target}:{remote_dir.rstrip('/')}/"
    dst = f"{str(Path(local_dir)).rstrip('/')}/"
    cmd = ["rsync", "-az", "-s", "--prune-empty-dirs"]
    if dry_run:
        cmd.append("--dry-run")
    cmd.extend(["-e", f"ssh -p {int(port)} -o BatchMode=yes -o ConnectTimeout=8"])
    for pat in HARVEST_EXCLUDE_PATTERNS:
        cmd.extend(["--exclude", pat])
    for pat in HARVEST_INCLUDE_PATTERNS:
        cmd.extend(["--include", pat])
    cmd.extend(["--exclude", "*"])
    cmd.extend([src, dst])
    return cmd


def _guess_engine(name: str) -> str:
    low = name.lower()
    if "orca" in low:
        return "ORCA"
    if "g16" in low or "g09" in low or "gauss" in low:
        return "Gaussian"
    if "brorsen" in low:
        return "newBRORSEN"
    if "crest" in low:
        return "CREST"
    if "xtb" in low:
        return "xTB"
    if "pyscf" in low:
        return "PySCF"
    return "QM"


def parse_squeue_output(text: str, cluster_name: str) -> list[ClusterJob]:
    """Parse `squeue -h -o '%i|%j|%T|%M|%P|%Z'` output into ClusterJob records."""
    jobs: list[ClusterJob] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) < 3:
            continue
        job_id = parts[0].strip()
        name = parts[1].strip()
        state = parts[2].strip().upper()
        elapsed = parts[3].strip() if len(parts) > 3 else ""
        partition = parts[4].strip() if len(parts) > 4 else ""
        work_dir = parts[5].strip() if len(parts) > 5 else ""
        jobs.append(
            ClusterJob(
                cluster=cluster_name,
                job_id=job_id,
                name=name,
                state=state,
                elapsed=elapsed,
                partition=partition,
                work_dir=work_dir,
                engine=_guess_engine(name),
            )
        )
    return jobs


def parse_qstat_output(text: str, cluster_name: str) -> list[ClusterJob]:
    """Parse both 6-column `qstat` and 11-column `qstat -a` PBS/Torque output."""
    state_map = {"R": "RUNNING", "Q": "PENDING", "C": "COMPLETED", "H": "HELD", "E": "EXITING"}
    jobs: list[ClusterJob] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("-", "Job ID", "Job id", "Req")):
            continue
        cols = line.split()
        if not cols or not cols[0][0].isdigit():
            continue
        job_id = cols[0].split(".")[0]
        if len(cols) >= 10:
            # qstat -a: JobID Username Queue Jobname SessID NDS TSK ReqMem ReqTime S ElapTime
            queue = cols[2]
            name = cols[3]
            st_code = cols[9]
            elapsed = cols[10] if len(cols) > 10 else ""
        elif len(cols) >= 6:
            # standard qstat: JobID Name User TimeUse S Queue
            name = cols[1]
            elapsed = cols[3]
            st_code = cols[4]
            queue = cols[5]
        else:
            continue
        jobs.append(
            ClusterJob(
                cluster=cluster_name,
                job_id=job_id,
                name=name,
                state=state_map.get(st_code, st_code),
                elapsed=elapsed,
                partition=queue,
                engine=_guess_engine(name),
            )
        )
    return jobs


def parse_df_quota(text: str) -> tuple[str, int]:
    """Parse `df -Ph <path>` (or wrapped `df -h`) output and return (summary_text, percent_used)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        return ("Unknown", 0)
    # Join wrapped 2-line NFS/Lustre mount rows (when last line lacks filesystem column)
    last_cols = lines[-1].split()
    if len(lines) >= 3 and len(last_cols) < 6 and len(lines[-2].split()) == 1:
        cols = lines[-2].split() + last_cols
    else:
        cols = last_cols
    pct = 0
    for c in cols:
        if c.endswith("%") and c[:-1].isdigit():
            pct = int(c[:-1])
            break
    avail = cols[3] if len(cols) >= 4 else "?"
    size = cols[1] if len(cols) >= 2 else "?"
    return (f"{pct}% used ({avail} free of {size})", pct)


_ORCA_ENERGY_RE = re.compile(r"FINAL SINGLE POINT ENERGY\s+(-?\d+\.\d+)")
_GAUSS_ENERGY_RE = re.compile(r"SCF Done:\s+E\([^)]+\)\s*=\s*(-?\d+\.\d+)")
_IMAG_ORCA_RE = re.compile(r"\*\*\*imaginary mode\*\*\*")
_IMAG_GAUSS_RE = re.compile(r"Frequencies\s+--\s+(.*)")


def diagnose_qm_log(log_text: str) -> DoctorReport:
    """Lightweight QC Doctor diagnostics matching agymol & agemacs conventions."""
    low = log_text.lower()
    if "o   r   c   a" in low or "orca terminated normally" in low or "final single point energy" in low:
        engine = "ORCA"
    elif "gaussian, inc." in low or "normal termination of gaussian" in low or "scf done:" in low:
        engine = "Gaussian"
    elif "brorsen" in low:
        engine = "newBRORSEN"
    else:
        engine = "QM"

    energies = _ORCA_ENERGY_RE.findall(log_text) or _GAUSS_ENERGY_RE.findall(log_text)
    last_energy = f"{float(energies[-1]):.6f} Ha" if energies else ""

    imag_count = len(_IMAG_ORCA_RE.findall(log_text))
    if imag_count == 0:
        for m in _IMAG_GAUSS_RE.findall(log_text):
            for tok in m.split():
                try:
                    if float(tok) < -1.0:
                        imag_count += 1
                except ValueError:
                    pass

    # Check normal termination first so earlier non-fatal SCF warnings on converged runs don't false-alarm
    if "orca terminated normally" in low or "normal termination of gaussian" in low:
        if imag_count > 0:
            return DoctorReport(
                status="WARNING",
                engine=engine,
                summary=f"Terminated normally with {imag_count} imaginary frequency(ies)",
                last_energy=last_energy,
                imag_freqs=imag_count,
                suggestions=("If seeking a minimum, displace along the imaginary mode and re-optimize",),
            )
        return DoctorReport(
            status="CONVERGED",
            engine=engine,
            summary="Terminated normally",
            last_energy=last_energy,
            imag_freqs=0,
        )

    # Error patterns
    if "scf not converged" in low or "error termination via lnk1e" in low and "l502" in low:
        return DoctorReport(
            status="ERROR",
            engine=engine,
            summary="SCF failed to converge",
            last_energy=last_energy,
            imag_freqs=imag_count,
            suggestions=("Try SlowConv / VerySlowConv or KDIIS (ORCA) / SCF=(XQC,MaxCycle=256) (Gaussian)",),
        )
    if "link 9999" in low or "l9999" in low or "optimization did not converge" in low:
        return DoctorReport(
            status="ERROR",
            engine=engine,
            summary="Geometry optimization did not converge (max steps reached)",
            last_energy=last_energy,
            imag_freqs=imag_count,
            suggestions=("Restart from latest geometry with Calc_Hess / Opt=(CalcFC,MaxCycles=150)",),
        )
    if "out of memory" in low or "not enough memory" in low or "oom-kill" in low:
        return DoctorReport(
            status="ERROR",
            engine=engine,
            summary="Out of memory / OOM termination",
            last_energy=last_energy,
            imag_freqs=imag_count,
            suggestions=("Increase %maxcore / %mem or reduce MPI ranks to give more RAM per core",),
        )
    if "no space left on device" in low:
        return DoctorReport(
            status="ERROR",
            engine=engine,
            summary="Scratch disk full (No space left on device)",
            last_energy=last_energy,
            imag_freqs=imag_count,
            suggestions=("Clean old .gbw/.chk/.rwf files on scratch or move to $SLURM_TMPDIR",),
        )
    if "aborting the run" in low or "error termination" in low:
        return DoctorReport(
            status="ERROR",
            engine=engine,
            summary="Calculation aborted with error",
            last_energy=last_energy,
            imag_freqs=imag_count,
            suggestions=("Inspect tail of log in agemacs for exact error message",),
        )

    if "orca terminated normally" in low or "normal termination of gaussian" in low:
        if imag_count > 0:
            return DoctorReport(
                status="WARNING",
                engine=engine,
                summary=f"Converged with {imag_count} imaginary frequency(ies)",
                last_energy=last_energy,
                imag_freqs=imag_count,
                suggestions=("Verify if this is an intended TS (1 imag) or displace along imaginary mode in agymol",),
            )
        return DoctorReport(
            status="CONVERGED",
            engine=engine,
            summary="Normal termination (0 imaginary frequencies)",
            last_energy=last_energy,
            imag_freqs=0,
        )

    return DoctorReport(
        status="RUNNING",
        engine=engine,
        summary="In progress (no termination marker yet)",
        last_energy=last_energy,
        imag_freqs=imag_count,
    )
