import sys

import errors
import gui
import system_prober


def main() -> int:
    try:
        system_prober.generic.check_linux_system()
    except errors.VasukiEnvoirmentError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    gpu_available = False
    try:
        gpu_available = system_prober.generic.check_nvidia_gpu()
    except errors.VasukiEnvoirmentError:
        gpu_available = False

    app = gui.VasukiApp(gpu_available=gpu_available)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
