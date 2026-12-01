import json
import subprocess
import sys
import unittest
from pathlib import Path
from queue import Queue
from threading import Thread
from urllib.request import urlopen


class DesktopLifecycleTests(unittest.TestCase):
    def test_local_server_exits_when_desktop_closes_its_input_pipe(self):
        script = Path(__file__).with_name("preview_server.py")
        with subprocess.Popen(
            [sys.executable, "-B", str(script), "--port", "0", "--shutdown-on-stdin-close"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as server:
            startup = Queue()
            Thread(target=lambda: startup.put(server.stdout.readline()), daemon=True).start()
            try:
                address = startup.get(timeout=10).strip()
                self.assertRegex(address, r"^http://127\.0\.0\.1:\d+/index\.html$")
                with urlopen(address.removesuffix("index.html") + "api/videos", timeout=5) as response:
                    self.assertTrue(json.load(response))

                server.stdin.close()
                self.assertEqual(server.wait(timeout=5), 0)
            finally:
                if server.poll() is None:
                    server.kill()
