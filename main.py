"""
 * Copyright (c) 2027 Neeraj R Rugi
 * Licensed under the MIT License.
 * See LICENSE file in the project root for details.
"""

import os
import signal
import sys

import errors
import gui
import system_prober


def kill_process(pid: int, sig: int = signal.SIGTERM, is_sudo: bool = False) -> tuple[bool, str]:
    """Send a signal to a process, guarding PID 1 and reporting permission errors."""
    if pid == 1:
        return (
            False,
            "Killing PID 1 is fatal and not allowed: Kernel can enter dangerous un-synced state.",
        )
    if pid <= 0:
        return False, f"Invalid PID: {pid}."

    try:
        os.kill(pid, sig)
        sig_name = signal.Signals(sig).name
        return True, f"Sent {sig_name} to PID {pid}."
    except ProcessLookupError:
        return False, f"Process {pid} no longer exists."
    except PermissionError:
        if not is_sudo:
            return (
                False,
                f"Permission denied killing PID {pid}. Relaunch with sudo for privileged kill.",
            )
        return False, f"Permission denied killing PID {pid}."
    except OSError as exc:
        return False, f"Failed to kill PID {pid}: {exc}"


def main() -> int:
    try:
        system_prober.generic.check_linux_system()
    except errors.VasukiEnvoirmentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    is_sudo = os.geteuid() == 0

    gpu_available = False
    try:
        gpu_available = system_prober.generic.check_nvidia_gpu()
    except errors.VasukiEnvoirmentError:
        gpu_available = False

    app = gui.VasukiApp(
        gpu_available=gpu_available,
        is_sudo=is_sudo,
        kill_callback=kill_process,
    )
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
