"""
 * Copyright (c) 2027 Neeraj R Rugi
 * Licensed under the MIT License.
 * See LICENSE file in the project root for details.
"""

from __future__ import annotations

from collections import deque
import platform
import queue
import signal
import threading
import time
from typing import Callable

import psutil

from rich.markup import escape as escape_markup
from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Static, TabbedContent, TabPane
from textual_plotext import PlotextPlot

import global_state
import system_prober

WINDOW_SECONDS = 60


def format_bytes(num_bytes: float) -> str:
    """Format a byte count using standard binary units (B, KB, MB, GB, TB)."""
    if num_bytes < 1024:
        return f"{int(num_bytes)} B"
    value = float(num_bytes)
    for unit in ("KB", "MB", "GB", "TB", "PB"):
        value /= 1024.0
        if value < 1024.0 or unit == "PB":
            return f"{value:.2f} {unit}"
    return f"{value:.2f} PB"


def format_rate(bytes_per_sec: float) -> str:
    """Format a byte-per-second rate using standard units (B/s, KB/s, MB/s, GB/s)."""
    return f"{format_bytes(max(0.0, bytes_per_sec))}/s"


def format_freq_mhz(mhz: float) -> str:
    """Format CPU frequency from MHz into MHz or GHz."""
    if mhz >= 1000.0:
        return f"{mhz / 1000.0:.2f} GHz"
    return f"{mhz:.0f} MHz"


def format_duration(seconds: float) -> str:
    """Format cumulative CPU time in seconds with human-readable h/m/s."""
    total_sec = int(seconds)
    hours, rem = divmod(total_sec, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{seconds:,.1f} s ({hours}h {minutes}m {secs}s)"
    if minutes > 0:
        return f"{seconds:,.1f} s ({minutes}m {secs}s)"
    return f"{seconds:,.1f} s"


def _prune_series(series: deque[tuple[float, float]], now: float) -> None:
    """Drop samples older than the rolling time window."""
    cutoff = now - WINDOW_SECONDS
    while series and series[0][0] < cutoff:
        series.popleft()


def _drain_latest(q: queue.Queue) -> dict | None:
    """Drain all queued payloads and return only the most recent one."""
    latest = None
    while True:
        try:
            latest = q.get_nowait()
        except queue.Empty:
            return latest


def _drain_all(q: queue.Queue) -> list[dict]:
    """Drain and return all queued payloads in order."""
    items = []
    while True:
        try:
            items.append(q.get_nowait())
        except queue.Empty:
            return items


class AlertBoxScreen(ModalScreen[None]):
    """Modal alert dialog for critical warnings such as PID 1 protection."""

    CSS = """
    AlertBoxScreen {
        align: center middle;
    }

    #alert-dialog {
        width: auto;
        min-width: 52;
        max-width: 80;
        height: auto;
        border: round $foreground;
        background: $surface;
        padding: 1 2;
        align: center middle;
    }

    #alert-title {
        text-style: bold;
        text-align: center;
        margin-bottom: 1;
    }

    #alert-message {
        text-align: center;
        margin-bottom: 1;
    }

    #alert-buttons {
        align: center middle;
        height: auto;
    }
    """

    BINDINGS = [
        Binding("enter", "dismiss_alert", "OK"),
        Binding("escape", "dismiss_alert", "Close"),
    ]

    def __init__(self, title: str, message: str) -> None:
        super().__init__()
        self._title = title
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="alert-dialog"):
            yield Static(self._title, id="alert-title")
            yield Static(self._message, id="alert-message")
            with Horizontal(id="alert-buttons"):
                yield Button("OK", id="alert-ok")

    @on(Button.Pressed, "#alert-ok")
    def _on_ok(self) -> None:
        self.dismiss(None)

    def action_dismiss_alert(self) -> None:
        self.dismiss(None)


