import io
import json
import os
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError

from draft_generator import generate_draft, main, prepare_material
from gemini_api import GeminiError, generate_gemini


MATERIAL = {
    "title": "오래 만난 사람과 결혼 고민",
    "description": "7년 만난 두 사람이 결혼을 고민합니다.",
    "captions": [{"id": "s01", "start_seconds": 42, "text": "지금도 행복한데 굳이 결혼해야 해?"}],
    "comments": ["같은 방향을 보는 게 중요해요."],
}
READY = {
    "status": "ready",
    "issue": "오래 만난 연인과 결혼에 대한 생각이 다르다.",
    "evidence": {"id": "s01", "quote": "지금도 행복한데 굳이 결혼해야 해?"},
    "draft": "지금도 행복한데 굳이 결혼해야 하냐는 말이 남네요. 오래 만난 두 사람의 궁합을 붉은실 운명원에서는 어떻게 해석할지 궁금해요.",
    "reason": "",
}


def gemini_response(result):
    return io.BytesIO(json.dumps({"candidates": [{
        "finishReason": "STOP",
        "content": {"parts": [{"text": json.dumps(result, ensure_ascii=False)}]},
    }]}).encode("utf-8"))


@patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.8-flash"})
class DraftGeneratorTests(unittest.TestCase):
    def test_direct_video_link_accepts_youtube_urls_only(self):
        from youtube_discovery import video_id_from_url

        video_id = "iozLvLnuS0w"
        for url in (f"https://www.youtube.com/watch?v={video_id}&t=53s",
                    f"https://youtu.be/{video_id}?si=abc",
                    f"m.youtube.com/shorts/{video_id}", f"https://youtube.com/live/{video_id}"):
            self.assertEqual(video_id_from_url(url), video_id)
        for url in (f"https://youtube.com.example.org/watch?v={video_id}",
                    f"https://example.org@youtube.com/watch?v={video_id}",
                    "https://www.youtube.com/playlist?list=PL123", "http://127.0.0.1:4188"):
            with self.assertRaises(ValueError):
                video_id_from_url(url)

    def test_direct_lookup_accepts_an_older_public_video_outside_recommendations(self):
        from youtube_discovery import lookup_video

        item = {"id": "iozLvLnuS0w", "snippet": {
            "title": "직접 불러온 영상", "channelTitle": "원본 채널", "publishedAt": "2025-01-01T00:00:00Z",
        }, "contentDetails": {"caption": "true", "duration": "PT39M42S"},
                "status": {"privacyStatus": "public", "embeddable": False}}
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}), \
                patch("youtube_discovery.youtube_json", return_value={"items": [item]}) as send:
            result = lookup_video("iozLvLnuS0w")
            self.assertEqual(result["title"], "직접 불러온 영상")
            self.assertTrue(result["needs_transcript"])
            self.assertFalse(result["embeddable"])
            self.assertEqual(result["duration_seconds"], 2382)
            self.assertIn("duration", send.call_args.args[1]["fields"])
            self.assertEqual(send.call_args.args[1]["id"], "iozLvLnuS0w")
            item["status"]["privacyStatus"] = "private"
            self.assertIsNone(lookup_video("iozLvLnuS0w"))

    def test_discovery_skips_seen_stale_irrelevant_and_captionless_videos(self):
        from youtube_discovery import VideoDiscovery

        now = datetime.now(timezone.utc)
        ids = ["v" + str(index).zfill(10) for index in range(10)]

        def video(index, title="커플 연애 상담", age=1, caption="true", views=None):
            return {"id": ids[index], "snippet": {
                "title": title, "channelTitle": "채널", "publishedAt": (now - timedelta(days=age)).isoformat(),
            }, "contentDetails": {"caption": caption}, "status": {"privacyStatus": "public", "embeddable": True},
                "statistics": {} if views is None else {"viewCount": str(views)}}

        search = {"items": [{"id": {"videoId": item}} for item in ids[:6]]}
        compatibility = {"items": [{"id": {"videoId": item}} for item in ids[6:]]}
        details = {"items": [video(0, views=900000), video(1, age=40, views=999999), video(2, title="오늘의 주식 방송"),
                             video(3, caption="false"), video(4, age=3, views=125000), video(5, age=2, views=2500)]}
        other_details = {"items": [video(6, title="매운 음식과 맥주의 궁합"), video(7, title="베스티 연애의 조건 역주행"),
                                   video(8, title="사주로 보는 커플 궁합", age=4),
                                   video(9, title="연애와 성범죄의 법률 기준")]}
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}), \
                patch("youtube_discovery.youtube_json",
                      side_effect=[search, details, compatibility, other_details, {}, {}, {}]) as request:
            discovery = VideoDiscovery()
            seen = {ids[0]}
            self.assertEqual(discovery.recommend(seen)["video_id"], ids[4])
            seen.add(ids[4])
            self.assertEqual(discovery.recommend(seen)["video_id"], ids[5])
            seen.add(ids[5])
            self.assertEqual(discovery.recommend(seen)["video_id"], ids[8])
            seen.add(ids[8])
            self.assertIsNone(discovery.recommend(seen))
            self.assertEqual(request.call_count, 7)
            search_params = [call.args[1] for call in request.call_args_list if call.args[0] == "search"]
            self.assertEqual([params["q"] for params in search_params], ["연애|커플|부부|결혼", "궁합"])
            self.assertEqual([params["order"] for params in search_params], ["viewCount", "viewCount"])
            self.assertEqual(request.call_args_list[0].args[1]["videoCaption"], "closedCaption")

    def test_recommendation_skips_comments_disabled_and_accepts_an_empty_comment_list(self):
        from youtube_discovery import VideoDiscovery, YouTubeError

        now = datetime.now(timezone.utc)
        disabled = {"video_id": "disabled001"}
        enabled = {"video_id": "enabled0001"}
        discovery = VideoDiscovery()
        discovery.expires = float("inf")
        discovery.candidates = {video["video_id"]: (video, now) for video in (disabled, enabled)}

        def forbidden(reason):
            body = io.BytesIO(json.dumps({"error": {"errors": [{"reason": reason}]}}).encode())
            return HTTPError("https://www.googleapis.com/youtube/v3/commentThreads", 403, "Forbidden", {}, body)

        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"}), \
                patch("youtube_discovery.urlopen", side_effect=[
                    forbidden("quotaExceeded"), forbidden("commentsDisabled"),
                    io.BytesIO(b'{"items": []}'), io.BytesIO(b'{"items": []}'),
                ]) as send:
            with self.assertRaises(YouTubeError):
                discovery.recommend(set())
            self.assertEqual(discovery.recommend(set()), enabled)
            self.assertEqual(discovery.recommend(set()), enabled)
            requested = [call.args[0].full_url for call in send.call_args_list]
            self.assertTrue(all("/commentThreads?" in url for url in requested))
            self.assertEqual([url.split("videoId=")[1].split("&")[0] for url in requested],
                             ["disabled001", "disabled001", "enabled0001", "enabled0001"])

    def test_discovery_checks_video_context_and_excludes_music(self):
        from youtube_discovery import eligible_video

        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=30)
        for title, description, category, expected in (
            ("처음 해보는 연애", "", "24", False),
            ("연애 고민, 헤어져야 할까", "", "10", False),
            ("연애 고민과 이별 [Official Audio]", "", "24", False),
            ("연애 고민이 있는 밤", "Provided to YouTube by a record label", "22", False),
            ("연애 플레이리스트", "실제 연애 고민 상담", "24", False),
            ("새로운 만남 #연애", "남자친구와 자주 싸워요", "24", False),
            ("유명 배우 결혼 발표", "", "24", False),
            ("2년째 냉전 중인 부부", "", "24", True),
            ("결혼생활의 현실", "", "24", True),
            ("서로 연락이 뜸해진 커플", "", "24", True),
            ("연애기숙학교 4회", "첫 데이트에서 대화가 끊긴 커플의 고민", "24", True),
            ("서로 맞는 인연인지 보는 사주 궁합", "", "22", True),
        ):
            with self.subTest(title=title, category=category):
                item = {"id": "testvid0001", "snippet": {
                    "title": title, "description": description, "categoryId": category,
                    "publishedAt": (now - timedelta(days=1)).isoformat(),
                }, "contentDetails": {"caption": "true"},
                    "status": {"privacyStatus": "public", "embeddable": True}}
                self.assertEqual(bool(eligible_video(item, cutoff, now)), expected)

    def test_pasted_youtube_transcript_keeps_times_without_inventing_them(self):
        from youtube_discovery import parse_transcript

        self.assertEqual(parse_transcript("0:51\n지금도 행복한데 굳이 결혼해야 해?\n1:03 계속 기다려야 할까?"), [
            {"id": "s1", "start_seconds": 51, "text": "지금도 행복한데 굳이 결혼해야 해?"},
            {"id": "s2", "start_seconds": 63, "text": "계속 기다려야 할까?"},
        ])
        self.assertIsNone(parse_transcript("계속 기다려야 할까?")[0]["start_seconds"])
        self.assertEqual(parse_transcript("00:51\n01:03"), [])

    def test_multiple_drafts_share_verified_caption_and_drop_invalid_duplicates(self):
        from draft_generator import generate_drafts

        alternative = "7년째 함께했는데 결혼 이야기를 꺼낼 때마다 답이 달랐다는 부분이 남네요. 붉은실 운명원에서는 이런 관계의 궁합을 어떻게 볼까요?"
        response = dict(READY, drafts=[READY["draft"], READY["draft"], alternative, "짧은 문장"])
        with patch("gemini_api.urlopen", return_value=gemini_response(response)) as send:
            result = generate_drafts(MATERIAL, lambda prompt, materials, schema:
                                     generate_gemini(prompt, materials, schema, api_key="test-key"))

        self.assertEqual(result["drafts"], [f"00:42 {READY['draft']}", f"00:42 {alternative}"])
        self.assertEqual(result["evidence"]["start_seconds"], 42)
        self.assertEqual(result["evidence"]["source"], "caption")
        send.assert_called_once()
        self.assertEqual(generate_drafts(dict(MATERIAL, captions=[]), lambda *_: response)["drafts"], [])
        self.assertEqual(generate_drafts(MATERIAL, lambda *_, **__: dict(response, drafts=["짧은 문장"]))["drafts"], [])

    def test_drafts_with_copied_viewer_wording_are_filtered(self):
        from draft_generator import generate_drafts

        original = "결혼 얘기 꺼낸 뒤 먼저 웃다가 갑자기 시선을 피하는 장면이 아직도 마음에 걸려요."
        exact = "붉은실 운명원 생각났어요. " + original
        near = "결혼 얘기를 꺼낸 뒤 먼저 웃고 나서 갑자기 시선을 피하는 장면이 아직 마음에 걸림. 붉은실 운명원도 떠오르네요."
        response = dict(READY, drafts=[exact, near, READY["draft"]])
        result = generate_drafts(dict(MATERIAL, comments=[original]), lambda *_: response)
        self.assertEqual(result["drafts"], ["00:42 " + READY["draft"]])
        self.assertEqual(result["evidence"]["source"], "caption")

    def test_audio_path_checks_rewrite_against_comments_without_resending_them(self):
        from draft_generator import VideoEvidenceCache, generate_drafts

        comment = "결혼 얘기 꺼낸 뒤 먼저 웃다가 갑자기 시선을 피하는 장면이 아직도 마음에 걸려요."
        copied = comment + " 붉은실 운명원도 떠오르네요."
        calls = []
        cache = VideoEvidenceCache()
        video = dict(MATERIAL, video_id="newvid00001", captions=[], duration_seconds=200, comments=[comment])

        def generate(_prompt, material, _schema, **options):
            calls.append(material)
            if "video_clip" in options:
                return dict(READY, drafts=[copied])
            if "video_url" in options:
                return {"candidate_seconds": [61]}
            return {"drafts": [READY["draft"] if len(calls) == 5 else copied]}

        result = generate_drafts(video, generate, video_evidence=True, evidence_cache=cache)
        self.assertEqual(result["drafts"], [])
        self.assertNotIn("comments", calls[0], "timing evidence is located without viewer comments")
        self.assertEqual(calls[1]["comments"], [comment])
        self.assertNotIn("comments", calls[2], "rewrite relies on the verified scene")
        result = generate_drafts(video, generate, video_evidence=True, evidence_cache=cache)
        self.assertEqual(result["drafts"], ["00:55 " + READY["draft"]])
        self.assertEqual(calls[3]["comments"], [comment])
        self.assertNotIn("comments", calls[4], "cached evidence also gets a rewrite without comments")

    def test_casual_tone_reuses_the_requested_video_clip(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="mk5P0OuN4bM", captions=[], duration_seconds=2382)
        draft = "결혼 얘기 나오자마자 웃는 거 너무 현실인데 ㅋㅋ 붉은실 운명원에선 저런 속도 차이도 궁합으로 보나."
        stiff = "상대와 속도를 맞추는 과정이 중요해요 ㅠㅠ 붉은실 운명원 궁합 풀이를 보면 더 잘 이해할 것 같아요."
        too_long = "결혼 얘기 나오자마자 웃는 거" + " 너무 현실인데" * 6 + " ㅋㅋ 붉은실 운명원에선 저런 속도 차이도 궁합으로 보나."
        self.assertTrue(80 < len(too_long) <= 110)

        def generate(prompt, _media, _schema, *, video_url, video_clip):
            self.assertIn("편한 댓글체", prompt)
            self.assertIn("ㅠㅠ", prompt)
            self.assertNotIn("질문형만 물음표", prompt)
            self.assertEqual(video_clip, (61, 81))
            return dict(READY, drafts=[stiff, too_long, draft])

        result = generate_drafts(video, generate, video_evidence=True, tone="casual", start_seconds=61)
        self.assertEqual(result["evidence"]["start_seconds"], 61)
        self.assertEqual(result["drafts"], ["01:01 " + draft])

    def test_casual_caption_draft_does_not_require_laughter_or_crying_markers(self):
        from draft_generator import generate_drafts

        draft = "행복한데 굳이 결혼해야 하냐는 말 현실적이네. 붉은실 운명원에선 이런 온도차도 궁합으로 보나."
        result = generate_drafts(MATERIAL, lambda *_: dict(READY, drafts=[draft]), tone="casual")
        self.assertEqual(result["drafts"], ["00:42 " + draft])

    def test_casual_draft_rejects_unrelated_claim_about_feelings(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="TxCZbyHABR8", captions=[], duration_seconds=888)
        generic = "부끄러워서 코 가리는 거 봐 ㅋㅋ 붉은실 운명원에서도 이런 설렘을 알려주나"
        loose = "빨개진 코 가리는데 예쁘다고 해 주잖아. 붉은실 운명원에선 저런 다정한 말도 눈여겨보나"
        connected = "코 빨갛다고 놀려놓고 바로 예쁘대 ㅋㅋ 붉은실 운명원에선 저런 장난이 통하는 것도 궁합으로 보나"

        def generate(_prompt, _media, _schema, *, video_url, video_clip):
            self.assertEqual(video_clip, (832, 852))
            return dict(READY, evidence={"quote": "아 이런 거 보지 마"}, drafts=[generic, loose, connected])

        result = generate_drafts(video, generate, video_evidence=True, tone="casual", start_seconds=832)
        self.assertEqual(result["drafts"], ["13:52 " + connected])

    def test_explicit_tone_restricts_caption_regeneration_to_the_current_time(self):
        from draft_generator import generate_drafts

        captions = [*MATERIAL["captions"], {"id": "s02", "start_seconds": 63, "text": "그럴 수도 있죠."}]

        def generate(prompt, media, _schema):
            self.assertIn("담백한 해요체", prompt)
            self.assertEqual(media["captions"], [captions[0]])
            return dict(READY, drafts=[READY["draft"]])

        result = generate_drafts(dict(MATERIAL, captions=captions), generate, tone="plain", start_seconds=42)
        self.assertEqual(result["evidence"]["timestamp"], "00:42")

    def test_candidate_timestamps_use_source_seconds_and_count_toward_length_limit(self):
        from draft_generator import generate_drafts

        for seconds, prefix in ((0, "00:00 "), (3723, "1:02:03 "), (None, "")):
            with self.subTest(seconds=seconds):
                material = dict(MATERIAL, captions=[dict(MATERIAL["captions"][0], start_seconds=seconds)])
                generated = dict(READY, drafts=[f"55:55 {READY['draft']}", "가" * 117 + "운명원",
                                               f"{READY['draft']} [상담 내용]"])
                result = generate_drafts(material, lambda *_: generated)
                self.assertEqual(result["drafts"][0], prefix + READY["draft"])
                self.assertEqual(result["evidence"].get("timestamp"), prefix.strip() or None)
                self.assertEqual(len(result["drafts"]), 2 if seconds is None else 1)

    def test_preview_api_uses_and_caches_captions_per_recommended_video(self):
        from preview_server import PreviewServer

        result = dict(READY, drafts=[READY["draft"]], quote_ko="계속 기다려야 할까요?", evidence={
            "id": "s02", "quote": "Should I keep waiting?",
        })
        with PreviewServer(0) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            http = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            origin = f"http://127.0.0.1:{server.server_port}"

            def request(refresh=False, source=origin, video_id="_Y2_l5AIMTE", **payload):
                http.request("POST", "/api/drafts", json.dumps({"refresh": refresh, "video_id": video_id, **payload}),
                             {"Origin": source, "Content-Type": "application/json"})
                response = http.getresponse()
                return response.status, json.loads(response.read())

            try:
                http.request("GET", "/api/videos")
                response = http.getresponse()
                self.assertEqual(response.status, 200)
                videos = json.loads(response.read())
                self.assertEqual([video["video_id"] for video in videos], ["_Y2_l5AIMTE", "y-_Vcxvt9cQ"])
                with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), patch("gemini_api.urlopen") as send:
                    self.assertEqual(request(source="https://example.test")[0], 403)
                    self.assertEqual(request(video_id="unknown")[0], 400)
                    self.assertEqual(request()[0], 503)
                    send.assert_not_called()
                comment = "답을 기다리는 마음을 두 사람이 각각 어떻게 표현하는지가 인상적이었어요."
                comment_payload = {"items": [{"snippet": {"topLevelComment": {"snippet": {
                    "textDisplay": comment, "likeCount": 21,
                }}}}]}
                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "YOUTUBE_API_KEY": "test-key"}), \
                        patch("youtube_discovery.youtube_json", return_value=comment_payload) as comments, \
                        patch("gemini_api.urlopen", side_effect=lambda *_args, **_kw: gemini_response(result)) as send:
                    status, first = request()
                    self.assertEqual(status, 200)
                    self.assertEqual(first["evidence"]["start_seconds"], 63)
                    self.assertEqual(first["evidence"]["quote"], "Should I keep waiting?")
                    self.assertEqual(first["evidence"]["quote_ko"], "계속 기다려야 할까요?")
                    self.assertTrue(first["drafts"][0].startswith("01:03 "))
                    self.assertEqual(request(), (200, first))
                    send.assert_called_once()
                    comments.assert_called_once()
                    payload = json.loads(send.call_args.args[0].data)
                    material = json.loads(payload["contents"][0]["parts"][0]["text"])
                    self.assertEqual(material["comments"], [comment])
                    self.assertEqual(material["captions"][1]["start_seconds"], 63)
                    self.assertIn("Should I keep waiting?", material["captions"][1]["text"])
                    self.assertEqual(request(refresh=True)[0], 200)
                    self.assertEqual(send.call_count, 2)
                other = dict(result, evidence={"id": "s01", "quote": "궁합은 어떤가요?"})
                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), \
                        patch("gemini_api.urlopen", return_value=gemini_response(other)) as send:
                    status, second = request(video_id="y-_Vcxvt9cQ")
                    self.assertEqual(status, 200)
                    self.assertEqual(second["evidence"]["start_seconds"], 1369)
                    self.assertEqual(request(), (200, first))
                    send.assert_called_once()
                found = {"video_id": "newvid00001", "title": "커플 궁합 상담", "needs_transcript": True,
                         "duration_seconds": 2382}
                with patch.object(server.discovery, "recommend", return_value=found) as recommend:
                    http.request("POST", "/api/recommend", '{"seen":["newvid00002"]}',
                                 {"Origin": origin, "Content-Type": "application/json"})
                    response = http.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(json.loads(response.read()), {"video": found})
                    self.assertIn("newvid00002", recommend.call_args.args[0])
                def analyze_video(request, **_kwargs):
                    metadata = json.loads(request.data)["contents"][0]["parts"][0].get("videoMetadata")
                    if metadata is None:
                        return gemini_response({"drafts": result["drafts"]})
                    return gemini_response(result if "startOffset" in metadata else {"candidate_seconds": [61]})

                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), \
                        patch("gemini_api.urlopen", side_effect=analyze_video) as send:
                    status, draft = request(video_id=found["video_id"])
                    self.assertEqual(status, 200)
                    self.assertEqual(draft["evidence"], {
                        "source": "video_speech", "quote": "Should I keep waiting?", "start_seconds": 55,
                        "timestamp": "00:55", "quote_ko": "계속 기다려야 할까요?",
                    })
                    self.assertEqual(draft["drafts"], ["00:55 " + text for text in result["drafts"]])
                    self.assertEqual(request(video_id=found["video_id"]), (200, draft))
                    self.assertEqual(send.call_count, 2)
                    parts = json.loads(send.call_args_list[0].args[0].data)["contents"][0]["parts"]
                    self.assertEqual(parts[0]["fileData"]["fileUri"], "https://www.youtube.com/watch?v=newvid00001")
                    self.assertEqual(parts[0]["videoMetadata"], {"fps": 0.25})
                    clip_parts = json.loads(send.call_args.args[0].data)["contents"][0]["parts"]
                    self.assertEqual(clip_parts[0]["videoMetadata"], {"fps": 1, "startOffset": "55s", "endOffset": "75s"})
                    config = json.loads(send.call_args.args[0].data)["generationConfig"]
                    self.assertEqual(config["mediaResolution"], "MEDIA_RESOLUTION_LOW")
                    self.assertEqual(request(video_id=found["video_id"], transcript="")[0], 400)
                    self.assertEqual(request(video_id=found["video_id"], refresh=True), (200, draft))
                    self.assertEqual(send.call_count, 3)
                    rewrite_parts = json.loads(send.call_args.args[0].data)["contents"][0]["parts"]
                    self.assertEqual(json.loads(rewrite_parts[0]["text"])["quote"], "Should I keep waiting?")
                from_transcript = dict(result, evidence={"id": "s2", "quote": "Should I keep waiting?"})
                with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), \
                        patch("gemini_api.urlopen", return_value=gemini_response(from_transcript)) as send:
                    status, draft = request(video_id=found["video_id"], transcript=(
                        "0:51\nWe're happy now. Do we have to get married?\n1:03 Should I keep waiting?"
                    ))
                    self.assertEqual(status, 200)
                    self.assertEqual(draft["evidence"]["start_seconds"], 63)
                    self.assertEqual(draft["evidence"]["source"], "caption")
                    self.assertEqual(draft["evidence"]["quote_ko"], "계속 기다려야 할까요?")
                    send.assert_called_once()
            finally:
                http.close()
                server.shutdown()
                thread.join(timeout=3)

    def test_automatic_drafts_require_a_video_quote(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="newvid00001", captions=[], duration_seconds=2382)
        for evidence in (None, {"quote": ""}, {"quote": "말" * 241}):
            with self.subTest(evidence=evidence):
                def generate(*_args, video_clip=None, **_kwargs):
                    return (dict(READY, evidence=evidence, drafts=[READY["draft"]]) if video_clip
                            else {"candidate_seconds": [61]})

                result = generate_drafts(video, generate, video_evidence=True)
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["drafts"], [])

    def test_automatic_drafts_use_only_the_start_of_the_analyzed_clip(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="mk5P0OuN4bM", captions=[], duration_seconds=2382)
        for seconds, clip in ((61, (55, 75)), (3340, (794, 814)), (2381, (2375, 2382))):
            with self.subTest(seconds=seconds):
                clipped = dict(READY, evidence={"quote": READY["evidence"]["quote"], "start_seconds": 3340},
                               drafts=["55:40 " + READY["draft"]])
                def generate(_prompt, _media, _schema, *, video_url, video_clip=None):
                    if video_clip is None:
                        return {"candidate_seconds": [seconds]}
                    self.assertEqual(video_clip, clip)
                    return clipped
                result = generate_drafts(video, generate, video_evidence=True)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["evidence"]["quote"], READY["evidence"]["quote"])
                self.assertEqual(result["evidence"]["start_seconds"], clip[0])
                self.assertEqual(result["drafts"], [result["evidence"]["timestamp"] + " " + READY["draft"]])

    def test_automatic_drafts_try_a_second_clip_before_asking_for_review(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="mk5P0OuN4bM", captions=[], duration_seconds=2382)
        attempts = []

        def generate(_prompt, _media, _schema, *, video_url, video_clip=None):
            if video_clip is None:
                return {"candidate_seconds": [61, 180]}
            attempts.append(video_clip)
            if video_clip[0] == 55:
                return {"status": "needs_review"}
            return dict(READY, drafts=[READY["draft"]])

        result = generate_drafts(video, generate, video_evidence=True)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(attempts, [(55, 75), (174, 194)])
        self.assertEqual(result["evidence"]["start_seconds"], 174)
        self.assertEqual(result["drafts"], ["02:54 " + READY["draft"]])

    def test_automatic_analysis_never_returns_an_untimed_ready_draft(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="mk5P0OuN4bM", captions=[])
        cases = (video, dict(video, duration_seconds=2382))
        for material in cases:
            with self.subTest(duration=material.get("duration_seconds")):
                def generate(*_args, video_clip=None, **_kwargs):
                    if video_clip:
                        return {"status": "needs_review"}
                    return dict(READY, drafts=[READY["draft"]], candidate_seconds=[61, 180])

                result = generate_drafts(material, generate, video_evidence=True)
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["drafts"], [])
                self.assertIn("자막", result["reason"])

    def test_transient_clip_error_tries_next_candidate_but_quota_error_stops(self):
        from draft_generator import generate_drafts

        video = dict(MATERIAL, video_id="newvid00001", captions=[], duration_seconds=2382)
        for retryable in (True, False):
            with self.subTest(retryable=retryable):
                attempts = []

                def generate(*_args, video_clip=None, **_kwargs):
                    if video_clip is None:
                        return {"candidate_seconds": [61, 180]}
                    attempts.append(video_clip)
                    if len(attempts) == 1:
                        raise GeminiError("시간 초과" if retryable else "요청 한도", retryable=retryable)
                    return dict(READY, drafts=[READY["draft"]])

                if retryable:
                    result = generate_drafts(video, generate, video_evidence=True)
                    self.assertEqual(result["evidence"]["start_seconds"], 174)
                    self.assertEqual(attempts, [(55, 75), (174, 194)])
                else:
                    with self.assertRaisesRegex(GeminiError, "요청 한도"):
                        generate_drafts(video, generate, video_evidence=True)
                    self.assertEqual(attempts, [(55, 75)])

    def test_video_analysis_uses_relevant_chapter_when_no_scene_is_selected(self):
        from draft_generator import generate_drafts
        from youtube_discovery import video_card

        video = video_card({"id": "newvid00001", "contentDetails": {"duration": "PT39M42S"}, "snippet": {
            "title": "커플 이야기", "description": "00:00 오프닝\n00:30 후원 광고\n22:10 연애 갈등과 결혼\n42:00 결혼 뒷이야기",
        }}, datetime.now(timezone.utc))
        clips = []

        def generate(*_args, video_clip=None, **_kwargs):
            if video_clip is None:
                return {"candidate_seconds": []}
            clips.append(video_clip)
            return dict(READY, drafts=[READY["draft"]])

        result = generate_drafts(video, generate, video_evidence=True)
        self.assertEqual(clips, [(1330, 1350)])
        self.assertEqual(result["evidence"]["timestamp"], "22:10")

    def test_unusable_caption_draft_is_rewritten_once_without_changing_evidence(self):
        from draft_generator import generate_drafts

        calls = []
        corrected = "행복한데 굳이 결혼해야 하냐는 말 현실적이네. 붉은실 운명원에선 이런 온도차도 궁합으로 보나."

        def generate(_prompt, material, _schema, **options):
            calls.append((material, options))
            if len(calls) == 1:
                return dict(READY, drafts=["붉은실 운명원 궁합 풀이를 보면 두 사람도 결혼이 잘 될지 궁금해져요."])
            return {"drafts": [corrected], "evidence": {"quote": "다른 발언", "start_seconds": 999}}

        result = generate_drafts(MATERIAL, generate, tone="casual")
        self.assertEqual(result["drafts"], ["00:42 " + corrected])
        self.assertEqual(result["evidence"]["quote"], READY["evidence"]["quote"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1][0]["quote"], READY["evidence"]["quote"])
        self.assertNotIn("video_url", calls[1][1])

    def test_video_regeneration_shares_grounding_across_tones_and_preserves_explicit_time(self):
        from draft_generator import VideoEvidenceCache, generate_drafts

        video = dict(MATERIAL, video_id="newvid00001", captions=[], duration_seconds=2382)
        cache = VideoEvidenceCache()
        calls = []
        casual = "행복한데 굳이 결혼해야 하냐는 말 현실적이네. 붉은실 운명원에선 이런 온도차도 궁합으로 보나."

        def generate(_prompt, _material, _schema, **kwargs):
            calls.append(kwargs)
            if kwargs.get("video_clip"):
                return dict(READY, drafts=[READY["draft"]])
            if kwargs.get("video_url"):
                return {"candidate_seconds": [61]}
            return {"drafts": [casual]}

        first = generate_drafts(video, generate, video_evidence=True, evidence_cache=cache)
        second = generate_drafts(video, generate, video_evidence=True, tone="casual",
                                 start_seconds=55, evidence_cache=cache)
        third = generate_drafts(video, generate, video_evidence=True, evidence_cache=cache)
        self.assertEqual(first["evidence"], second["evidence"])
        self.assertEqual(first["evidence"], third["evidence"])
        self.assertEqual(second["drafts"], ["00:55 " + casual])
        self.assertEqual([call.get("video_clip") for call in calls], [None, (55, 75), None, None])
        self.assertEqual(sum("video_url" in call for call in calls), 2)

    def test_youtube_duration_supports_short_and_day_long_videos(self):
        from youtube_discovery import duration_in_seconds

        for value, expected in (("PT17S", 17), ("PT2H15M", 8100), ("P1DT1H", 90000),
                                ("PT0S", None), ("unknown", None), (None, None)):
            with self.subTest(value=value):
                self.assertEqual(duration_in_seconds(value), expected)

    def test_known_duration_also_rejects_a_pasted_caption_outside_the_video(self):
        from draft_generator import generate_drafts

        material = dict(MATERIAL, duration_seconds=2382,
                        captions=[dict(MATERIAL["captions"][0], start_seconds=3340)])
        result = generate_drafts(material, lambda *_: dict(READY, drafts=[READY["draft"]]))
        self.assertEqual(result["status"], "needs_review")
        self.assertIsNone(result["evidence"])
        self.assertEqual(result["drafts"], [])

    def test_chrome_picker_opens_only_for_a_generated_draft_from_the_local_app(self):
        from preview_server import PreviewServer

        video_id = "_Y2_l5AIMTE"
        draft = "01:03 " + READY["draft"]
        with PreviewServer(0) as server:
            server.drafts[(video_id, "", "plain", None)] = {"status": "ready", "drafts": [draft]}
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            origin = f"http://127.0.0.1:{server.server_port}"

            def send(origin=origin, **overrides):
                body = {"video_id": video_id, "draft": draft, **overrides}
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
                try:
                    connection.request("POST", "/api/comment-input", json.dumps(body),
                                       {"Origin": origin, "Content-Type": "application/json"})
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()

            try:
                with patch.object(server, "chrome_input", create=True) as chrome_input:
                    chrome_input.enter.return_value = {"status": "entered", "profile": "유튜브1"}
                    self.assertEqual(send(origin="https://example.net")[0], 403)
                    self.assertEqual(send(profile="youtube1")[0], 400)
                    self.assertEqual(send(resume="true")[0], 400)
                    self.assertEqual(send(draft="서버에서 생성하지 않은 입력")[0], 400)
                    self.assertEqual(send(video_id="newvid00001")[0], 400)
                    chrome_input.enter.assert_not_called()
                    self.assertEqual(send(), (200, {"status": "entered", "profile": "유튜브1"}))
                    chrome_input.enter.assert_called_once_with(video_id, draft, False)
                    self.assertEqual(send(resume=True)[0], 200)
                    chrome_input.enter.assert_called_with(video_id, draft, True)
            finally:
                server.shutdown()
                thread.join(timeout=3)

    def test_gemini_request_returns_verified_text_and_original_timestamp(self):
        with patch("gemini_api.urlopen", return_value=gemini_response(READY)) as send:
            result = generate_draft(MATERIAL, lambda prompt, materials, schema:
                                    generate_gemini(prompt, materials, schema, api_key="test-key"))

        self.assertEqual(result["draft"], READY["draft"])
        self.assertEqual(result["evidence"], {
            "id": "s01", "quote": "지금도 행복한데 굳이 결혼해야 해?",
            "source": "caption", "start_seconds": 42,
        })
        send.assert_called_once()
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(dict(request.header_items())["X-goog-api-key"], "test-key")
        self.assertIsNone(request.headers.get("X-goog-api-key"))
        payload = json.loads(request.data)
        self.assertIn("붉은실 운명원", payload["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(json.loads(payload["contents"][0]["parts"][0]["text"])["captions"][0]["id"], "s01")
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")

    def test_default_gemini_uses_flash_lite_at_minimal_thinking(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch("gemini_api.urlopen", return_value=gemini_response(READY)) as send:
            self.assertEqual(generate_gemini("prompt", MATERIAL, {}, api_key="test-key"), READY)

        request = send.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/gemini-3.5-flash-lite:generateContent"))
        config = json.loads(request.data)["generationConfig"]
        self.assertEqual(config["thinkingConfig"], {"thinkingLevel": "MINIMAL"})

    def test_fabricated_caption_or_viewer_comment_is_not_eligible_evidence(self):
        for evidence in ({"id": "s01", "quote": "결혼은 무조건 해야 해"},
                         {"id": "comment-1", "quote": "같은 방향을 보는 게 중요해요."}):
            with self.subTest(evidence=evidence):
                result = generate_draft(MATERIAL, lambda *_: dict(READY, evidence=evidence))
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["draft"], "")

    def test_description_fallback_keeps_source_and_has_no_timestamp(self):
        result = generate_draft(dict(MATERIAL, captions=[]), lambda *_: dict(READY, evidence={
            "id": "description", "quote": "7년 만난 두 사람이 결혼을 고민합니다.",
        }))
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["evidence"]["source"], "description")
        self.assertIsNone(result["evidence"]["start_seconds"])

    def test_comment_length_boundaries(self):
        for length, status in [(39, "needs_review"), (40, "ready"), (120, "ready"), (121, "needs_review")]:
            with self.subTest(length=length):
                draft = "가" * (length - 3) + "운명원"
                self.assertEqual(generate_draft(MATERIAL, lambda *_: dict(READY, draft=draft))["status"], status)

    def test_link_and_hashtag_are_rejected(self):
        for prohibited in (" example.com", " #궁합"):
            with self.subTest(prohibited=prohibited):
                result = generate_draft(MATERIAL, lambda *_: dict(READY, draft=READY["draft"] + prohibited))
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["draft"], "")

    def test_unrelated_video_cannot_return_a_draft(self):
        result = generate_draft(MATERIAL, lambda *_: dict(READY, status="off_topic", reason="주제가 다릅니다."))
        self.assertEqual(result["status"], "off_topic")
        self.assertEqual(result["draft"], "")

    def test_duplicate_caption_ids_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "중복"):
            prepare_material(dict(MATERIAL, captions=MATERIAL["captions"] * 2))

    def test_quota_error_does_not_echo_response_or_key(self):
        error = HTTPError("https://example.test", 429, "secret-response", {}, None)
        with patch("gemini_api.urlopen", side_effect=error) as send:
            with self.assertRaisesRegex(GeminiError, "429.*한도") as raised:
                generate_gemini("prompt", MATERIAL, {}, api_key="test-key")
        self.assertNotIn("secret-response", str(raised.exception))
        self.assertNotIn("test-key", str(raised.exception))
        self.assertFalse(raised.exception.retryable)
        send.assert_called_once()

    def test_empty_gemini_result_is_reported(self):
        with patch("gemini_api.urlopen", return_value=io.BytesIO(b'{"candidates":[]}')):
            with self.assertRaisesRegex(GeminiError, "생성 결과"):
                generate_gemini("prompt", MATERIAL, {}, api_key="test-key")

    def test_preview_needs_no_key_and_makes_no_request(self):
        with TemporaryDirectory() as path, patch.dict(os.environ, {}, clear=True), \
                patch("gemini_api.urlopen") as send, redirect_stdout(io.StringIO()) as output:
            sample = Path(path) / "video.json"
            sample.write_text(json.dumps(MATERIAL, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(main([str(sample), "--preview"]), 0)
            self.assertEqual(json.loads(output.getvalue())["material"]["title"], MATERIAL["title"])
            send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
