"""Automated offscreen tests for AgyOps (shared remotes, parsers, QC Doctor, harvester, matrix, UI, IPC)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from PyQt6.QtWidgets import QApplication

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agyops.benchmark_matrix import (
    create_benchmark_campaign,
    export_matrix_csv,
    scan_benchmark_campaign,
)
from agyops.cluster_parsers import (
    ClusterJob,
    build_smart_harvest_rsync_cmd,
    diagnose_qm_log,
    parse_df_quota,
    parse_qstat_output,
    parse_squeue_output,
)
from agyops.ipc import AGYOPS_IPC, send_ipc
from agyops.main_window import AgyOpsMainWindow
from agyops.remotes import RemoteCluster, SharedRemotesStore, VpnProfile, discover_ssh_config_hosts


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    return app


def test_shared_remotes_preserves_cross_app_fields(tmp_path: Path):
    remotes_file = tmp_path / "remotes.json"
    remotes_file.write_text(
        json.dumps(
            {
                "version": 1,
                "remotes": [
                    {
                        "name": "UNAL_HPC",
                        "protocol": "sshfs",
                        "host": "hpc.unal.edu.co",
                        "user": "andres",
                        "port": 2222,
                        "remote_path": "/scratch/andres",
                        "use_slurm": True,
                        "custom_agymol_flag": "keep_me",
                    }
                ],
                "vpns": [],
            }
        ),
        encoding="utf-8",
    )

    store = SharedRemotesStore(remotes_file)
    remotes = store.list_remotes()
    assert len(remotes) == 1
    assert remotes[0].ssh_target == "andres@hpc.unal.edu.co"
    assert remotes[0].extra["custom_agymol_flag"] == "keep_me"

    store.upsert_remote(RemoteCluster(name="LabBox", host="lab.local", user="chem", scheduler="pbs"))
    store.upsert_vpn(VpnProfile(name="UNAL VPN", kind="script", command="/usr/bin/true"))

    raw = json.loads(remotes_file.read_text(encoding="utf-8"))
    unal = next(r for r in raw["remotes"] if r["name"] == "UNAL_HPC")
    assert unal["custom_agymol_flag"] == "keep_me"
    assert unal["use_slurm"] is True
    assert len(raw["remotes"]) == 2
    assert len(raw["vpns"]) == 1


def test_ssh_config_discovery(tmp_path: Path):
    cfg = tmp_path / "ssh_config"
    cfg.write_text(
        "Host *\n  ServerAliveInterval 60\n\nHost unal-hpc\n  HostName 10.1.2.3\n  User andres\n  Port 2200\n",
        encoding="utf-8",
    )
    hosts = discover_ssh_config_hosts(cfg)
    assert len(hosts) == 1
    assert hosts[0].name == "unal-hpc"
    assert hosts[0].ssh_target == "andres@10.1.2.3"
    assert hosts[0].port == 2200


def test_slurm_pbs_and_quota_parsers():
    squeue = "12345|orca_h2o_opt|RUNNING|01:23:45|gpu|/scratch/h2o\n12346|g16_ts|PENDING|0:00|cpu|/scratch/ts\n"
    jobs = parse_squeue_output(squeue, "UNAL")
    assert len(jobs) == 2
    assert jobs[0].engine == "ORCA" and jobs[0].state == "RUNNING"
    assert jobs[1].engine == "Gaussian" and jobs[1].state == "PENDING"

    qstat = (
        "Job ID                    Name             User            Time Use S Queue\n"
        "------------------------- ---------------- --------------- -------- - -----\n"
        "9001.pbs                  brorsen_run      andres          00:45:10 R batch\n"
    )
    pjobs = parse_qstat_output(qstat, "PBS1")
    assert len(pjobs) == 1
    assert pjobs[0].job_id == "9001"
    assert pjobs[0].state == "RUNNING"
    assert pjobs[0].engine == "newBRORSEN"

    df_out = "Filesystem Size Used Avail Use% Mounted on\n/dev/sda1 1.0T 920G 80G 92% /scratch\n"
    summary, pct = parse_df_quota(df_out)
    assert pct == 92
    assert "92%" in summary


def test_qc_doctor_diagnostics():
    orca_ok = (
        "FINAL SINGLE POINT ENERGY      -76.432100123\n"
        "****ORCA TERMINATED NORMALLY****\n"
    )
    rep_ok = diagnose_qm_log(orca_ok)
    assert rep_ok.status == "CONVERGED"
    assert rep_ok.engine == "ORCA"
    assert "-76.432100 Ha" in rep_ok.last_energy

    orca_imag = orca_ok + "   6:   -142.55 cm**-1 ***imaginary mode***\n"
    rep_warn = diagnose_qm_log(orca_imag)
    assert rep_warn.status == "WARNING"
    assert rep_warn.imag_freqs == 1

    scf_fail = "ORCA\nSCF NOT CONVERGED AFTER 125 CYCLES\n"
    rep_err = diagnose_qm_log(scf_fail)
    assert rep_err.status == "ERROR"
    assert "SCF" in rep_err.summary

    disk_fail = "Gaussian, Inc.\nNo space left on device\n"
    assert diagnose_qm_log(disk_fail).status == "ERROR"


def test_smart_harvest_rsync_filters(tmp_path: Path):
    cmd = build_smart_harvest_rsync_cmd("andres@hpc.edu", "/scratch/jobs", tmp_path, port=2222, dry_run=True)
    joined = " ".join(cmd)
    assert "--dry-run" in cmd
    assert "--exclude *.gbw" in joined
    assert "--exclude *.chk" in joined
    assert "--exclude *.rwf" in joined
    assert "--include *.log" in joined
    assert "--include *.xyz" in joined
    assert "--include *.molden.input" in joined


def test_benchmark_matrix_campaign_roundtrip(tmp_path: Path):
    xyz = tmp_path / "water.xyz"
    xyz.write_text("3\nwater\nO 0.0 0.0 0.0\nH 0.75 0.58 0.0\nH -0.75 0.58 0.0\n", encoding="utf-8")
    camp = tmp_path / "campaign"
    created = create_benchmark_campaign(camp, [xyz], [("B3LYP", "def2-SVP"), ("PBE0", "def2-TZVP")])
    assert len(created) == 2

    # Simulate one converged ORCA output
    (camp / "water" / "B3LYP_def2-SVP" / "water_B3LYP_def2-SVP.out").write_text(
        "FINAL SINGLE POINT ENERGY -76.381234\n****ORCA TERMINATED NORMALLY****\n",
        encoding="utf-8",
    )
    mols, methods, cells = scan_benchmark_campaign(camp)
    assert mols == ["water"]
    assert "B3LYP_def2-SVP" in methods
    assert cells[("water", "B3LYP_def2-SVP")].status == "CONVERGED"
    assert cells[("water", "PBE0_def2-TZVP")].status == "MISSING"

    csv_text = export_matrix_csv(mols, methods, cells)
    assert "-76.381234 Ha (CONVERGED)" in csv_text


def test_main_window_ui_theme_and_ipc(qapp, tmp_path: Path):
    store = SharedRemotesStore(tmp_path / "remotes.json")
    store.upsert_remote(RemoteCluster(name="HPC1", host="hpc.local", user="andres"))
    win = AgyOpsMainWindow(store=store, start_ipc=True, enable_tray=False)
    try:
        assert win.remotes_table.rowCount() == 1
        win.populate_jobs_for_display(
            [ClusterJob(cluster="HPC1", job_id="42", name="orca_opt", engine="ORCA", state="RUNNING", elapsed="00:10:00")]
        )
        assert win.jobs_table.rowCount() == 1

        log_f = tmp_path / "test.out"
        log_f.write_text("FINAL SINGLE POINT ENERGY -40.518000\n****ORCA TERMINATED NORMALLY****\n", encoding="utf-8")
        win.inspect_local_log(log_f)
        assert "CONVERGED" in win.lbl_doctor.text()

        was_dark = win._dark_mode
        win.toggle_theme()
        assert win._dark_mode is (not was_dark)

        assert send_ipc(AGYOPS_IPC, {"action": "show"}) is True
        qapp.processEvents()
    finally:
        win.close()


def test_single_instance_new_window_flag():
    from unittest.mock import patch

    import agyops.__main__ as agyops_main

    with patch("agyops.ipc.send_ipc", return_value=True) as mock_send:
        assert agyops_main.main([]) == 0
        mock_send.assert_called_once_with(AGYOPS_IPC, {"action": "show"})
