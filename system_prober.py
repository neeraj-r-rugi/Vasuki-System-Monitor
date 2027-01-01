"""
 * Copyright (c) 2027 Neeraj R Rugi
 * Licensed under the MIT License.
 * See LICENSE file in the project root for details.
"""

import functools
import json
import os
import shutil
import socket
import subprocess
import sys
from time import time, sleep, monotonic
import psutil
import errors
import pynvml
import threading
from queue import Queue
import global_state


class generic:
    @staticmethod
    def check_linux_system():
        if sys.platform.startswith("linux"):
            return True
        else:
            raise errors.VasukiEnvoirmentError(
                "This application is designed to run on Linux systems only."
            )

    @staticmethod
    def check_nvidia_gpu():
        try:
            pynvml.nvmlInit()
            device_count = pynvml.nvmlDeviceGetCount()
            if device_count > 0:
                return True
            else:
                return False
        except pynvml.NVMLError as e:
            raise errors.VasukiEnvoirmentError(f"Error checking NVIDIA GPU: {e}")


class Memory:
    @staticmethod
    def get_memory_info():
        mem = psutil.virtual_memory()
        return {
            "total": mem.total,
            "available": mem.available,
            "used": mem.used,
            "percent": mem.percent,
        }

    @staticmethod
    def get_swap_info():
        swap = psutil.swap_memory()
        return {
            "total": swap.total,
            "used": swap.used,
            "free": swap.free,
            "percent": swap.percent,
        }

    @staticmethod
    def memory_monitoring_thread(interval=2, stop_event=None):
        while not (stop_event and stop_event.is_set()):
            mem_info = Memory.get_memory_info()
            swap_info = Memory.get_swap_info()
            global_state.memory_payload_queue.put(
                {"memory": mem_info, "swap": swap_info, "timestamp": time()}
            )
            if stop_event:
                stop_event.wait(interval)
            else:
                sleep(interval)


