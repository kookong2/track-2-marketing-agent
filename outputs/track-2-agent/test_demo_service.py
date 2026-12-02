import json
import os
import unittest
from collections import OrderedDict
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import patch

from api.demo import DemoRateLimit, dispatch
from demo_service import DemoClient, DemoError
from preview_server import PreviewServer


DEMO_ENV = {"TRACK2_DEMO_ENABLED": "1", "YOUTUBE_API_KEY": "mock", "GEMINI_API_KEY": "mock"}


class DemoServiceTests(unittest.TestCase):
    def setUp(self):
        network = patch("youtube_discovery.youtube_json", return_value={"items": []})
        self.youtube = network.start()
        self.addCleanup(network.stop)

    @patch("api.demo.generate_drafts")
    def test_demo_generates_from_a_server_known_video(self, generate):
        def thread(text, likes):
            return {"snippet": {"topLevelComment": {"snippet": {
                "textDisplay": text, "likeCount": likes, "authorDisplayName": "작성자",
            }}}}

        first = "결혼 얘기가 나오니 대화 분위기가 달라져서 기억에 남네요."
        second = "두 사람이 기다림을 다르게 생각하던 장면이 인상적이었어요."
        self.youtube.return_value = {"items": [
            thread(second, 5), thread("연락은 test@example.test로 주세요.", 200),
            thread(first, 80), thread("010-1234-5678에 연락해 주세요.", 30), thread(first, 12),
            thread("＠viewer 님 결혼 얘기가 정말 기억에 남아요.", 40),
        ]}
        generate.return_value = {"status": "ready", "drafts": ["검토용 초안"]}
        with patch.dict(os.environ, DEMO_ENV):
            status, result = dispatch({"operation": "drafts", "video_id": "_Y2_l5AIMTE"})
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(generate.call_args.args[0]["video_id"], "_Y2_l5AIMTE")
        self.assertEqual(generate.call_args.args[0]["comments"], [first, second])
        resource, query, _key = self.youtube.call_args.args
        self.assertEqual((resource, query["videoId"], query["order"], query["textFormat"]),
                         ("commentThreads", "_Y2_l5AIMTE", "relevance", "plainText"))
        self.assertNotIn("author", query["fields"])

    @patch("api.demo.generate_drafts", return_value={"status": "ready", "drafts": ["검토용 초안"]})
    def test_demo_still_generates_when_comments_cannot_be_loaded(self, generate):
        from youtube_discovery import YouTubeError

        self.youtube.side_effect = YouTubeError("할당량 초과")
        with patch.dict(os.environ, DEMO_ENV):
            status, result = dispatch({"operation": "drafts", "video_id": "_Y2_l5AIMTE"})
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(generate.call_args.args[0]["comments"], [])

    @patch("api.demo.lookup_video", return_value={"video_id": "newvid00001", "needs_transcript": True})
    @patch("api.demo.generate_drafts")
    def test_demo_reuses_video_analysis_until_refresh_or_expiry(self, generate, lookup):
        results = [{"status": "ready", "drafts": [value]} for value in ("처음", "다시 생성", "만료 뒤", "이전 앱")]
        generate.side_effect = results
        request = {"operation": "drafts", "video_id": "newvid00001", "refresh": False}
        with patch.dict(os.environ, DEMO_ENV), patch("api.demo.automatic_drafts", OrderedDict()), \
                patch("api.demo.monotonic", return_value=100) as clock:
            self.assertEqual(dispatch(request), (200, results[0]))
            self.assertEqual(dispatch(request), (200, results[0]))
            self.assertEqual(lookup.call_count, 1)
            self.assertEqual(dispatch({**request, "refresh": True}), (200, results[1]))
            self.assertEqual(dispatch(request), (200, results[1]))
            clock.return_value = 1800
            self.assertEqual(dispatch(request), (200, results[2]))
            self.assertEqual(dispatch({"operation": "drafts", "video_id": "newvid00001"}), (200, results[3]))
        self.assertEqual(generate.call_count, 4)

    @patch("api.demo.generate_drafts")
    def test_demo_rejects_arbitrary_prompts_and_non_video_ids(self, generate):
        with patch.dict(os.environ, DEMO_ENV):
            for body in (
                {"operation": "drafts", "video_id": "_Y2_l5AIMTE", "prompt": "arbitrary"},
                {"operation": "video", "video_id": "https://example.com"},
                {"operation": "comment-input", "video_id": "_Y2_l5AIMTE"},
                {"operation": "drafts", "video_id": "_Y2_l5AIMTE", "tone": "anything"},
                {"operation": "drafts", "video_id": "_Y2_l5AIMTE", "tone": []},
                {"operation": "drafts", "video_id": "_Y2_l5AIMTE", "start_seconds": False},
            ):
                self.assertGreaterEqual(dispatch(body)[0], 400)
        generate.assert_not_called()

    @patch("api.demo.lookup_video", return_value={"video_id": "newvid00001", "needs_transcript": True})
    @patch("api.demo.generate_drafts")
    def test_demo_draft_cache_distinguishes_tones_and_requested_times(self, generate, _lookup):
        generate.side_effect = lambda _video, evidence_cache, **kwargs: {"status": "ready", "drafts": [kwargs]}
        request = {"operation": "drafts", "video_id": "newvid00001", "refresh": False}
        with patch.dict(os.environ, DEMO_ENV), patch("api.demo.automatic_drafts", OrderedDict()):
            for tone, start in (("plain", None), ("casual", None), ("casual", 12)):
                payload = {**request, "tone": tone}
                if start is not None:
                    payload["start_seconds"] = start
                expected = {"status": "ready", "drafts": [{"video_evidence": True, "tone": tone,
                                                           "start_seconds": start}]}
                self.assertEqual(dispatch(payload), (200, expected))
                self.assertEqual(dispatch(payload), (200, expected))
        self.assertEqual(generate.call_count, 3)

    @patch("demo_service.urlopen")
    def test_client_uses_demo_without_provider_keys(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = b'{"video":null}'
        client = DemoClient("https://demo.example/api/demo")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(client.request("recommend", seen=[]), {"video": None})
        self.assertNotIn("api-key", str(open_url.call_args.args[0].headers).lower())

    @patch("demo_service.urlopen")
    def test_installed_mode_generates_and_caches_drafts_without_keys(self, open_url):
        result = {"status": "ready", "drafts": ["검토용 초안"]}
        open_url.return_value.__enter__.return_value.read.return_value = json.dumps(result).encode()
        with patch.dict(os.environ, {}, clear=True), PreviewServer(0, "https://demo.example/api/demo") as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            origin = f"http://127.0.0.1:{server.server_port}"
            body = json.dumps({"video_id": "_Y2_l5AIMTE", "refresh": False})
            try:
                for _ in range(2):
                    connection.request("POST", "/api/drafts", body,
                                       {"Origin": origin, "Content-Type": "application/json"})
                    response = connection.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.load(response), result)
            finally:
                connection.close()
                server.shutdown()
                thread.join()
        open_url.assert_called_once()
        self.assertEqual(json.loads(open_url.call_args.args[0].data),
                         {"operation": "drafts", "video_id": "_Y2_l5AIMTE", "refresh": False, "tone": "plain"})

    @patch("api.demo.generate_drafts")
    def test_demo_with_missing_server_keys_calls_no_provider(self, generate):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(dispatch({"operation": "drafts", "video_id": "_Y2_l5AIMTE"})[0], 503)
        generate.assert_not_called()

    def test_client_rejects_non_https_demo_url(self):
        with self.assertRaises(DemoError):
            DemoClient("http://demo.example/api/demo")

    @patch("api.demo.monotonic")
    def test_rate_limit_resets_and_caps_each_client_and_instance(self, clock):
        limiter = DemoRateLimit()
        clock.return_value = 60
        for client in ("192.0.2.1", "192.0.2.2", "192.0.2.3"):
            for _ in range(8):
                self.assertTrue(limiter.allow(client))
            self.assertFalse(limiter.allow(client))
        self.assertFalse(limiter.allow("192.0.2.4"))
        clock.return_value = 120
        self.assertTrue(limiter.allow("192.0.2.1"))
