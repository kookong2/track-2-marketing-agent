import argparse
import json
import os
import re
import sqlite3
import sys
import webbrowser
from contextlib import closing
from getpass import getpass
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread

from chrome_comment_input import ChromeCommentInput
from demo_service import DemoClient, DemoError
from draft_generator import draft_options, generate_drafts
from gemini_api import GeminiError
from youtube_discovery import (MAX_TRANSCRIPT, VIDEO_ID, VIDEOS, VideoDiscovery, YouTubeError,
                               lookup_video, parse_transcript, video_id_from_url)


HERE = Path(__file__).resolve().parent
PROTOTYPE = HERE.parent / "track-2-prototype"
MAX_SEEN_VIDEOS = 1000


def seed_card(video):
    return {
        **{key: video[key] for key in ("video_id", "title", "channel", "published", "caption_language")},
        "excerpt_start": video["captions"][0]["start_seconds"],
    }


class RecommendationHistory:
    def __init__(self, path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS seen_videos (video_id TEXT PRIMARY KEY)")

    def recent(self):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute("SELECT video_id FROM seen_videos ORDER BY rowid DESC LIMIT ?",
                              (MAX_SEEN_VIDEOS,)).fetchall()
        return [row[0] for row in reversed(rows)]

    def add(self, video_id):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute("INSERT OR IGNORE INTO seen_videos (video_id) VALUES (?)", (video_id,)).rowcount == 1


class PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PROTOTYPE), **kwargs)

    def send_json(self, status, result):
        body = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/api/videos":
            return super().do_GET()
        self.send_json(200, [seed_card(video) for video in VIDEOS.values()])

    def do_POST(self):
        if self.path not in ("/api/drafts", "/api/recommend", "/api/video", "/api/comment-input"):
            self.send_json(404, {"error": "지원하지 않는 주소입니다."})
            return
        host = self.headers.get("Host", "")
        if not re.fullmatch(r"(127\.0\.0\.1|localhost):\d+", host) or self.headers.get("Origin") != f"http://{host}":
            self.send_json(403, {"error": "로컬 미리보기에서 요청해 주세요."})
            return
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "JSON 요청이 필요합니다."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 128_000:
                raise ValueError
            self.connection.settimeout(5)
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                raise ValueError
        except (ValueError, TimeoutError):
            self.send_json(400, {"error": "올바른 JSON 요청이 필요합니다."})
            return

        if self.path == "/api/recommend":
            self.recommend(request)
        elif self.path == "/api/video":
            self.import_video(request)
        elif self.path == "/api/comment-input":
            self.enter_comment_draft(request)
        else:
            self.create_drafts(request)

    def enter_comment_draft(self, request):
        video_id, draft = request.get("video_id"), request.get("draft")
        resume = request.get("resume", False)
        if (set(request) - {"video_id", "draft", "resume"} or not isinstance(video_id, str)
                or not VIDEO_ID.fullmatch(video_id) or not isinstance(draft, str) or type(resume) is not bool):
            self.send_json(400, {"error": "영상을 불러와 생성된 초안을 선택해 주세요."})
            return
        with self.server.draft_lock:
            exists = any(cached_id == video_id and draft in result["drafts"]
                         for (cached_id, *_), result in self.server.drafts.items())
        if not exists:
            self.send_json(400, {"error": "이 영상의 초안을 새로 생성한 뒤 다시 시도해 주세요."})
            return
        self.send_json(200, self.server.chrome_input.enter(video_id, draft, resume))

    def import_video(self, request):
        try:
            if set(request) != {"url"}:
                raise ValueError
            video_id = video_id_from_url(request["url"])
        except ValueError:
            self.send_json(400, {"error": "유튜브 동영상, Shorts 또는 공유 링크를 입력해 주세요."})
            return
        if video_id in VIDEOS:
            self.send_json(200, {"video": seed_card(VIDEOS[video_id])})
            return
        try:
            video = self.server.discovered.get(video_id)
            if video is None:
                if self.server.demo:
                    video = self.server.demo.request("video", video_id=video_id)["video"]
                else:
                    video = lookup_video(video_id)
        except (DemoError, YouTubeError) as error:
            self.send_json(503, {"error": str(error)})
            return
        if not video:
            self.send_json(404, {"error": "한국에서 볼 수 있는 공개 유튜브 영상인지 확인해 주세요."})
            return
        self.server.discovered[video_id] = video
        if self.server.recommendation_history:
            try:
                self.server.recommendation_history.add(video_id)
            except sqlite3.Error:
                self.log_error("Could not save imported video to recommendation history")
        self.send_json(200, {"video": video})

    def recommend(self, request):
        seen = request.get("seen")
        if set(request) != {"seen"} or not isinstance(seen, list) or not all(
            isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id) for video_id in seen
        ):
            self.send_json(400, {"error": "올바른 추천 영상 이력이 필요합니다."})
            return
        try:
            result = self.server.find_recommendation(seen)
        except (DemoError, YouTubeError) as error:
            self.send_json(503, {"error": str(error)})
            return
        except sqlite3.Error:
            self.send_json(503, {"error": "추천 이력을 읽거나 저장하지 못했습니다. 잠시 뒤 다시 시도해 주세요."})
            return
        if result:
            self.server.discovered[result["video_id"]] = result
        self.send_json(200, {"video": result})

    def create_drafts(self, request):
        video_id = request.get("video_id")
        if (not isinstance(video_id, str) or type(request.get("refresh")) is not bool
                or set(request) - {"video_id", "refresh", "transcript", "tone", "start_seconds"}):
            self.send_json(400, {"error": "올바른 초안 요청이 필요합니다."})
            return
        try:
            tone, start = draft_options(request)
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
            return
        video = VIDEOS.get(video_id) or self.server.discovered.get(video_id)
        if not video:
            self.send_json(400, {"error": "먼저 영상을 추천받거나 링크로 불러와 주세요."})
            return
        video_evidence = video.get("needs_transcript") and "transcript" not in request
        transcript_key = "video" if video_evidence else ""
        if video.get("needs_transcript") and not video_evidence:
            transcript = request.get("transcript")
            captions = parse_transcript(transcript) if isinstance(transcript, str) and 0 < len(transcript) <= MAX_TRANSCRIPT else []
            if not captions:
                self.send_json(400, {"error": "해당 영상의 자막을 붙여넣어 주세요. 시간과 함께 복사하면 근거부터 재생할 수 있습니다."})
                return
            try:
                transcript_key = sha256(transcript.encode("utf-8")).hexdigest()
            except UnicodeError:
                self.send_json(400, {"error": "자막을 읽지 못했습니다. 원문을 다시 복사해 주세요."})
                return
            video = {**video, "captions": captions}
        cache_key = (video_id, transcript_key, tone, start)

        if not self.server.demo and not os.getenv("GEMINI_API_KEY", "").strip():
            self.send_json(503, {"error": "Gemini API 키를 설정해 미리보기 서버를 다시 시작해 주세요."})
            return
        try:
            with self.server.draft_lock:
                result = self.server.drafts.get(cache_key)
                if result is None or request["refresh"]:
                    if self.server.demo:
                        data = {"transcript": request["transcript"]} if transcript_key not in ("", "video") else {}
                        if start is not None:
                            data["start_seconds"] = start
                        result = self.server.demo.request("drafts", video_id=video_id, refresh=request["refresh"], tone=tone, **data)
                    else:
                        result = generate_drafts(video, video_evidence=video_evidence, tone=tone, start_seconds=start)
                    if result["status"] == "ready":
                        self.server.drafts[cache_key] = result
        except (DemoError, GeminiError) as error:
            self.send_json(502, {"error": str(error)})
            return
        self.send_json(200, result)