class BiosStaticInfo:
    """Query and cache static SMBIOS/DMI hardware information via dmidecode."""

    DMI_TYPES = ("processor", "memory", "system", "bios")

    @staticmethod
    def _read_dmi_type(dmi_type: str) -> str:
        """Run dmidecode for a single DMI type and return its raw output."""
        dmidecode_bin = shutil.which("dmidecode") or "/usr/sbin/dmidecode"
        try:
            proc = subprocess.run(
                [dmidecode_bin, "--type", dmi_type],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            return proc.stdout.strip() or f"No {dmi_type} information returned."
        except (subprocess.SubprocessError, OSError) as exc:
            return f"Unable to read {dmi_type} information: {exc}"

    @staticmethod
    @functools.lru_cache(maxsize=1)
    def get_bios_static_info() -> dict[str, str]:
        """Pull and cache processor, memory, system, and bios info once at startup."""
        if os.geteuid() != 0:
            return {}
        return {
            dmi_type: BiosStaticInfo._read_dmi_type(dmi_type)
            for dmi_type in BiosStaticInfo.DMI_TYPES
        }



class CPU:
    @staticmethod
    def get_cpu_info():
        per_cpu = psutil.cpu_percent(interval=1, percpu=True)
        cpu_percent = round(sum(per_cpu) / len(per_cpu), 1) if per_cpu else 0.0
        cpu_freq = psutil.cpu_freq()
        return {
            "percent": cpu_percent,
            "per_cpu": per_cpu,
            "frequency": cpu_freq._asdict() if cpu_freq else None,
        }

    @staticmethod
    def get_cpu_count():
        return psutil.cpu_count(logical=True)

    @staticmethod
    def _flatten_lscpu(nodes, out=None):
        """Recursively flatten lscpu JSON nodes into a field -> data dictionary."""
        if out is None:
            out = {}
        for node in nodes:
            field = str(node.get("field", "")).rstrip(":")
            data = node.get("data")
            if field and data is not None:
                out[field] = data
            children = node.get("children")
            if children:
                CPU._flatten_lscpu(children, out)
        return out

    @staticmethod
    @functools.lru_cache(maxsize=1)
    def get_cpu_static_info():
        """Query and cache static CPU hardware details using lscpu -J."""
        try:
            proc = subprocess.run(
                ["lscpu", "-J"],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            raw_nodes = json.loads(proc.stdout).get("lscpu", [])
            fields = CPU._flatten_lscpu(raw_nodes)
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            fields = {}

        raw_flags = fields.get("Flags", "")
        flag_set = set(raw_flags.split())
        notable_order = (
            "sse4_2", "avx", "avx2", "avx512f", "avx512_bf16", "fma",
            "f16c", "bmi1", "bmi2", "aes", "sha_ni", "rdrand", "rdseed",
            "svm", "vmx", "npt", "ept", "hypervisor",
        )
        key_features = [f for f in notable_order if f in flag_set]

        caches = {}
        for level in ("L1d", "L1i", "L2", "L3"):
            if level in fields:
                caches[level] = fields[level]

        return {
            "model_name": fields.get("Model name", "Unknown"),
            "vendor_id": fields.get("Vendor ID", "Unknown"),
            "architecture": fields.get("Architecture", "Unknown"),
            "op_modes": fields.get("CPU op-mode(s)", "N/A"),
            "address_sizes": fields.get("Address sizes", "N/A"),
            "sockets": fields.get("Socket(s)", "N/A"),
            "cores_per_socket": fields.get("Core(s) per socket", "N/A"),
            "threads_per_core": fields.get("Thread(s) per core", "N/A"),
            "family": fields.get("CPU family", "N/A"),
            "model": fields.get("Model", "N/A"),
            "stepping": fields.get("Stepping", "N/A"),
            "virtualization": fields.get("Virtualization", "None"),
            "hypervisor": fields.get("Hypervisor vendor", "Bare Metal"),
            "virtualization_type": fields.get("Virtualization type", "N/A"),
            "caches": caches,
            "key_features": key_features,
        }

    @staticmethod
    def get_cpu_times():
        return psutil.cpu_times()._asdict()

    @staticmethod
    def cpu_monitoring_thread(interval=1, stop_event=None):
        while not (stop_event and stop_event.is_set()):
            cpu_info = CPU.get_cpu_info()
            cpu_times = CPU.get_cpu_times()
            global_state.cpu_payload_queue.put(
                {"cpu": cpu_info, "cpu_times": cpu_times, "timestamp": time()}
            )
            if stop_event:
                stop_event.wait(interval)
            else:
                sleep(interval)


class BiosStaticInfo:
    """Query and cache static SMBIOS/DMI hardware information via dmidecode."""

    DMI_TYPES = ("processor", "memory", "system", "bios")

    @staticmethod
    def _read_dmi_type(dmi_type: str) -> str:
        """Run dmidecode for a single DMI type and return its raw output."""
        dmidecode_bin = shutil.which("dmidecode") or "/usr/sbin/dmidecode"
        try:
            proc = subprocess.run(
                [dmidecode_bin, "--type", dmi_type],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            return proc.stdout.strip() or f"No {dmi_type} information returned."
        except (subprocess.SubprocessError, OSError) as exc:
            return f"Unable to read {dmi_type} information: {exc}"

    @staticmethod
    @functools.lru_cache(maxsize=1)
    def get_bios_static_info() -> dict[str, str]:
        """Pull and cache processor, memory, system, and bios info once at startup."""
        if os.geteuid() != 0:
            return {}
        return {
            dmi_type: BiosStaticInfo._read_dmi_type(dmi_type)
            for dmi_type in BiosStaticInfo.DMI_TYPES
        }



class Network:
    @staticmethod
    def get_network_info(pernic=True):
        return psutil.net_io_counters(pernic=pernic)

    @staticmethod
    def get_interface_ips():
        """Return a mapping of interface name to IPv4 (or fallback IPv6) address."""
        ips = {}
        for nic, addrs in psutil.net_if_addrs().items():
            ipv4 = [addr.address for addr in addrs if addr.family == socket.AF_INET]
            if ipv4:
                ips[nic] = ", ".join(ipv4)
                continue
            ipv6 = [addr.address.split("%")[0] for addr in addrs if addr.family == socket.AF_INET6]
            ips[nic] = ", ".join(ipv6) if ipv6 else "N/A"
        return ips

    @staticmethod
    def network_monitoring_thread(interval=2, stop_event=None):
        prev_io = Network.get_network_info(pernic=True)
        prev_t = monotonic()

        while not (stop_event and stop_event.is_set()):
            if stop_event:
                if stop_event.wait(interval):
                    break
            else:
                sleep(interval)
            curr_io = Network.get_network_info(pernic=True)
            curr_t = monotonic()
            dt = curr_t - prev_t
            if_ips = Network.get_interface_ips()

            interfaces = {}
            for nic, curr in curr_io.items():
                if nic == "lo" or nic not in prev_io:
                    continue
                prev = prev_io[nic]
                interfaces[nic] = {
                    "ip_address": if_ips.get(nic, "N/A"),
                    "bytes_sent": curr.bytes_sent,
                    "bytes_recv": curr.bytes_recv,
                    "send_bytes_per_sec": (curr.bytes_sent - prev.bytes_sent) / dt,
                    "recv_bytes_per_sec": (curr.bytes_recv - prev.bytes_recv) / dt,
                    "packets_sent": curr.packets_sent,
                    "packets_recv": curr.packets_recv,
                    "errin": curr.errin,
                    "errout": curr.errout,
                    "dropin": curr.dropin,
                    "dropout": curr.dropout,
                }

            global_state.network_payload_queue.put(
                {
                    "network": interfaces,
                    "timestamp": time(),
                }
            )

            prev_io, prev_t = curr_io, curr_t


class GPU:
    @staticmethod
    def get_gpu_info():
        pynvml.nvmlInit()
        device_count = pynvml.nvmlDeviceGetCount()
        gpus = []
        for i in range(device_count):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(handle)
            util_info = pynvml.nvmlDeviceGetUtilizationRates(handle)
            gpus.append(
                {
                    "index": i,
                    "name": pynvml.nvmlDeviceGetName(handle),
                    "memory_total": mem_info.total,
                    "memory_used": mem_info.used,
                    "memory_free": mem_info.free,
                    "utilization_gpu": util_info.gpu,
                    "utilization_memory": util_info.memory,
                }
            )
        return gpus

    @staticmethod
    def gpu_monitoring_thread(interval=2, stop_event=None):
        while not (stop_event and stop_event.is_set()):
            gpu_info = GPU.get_gpu_info()
            global_state.gpu_payload_queue.put({"gpu": gpu_info, "timestamp": time()})
            if stop_event:
                stop_event.wait(interval)
            else:
                sleep(interval)


class BiosStaticInfo:
    """Query and cache static SMBIOS/DMI hardware information via dmidecode."""

    DMI_TYPES = ("processor", "memory", "system", "bios")

    @staticmethod
    def _read_dmi_type(dmi_type: str) -> str:
        """Run dmidecode for a single DMI type and return its raw output."""
        dmidecode_bin = shutil.which("dmidecode") or "/usr/sbin/dmidecode"
        try:
            proc = subprocess.run(
                [dmidecode_bin, "--type", dmi_type],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            return proc.stdout.strip() or f"No {dmi_type} information returned."
        except (subprocess.SubprocessError, OSError) as exc:
            return f"Unable to read {dmi_type} information: {exc}"

    @staticmethod
    @functools.lru_cache(maxsize=1)
    def get_bios_static_info() -> dict[str, str]:
        """Pull and cache processor, memory, system, and bios info once at startup."""
        if os.geteuid() != 0:
            return {}
        return {
            dmi_type: BiosStaticInfo._read_dmi_type(dmi_type)
            for dmi_type in BiosStaticInfo.DMI_TYPES
        }


class ProcessInfo:
    """
    A class to provide information about ALL system processes.
    """
    @staticmethod
    def get_all_processes_info():
        processes = []
        for proc in psutil.process_iter(['pid', 'name', 'username', 'cpu_percent', 'memory_info']):
            try:
                processes.append(proc.info)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return processes

    @staticmethod
    def process_monitoring_thread(interval=5, stop_event=None):
        while not (stop_event and stop_event.is_set()):
            processes_info = ProcessInfo.get_all_processes_info()
            global_state.process_payload_queue.put({"processes": processes_info, "timestamp": time()})
            if stop_event:
                stop_event.wait(interval)
            else:
                sleep(interval)


class BiosStaticInfo:
    """Query and cache static SMBIOS/DMI hardware information via dmidecode."""

    DMI_TYPES = ("processor", "memory", "system", "bios")

    @staticmethod
    def _read_dmi_type(dmi_type: str) -> str:
        """Run dmidecode for a single DMI type and return its raw output."""
        dmidecode_bin = shutil.which("dmidecode") or "/usr/sbin/dmidecode"
        try:
            proc = subprocess.run(
                [dmidecode_bin, "--type", dmi_type],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            return proc.stdout.strip() or f"No {dmi_type} information returned."
        except (subprocess.SubprocessError, OSError) as exc:
            return f"Unable to read {dmi_type} information: {exc}"

    @staticmethod
    @functools.lru_cache(maxsize=1)
    def get_bios_static_info() -> dict[str, str]:
        """Pull and cache processor, memory, system, and bios info once at startup."""
        if os.geteuid() != 0:
            return {}
        return {
            dmi_type: BiosStaticInfo._read_dmi_type(dmi_type)
            for dmi_type in BiosStaticInfo.DMI_TYPES
        }
