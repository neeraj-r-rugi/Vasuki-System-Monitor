# Vasuki System Monitor

A terminal-based system monitor for Linux with live telemetry and rolling 60-second graphs.

## Platform Requirements

This application is built strictly for **Linux** systems and will not run on Windows or macOS.

It also requires **`lscpu`** (from `util-linux`, pre-installed on most Linux distributions) to resolve CPU hardware details such as model name, virtualization/hypervisor capabilities, caches, and feature flags.

For the **BIOS Info** panel, **`dmidecode`** is used to read SMBIOS/DMI tables (`processor`, `memory`, `system`, and `bios`). Because `dmidecode` reads `/sys/firmware/dmi/tables` / `/dev/mem`, it requires **root (`sudo`) privileges**. If launched as a standard user, the app still runs normally and the BIOS Info panel displays a prompt to relaunch with `sudo`.

For GPU monitoring, **NVIDIA GPUs** are supported via NVML. If your Linux machine does not have an NVIDIA GPU (or NVIDIA drivers/NVML are not present), the application will still run and monitor CPU, Memory, Network, and Processes, while the GPU panel will report that no NVIDIA GPU was detected. Other GPU vendors (AMD, Intel) are not supported.

## Panels

1. **Overview**: System information (including CPU model) and summary metrics from all panels.
2. **CPU**: Overall and per-logical-unit utilization, frequency, CPU times, 60s graphs, and hardware/virtualization/feature details.
3. **Memory**: RAM and swap usage with 60s graphs.
4. **GPU**: NVIDIA GPU core/memory utilization, VRAM usage, and 60s graphs.
5. **Network**: Per-interface IP addresses, send/receive rates, totals, packet/error counts, and 60s throughput graph.
6. **Processes**: Full process list with column sorting and process termination (`k`).
7. **BIOS Info**: SMBIOS/DMI hardware details (`processor`, `memory`, `system`, `bios`) via `dmidecode` (requires `sudo`).

## Screenshots

### Overview
![Overview Panel](images/Panel_1.svg)

### CPU
![CPU Panel](images/Panel_2.svg)

### Memory
![Memory Panel](images/Panel_3.svg)

### GPU
![GPU Panel](images/Panel_4.svg)

### Network
![Network Panel](images/Panel_5.svg)

### Processes
![Processes Panel](images/Panel_6.svg)

## Usage

Run as a standard user:

```bash
.venv/bin/python main.py
```

Run with `sudo` to enable **BIOS Info** (`dmidecode` requires root privileges) and to terminate privileged processes from the Processes panel:

```bash
sudo .venv/bin/python main.py
```

### Controls

- `1` - `7` or `Left` / `Right` arrow keys: Switch between panels
- `Up` / `Down` / `PageUp` / `PageDown`: Scroll the active panel or process list
- `s`: Cycle sort column in Processes (or click any column header)
- `r`: Reverse sort order in Processes
- `k`: Kill selected process in Processes (PID 1 is protected)
- `q`: Quit

## Building

Build a standalone binary with PyInstaller using `build.sh`:

```bash
./build.sh
```
