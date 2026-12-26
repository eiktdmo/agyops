"""Main window & System Tray for AgyOps — Unified VPN, SSH & Multi-Cluster HPC Control Center."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap
from PyQt6.QtNetwork import QLocalServer
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .benchmark_matrix import (
    create_benchmark_campaign,
    export_matrix_csv,
    scan_benchmark_campaign,
)
from .cluster_parsers import ClusterJob, diagnose_qm_log
from .ipc import (
    AGYOPS_IPC,
    clean_subprocess_env,
    open_in_agemacs,
    open_in_agyfiles,
    open_in_agymol,
    probe_and_prepare_server,
    send_desktop_notification,
)
from .remotes import (
    RemoteCluster,
    SharedRemotesStore,
    VpnProfile,
    discover_ssh_config_hosts,
    discover_system_vpns,
)
from .theme import apply_theme
from .workers import ClusterPollWorker, LogTailWorker, SmartHarvestWorker


def _make_tray_icon() -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor("#059669"))
    p.setPen(QColor("#38bdf8"))
    p.drawRoundedRect(3, 3, 26, 26, 6, 6)
    p.setPen(QColor("#ffffff"))
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "OPS")
    p.end()
    return QIcon(pix)


class AddClusterDialog(QDialog):
    """Non-modal-friendly dialog to add or edit a shared SSH/HPC cluster profile."""

    def __init__(self, parent: QWidget | None = None, existing: RemoteCluster | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("SSH / HPC Cluster Profile")
        self.resize(420, 280)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.ed_name = QLineEdit(existing.name if existing else "")
        self.ed_host = QLineEdit(existing.host if existing else "")
        self.ed_user = QLineEdit(existing.user if existing else "")
        self.sp_port = QSpinBox()
        self.sp_port.setRange(1, 65535)
        self.sp_port.setValue(existing.port if existing else 22)
        self.ed_rpath = QLineEdit(existing.remote_path if existing else "/scratch")
        self.cb_sched = QComboBox()
        self.cb_sched.addItems(["slurm", "pbs", "local"])
        if existing and existing.scheduler in ("slurm", "pbs", "local"):
            self.cb_sched.setCurrentText(existing.scheduler)
        self.ed_harvest = QLineEdit(existing.local_harvest_dir if existing else str(Path.home() / "HPC_Harvest"))

        form.addRow("Name:", self.ed_name)
        form.addRow("Host:", self.ed_host)
        form.addRow("User:", self.ed_user)
        form.addRow("Port:", self.sp_port)
        form.addRow("Remote Path:", self.ed_rpath)
        form.addRow("Scheduler:", self.cb_sched)
        form.addRow("Local Harvest Dir:", self.ed_harvest)
        lay.addLayout(form)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def to_cluster(self) -> RemoteCluster:
        sched = self.cb_sched.currentText()
        return RemoteCluster(
            name=self.ed_name.text().strip() or self.ed_host.text().strip(),
            host=self.ed_host.text().strip(),
            user=self.ed_user.text().strip(),
            port=int(self.sp_port.value()),
            remote_path=self.ed_rpath.text().strip() or "~",
            use_slurm=(sched == "slurm"),
            scheduler=sched,
            local_harvest_dir=self.ed_harvest.text().strip(),
        )


class AgyOpsMainWindow(QMainWindow):
    """Unified VPN, SSH, Multi-Cluster HPC Fleet Monitor & Benchmark Matrix."""

    def __init__(
        self,
        store: SharedRemotesStore | None = None,
        start_ipc: bool = True,
        enable_tray: bool = True,
    ) -> None:
        super().__init__()
        self.setWindowTitle("AgyOps — VPN, SSH & Multi-Cluster HPC Control Center")
        self.resize(1320, 800)

        self.settings = QSettings("AgyApps", "AgyOps")
        self.store = store or SharedRemotesStore()
        self._dark_mode = bool(self.settings.value("dark_mode", True, type=bool))
        self._jobs_by_cluster: dict[str, list[ClusterJob]] = {}
        self._prev_states: dict[tuple[str, str], str] = {}
        self._quotas: dict[str, tuple[str, int]] = {}
        self._active_workers: list[QThread] = []
        self._ipc_server: QLocalServer | None = None
        self._tray: QSystemTrayIcon | None = None
        self._campaign_root: Path | None = None

        self._build_ui()
        self._build_toolbar()
        apply_theme(QApplication.instance(), dark=self._dark_mode)
        self.refresh_remotes_table()
        self.refresh_vpns_table()

        if start_ipc:
            self._start_ipc_server()
        if enable_tray and QSystemTrayIcon.isSystemTrayAvailable():
            self._setup_tray()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(60_000)
        self._poll_timer.timeout.connect(self.poll_all_clusters)

    def _build_toolbar(self) -> None:
        tb = QToolBar("AgyOps Toolbar", self)
        tb.setMovable(False)
        self.addToolBar(tb)

        act_poll = QAction("Poll Clusters", self)
        act_poll.setShortcut(QKeySequence("F5"))
        act_poll.triggered.connect(self.poll_all_clusters)
        tb.addAction(act_poll)

        self.act_auto = QAction("Auto-Poll (60s)", self)
        self.act_auto.setCheckable(True)
        self.act_auto.triggered.connect(self._toggle_auto_poll)
        tb.addAction(self.act_auto)

        tb.addSeparator()
        act_add_cl = QAction("+ Add Cluster", self)
        act_add_cl.triggered.connect(self.add_cluster_dialog)
        tb.addAction(act_add_cl)

        act_import_ssh = QAction("Import ~/.ssh/config", self)
        act_import_ssh.triggered.connect(self.import_ssh_hosts)
        tb.addAction(act_import_ssh)

        tb.addSeparator()
        act_theme = QAction("Toggle Theme", self)
        act_theme.setShortcut(QKeySequence("Ctrl+Shift+T"))
        act_theme.triggered.connect(self.toggle_theme)
        tb.addAction(act_theme)

    def _build_ui(self) -> None:
        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        # ---- Tab 1: Fleet & Live Jobs ----
        tab_fleet = QWidget()
        flay = QVBoxLayout(tab_fleet)
        splitter = QSplitter(Qt.Orientation.Vertical)

        top_w = QWidget()
        tlay = QVBoxLayout(top_w)
        tlay.setContentsMargins(0, 0, 0, 0)
        self.jobs_table = QTableWidget(0, 8)
        self.jobs_table.setHorizontalHeaderLabels(
            ["Cluster", "Job ID", "Name", "Engine", "State", "Elapsed", "Last Energy", "QC Doctor"]
        )
        self.jobs_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.jobs_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.jobs_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tlay.addWidget(self.jobs_table)

        act_row = QHBoxLayout()
        btn_harvest = QPushButton("Smart Harvest Outputs (rsync)")
        btn_harvest.clicked.connect(self.harvest_selected_cluster)
        act_row.addWidget(btn_harvest)

        btn_inspect_log = QPushButton("Inspect Local QM Log...")
        btn_inspect_log.clicked.connect(self.inspect_local_log_dialog)
        act_row.addWidget(btn_inspect_log)

        btn_agymol = QPushButton("Open in agymol")
        btn_agymol.clicked.connect(self.open_selected_in_agymol)
        act_row.addWidget(btn_agymol)

        btn_agemacs = QPushButton("Open in agemacs")
        btn_agemacs.clicked.connect(self.open_selected_in_agemacs)
        act_row.addWidget(btn_agemacs)

        btn_agyfiles = QPushButton("Open in agyfiles")
        btn_agyfiles.clicked.connect(self.open_selected_in_agyfiles)
        act_row.addWidget(btn_agyfiles)
        act_row.addStretch(1)
        tlay.addLayout(act_row)
        splitter.addWidget(top_w)

        bot_w = QWidget()
        blay = QVBoxLayout(bot_w)
        blay.setContentsMargins(0, 4, 0, 0)
        self.lbl_doctor = QLabel("QC Doctor Live Log Tailer — select a job or open a local QM log")
        self.lbl_doctor.setStyleSheet("font-weight: bold;")
        blay.addWidget(self.lbl_doctor)
        self.log_viewer = QPlainTextEdit()
        self.log_viewer.setReadOnly(True)
        blay.addWidget(self.log_viewer)
        splitter.addWidget(bot_w)
        splitter.setSizes([460, 240])
        flay.addWidget(splitter)
        self.tabs.addTab(tab_fleet, "Fleet & Jobs")

        # ---- Tab 2: VPN & Shared Remotes ----
        tab_rem = QWidget()
        rlay = QVBoxLayout(tab_rem)

        rlay.addWidget(QLabel("VPN Profiles (UNAL OpenConnect, NetworkManager, Tailscale, Custom Scripts)"))
        self.vpn_table = QTableWidget(0, 4)
        self.vpn_table.setHorizontalHeaderLabels(["Name", "Type", "Connect Command", "Disconnect Command"])
        self.vpn_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.vpn_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        rlay.addWidget(self.vpn_table, 1)

        vpn_btns = QHBoxLayout()
        btn_vpn_up = QPushButton("Connect Selected VPN")
        btn_vpn_up.clicked.connect(lambda: self._run_selected_vpn(connect=True))
        vpn_btns.addWidget(btn_vpn_up)
        btn_vpn_dn = QPushButton("Disconnect Selected VPN")
        btn_vpn_dn.clicked.connect(lambda: self._run_selected_vpn(connect=False))
        vpn_btns.addWidget(btn_vpn_dn)
        btn_vpn_disc = QPushButton("Auto-Discover System VPNs")
        btn_vpn_disc.clicked.connect(self.discover_and_add_vpns)
        vpn_btns.addWidget(btn_vpn_disc)
        vpn_btns.addStretch(1)
        rlay.addLayout(vpn_btns)

        rlay.addWidget(QLabel(f"Shared SSH / HPC Clusters ({self.store.path})"))
        self.remotes_table = QTableWidget(0, 6)
        self.remotes_table.setHorizontalHeaderLabels(
            ["Name", "Target", "Port", "Remote Path", "Scheduler", "Scratch Quota"]
        )
        self.remotes_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.remotes_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        rlay.addWidget(self.remotes_table, 2)

        rem_btns = QHBoxLayout()
        btn_add_r = QPushButton("+ Add Cluster")
        btn_add_r.clicked.connect(self.add_cluster_dialog)
        rem_btns.addWidget(btn_add_r)
        btn_del_r = QPushButton("Remove Selected")
        btn_del_r.clicked.connect(self.remove_selected_cluster)
        rem_btns.addWidget(btn_del_r)
        rem_btns.addStretch(1)
        rlay.addLayout(rem_btns)
        self.tabs.addTab(tab_rem, "VPN & Shared Remotes")

        # ---- Tab 3: Benchmark Matrix ----
        tab_bench = QWidget()
        bmlay = QVBoxLayout(tab_bench)
        bm_top = QHBoxLayout()
        btn_scan_bm = QPushButton("Open / Scan Campaign Folder...")
        btn_scan_bm.clicked.connect(self.choose_and_scan_campaign)
        bm_top.addWidget(btn_scan_bm)

        btn_gen_bm = QPushButton("Generate Benchmark Grid...")
        btn_gen_bm.clicked.connect(self.generate_campaign_dialog)
        bm_top.addWidget(btn_gen_bm)

        btn_exp_csv = QPushButton("Export CSV...")
        btn_exp_csv.clicked.connect(self.export_campaign_csv)
        bm_top.addWidget(btn_exp_csv)
        bm_top.addStretch(1)
        bmlay.addLayout(bm_top)

        self.matrix_table = QTableWidget(0, 0)
        self.matrix_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        bmlay.addWidget(self.matrix_table, 1)
        self.tabs.addTab(tab_bench, "Benchmark Matrix")

        self.statusBar().showMessage(f"Shared remotes store: {self.store.path}")

    # ------------------------------------------------------------------
    # Tray & IPC
    # ------------------------------------------------------------------
    def _setup_tray(self) -> None:
        self._tray = QSystemTrayIcon(_make_tray_icon(), self)
        menu = QMenu()
        act_show = menu.addAction("Show AgyOps Dashboard")
        act_show.triggered.connect(self.showNormal)
        act_poll = menu.addAction("Poll Clusters Now")
        act_poll.triggered.connect(self.poll_all_clusters)
        menu.addSeparator()
        act_quit = menu.addAction("Quit AgyOps")
        act_quit.triggered.connect(QApplication.quit)
        self._tray.setContextMenu(menu)
        self._tray.setToolTip("AgyOps — HPC & VPN Control Center")
        self._tray.show()

    def _start_ipc_server(self) -> None:
        self._ipc_server = QLocalServer(self)
        if probe_and_prepare_server(self._ipc_server, AGYOPS_IPC):
            self._ipc_server.newConnection.connect(self._on_ipc_connection)

    def _on_ipc_connection(self) -> None:
        if not self._ipc_server:
            return
        sock = self._ipc_server.nextPendingConnection()
        if not sock:
            return

        def _read() -> None:
            raw = bytes(sock.readAll()).decode("utf-8", errors="replace")
            for line in raw.splitlines():
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if msg.get("action") == "show":
                    self.showNormal()
                    self.raise_()
                    self.activateWindow()
                elif msg.get("action") == "poll":
                    self.poll_all_clusters()
            sock.disconnectFromServer()
            sock.deleteLater()

        sock.readyRead.connect(_read)

    # ------------------------------------------------------------------
    # Fleet & Polling
    # ------------------------------------------------------------------
    def _toggle_auto_poll(self, checked: bool) -> None:
        if checked:
            self._poll_timer.start()
            self.poll_all_clusters()
        else:
            self._poll_timer.stop()

    def poll_all_clusters(self) -> None:
        clusters = self.store.list_remotes()
        if not clusters:
            self.statusBar().showMessage("No remote clusters configured yet. Add one in VPN & Shared Remotes.")
            return
        worker = ClusterPollWorker(clusters, self)
        worker.jobs_ready.connect(self._on_cluster_jobs_ready)
        worker.poll_error.connect(self._on_cluster_poll_error)
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        worker.start()
        self.statusBar().showMessage(f"Polling {len(clusters)} cluster(s)...")

    def _cleanup_worker(self, worker: QThread) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)

    def _on_cluster_jobs_ready(self, cluster_name: str, jobs: list, quota_text: str, quota_pct: int) -> None:
        # Detect state transitions for desktop notifications
        for j in jobs:
            key = (cluster_name, j.job_id)
            prev = self._prev_states.get(key)
            if prev and prev != j.state and j.state in ("COMPLETED", "FAILED", "TIMEOUT"):
                send_desktop_notification(
                    f"AgyOps: {j.name} ({j.state})",
                    f"Cluster {cluster_name} — Job {j.job_id} changed {prev} -> {j.state}",
                    urgency="critical" if j.state != "COMPLETED" else "normal",
                )
            self._prev_states[key] = j.state

        if quota_pct >= 90:
            if not hasattr(self, "_quota_alerted"):
                self._quota_alerted: set[str] = set()
            if cluster_name not in self._quota_alerted:
                self._quota_alerted.add(cluster_name)
                send_desktop_notification(
                    f"AgyOps: Scratch Quota Warning ({cluster_name})",
                    f"{quota_text} — consider cleaning .gbw/.chk scratch files.",
                    urgency="critical",
                )
        elif hasattr(self, "_quota_alerted"):
            self._quota_alerted.discard(cluster_name)

        self._jobs_by_cluster[cluster_name] = jobs
        self._quotas[cluster_name] = (quota_text, quota_pct)
        self.refresh_jobs_table()
        self.refresh_remotes_table()
        self.statusBar().showMessage(f"Updated {cluster_name}: {len(jobs)} job(s) | Quota: {quota_text}")

    def _on_cluster_poll_error(self, cluster_name: str, err: str) -> None:
        self.statusBar().showMessage(f"Poll error on {cluster_name}: {err}")

    def populate_jobs_for_display(self, jobs: list[ClusterJob]) -> None:
        """Directly populate the jobs table (also convenient for local scans and tests)."""
        self._jobs_by_cluster.clear()
        for j in jobs:
            self._jobs_by_cluster.setdefault(j.cluster, []).append(j)
        self.refresh_jobs_table()

    def refresh_jobs_table(self) -> None:
        all_jobs = [j for jlist in self._jobs_by_cluster.values() for j in jlist]
        self.jobs_table.setRowCount(len(all_jobs))
        for row, j in enumerate(all_jobs):
            vals = [j.cluster, j.job_id, j.name, j.engine, j.state, j.elapsed, j.last_energy, j.doctor_status]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col == 4:
                    if j.state == "RUNNING":
                        item.setForeground(QColor("#38bdf8"))
                    elif j.state == "COMPLETED":
                        item.setForeground(QColor("#22c55e"))
                    elif j.state in ("FAILED", "TIMEOUT"):
                        item.setForeground(QColor("#ef4444"))
                self.jobs_table.setItem(row, col, item)

    def harvest_selected_cluster(self) -> None:
        clusters = self.store.list_remotes()
        if not clusters:
            return
        cl = clusters[0]
        # Prefer the cluster of the selected job row when on Fleet tab
        j_row = self.jobs_table.currentRow()
        if 0 <= j_row < self.jobs_table.rowCount():
            c_item = self.jobs_table.item(j_row, 0)
            if c_item and c_item.text():
                match = next((c for c in clusters if c.name == c_item.text()), None)
                if match is not None:
                    cl = match
        else:
            row = self.remotes_table.currentRow()
            if 0 <= row < len(clusters):
                cl = clusters[row]
        local_dir = Path(cl.local_harvest_dir or (Path.home() / "HPC_Harvest" / cl.name))
        worker = SmartHarvestWorker(cl, local_dir, parent=self)
        worker.harvest_done.connect(
            lambda name, ok, msg: self.statusBar().showMessage(
                f"Harvest {name} ({'OK' if ok else 'ERR'}): {msg[:120]}"
            )
        )
        self._active_workers.append(worker)
        worker.finished.connect(lambda: self._cleanup_worker(worker))
        worker.start()
        self.statusBar().showMessage(f"Harvesting lightweight QM outputs from {cl.name} -> {local_dir}...")

    def inspect_local_log_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Inspect QM Log", "", "QM Logs (*.out *.log *.txt);;All (*)"
        )
        if path:
            self.inspect_local_log(Path(path))

    def inspect_local_log(self, log_path: Path) -> None:
        text = log_path.read_text(encoding="utf-8", errors="replace")
        rep = diagnose_qm_log(text)
        self.lbl_doctor.setText(f"QC Doctor [{rep.status}] ({rep.engine}): {rep.summary} {rep.last_energy}")
        self.log_viewer.setPlainText("\n".join(text.splitlines()[-150:]))
        self._last_inspected_file = str(log_path)

    def open_selected_in_agymol(self) -> None:
        path = getattr(self, "_last_inspected_file", "")
        if path:
            open_in_agymol(path)

    def open_selected_in_agemacs(self) -> None:
        path = getattr(self, "_last_inspected_file", "")
        if path:
            open_in_agemacs([path])

    def open_selected_in_agyfiles(self) -> None:
        path = getattr(self, "_last_inspected_file", "")
        folder = str(Path(path).parent) if path else str(Path.home())
        open_in_agyfiles(folder)

    # ------------------------------------------------------------------
    # VPN & Shared Remotes CRUD
    # ------------------------------------------------------------------
    def refresh_remotes_table(self) -> None:
        clusters = self.store.list_remotes()
        self.remotes_table.setRowCount(len(clusters))
        for row, cl in enumerate(clusters):
            quota_text, _ = self._quotas.get(cl.name, ("—", 0))
            vals = [cl.name, cl.ssh_target, str(cl.port), cl.remote_path, cl.scheduler, quota_text]
            for col, val in enumerate(vals):
                self.remotes_table.setItem(row, col, QTableWidgetItem(val))

    def refresh_vpns_table(self) -> None:
        vpns = self.store.list_vpns()
        self.vpn_table.setRowCount(len(vpns))
        for row, v in enumerate(vpns):
            for col, val in enumerate([v.name, v.kind, v.command, v.disconnect_command]):
                self.vpn_table.setItem(row, col, QTableWidgetItem(val))

    def add_cluster_dialog(self) -> None:
        dlg = AddClusterDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            cl = dlg.to_cluster()
            if cl.host:
                self.store.upsert_remote(cl)
                self.refresh_remotes_table()

    def remove_selected_cluster(self) -> None:
        row = self.remotes_table.currentRow()
        if row < 0:
            return
        name = self.remotes_table.item(row, 0).text()
        if self.store.remove_remote(name):
            self.refresh_remotes_table()

    def import_ssh_hosts(self) -> None:
        hosts = discover_ssh_config_hosts()
        for h in hosts:
            self.store.upsert_remote(h)
        self.refresh_remotes_table()
        self.statusBar().showMessage(f"Imported {len(hosts)} host(s) from ~/.ssh/config")

    def discover_and_add_vpns(self) -> None:
        vpns = discover_system_vpns()
        for v in vpns:
            self.store.upsert_vpn(v)
        self.refresh_vpns_table()
        self.statusBar().showMessage(f"Discovered {len(vpns)} VPN profile(s)")

    def _run_selected_vpn(self, connect: bool) -> None:
        row = self.vpn_table.currentRow()
        vpns = self.store.list_vpns()
        if not (0 <= row < len(vpns)):
            return
        vpn = vpns[row]
        cmd = vpn.command if connect else vpn.disconnect_command
        if not cmd:
            return
        subprocess.Popen(["bash", "-lc", cmd], env=clean_subprocess_env(), start_new_session=True)
        self.statusBar().showMessage(f"{'Connecting' if connect else 'Disconnecting'} VPN: {vpn.name}")

    # ------------------------------------------------------------------
    # Benchmark Matrix
    # ------------------------------------------------------------------
    def choose_and_scan_campaign(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select Benchmark Campaign Folder")
        if folder:
            self.load_benchmark_campaign(Path(folder))

    def load_benchmark_campaign(self, root: Path) -> None:
        self._campaign_root = Path(root)
        mols, methods, cells = scan_benchmark_campaign(self._campaign_root)
        self._last_matrix = (mols, methods, cells)
        self.matrix_table.setRowCount(len(mols))
        self.matrix_table.setColumnCount(len(methods))
        self.matrix_table.setVerticalHeaderLabels(mols)
        self.matrix_table.setHorizontalHeaderLabels(methods)
        colors = {
            "CONVERGED": QColor("#22c55e"),
            "WARNING": QColor("#facc15"),
            "ERROR": QColor("#ef4444"),
            "RUNNING": QColor("#38bdf8"),
        }
        for r, mol in enumerate(mols):
            for c, mb in enumerate(methods):
                cell = cells.get((mol, mb))
                txt = f"{cell.energy}\n[{cell.status}]" if cell and cell.energy else (cell.status if cell else "—")
                item = QTableWidgetItem(txt)
                if cell and cell.status in colors:
                    item.setForeground(colors[cell.status])
                self.matrix_table.setItem(r, c, item)
        self.statusBar().showMessage(f"Scanned campaign: {len(mols)} molecules x {len(methods)} method/basis combos")

    def generate_campaign_dialog(self) -> None:
        xyzs, _ = QFileDialog.getOpenFileNames(self, "Select XYZ Geometries", "", "XYZ Files (*.xyz)")
        if not xyzs:
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Select Output Campaign Directory")
        if not out_dir:
            return
        pairs = [("B3LYP", "def2-SVP"), ("PBE0", "def2-TZVP"), ("wB97X-D3", "def2-TZVP")]
        created = create_benchmark_campaign(Path(out_dir), [Path(x) for x in xyzs], pairs)
        self.load_benchmark_campaign(Path(out_dir))
        self.statusBar().showMessage(f"Generated {len(created)} benchmark inputs + SLURM scripts in {out_dir}")

    def export_campaign_csv(self) -> None:
        if not hasattr(self, "_last_matrix"):
            return
        mols, methods, cells = self._last_matrix
        out, _ = QFileDialog.getSaveFileName(self, "Export Benchmark Matrix CSV", "benchmark_matrix.csv", "CSV (*.csv)")
        if out:
            Path(out).write_text(export_matrix_csv(mols, methods, cells), encoding="utf-8")
            self.statusBar().showMessage(f"Exported benchmark matrix to {out}")

    def toggle_theme(self) -> None:
        self._dark_mode = not self._dark_mode
        self.settings.setValue("dark_mode", self._dark_mode)
        apply_theme(QApplication.instance(), dark=self._dark_mode)

    def closeEvent(self, event) -> None:
        self._poll_timer.stop()
        if self._ipc_server:
            self._ipc_server.close()
        if self._tray:
            self._tray.hide()
        super().closeEvent(event)