class PreviewServer(ThreadingHTTPServer):
    def __init__(self, port, demo_url=None, recommendation_history=None):
        self.drafts = {}
        self.discovered = {}
        self.discovery = VideoDiscovery()
        self.draft_lock = Lock()
        self.chrome_input = ChromeCommentInput()
        self.demo = DemoClient(demo_url) if demo_url else None
        self.recommendation_history = RecommendationHistory(recommendation_history) if recommendation_history else None
        super().__init__(("127.0.0.1", port), PreviewHandler)

    def find_recommendation(self, seen):
        history = self.recommendation_history
        for _ in range(3):
            saved = history.recent() if history else []
            excluded = list(dict.fromkeys(saved + seen))[-MAX_SEEN_VIDEOS:]
            if self.demo:
                result = self.demo.request("recommend", seen=excluded)["video"]
            else:
                result = self.discovery.recommend(set(excluded) | VIDEOS.keys())
            if not result or not history or history.add(result["video_id"]):
                return result
            seen = [*seen, result["video_id"]]
        return None

    def server_close(self):
        super().server_close()
        self.chrome_input.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="트랙 2 로컬 댓글 초안 미리보기")
    parser.add_argument("--port", type=int, default=4186)
    parser.add_argument("--open-browser", action="store_true", help="기본 브라우저에서 대시보드 열기")
    parser.add_argument("--prompt-keys", action="store_true", help="누락된 API 키를 가려서 입력받기")
    parser.add_argument("--shutdown-on-stdin-close", action="store_true", help="데스크톱 앱이 종료되면 서버도 종료")
    parser.add_argument("--recommendation-history", type=Path, help="이전에 보여준 영상 ID를 저장할 파일")
    args = parser.parse_args()
    try:
        demo_url = os.getenv("TRACK2_DEMO_API_URL", "").strip()
        demo_config = HERE.parents[1] / "demo-api-url.txt"
        if not demo_url and demo_config.is_file():
            demo_url = demo_config.read_text(encoding="utf-8").strip()
        if not demo_url and args.prompt_keys and sys.stdin.isatty():
            for name, label in (("YOUTUBE_API_KEY", "YouTube Data API 키"), ("GEMINI_API_KEY", "Gemini API 키")):
                if not os.getenv(name, "").strip():
                    os.environ[name] = getpass(f"{label} (건너뛰려면 Enter): ").strip()
        with PreviewServer(args.port, demo_url, args.recommendation_history) as server:
            if args.shutdown_on_stdin_close:
                def wait_for_desktop():
                    sys.stdin.buffer.read()
                    server.shutdown()

                Thread(target=wait_for_desktop, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}/index.html"
            print(url, flush=True)
            if args.open_browser:
                webbrowser.open(url)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
