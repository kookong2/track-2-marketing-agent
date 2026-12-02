import json
import subprocess
import sys
import unittest
from base64 import b64encode
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from preview_server import PROTOTYPE, PreviewServer, PublicationHistory


class DesktopLifecycleTests(unittest.TestCase):
    def test_publish_history_reserves_once_and_keeps_unknown_attempts_across_restarts(self):
        with TemporaryDirectory() as data:
            path = Path(data) / "history.sqlite3"
            records = PublicationHistory(path)
            entry = {"video_id": "newvid00001", "title": "테스트", "profile": "유튜브1", "draft": "확인된 초안"}
            ticket = records.reserve(entry)
            records.finish(ticket, {"status": "unknown", "error": "결과 확인 필요"})
            reopened = PublicationHistory(path)
            with self.assertRaises(ValueError):
                reopened.reserve({**entry, "profile": "유튜브2"})
            self.assertEqual(reopened.recent()[0]["status"], "unknown")

    def test_rejected_publications_free_the_slot_but_ten_attempts_block_new_videos(self):
        with TemporaryDirectory() as data:
            records = PublicationHistory(Path(data) / "history.sqlite3")
            entry = {"video_id": "newvid00000", "title": "테스트", "profile": "유튜브1", "draft": "확인된 초안"}
            records.finish(records.reserve(entry), {"status": "rejected"})
            self.assertEqual(records.today_count(), 0)
            for number in range(10):
                records.reserve({**entry, "video_id": f"newvid{number:05d}"})
            self.assertEqual(records.today_count(), 10)
            with self.assertRaisesRegex(ValueError, "한도 10건"):
                records.reserve({**entry, "video_id": "newvid00010", "profile": "유튜브2"})

    def test_publication_requires_one_confirmation_and_records_uncertain_results(self):
        video_id, draft = "newvid00001", "확인된 초안"
        png = (PROTOTYPE / "wireframe-thumbnail.png").read_bytes()
        with TemporaryDirectory() as data, PreviewServer(0, recommendation_history=Path(data) / "history.sqlite3") as server:
            server.drafts[(video_id,)] = {"drafts": [draft]}
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{server.server_port}"

            def post(path, payload, request_origin=origin):
                request = Request(f"{origin}/api/{path}", data=json.dumps(payload).encode(), headers={
                    "Origin": request_origin, "Content-Type": "application/json",
                })
                with urlopen(request, timeout=5) as response:
                    return json.load(response)

            try:
                with patch.object(server.chrome_input, "enter", return_value={
                    "status": "entered", "profile": "유튜브1", "publish_ready": True,
                }), patch.object(server.chrome_input, "publish", return_value={
                    "status": "unknown", "error": "결과 확인 필요", "capture": b64encode(png).decode(),
                }) as publish:
                    prepared = post("comment-input", {"video_id": video_id, "draft": draft})
                    publish.assert_not_called()
                    with self.assertRaises(HTTPError) as foreign:
                        post("comment-publish", {"ticket": prepared["ticket"]}, "https://example.com")
                    self.assertEqual(foreign.exception.code, 403)
                    with self.assertRaises(HTTPError) as wrong:
                        post("comment-publish", {"ticket": "wrong"})
                    self.assertEqual(wrong.exception.code, 409)
                    result = post("comment-publish", {"ticket": prepared["ticket"]})
                    self.assertEqual(result, {"status": "unknown", "error": "결과 확인 필요"})
                    publish.assert_called_once_with(video_id, draft)
                    with self.assertRaises(HTTPError) as replay:
                        post("comment-publish", {"ticket": prepared["ticket"]})
                    self.assertEqual(replay.exception.code, 409)
                    publish.assert_called_once_with(video_id, draft)
                with urlopen(f"{origin}/api/publications", timeout=5) as response:
                    history = json.load(response)
                self.assertEqual(history["count"], 1)
                record = history["items"][0]
                self.assertEqual(record["status"], "unknown")
                self.assertEqual(record["has_capture"], 1)
                with urlopen(f"{origin}/api/publication-capture/{record['id']}", timeout=5) as response:
                    self.assertEqual(response.headers.get_content_type(), "image/png")
                    self.assertEqual(response.read(), png)
            finally:
                server.shutdown()
                thread.join()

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

    def test_recommendation_list_returns_three_unseen_videos_and_tracks_each_one(self):
        videos = [{"video_id": f"newvid0000{i}"} for i in range(1, 5)]

        def recommend(seen):
            return next((video for video in videos if video["video_id"] not in seen), None)

        with TemporaryDirectory() as data, PreviewServer(0, recommendation_history=Path(data) / "history.sqlite3") as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{server.server_port}"
            request = Request(f"{origin}/api/recommend", data=b'{"seen":[],"limit":3}', headers={
                "Origin": origin, "Content-Type": "application/json",
            })
            try:
                with patch.object(server.discovery, "recommend", side_effect=recommend):
                    for expected in (videos[:3], videos[3:], []):
                        with urlopen(request, timeout=5) as response:
                            self.assertEqual(json.load(response), {"videos": expected})
                self.assertEqual(set(server.discovered), {video["video_id"] for video in videos})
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