class ConfirmKillScreen(ModalScreen[int | None]):
    """Modal confirmation dialog for sending a kill signal to a process."""

    CSS = """
    ConfirmKillScreen {
        align: center middle;
    }

    #kill-dialog {
        width: auto;
        min-width: 56;
        max-width: 80;
        height: auto;
        border: round $foreground;
        background: $surface;
        padding: 1 2;
        align: center middle;
    }

    #kill-title {
        text-style: bold;
        text-align: center;
        margin-bottom: 1;
    }

    #kill-info {
        text-align: center;
        margin-bottom: 1;
    }

    #kill-buttons {
        align: center middle;
        height: auto;
    }

    #kill-buttons Button {
        margin: 0 1;
    }
    """

    BINDINGS = [
        Binding("y", "confirm_term", "SIGTERM"),
        Binding("k", "confirm_kill", "SIGKILL"),
        Binding("n", "cancel", "Cancel"),
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(self, pid: int, name: str, user: str, is_sudo: bool) -> None:
        super().__init__()
        self._pid = pid
        self._name = name
        self._user = user
        self._is_sudo = is_sudo

    def compose(self) -> ComposeResult:
        mode_note = "[b]Mode:[/b] sudo/root" if self._is_sudo else "[b]Mode:[/b] standard user"
        with Vertical(id="kill-dialog"):
            yield Static("Confirm Process Kill", id="kill-title")
            yield Static(
                f"Send signal to process?\n"
                f"[b]PID:[/b] {self._pid}  |  [b]Name:[/b] {self._name}  |  [b]User:[/b] {self._user}\n"
                f"{mode_note}",
                id="kill-info",
            )
            with Horizontal(id="kill-buttons"):
                yield Button(Text("SIGTERM [Y]"), id="btn-term")
                yield Button(Text("SIGKILL [K]"), id="btn-kill")
                yield Button(Text("CANCEL [N]"), id="btn-cancel")

    @on(Button.Pressed, "#btn-term")
    def _on_term(self) -> None:
        self.dismiss(signal.SIGTERM)

    @on(Button.Pressed, "#btn-kill")
    def _on_kill(self) -> None:
        self.dismiss(signal.SIGKILL)

    @on(Button.Pressed, "#btn-cancel")
    def _on_cancel(self) -> None:
        self.dismiss(None)

    def action_confirm_term(self) -> None:
        self.dismiss(signal.SIGTERM)

    def action_confirm_kill(self) -> None:
        self.dismiss(signal.SIGKILL)

    def action_cancel(self) -> None:
        self.dismiss(None)


class VasukiApp(App):
    """Textual TUI master application for Vasuki System Monitor."""

    TITLE = "Vasuki System Monitor"

    CSS = """
    Screen {
        layout: vertical;
    }

    TabbedContent {
        height: 1fr;
    }

    TabPane {
        padding: 1 2;
        height: 1fr;
        overflow-y: auto;
    }

    .stats-box {
        height: auto;
        border: round $primary;
        padding: 1 2;
        margin-bottom: 1;
        background: $surface;
    }

    #cpu-hw-info {
        margin-top: 1;
        margin-bottom: 0;
    }

    .plots-row {
        height: 1fr;
        min-height: 16;
    }

    .plot-card {
        width: 1fr;
        height: 1fr;
        min-height: 16;
        border: round $secondary;
        padding: 0 1;
        margin-right: 1;
    }

    .plot-card:last-child {
        margin-right: 0;
    }

    PlotextPlot {
        width: 1fr;
        height: 1fr;
    }

    #net-table, #proc-table {
        height: auto;
        max-height: 12;
        border: round $primary;
        margin-bottom: 1;
    }

    #proc-table {
        height: 1fr;
        max-height: 1fr;
        margin-bottom: 0;
    }

    .overview-row {
        height: auto;
        margin-bottom: 1;
    }

    .overview-card {
        width: 1fr;
        height: auto;
        border: round $secondary;
        padding: 1 2;
        margin-right: 1;
        background: $surface;
    }

    .overview-card:last-child {
        margin-right: 0;
    }
    """

    BINDINGS = [
        Binding("1", "switch_tab('tab-overview')", "Overview"),
        Binding("2", "switch_tab('tab-cpu')", "CPU"),
        Binding("3", "switch_tab('tab-memory')", "Memory"),
        Binding("4", "switch_tab('tab-gpu')", "GPU"),
        Binding("5", "switch_tab('tab-network')", "Network"),
        Binding("6", "switch_tab('tab-processes')", "Processes"),
        Binding("7", "switch_tab('tab-bios')", "BIOS Info"),
        Binding("up", "scroll_panel(-3)", "Scroll Up", show=False),
        Binding("down", "scroll_panel(3)", "Scroll Down", show=False),
        Binding("pageup", "scroll_panel(-12)", "Page Up", show=False),
        Binding("pagedown", "scroll_panel(12)", "Page Down", show=False),
        Binding("s", "cycle_proc_sort", "Sort Procs"),
        Binding("r", "reverse_proc_sort", "Reverse Sort"),
        Binding("k", "kill_selected_process", "Kill Proc"),
        Binding("q", "quit", "Quit"),
    ]

    PROC_COLUMNS = [
        ("pid", "PID"),
        ("name", "Name"),
        ("username", "User"),
        ("cpu_percent", "CPU %"),
        ("rss", "RSS Memory"),
        ("vms", "Virtual Memory"),
    ]

    def __init__(
        self,
        gpu_available: bool = True,
        is_sudo: bool = False,
        kill_callback: Callable[[int, int, bool], tuple[bool, str]] | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.gpu_available = gpu_available
        self.is_sudo = is_sudo
        self._kill_callback = kill_callback
        if self.is_sudo:
            self.sub_title = "Live Linux & NVIDIA GPU Telemetry [SUDO]"
        self._stop_event = threading.Event()
        self._probe_threads: list[threading.Thread] = []

        # 60-second rolling time-series buffers: (timestamp, value)
        self._cpu_percent_series: deque[tuple[float, float]] = deque()
        self._cpu_freq_series: deque[tuple[float, float]] = deque()
        self._cpu_max_freq_mhz: float | None = None

        self._mem_gb_series: deque[tuple[float, float]] = deque()
        self._mem_pct_series: deque[tuple[float, float]] = deque()
        self._swap_pct_series: deque[tuple[float, float]] = deque()
        self._mem_total_gb: float | None = None

        self._gpu_util_series: deque[tuple[float, float]] = deque()
        self._gpu_mem_util_series: deque[tuple[float, float]] = deque()
        self._gpu_vram_gb_series: deque[tuple[float, float]] = deque()
        self._gpu_vram_total_gb: float | None = None

        self._net_send_bps_series: deque[tuple[float, float]] = deque()
        self._net_recv_bps_series: deque[tuple[float, float]] = deque()

        self._latest_processes: list[dict] = []
        self._proc_sort_col: str = "cpu_percent"
        self._proc_sort_reverse: bool = True

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with TabbedContent(initial="tab-overview"):
            with TabPane("Overview [1]", id="tab-overview"):
                yield Static(self._build_sysinfo_text(), id="overview-sysinfo", classes="stats-box")
                with Horizontal(classes="overview-row"):
                    yield Static("CPU: Waiting for telemetry...", id="ov-cpu", classes="overview-card")
                    yield Static("Memory: Waiting for telemetry...", id="ov-mem", classes="overview-card")
                with Horizontal(classes="overview-row"):
                    ov_gpu_init = (
                        "GPU: Waiting for telemetry..."
                        if self.gpu_available
                        else "[b]GPU[/b]\nNo NVIDIA GPU detected or NVML unavailable."
                    )
                    yield Static(ov_gpu_init, id="ov-gpu", classes="overview-card")
                    yield Static("Network: Waiting for telemetry...", id="ov-net", classes="overview-card")
                with Horizontal(classes="plots-row"):
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="ov-util-plot")
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="ov-net-plot")

            with TabPane("CPU [2]", id="tab-cpu"):
                yield Static("Waiting for CPU telemetry...", id="cpu-stats", classes="stats-box")
                yield Static("Waiting for per-core utilization...", id="cpu-per-core", classes="stats-box")
                with Horizontal(classes="plots-row"):
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="cpu-freq-plot")
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="cpu-pct-plot")
                yield Static(self._build_cpu_hardware_text(), id="cpu-hw-info", classes="stats-box")

            with TabPane("Memory [3]", id="tab-memory"):
                yield Static("Waiting for Memory telemetry...", id="mem-stats", classes="stats-box")
                with Horizontal(classes="plots-row"):
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="mem-gb-plot")
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="mem-pct-plot")

            with TabPane("GPU [4]", id="tab-gpu"):
                initial_gpu_msg = (
                    "Waiting for GPU telemetry..."
                    if self.gpu_available
                    else "No NVIDIA GPU detected or NVML unavailable."
                )
                yield Static(initial_gpu_msg, id="gpu-stats", classes="stats-box")
                with Horizontal(classes="plots-row"):
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="gpu-util-plot")
                    with Vertical(classes="plot-card"):
                        yield PlotextPlot(id="gpu-vram-plot")

            with TabPane("Network [5]", id="tab-network"):
                yield DataTable(id="net-table")
                with Vertical(classes="plot-card"):
                    yield PlotextPlot(id="net-plot")

            with TabPane("Processes [6]", id="tab-processes"):
                yield Static("Top processes by CPU & Memory", id="proc-summary", classes="stats-box")
                yield DataTable(id="proc-table")

            with TabPane("BIOS Info [7]", id="tab-bios"):
                if not self.is_sudo:
                    yield Static(
                        "Require Root acsses to read BIOS, run with SUDO.",
                        id="bios-root-warning",
                        classes="stats-box",
                    )
                else:
                    bios_info = system_prober.BiosStaticInfo.get_bios_static_info()
                    sections = (
                        ("processor", "Processor"),
                        ("memory", "Memory"),
                        ("system", "System"),
                        ("bios", "BIOS"),
                    )
                    for key, title in sections:
                        raw_text = bios_info.get(key, "N/A")
                        yield Static(
                            f"[b]{title}[/b]\n{escape_markup(raw_text)}",
                            id=f"bios-{key}",
                            classes="stats-box",
                        )
        yield Footer()

    def on_mount(self) -> None:
        """Start all probe threads under GUI master control and begin UI polling."""
        net_table = self.query_one("#net-table", DataTable)
        net_table.add_columns(
            "Interface", "IP Address", "Send Rate", "Recv Rate", "Total Sent", "Total Recv", "Packets (Tx/Rx)", "Err/Drop"
        )
        net_table.cursor_type = "none"

        proc_table = self.query_one("#proc-table", DataTable)
        for col_key, col_label in self.PROC_COLUMNS:
            proc_table.add_column(self._proc_col_header(col_key, col_label), key=col_key)
        proc_table.cursor_type = "row"

        self._start_probe_threads()
        self.set_interval(0.5, self._poll_queues)

    def on_unmount(self) -> None:
        """Signal all probe threads to stop and wait briefly for clean exit."""
        self._stop_event.set()
        for thread in self._probe_threads:
            thread.join(timeout=0.5)

    def action_switch_tab(self, tab_id: str) -> None:
        """Switch active panel tab."""
        self.query_one(TabbedContent).active = tab_id

    def action_scroll_panel(self, delta: int) -> None:
        """Scroll the active TabPane (or #proc-table on Processes) with Up/Down/PageUp/PageDown."""
        tabbed = self.query_one(TabbedContent)
        active_id = tabbed.active
        if not active_id:
            return
        if active_id == "tab-processes":
            proc_table = self.query_one("#proc-table", DataTable)
            if delta == -3:
                proc_table.action_cursor_up()
            elif delta == 3:
                proc_table.action_cursor_down()
            elif delta < 0:
                proc_table.action_page_up()
            else:
                proc_table.action_page_down()
            return
        pane = self.query_one(f"#{active_id}", TabPane)
        pane.scroll_relative(y=delta, animate=False)

    def _build_sysinfo_text(self) -> str:
        """Build static + live uptime system information banner for Overview."""
        uname = platform.uname()
        cpu_hw = system_prober.CPU.get_cpu_static_info()
        phys_cores = psutil.cpu_count(logical=False)
        log_cores = system_prober.CPU.get_cpu_count()
        cores_str = f"{log_cores} logical" + (f" ({phys_cores} physical)" if phys_cores else "")
        uptime_secs = max(0.0, time.time() - psutil.boot_time())
        days, rem = divmod(int(uptime_secs), 86400)
        hours, rem = divmod(rem, 3600)
        mins, secs = divmod(rem, 60)
        uptime_str = (
            f"{days}d {hours}h {mins}m" if days > 0 else f"{hours}h {mins}m {secs}s"
        )
        return (
            f"[b]System Information[/b]\n"
            f"[b]Host:[/b] {uname.node}  |  "
            f"[b]OS:[/b] {uname.system} {uname.release} ({uname.machine})  |  "
            f"[b]Uptime:[/b] {uptime_str}\n"
            f"[b]CPU:[/b] {cpu_hw['model_name']}  |  "
            f"[b]Cores:[/b] {cores_str}"
        )

    def _build_cpu_hardware_text(self) -> str:
        """Build static CPU hardware, virtualization, cache, and feature details."""
        hw = system_prober.CPU.get_cpu_static_info()
        caches = hw.get("caches") or {}
        caches_str = (
            "  |  ".join(f"[b]{k}:[/b] {v}" for k, v in caches.items())
            if caches
            else "N/A"
        )
        features = hw.get("key_features") or []
        features_str = ", ".join(features) if features else "N/A"
        virt_type = hw.get("virtualization_type", "N/A")
        virt_extra = f" ({virt_type})" if virt_type != "N/A" else ""
        return (
            f"[b]CPU Hardware & Capabilities[/b]\n"
            f"[b]Model:[/b] {hw['model_name']}  |  "
            f"[b]Vendor:[/b] {hw['vendor_id']}  |  "
            f"[b]Arch:[/b] {hw['architecture']} ({hw['op_modes']})\n"
            f"[b]Topology:[/b] {hw['sockets']} socket(s), {hw['cores_per_socket']} cores/socket, "
            f"{hw['threads_per_core']} thread(s)/core  |  "
            f"[b]Family/Model/Stepping:[/b] {hw['family']}/{hw['model']}/{hw['stepping']}  |  "
            f"[b]Address Sizes:[/b] {hw['address_sizes']}\n"
            f"[b]Virtualization:[/b] {hw['virtualization']}  |  "
            f"[b]Hypervisor:[/b] {hw['hypervisor']}{virt_extra}\n"
            f"[b]Caches:[/b] {caches_str}\n"
            f"[b]Key Features:[/b] {features_str}"
        )

    def _start_probe_threads(self) -> None:
        """Spawn and track all system_prober background threads."""
        targets = [
            ("vasuki-mem", system_prober.Memory.memory_monitoring_thread, (2, self._stop_event)),
            ("vasuki-cpu", system_prober.CPU.cpu_monitoring_thread, (1, self._stop_event)),
            ("vasuki-net", system_prober.Network.network_monitoring_thread, (2, self._stop_event)),
            ("vasuki-proc", system_prober.ProcessInfo.process_monitoring_thread, (5, self._stop_event)),
        ]
        if self.gpu_available:
            targets.append(
                ("vasuki-gpu", system_prober.GPU.gpu_monitoring_thread, (2, self._stop_event))
            )

        for name, target, args in targets:
            t = threading.Thread(name=name, target=target, args=args, daemon=True)
            t.start()
            self._probe_threads.append(t)

    def _poll_queues(self) -> None:
        """Drain probe queues and update active/all panel widgets."""
        now = time.time()
        self.query_one("#overview-sysinfo", Static).update(self._build_sysinfo_text())

        cpu_items = _drain_all(global_state.cpu_payload_queue)
        if cpu_items:
            for item in cpu_items:
                self._ingest_cpu(item)
            self._update_cpu_view(cpu_items[-1], now)

        mem_items = _drain_all(global_state.memory_payload_queue)
        if mem_items:
            for item in mem_items:
                self._ingest_memory(item)
            self._update_memory_view(mem_items[-1], now)

        gpu_items = _drain_all(global_state.gpu_payload_queue)
        if gpu_items:
            for item in gpu_items:
                self._ingest_gpu(item)
            self._update_gpu_view(gpu_items[-1], now)

        net_items = _drain_all(global_state.network_payload_queue)
        if net_items:
            for item in net_items:
                self._ingest_network(item)
            self._update_network_view(net_items[-1], now)

        proc_latest = _drain_latest(global_state.process_payload_queue)
        if proc_latest:
            self._update_process_view(proc_latest)

        self._update_overview_plots(now)

    def _ingest_cpu(self, payload: dict) -> None:
        ts = float(payload.get("timestamp", time.time()))
        cpu = payload.get("cpu", {})
        self._cpu_percent_series.append((ts, float(cpu.get("percent", 0.0))))
        freq = cpu.get("frequency")
        if freq and freq.get("current") is not None:
            self._cpu_freq_series.append((ts, float(freq["current"])))
            if freq.get("max"):
                self._cpu_max_freq_mhz = float(freq["max"])
        _prune_series(self._cpu_percent_series, ts)
        _prune_series(self._cpu_freq_series, ts)

    def _update_cpu_view(self, payload: dict, now: float) -> None:
        cpu = payload.get("cpu", {})
        times = payload.get("cpu_times", {})
        freq = cpu.get("frequency") or {}
        cores = system_prober.CPU.get_cpu_count()

        freq_str = (
            f"{format_freq_mhz(freq['current'])} "
            f"(min {format_freq_mhz(freq['min'])}, max {format_freq_mhz(freq['max'])})"
            if freq
            else "N/A"
        )
        stats_text = (
            f"[b]CPU Utilization:[/b] {cpu.get('percent', 0.0):.1f}%  |  "
            f"[b]Logical Cores:[/b] {cores}  |  "
            f"[b]Frequency:[/b] {freq_str}\n"
            f"[b]CPU Times:[/b] "
            f"[b]User:[/b] {format_duration(times.get('user', 0.0))}  |  "
            f"[b]Sys:[/b] {format_duration(times.get('system', 0.0))}  |  "
            f"[b]Idle:[/b] {format_duration(times.get('idle', 0.0))}  |  "
            f"[b]I/O Wait:[/b] {format_duration(times.get('iowait', 0.0))}"
        )
        self.query_one("#cpu-stats", Static).update(stats_text)
        self.query_one("#ov-cpu", Static).update(
            f"[b]CPU[/b]\n"
            f"[b]Usage:[/b] {cpu.get('percent', 0.0):.1f}%  |  "
            f"[b]Freq:[/b] {format_freq_mhz(freq['current']) if freq else 'N/A'}\n"
            f"[b]User:[/b] {format_duration(times.get('user', 0.0))}  |  "
            f"[b]Sys:[/b] {format_duration(times.get('system', 0.0))}"
        )

        per_cpu = cpu.get("per_cpu") or []
        if per_cpu:
            cols = 4
            core_cells = []
            for idx, pct in enumerate(per_cpu):
                filled = int(round(pct / 10.0))
                bar = "#" * filled + "-" * (10 - filled)
                core_cells.append(f"[b]CPU{idx:<2d}[/b] [{bar}] {pct:5.1f}%")
            rows = [
                "   ".join(core_cells[i : i + cols])
                for i in range(0, len(core_cells), cols)
            ]
            self.query_one("#cpu-per-core", Static).update(
                "[b]Per-Logical-Unit Utilization[/b]\n" + "\n".join(rows)
            )

        self._render_plot(
            "#cpu-freq-plot",
            title=f"CPU Frequency vs Time ({WINDOW_SECONDS}s)",
            ylabel="MHz",
            series_list=[("Frequency (MHz)", self._cpu_freq_series, "cyan")],
            now=now,
            y_min=0.0,
            y_max=(self._cpu_max_freq_mhz * 1.05) if self._cpu_max_freq_mhz else None,
        )
        self._render_plot(
            "#cpu-pct-plot",
            title=f"CPU Usage (%) vs Time ({WINDOW_SECONDS}s)",
            ylabel="%",
            series_list=[("CPU %", self._cpu_percent_series, "green")],
            now=now,
            y_min=0.0,
            y_max=100.0,
        )

    def _ingest_memory(self, payload: dict) -> None:
        ts = float(payload.get("timestamp", time.time()))
        mem = payload.get("memory", {})
        swap = payload.get("swap", {})
        gb_div = 1024.0 ** 3
        if mem.get("total"):
            self._mem_total_gb = mem["total"] / gb_div
        self._mem_gb_series.append((ts, mem.get("used", 0) / gb_div))
        self._mem_pct_series.append((ts, float(mem.get("percent", 0.0))))
        self._swap_pct_series.append((ts, float(swap.get("percent", 0.0))))
        _prune_series(self._mem_gb_series, ts)
        _prune_series(self._mem_pct_series, ts)
        _prune_series(self._swap_pct_series, ts)

    def _update_memory_view(self, payload: dict, now: float) -> None:
        mem = payload.get("memory", {})
        swap = payload.get("swap", {})
        stats_text = (
            f"[b]RAM:[/b] {format_bytes(mem.get('used', 0))} / {format_bytes(mem.get('total', 0))} "
            f"({mem.get('percent', 0.0):.1f}%)  |  "
            f"[b]Available:[/b] {format_bytes(mem.get('available', 0))}\n"
            f"[b]Swap:[/b] {format_bytes(swap.get('used', 0))} / {format_bytes(swap.get('total', 0))} "
            f"({swap.get('percent', 0.0):.1f}%)  |  "
            f"[b]Free:[/b] {format_bytes(swap.get('free', 0))}"
        )
        self.query_one("#mem-stats", Static).update(stats_text)
        self.query_one("#ov-mem", Static).update(
            f"[b]Memory[/b]\n"
            f"[b]RAM:[/b] {format_bytes(mem.get('used', 0))} / {format_bytes(mem.get('total', 0))} ({mem.get('percent', 0.0):.1f}%)\n"
            f"[b]Available:[/b] {format_bytes(mem.get('available', 0))}  |  "
            f"[b]Swap:[/b] {swap.get('percent', 0.0):.1f}%"
        )

        self._render_plot(
            "#mem-gb-plot",
            title=f"RAM Used (GB) vs Time ({WINDOW_SECONDS}s)",
            ylabel="GB",
            series_list=[("RAM Used (GB)", self._mem_gb_series, "magenta")],
            now=now,
            y_min=0.0,
            y_max=self._mem_total_gb,
        )
        self._render_plot(
            "#mem-pct-plot",
            title=f"RAM & Swap (%) vs Time ({WINDOW_SECONDS}s)",
            ylabel="%",
            series_list=[
                ("RAM %", self._mem_pct_series, "yellow"),
                ("Swap %", self._swap_pct_series, "red"),
            ],
            now=now,
            y_min=0.0,
            y_max=100.0,
        )

    def _ingest_gpu(self, payload: dict) -> None:
        ts = float(payload.get("timestamp", time.time()))
        gpus = payload.get("gpu", [])
        if not gpus:
            return
        gpu0 = gpus[0]
        gb_div = 1024.0 ** 3
        if gpu0.get("memory_total"):
            self._gpu_vram_total_gb = gpu0["memory_total"] / gb_div
        self._gpu_util_series.append((ts, float(gpu0.get("utilization_gpu", 0))))
        self._gpu_mem_util_series.append((ts, float(gpu0.get("utilization_memory", 0))))
        self._gpu_vram_gb_series.append((ts, gpu0.get("memory_used", 0) / gb_div))
        _prune_series(self._gpu_util_series, ts)
        _prune_series(self._gpu_mem_util_series, ts)
        _prune_series(self._gpu_vram_gb_series, ts)

    def _update_gpu_view(self, payload: dict, now: float) -> None:
        gpus = payload.get("gpu", [])
        if not gpus:
            self.query_one("#gpu-stats", Static).update("No NVIDIA GPU devices reported.")
            return

        lines = []
        for g in gpus:
            total = g.get("memory_total", 0)
            used = g.get("memory_used", 0)
            free = g.get("memory_free", 0)
            vram_pct = (used / total * 100.0) if total else 0.0
            lines.append(
                f"[b]GPU {g['index']}:[/b] {g['name']}  |  "
                f"[b]Core Util:[/b] {g.get('utilization_gpu', 0)}%  |  "
                f"[b]Mem Ctrl Util:[/b] {g.get('utilization_memory', 0)}%\n"
                f"[b]VRAM:[/b] {format_bytes(used)} / {format_bytes(total)} ({vram_pct:.1f}%)  |  "
                f"[b]Free:[/b] {format_bytes(free)}"
            )
        self.query_one("#gpu-stats", Static).update("\n".join(lines))
        g0 = gpus[0]
        g0_total = g0.get("memory_total", 0)
        g0_used = g0.get("memory_used", 0)
        g0_vram_pct = (g0_used / g0_total * 100.0) if g0_total else 0.0
        self.query_one("#ov-gpu", Static).update(
            f"[b]GPU ({g0['name']})[/b]\n"
            f"[b]Core:[/b] {g0.get('utilization_gpu', 0)}%  |  "
            f"[b]Mem Ctrl:[/b] {g0.get('utilization_memory', 0)}%\n"
            f"[b]VRAM:[/b] {format_bytes(g0_used)} / {format_bytes(g0_total)} ({g0_vram_pct:.1f}%)"
        )

        self._render_plot(
            "#gpu-util-plot",
            title=f"GPU Utilization (%) vs Time ({WINDOW_SECONDS}s)",
            ylabel="%",
            series_list=[
                ("GPU Core %", self._gpu_util_series, "green"),
                ("Mem Ctrl %", self._gpu_mem_util_series, "cyan"),
            ],
            now=now,
            y_min=0.0,
            y_max=100.0,
        )
        self._render_plot(
            "#gpu-vram-plot",
            title=f"VRAM Used (GB) vs Time ({WINDOW_SECONDS}s)",
            ylabel="GB",
            series_list=[("VRAM Used (GB)", self._gpu_vram_gb_series, "orange")],
            now=now,
            y_min=0.0,
            y_max=self._gpu_vram_total_gb,
        )

    def _ingest_network(self, payload: dict) -> None:
        ts = float(payload.get("timestamp", time.time()))
        interfaces = payload.get("network", {})
        total_send = sum(info.get("send_bytes_per_sec", 0.0) for info in interfaces.values())
        total_recv = sum(info.get("recv_bytes_per_sec", 0.0) for info in interfaces.values())
        self._net_send_bps_series.append((ts, total_send))
        self._net_recv_bps_series.append((ts, total_recv))
        _prune_series(self._net_send_bps_series, ts)
        _prune_series(self._net_recv_bps_series, ts)

    def _update_network_view(self, payload: dict, now: float) -> None:
        interfaces = payload.get("network", {})
        table = self.query_one("#net-table", DataTable)
        table.clear()
        for nic, info in sorted(interfaces.items()):
            errs_drops = (
                f"{info.get('errin', 0)}/{info.get('errout', 0)} | "
                f"{info.get('dropin', 0)}/{info.get('dropout', 0)}"
            )
            table.add_row(
                nic,
                info.get("ip_address", "N/A"),
                format_rate(info.get("send_bytes_per_sec", 0.0)),
                format_rate(info.get("recv_bytes_per_sec", 0.0)),
                format_bytes(info.get("bytes_sent", 0)),
                format_bytes(info.get("bytes_recv", 0)),
                f"{info.get('packets_sent', 0):,} / {info.get('packets_recv', 0):,}",
                errs_drops,
            )

        max_bps = max(
            [v for _, v in self._net_send_bps_series] + [v for _, v in self._net_recv_bps_series] + [0.0]
        )
        if max_bps >= 1024.0 * 1024.0:
            scale = 1024.0 * 1024.0
            unit = "MB/s"
        else:
            scale = 1024.0
            unit = "KB/s"

        send_scaled = deque((ts, val / scale) for ts, val in self._net_send_bps_series)
        recv_scaled = deque((ts, val / scale) for ts, val in self._net_recv_bps_series)

        self._render_plot(
            "#net-plot",
            title=f"Total Network Throughput ({unit}) vs Time ({WINDOW_SECONDS}s)",
            ylabel=unit,
            series_list=[
                (f"Send ({unit})", send_scaled, "cyan"),
                (f"Recv ({unit})", recv_scaled, "green"),
            ],
            now=now,
            y_min=0.0,
        )

        total_send_rate = sum(info.get("send_bytes_per_sec", 0.0) for info in interfaces.values())
        total_recv_rate = sum(info.get("recv_bytes_per_sec", 0.0) for info in interfaces.values())
        total_sent_bytes = sum(info.get("bytes_sent", 0) for info in interfaces.values())
        total_recv_bytes = sum(info.get("bytes_recv", 0) for info in interfaces.values())
        self.query_one("#ov-net", Static).update(
            f"[b]Network ({len(interfaces)} interfaces)[/b]\n"
            f"[b]Up:[/b] {format_rate(total_send_rate)}  |  "
            f"[b]Down:[/b] {format_rate(total_recv_rate)}\n"
            f"[b]Total Tx:[/b] {format_bytes(total_sent_bytes)}  |  "
            f"[b]Total Rx:[/b] {format_bytes(total_recv_bytes)}"
        )

    def _update_overview_plots(self, now: float) -> None:
        """Update the summary graphs on the Overview tab."""
        util_series: list[tuple[str, deque[tuple[float, float]], str]] = [
            ("CPU %", self._cpu_percent_series, "green"),
            ("RAM %", self._mem_pct_series, "yellow"),
        ]
        if self.gpu_available:
            util_series.append(("GPU %", self._gpu_util_series, "cyan"))

        self._render_plot(
            "#ov-util-plot",
            title=f"CPU / RAM / GPU Utilization (%) vs Time ({WINDOW_SECONDS}s)",
            ylabel="%",
            series_list=util_series,
            now=now,
            y_min=0.0,
            y_max=100.0,
        )

        max_bps = max(
            [v for _, v in self._net_send_bps_series] + [v for _, v in self._net_recv_bps_series] + [0.0]
        )
        if max_bps >= 1024.0 * 1024.0:
            scale = 1024.0 * 1024.0
            unit = "MB/s"
        else:
            scale = 1024.0
            unit = "KB/s"

        send_scaled = deque((ts, val / scale) for ts, val in self._net_send_bps_series)
        recv_scaled = deque((ts, val / scale) for ts, val in self._net_recv_bps_series)
        self._render_plot(
            "#ov-net-plot",
            title=f"Network Throughput ({unit}) vs Time ({WINDOW_SECONDS}s)",
            ylabel=unit,
            series_list=[
                (f"Send ({unit})", send_scaled, "cyan"),
                (f"Recv ({unit})", recv_scaled, "green"),
            ],
            now=now,
            y_min=0.0,
        )

    def _proc_col_header(self, col_key: str, col_label: str) -> str:
        if col_key == self._proc_sort_col:
            arrow = "▼" if self._proc_sort_reverse else "▲"
            return f"{col_label} {arrow}"
        return f"{col_label}  "

    def _refresh_proc_headers(self) -> None:
        table = self.query_one("#proc-table", DataTable)
        for col_key, col_label in self.PROC_COLUMNS:
            if col_key in table.columns:
                new_label = self._proc_col_header(col_key, col_label)
                col = table.columns[col_key]
                col.label = Text(new_label)
                col.content_width = max(col.content_width, len(new_label))
        table.refresh()

    @on(DataTable.HeaderSelected, "#proc-table")
    def _on_proc_header_selected(self, event: DataTable.HeaderSelected) -> None:
        col_key = str(event.column_key.value)
        if self._proc_sort_col == col_key:
            self._proc_sort_reverse = not self._proc_sort_reverse
        else:
            self._proc_sort_col = col_key
            self._proc_sort_reverse = col_key in ("pid", "cpu_percent", "rss", "vms")
        self._refresh_proc_headers()
        self._render_process_table()

    def action_cycle_proc_sort(self) -> None:
        """Cycle the active sort column on the Processes table."""
        keys = [k for k, _ in self.PROC_COLUMNS]
        next_idx = (keys.index(self._proc_sort_col) + 1) % len(keys)
        self._proc_sort_col = keys[next_idx]
        self._proc_sort_reverse = self._proc_sort_col in ("pid", "cpu_percent", "rss", "vms")
        self._refresh_proc_headers()
        self._render_process_table()

    def action_reverse_proc_sort(self) -> None:
        """Toggle ascending/descending sort order on the Processes table."""
        self._proc_sort_reverse = not self._proc_sort_reverse
        self._refresh_proc_headers()
        self._render_process_table()

    def action_kill_selected_process(self) -> None:
        """Prompt to kill the currently selected process in the Processes tab."""
        if self.query_one(TabbedContent).active != "tab-processes":
            return
        table = self.query_one("#proc-table", DataTable)
        if table.row_count == 0 or table.cursor_row < 0 or table.cursor_row >= table.row_count:
            return
        row_values = table.get_row_at(table.cursor_row)
        try:
            pid = int(row_values[0])
        except (ValueError, IndexError):
            return
        name = str(row_values[1]) if len(row_values) > 1 else ""
        user = str(row_values[2]) if len(row_values) > 2 else ""

        if pid == 1:
            self.push_screen(
                AlertBoxScreen(
                    "Action Blocked: PID 1 Protected",
                    "Killing PID 1 is fatal and not allowed: Kernel can enter dangerous un-synced state.",
                )
            )
            return

        def _handle_confirm(sig: int | None) -> None:
            if sig is None:
                return
            if self._kill_callback is None:
                self.notify("Kill handler not configured.", severity="error")
                return
            ok, message = self._kill_callback(pid, sig, self.is_sudo)
            self.notify(message, severity="information" if ok else "error")
            if ok:
                self._latest_processes = [
                    p for p in self._latest_processes if p.get("pid") != pid
                ]
                self._render_process_table()

        self.push_screen(
            ConfirmKillScreen(pid=pid, name=name, user=user, is_sudo=self.is_sudo),
            _handle_confirm,
        )

    def _update_process_view(self, payload: dict) -> None:
        self._latest_processes = payload.get("processes", [])
        self._render_process_table()

    def _render_process_table(self) -> None:
        procs = self._latest_processes
        col_label = dict(self.PROC_COLUMNS).get(self._proc_sort_col, self._proc_sort_col)
        order_str = "desc" if self._proc_sort_reverse else "asc"
        sudo_badge = "  |  [b]Mode:[/b] SUDO" if self.is_sudo else ""
        self.query_one("#proc-summary", Static).update(
            f"[b]Total Processes:[/b] {len(procs)}  |  "
            f"[b]Sorted by:[/b] {col_label} ({order_str}){sudo_badge}\n"
            "Click column header or press [b]s[/b] to change column, [b]r[/b] to reverse, [b]k[/b] to kill selected process"
        )

        def sort_key(p: dict):
            mem_info = p.get("memory_info")
            if self._proc_sort_col == "pid":
                return p.get("pid") or 0
            if self._proc_sort_col == "name":
                return str(p.get("name") or "").lower()
            if self._proc_sort_col == "username":
                return str(p.get("username") or "").lower()
            if self._proc_sort_col == "rss":
                return mem_info.rss if mem_info else 0
            if self._proc_sort_col == "vms":
                return mem_info.vms if mem_info else 0
            return float(p.get("cpu_percent") or 0.0)

        sorted_procs = sorted(procs, key=sort_key, reverse=self._proc_sort_reverse)

        table = self.query_one("#proc-table", DataTable)
        prev_row = table.cursor_row
        prev_scroll_y = table.scroll_y
        table.clear()
        for p in sorted_procs:
            mem_info = p.get("memory_info")
            rss = format_bytes(mem_info.rss) if mem_info else "0 B"
            vms = format_bytes(mem_info.vms) if mem_info else "0 B"
            table.add_row(
                str(p.get("pid", "")),
                str(p.get("name") or ""),
                str(p.get("username") or ""),
                f"{p.get('cpu_percent') or 0.0:.1f}%",
                rss,
                vms,
            )
        if sorted_procs:
            target_row = min(prev_row, len(sorted_procs) - 1)
            table.move_cursor(row=target_row, animate=False)
            table.scroll_to(y=prev_scroll_y, animate=False)

    def _render_plot(
        self,
        selector: str,
        title: str,
        ylabel: str,
        series_list: list[tuple[str, deque[tuple[float, float]], str]],
        now: float,
        y_min: float | None = None,
        y_max: float | None = None,
    ) -> None:
        plot_widget = self.query_one(selector, PlotextPlot)
        plt = plot_widget.plt
        plt.clear_data()
        plt.title(title)
        plt.xlabel("Time (s relative to now)")
        plt.ylabel(ylabel)
        plt.xlim(-WINDOW_SECONDS, 0)
        if y_min is not None or y_max is not None:
            plt.ylim(y_min, y_max)

        has_data = False
        for label, series, color in series_list:
            if series:
                has_data = True
                x = [ts - now for ts, _ in series]
                y = [val for _, val in series]
                plt.plot(x, y, label=label, color=color, marker="braille")

        if not has_data:
            plt.title(f"{title} (waiting for data...)")

        plot_widget.refresh()
