# AgyOps (`agyops`) Project Rules

## Purpose & Ecosystem Role
- **AgyOps** is the unified VPN, SSH, and multi-cluster HPC fleet monitor for the `agyapps` suite.
- Shares `~/.config/agyapps/remotes.json` (`AGYAPPS_REMOTES_PATH`) with `agymol`, `agemacs`, and `agyfiles` — always preserve unknown fields during read/write!

## Invariants
- **Do everything end-to-end for the user**: run `.venv` setup, `./install.sh`, desktop launcher creation, and live CLI verification yourself rather than leaving manual setup commands for the user.
- Never require Conda / Anaconda — use standard system Python `>=3.10` + `.venv`.
- Strip inherited Qt/venv/AppImage env vars (`clean_subprocess_env()`) before spawning SSH, rsync, VPN, or companion app processes.
- Keep Smart Harvest rsync exclusions strict so multi-GB `.gbw`/`.chk`/`.rwf`/`.tmp` scratch files are never downloaded accidentally.
- Never run `git commit`, `git push`, or build release bundles unless explicitly requested.

## Verification
```bash
QT_QPA_PLATFORM=offscreen .venv/bin/pytest tests/test_agyops.py -q
```
