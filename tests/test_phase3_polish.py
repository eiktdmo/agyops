"""Phase 1-3 regression tests for AgyOps security, parsers, benchmark matrix, and remotes interop."""

from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from agyops.benchmark_matrix import scan_benchmark_campaign
from agyops.cluster_parsers import build_smart_harvest_rsync_cmd, diagnose_qm_log, parse_df_quota
from agyops.remotes import RemoteCluster, SharedRemotesStore, VpnProfile


def test_benchmark_scanner_ignores_slurm_out(tmp_path: Path) -> None:
    cell = tmp_path / "water" / "B3LYP_def2-SVP"
    cell.mkdir(parents=True)
    (cell / "water_B3LYP_def2-SVP.out").write_text(
        "O   R   C   A\nFINAL SINGLE POINT ENERGY -76.345678\n****ORCA TERMINATED NORMALLY****\n",
        encoding="utf-8",
    )
    (cell / "water_B3LYP_def2-SVP.slurm.out").write_text("SLURM wrapper log\n", encoding="utf-8")
    mols, methods, cells = scan_benchmark_campaign(tmp_path)
    assert mols == ["water"]
    assert methods == ["B3LYP_def2-SVP"]
    assert cells[("water", "B3LYP_def2-SVP")].status == "CONVERGED"
    assert "-76.345678" in cells[("water", "B3LYP_def2-SVP")].energy


def test_diagnose_qm_log_converged_after_warning() -> None:
    txt = (
        "O   R   C   A\n"
        "WARNING: SCF not converged on cycle 1\n"
        "FINAL SINGLE POINT ENERGY -100.123456\n"
        "****ORCA TERMINATED NORMALLY****\n"
    )
    rep = diagnose_qm_log(txt)
    assert rep.status == "CONVERGED"


def test_parse_df_quota_wrapped_and_portable() -> None:
    wrapped = (
        "Filesystem Size Used Avail Use% Mounted on\n"
        "lustre-storage.hpc.edu:/scratch/users\n"
        " 10T 8.5T 1.5T 85% /scratch\n"
    )
    summary, pct = parse_df_quota(wrapped)
    assert pct == 85
    assert "1.5T free" in summary


def test_remotes_vpn_schema_interop_and_ftp_filter(tmp_path: Path) -> None:
    store = SharedRemotesStore(tmp_path / "remotes.json")
    store.upsert_remote(RemoteCluster(name="hpc1", host="login.hpc.edu", user="areyes"))
    store.upsert_remote(RemoteCluster(name="ftp1", host="ftp.example.edu", protocol="ftp"))
    store.upsert_vpn(VpnProfile(name="UNAL", kind="openconnect", command="openconnect vpn.unal.edu.co"))

    names = [r.name for r in store.list_remotes()]
    assert names == ["hpc1"]

    raw = store.path.read_text(encoding="utf-8")
    assert '"connect_cmd": "openconnect vpn.unal.edu.co"' in raw
    assert '"protocol": "openconnect"' in raw
    assert '"command": "openconnect vpn.unal.edu.co"' in raw


def test_ssh_base_cmd_has_double_dash_and_rsync_has_s() -> None:
    cl = RemoteCluster(name="hpc1", host="login.hpc.edu", user="areyes")
    cmd = cl.ssh_base_cmd()
    assert "--" in cmd
    assert cmd[-1] == "areyes@login.hpc.edu"
    rcmd = build_smart_harvest_rsync_cmd("areyes@login.hpc.edu", "/scratch/my job", Path("/tmp/out"))
    assert "-s" in rcmd
