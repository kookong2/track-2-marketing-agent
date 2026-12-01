import json
import subprocess
import sys
import unittest
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.request import Request, urlopen

from preview_server import PreviewServer


class DesktopLifecycleTests(unittest.TestCase):
    def test_next_app_session_excludes_previous_recommendation(self):
        videos = [{"video_id": "newvid00001"}, {"video_id": "newvid00002"}]

        def recommend(seen):
            return next((video for video in videos if video["video_id"] not in seen), None)

        with TemporaryDirectory() as data:
            history = Path(data) / "recommendations.sqlite3"
            for expected in videos:
                with PreviewServer(0, recommendation_history=history) as server:
                    thread = Thread(target=server.serve_forever, daemon=True)
                    thread.start()
                    origin = f"http://127.0.0.1:{server.server_port}"
                    try:
                        with patch.object(server.discovery, "recommend", side_effect=recommend):
                            request = Request(f"{origin}/api/recommend", data=b'{"seen":[]}', headers={
                                "Origin": origin, "Content-Type": "application/json",
                            })
                            with urlopen(request, timeout=5) as response:
                                self.assertEqual(json.load(response)["video"], expected)
                    finally:
                        server.shutdown()
                        thread.join()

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
