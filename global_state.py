"""
 * Copyright (c) 2027 Neeraj R Rugi
 * Licensed under the MIT License.
 * See LICENSE file in the project root for details.
"""

import queue
memory_payload_queue = queue.Queue()
cpu_payload_queue = queue.Queue()
network_payload_queue = queue.Queue()
gpu_payload_queue = queue.Queue()
process_payload_queue = queue.Queue()