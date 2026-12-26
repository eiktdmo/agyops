"""CLI entry point for AgyOps."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, configure_linux_display_platform
from .cluster_parsers import build_smart_harvest_rsync_cmd
from .remotes import SharedRemotesStore, discover_system_vpns


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agyops", description="AgyOps — Unified VPN, SSH & Multi-Cluster HPC Control Center")
    parser.add_argument("--tray", action="store_true", help="Start minimized to the system tray")
    parser.add_argument(
        "--new-window",
        action="store_true",
        help="Force opening a new window instead of reusing a running instance",
    )
    parser.add_argument("--status", action="store_true", help="Print configured clusters and VPNs and exit")
    parser.add_argument("--harvest-cmd", metavar="CLUSTER", help="Print the smart rsync harvest command for CLUSTER")
    parser.add_argument("--version", action="version", version=f"agyops {__version__}")
    args = parser.parse_args(argv)

    store = SharedRemotesStore()
    if args.status:
        remotes = store.list_remotes()
        vpns = store.list_vpns() or discover_system_vpns()
        print(f"Shared remotes file: {store.path}")
        print(f"Clusters ({len(remotes)}):")
        for r in remotes:
            print(f"  - {r.name}: {r.ssh_target}:{r.port} ({r.scheduler}) -> {r.remote_path}")
        print(f"VPNs ({len(vpns)}):")
        for v in vpns:
            print(f"  - {v.name} [{v.kind}]: {v.command}")
        return 0

    if args.harvest_cmd:
        match = next((r for r in store.list_remotes() if r.name == args.harvest_cmd), None)
        if not match:
            print(f"Cluster '{args.harvest_cmd}' not found in {store.path}", file=sys.stderr)
            return 1
        cmd = build_smart_harvest_rsync_cmd(
            match.ssh_target,
            match.remote_path,
            Path(match.local_harvest_dir or (Path.home() / "HPC_Harvest" / match.name)),
            port=match.port,
        )
        import shlex

        print(shlex.join(cmd))
        return 0

    configure_linux_display_platform()

    from PyQt6.QtWidgets import QApplication

    from .ipc import AGYOPS_IPC, send_ipc
    from .main_window import AgyOpsMainWindow

    if not args.tray and not args.new_window and send_ipc(AGYOPS_IPC, {"action": "show"}):
        return 0

    app = QApplication(sys.argv)
    app.setApplicationName("AgyOps")
    app.setDesktopFileName("agyops")
    _icon_path = Path(__file__).resolve().parent.parent / "assets" / "icon-256.png"
    if _icon_path.is_file():
        from PyQt6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(_icon_path)))
    win = AgyOpsMainWindow(store=store)
    if args.tray:
        from PyQt6.QtWidgets import QSystemTrayIcon

        if not QSystemTrayIcon.isSystemTrayAvailable():
            win.show()
    else:
        win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
