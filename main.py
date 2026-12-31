import system_prober
import gui
import errors
import queue
import threading
import global_state


def test_display():
    while True:
        try:
            payload = global_state.memory_payload_queue.get(timeout=1)
            print(f"Memory Payload: {payload}")
        except queue.Empty:
            continue
        try:
            payload = global_state.cpu_payload_queue.get(timeout=1)
            print(f"CPU Payload: {payload}")
        except queue.Empty:
            continue
        try:
            payload = global_state.network_payload_queue.get(timeout=1)
            print(f"Network Payload: {payload}")
        except queue.Empty:
            continue
        try:
            payload = global_state.gpu_payload_queue.get(timeout=1)
            print(f"GPU Payload: {payload}")
        except queue.Empty:
            continue
        try:
            payload = global_state.process_payload_queue.get(timeout=1)
            print(f"Process Payload: {payload}")
        except queue.Empty:
            continue


def start_memory_monitoring():
    monitoring_thread = threading.Thread(
        target=system_prober.Memory.memory_monitoring_thread, daemon=True
    )
    monitoring_thread.start()


def start_cpu_monitoring():
    monitoring_thread = threading.Thread(
        target=system_prober.CPU.cpu_monitoring_thread, daemon=True
    )
    monitoring_thread.start()

def start_network_monitoring():
    monitoring_thread = threading.Thread(
        target=system_prober.Network.network_monitoring_thread, daemon=True
    )
    monitoring_thread.start()

def start_gpu_monitoring():
    monitoring_thread = threading.Thread(
        target=system_prober.GPU.gpu_monitoring_thread, daemon=True
    )
    monitoring_thread.start()

def start_process_monitoring():
    monitoring_thread = threading.Thread(
        target=system_prober.ProcessInfo.process_monitoring_thread, daemon=True
    )
    monitoring_thread.start()


if __name__ == "__main__":
    try:
        if system_prober.generic.check_linux_system():
            print("Running on a Linux system. Proceeding with the application.")
        if system_prober.generic.check_nvidia_gpu():
            print("NVIDIA GPU is available.")
    except errors.VasukiEnvoirmentError as e:
        print(f"Error: {e}")

    start_memory_monitoring()
    start_cpu_monitoring()
    start_network_monitoring()
    start_gpu_monitoring()
    start_process_monitoring()
    test_display()
