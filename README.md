# AgyOps

Unified **VPN, SSH & Multi-Cluster HPC Control Center** for the `agyapps` computational chemistry suite (`agymol`, `agemacs`, `agyfiles`, `agypdf`).

## Core Features
- **Single Source of Truth for Remotes & VPNs**: Losslessly reads and writes `~/.config/agyapps/remotes.json` (`AGYAPPS_REMOTES_PATH`), staying 100% compatible with `agymol`, `agemacs`, and `agyfiles`, plus auto-discovery for `~/.ssh/config`, NetworkManager VPNs, Tailscale, and `~/.config/agymolden_vpn.sh`.
- **Multi-Cluster Fleet Monitor & Tray Alerts**: Polls SLURM (`squeue`) and PBS (`qstat`) queues + scratch disk quotas (`df -h`), and sends KDE desktop notifications (`notify-send`) on job completion, failure, timeout, or >=90% scratch usage.
- **Smart Artifact Harvester (`rsync`)**: Pulls back lightweight QM results (`.log`, `.out`, `.xyz`, `.prop`, `.molden.input`, `.inp`, `.hess`) while automatically skipping multi-GB scratch files (`.gbw`, `.chk`, `.rwf`, `.tmp`, `.densities`).
- **Live QC Doctor Diagnostics**: Detects ORCA/Gaussian/newBRORSEN normal termination, SCF divergence, Link 9999 optimization failure, OOM, scratch-full errors, and imaginary frequency counts.
- **Benchmark Matrix Studio**: Generates `molecule × method/basis` ORCA + SLURM campaign directories, scans live convergence/energies into a color-coded grid, and exports CSV tables.

## Install & Run (Linux)
```bash
chmod +x install.sh
./install.sh
agyops            # open dashboard
agyops --tray     # start minimized in system tray
agyops --status   # print configured clusters & VPNs
```
