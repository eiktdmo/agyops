"""Shared remotes & VPN store compatible with agymol, agemacs, and agyfiles.

Reads and writes `~/.config/agyapps/remotes.json` (or `AGYAPPS_REMOTES_PATH`)
while preserving unknown fields so all 4+ AgyApps share a single source of truth.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def shared_remotes_path() -> Path:
    override = os.environ.get("AGYAPPS_REMOTES_PATH")
    if override:
        return Path(override)
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "agyapps" / "remotes.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "agyapps" / "remotes.json"


@dataclass
class RemoteCluster:
    name: str
    host: str
    user: str = ""
    port: int = 22
    remote_path: str = "~"
    protocol: str = "sshfs"
    use_slurm: bool = True
    scheduler: str = "slurm"  # "slurm" | "pbs" | "local"
    local_harvest_dir: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ssh_target(self) -> str:
        if "@" in self.host or not self.user:
            return self.host
        return f"{self.user}@{self.host}"

    def ssh_base_cmd(self, connect_timeout: int = 8) -> list[str]:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={connect_timeout}",
            "-p",
            str(self.port),
        ]
        if os.name != "nt":
            cm_dir = Path.home() / ".cache" / "agyops"
            try:
                cm_dir.mkdir(parents=True, exist_ok=True)
                os.chmod(cm_dir, 0o700)
            except OSError:
                pass
            cmd.extend([
                "-o", "ControlMaster=auto",
                "-o", "ControlPersist=10m",
                "-o", f"ControlPath={cm_dir / 'cm_%C'}",
            ])
        id_file = str(self.extra.get("identity_file") or "").strip()
        if id_file and os.path.isfile(os.path.expanduser(id_file)):
            cmd.extend(["-i", os.path.expanduser(id_file), "-o", "IdentitiesOnly=yes"])
        cmd.extend(["--", self.ssh_target])
        return cmd

    def to_dict(self) -> dict[str, Any]:
        out = {k: v for k, v in self.extra.items() if k != "password"}
        out.update(
            {
                "name": self.name,
                "protocol": self.protocol,
                "host": self.host,
                "user": self.user,
                "port": int(self.port),
                "remote_path": self.remote_path,
                "use_slurm": bool(self.use_slurm),
                "scheduler": self.scheduler,
            }
        )
        if self.local_harvest_dir:
            out["local_harvest_dir"] = self.local_harvest_dir
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RemoteCluster":
        known = {"name", "protocol", "host", "user", "port", "remote_path", "use_slurm", "scheduler", "local_harvest_dir", "password"}
        extra = {k: v for k, v in data.items() if k not in known}
        use_slurm = bool(data.get("use_slurm", data.get("scheduler", "slurm") == "slurm"))
        scheduler = str(data.get("scheduler", "slurm" if use_slurm else "pbs"))
        return cls(
            name=str(data.get("name", data.get("host", "cluster"))),
            host=str(data.get("host", "")),
            user=str(data.get("user", "")),
            port=int(data.get("port", 22) or 22),
            remote_path=str(data.get("remote_path", "~")),
            protocol=str(data.get("protocol", "sshfs")),
            use_slurm=use_slurm,
            scheduler=scheduler,
            local_harvest_dir=str(data.get("local_harvest_dir", "")),
            extra=extra,
        )


@dataclass
class VpnProfile:
    name: str
    kind: str  # "script" | "nmcli" | "tailscale" | "openconnect"
    command: str = ""
    disconnect_command: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = dict(self.extra)
        out.update(
            {
                "name": self.name,
                "kind": self.kind,
                "protocol": self.kind,
                "command": self.command,
                "connect_cmd": self.command,
                "disconnect_command": self.disconnect_command,
            }
        )
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VpnProfile":
        known = {"name", "kind", "protocol", "command", "connect_cmd", "disconnect_command"}
        extra = {k: v for k, v in data.items() if k not in known}
        return cls(
            name=str(data.get("name", "VPN")),
            kind=str(data.get("kind") or data.get("protocol") or "script"),
            command=str(data.get("command") or data.get("connect_cmd") or ""),
            disconnect_command=str(data.get("disconnect_command", "")),
            extra=extra,
        )


class SharedRemotesStore:
    """Lossless reader/writer for `~/.config/agyapps/remotes.json`."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else shared_remotes_path()

    def _read_raw(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"version": 1, "remotes": [], "vpns": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("version", 1)
                data.setdefault("remotes", [])
                data.setdefault("vpns", [])
                return data
        except Exception:
            pass
        return {"version": 1, "remotes": [], "vpns": []}

    def _write_raw(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.path)

    def list_remotes(self) -> list[RemoteCluster]:
        raw = self._read_raw()
        return [
            RemoteCluster.from_dict(r)
            for r in raw.get("remotes", [])
            if isinstance(r, dict) and str(r.get("protocol", "sshfs")).lower() != "ftp"
        ]

    def upsert_remote(self, cluster: RemoteCluster) -> None:
        raw = self._read_raw()
        remotes = [r for r in raw.get("remotes", []) if isinstance(r, dict)]
        for i, r in enumerate(remotes):
            if r.get("name") == cluster.name:
                merged = dict(r)
                merged.update(cluster.to_dict())
                remotes[i] = merged
                break
        else:
            remotes.append(cluster.to_dict())
        raw["remotes"] = remotes
        self._write_raw(raw)

    def remove_remote(self, name: str) -> bool:
        raw = self._read_raw()
        before = len(raw.get("remotes", []))
        raw["remotes"] = [r for r in raw.get("remotes", []) if r.get("name") != name]
        if len(raw["remotes"]) != before:
            self._write_raw(raw)
            return True
        return False

    def list_vpns(self) -> list[VpnProfile]:
        raw = self._read_raw()
        return [VpnProfile.from_dict(v) for v in raw.get("vpns", []) if isinstance(v, dict)]

    def upsert_vpn(self, vpn: VpnProfile) -> None:
        raw = self._read_raw()
        vpns = [v for v in raw.get("vpns", []) if isinstance(v, dict)]
        for i, v in enumerate(vpns):
            if v.get("name") == vpn.name:
                merged = dict(v)
                merged.update(vpn.to_dict())
                vpns[i] = merged
                break
        else:
            vpns.append(vpn.to_dict())
        raw["vpns"] = vpns
        self._write_raw(raw)

    def remove_vpn(self, name: str) -> bool:
        raw = self._read_raw()
        before = len(raw.get("vpns", []))
        raw["vpns"] = [v for v in raw.get("vpns", []) if v.get("name") != name]
        if len(raw["vpns"]) != before:
            self._write_raw(raw)
            return True
        return False


def discover_ssh_config_hosts(ssh_config: Path | None = None) -> list[RemoteCluster]:
    """Parse ~/.ssh/config into candidate RemoteCluster entries."""
    cfg = ssh_config or (Path.home() / ".ssh" / "config")
    if not cfg.is_file():
        return []
    clusters: list[RemoteCluster] = []
    cur: dict[str, Any] | None = None
    for raw_line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        key, val = parts[0].lower(), parts[1].strip()
        if key == "host":
            if cur and cur.get("name"):
                clusters.append(
                    RemoteCluster(
                        name=cur["name"],
                        host=cur.get("hostname", cur["name"]),
                        user=cur.get("user", ""),
                        port=int(cur.get("port", 22)),
                    )
                )
            host_tok = val.split()[0]
            if "*" in host_tok or "?" in host_tok:
                cur = None
            else:
                cur = {"name": host_tok}
        elif cur is not None:
            if key == "hostname":
                cur["hostname"] = val
            elif key == "user":
                cur["user"] = val
            elif key == "port":
                try:
                    cur["port"] = int(val)
                except ValueError:
                    pass
    if cur and cur.get("name"):
        clusters.append(
            RemoteCluster(
                name=cur["name"],
                host=cur.get("hostname", cur["name"]),
                user=cur.get("user", ""),
                port=int(cur.get("port", 22)),
            )
        )
    return clusters


def discover_system_vpns() -> list[VpnProfile]:
    """Auto-discover NetworkManager VPNs, Tailscale, and ~/.config/agymolden_vpn.sh."""
    found: list[VpnProfile] = []
    custom_script = Path.home() / ".config" / "agymolden_vpn.sh"
    if custom_script.is_file():
        found.append(
            VpnProfile(
                name="UNAL / Custom VPN Script",
                kind="script",
                command=str(custom_script),
                disconnect_command="pkill -SIGINT openconnect || true",
            )
        )
    nmcli = shutil.which("nmcli")
    if nmcli:
        try:
            res = subprocess.run(
                [nmcli, "-t", "-f", "NAME,TYPE", "connection", "show"],
                capture_output=True,
                text=True,
                timeout=4,
            )
            for line in res.stdout.splitlines():
                if ":" not in line:
                    continue
                name, ctype = line.rsplit(":", 1)
                if ctype in ("vpn", "wireguard"):
                    q_name = shlex.quote(name)
                    found.append(
                        VpnProfile(
                            name=name,
                            kind="nmcli",
                            command=f"nmcli connection up {q_name}",
                            disconnect_command=f"nmcli connection down {q_name}",
                        )
                    )
        except Exception:
            pass
    if shutil.which("tailscale"):
        found.append(
            VpnProfile(
                name="Tailscale",
                kind="tailscale",
                command="tailscale up",
                disconnect_command="tailscale down",
            )
        )
    return found
