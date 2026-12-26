"""Background QThread workers for SSH polling, VPN toggling, and Smart Artifact Harvesting."""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from PyQt6.QtCore import QThread, pyqtSignal

from .cluster_parsers import (
    ClusterJob,
    build_smart_harvest_rsync_cmd,
    diagnose_qm_log,
    parse_df_quota,
    parse_qstat_output,
    parse_squeue_output,
)
from .ipc import clean_subprocess_env
from .remotes import RemoteCluster


class ClusterPollWorker(QThread):
    """Poll one or more remote clusters for SLURM/PBS queues and scratch quota."""

    jobs_ready = pyqtSignal(str, list, str, int)  # cluster_name, jobs, quota_text, quota_pct
    poll_error = pyqtSignal(str, str)

    def __init__(self, clusters: list[RemoteCluster], parent=None) -> None:
        super().__init__(parent)
        self._clusters = list(clusters)

    def run(self) -> None:
        env = clean_subprocess_env()
        for cl in self._clusters:
            if self.isInterruptionRequested():
                break
            try:
                if cl.scheduler == "local":
                    self.jobs_ready.emit(cl.name, [], "local", 0)
                    continue
                if cl.scheduler == "pbs":
                    q_cmd = 'qstat -a -u "$USER" 2>/dev/null || true'
                else:
                    q_cmd = "squeue -u $USER -h -o '%i|%j|%T|%M|%P|%Z' 2>/dev/null || true"
                q_path = shlex.quote(cl.remote_path or "~")
                remote_cmd = f"{q_cmd}; echo '___AGYOPS_DF___'; df -Ph {q_path} 2>/dev/null || true"
                res = subprocess.run(
                    cl.ssh_base_cmd(connect_timeout=6) + [remote_cmd],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=12,
                    env=env,
                )
                if res.returncode != 0 and not res.stdout.strip():
                    self.poll_error.emit(cl.name, res.stderr.strip() or f"SSH exit {res.returncode}")
                    continue
                q_part, _, df_part = res.stdout.partition("___AGYOPS_DF___")
                jobs: list[ClusterJob] = (
                    parse_qstat_output(q_part, cl.name)
                    if cl.scheduler == "pbs"
                    else parse_squeue_output(q_part, cl.name)
                )
                quota_text, quota_pct = parse_df_quota(df_part)
                self.jobs_ready.emit(cl.name, jobs, quota_text, quota_pct)
            except Exception as exc:
                self.poll_error.emit(cl.name, str(exc))


class SmartHarvestWorker(QThread):
    """Run smart rsync artifact harvesting (skipping multi-GB scratch files)."""

    harvest_done = pyqtSignal(str, bool, str)  # cluster_name, ok, summary

    def __init__(self, cluster: RemoteCluster, local_dir: Path, dry_run: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._cluster = cluster
        self._local_dir = Path(local_dir)
        self._dry_run = dry_run

    def run(self) -> None:
        self._local_dir.mkdir(parents=True, exist_ok=True)
        cmd = build_smart_harvest_rsync_cmd(
            ssh_target=self._cluster.ssh_target,
            remote_dir=self._cluster.remote_path,
            local_dir=self._local_dir,
            port=self._cluster.port,
            dry_run=self._dry_run,
        )
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=180,
                env=clean_subprocess_env(),
            )
            ok = res.returncode == 0
            msg = res.stdout.strip() or res.stderr.strip() or ("Harvested cleanly" if ok else f"rsync exit {res.returncode}")
            self.harvest_done.emit(self._cluster.name, ok, msg)
        except Exception as exc:
            self.harvest_done.emit(self._cluster.name, False, str(exc))


class LogTailWorker(QThread):
    """Tail a local or remote QM log file and run QC Doctor diagnostics."""

    log_ready = pyqtSignal(str, str, str)  # text, status, summary

    def __init__(self, path: str, cluster: RemoteCluster | None = None, lines: int = 120, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._cluster = cluster
        self._lines = lines

    def run(self) -> None:
        try:
            if self._cluster is None:
                p = Path(self._path)
                content = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
                tail = "\n".join(content.splitlines()[-self._lines :])
                rep = diagnose_qm_log(content)
            else:
                safe_lines = max(1, min(int(self._lines), 2000))
                res = subprocess.run(
                    self._cluster.ssh_base_cmd(connect_timeout=6) + [f"tail -n {safe_lines} {shlex.quote(self._path)}"],
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=12,
                    env=clean_subprocess_env(),
                )
                tail = res.stdout
                rep = diagnose_qm_log(tail)
            self.log_ready.emit(tail, rep.status, f"{rep.engine}: {rep.summary} {rep.last_energy}".strip())
        except Exception as exc:
            self.log_ready.emit("", "ERROR", str(exc))
