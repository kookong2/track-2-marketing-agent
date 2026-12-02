import argparse
import json
import os
import re
import sqlite3
import sys
import webbrowser
from base64 import b64decode
from binascii import Error as Base64Error
from contextlib import closing
from datetime import datetime
from getpass import getpass
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock, Thread
from urllib.parse import parse_qs, urlsplit

from chrome_comment_input import ChromeCommentInput
from demo_service import DemoClient, DemoError
from draft_generator import VideoEvidenceCache, draft_options, generate_drafts
from gemini_api import GeminiError
from youtube_discovery import (KST, MAX_TRANSCRIPT, VIDEO_ID, VIDEOS, VideoDiscovery, YouTubeError,
                               lookup_video, parse_transcript, popular_comments, video_id_from_url)


HERE = Path(__file__).resolve().parent
PROTOTYPE = HERE.parent / "track-2-prototype"
MAX_SEEN_VIDEOS = 1000
DAILY_PUBLICATION_LIMIT = 10
MAX_CAPTURE = 1024 * 1024
PROGRESS_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def take_capture(result):
    encoded = result.pop("capture", None)
    if isinstance(encoded, str) and len(encoded) <= (MAX_CAPTURE + 2) // 3 * 4:
        try:
            png = b64decode(encoded, validate=True)
            if len(png) <= MAX_CAPTURE and png.startswith(b"\x89PNG\r\n\x1a\n"):
                return png
        except (ValueError, Base64Error):
            pass
    return None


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


class PublicationHistory:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS publications (
                id INTEGER PRIMARY KEY, video_id TEXT NOT NULL, title TEXT NOT NULL,
                profile TEXT NOT NULL, draft TEXT NOT NULL, created TEXT NOT NULL,
                day TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT ''
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS publication_captures (publication_id INTEGER PRIMARY KEY, png BLOB NOT NULL)")

    def reserve(self, entry):
        now = datetime.now(KST)
        day = now.date().isoformat()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM publications WHERE video_id = ? AND status != 'rejected'",
                          (entry["video_id"],)).fetchone():
                raise ValueError("이 영상의 게시 기록이 이미 있습니다. 유튜브에서 댓글을 확인해 주세요.")
            used = db.execute("SELECT COUNT(*) FROM publications WHERE day = ? AND status != 'rejected'", (day,)).fetchone()[0]
            if used >= DAILY_PUBLICATION_LIMIT:
                raise ValueError("오늘 게시 한도 10건에 도달했습니다.")
            return db.execute(
                """INSERT INTO publications (video_id, title, profile, draft, created, day, status)
                   VALUES (?, ?, ?, ?, ?, ?, 'unknown')""",
                (entry["video_id"], entry["title"], entry["profile"], entry["draft"], now.isoformat(), day),
            ).lastrowid

    def finish(self, row_id, result, capture=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE publications SET status = ?, detail = ?, url = ? WHERE id = ?",
                       (result["status"], result.get("error", ""), result.get("url", ""), row_id))
            if capture:
                db.execute("INSERT INTO publication_captures VALUES (?, ?)", (row_id, capture))

    def record_input_failure(self, entry, error, capture):
        now = datetime.now(KST)
        with closing(sqlite3.connect(self.path)) as db, db:
            row_id = db.execute(
                """INSERT INTO publications (video_id, title, profile, draft, created, day, status, detail)
                   VALUES (?, ?, ?, ?, ?, ?, 'rejected', ?)""",
                (entry["video_id"], entry["title"], entry["profile"], entry["draft"], now.isoformat(),
                 now.date().isoformat(), f"크롬 입력 단계 · {error}"),
            ).lastrowid
            if capture:
                db.execute("INSERT INTO publication_captures VALUES (?, ?)", (row_id, capture))

    def recent(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""SELECT id, video_id, title, profile, draft, created, status, detail, url,
                                 EXISTS(SELECT 1 FROM publication_captures WHERE publication_id = id) AS has_capture
                                 FROM publications ORDER BY id DESC LIMIT 100""").fetchall()
        return [dict(row) for row in rows]

    def capture(self, row_id):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT png FROM publication_captures WHERE publication_id = ?", (row_id,)).fetchone()
            return row[0] if row else None

    def today_count(self):
        day = datetime.now(KST).date().isoformat()
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM publications WHERE day = ? AND status != 'rejected'",
                              (day,)).fetchone()[0]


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
        capture_id = re.fullmatch(r"/api/publication-capture/([0-9]{1,15})", self.path)
        progress_id = self.path.removeprefix("/api/comment-progress/")
        is_progress = PROGRESS_ID.fullmatch(progress_id)
        if self.path == "/api/publications" or capture_id or is_progress:
            if not re.fullmatch(r"(127\.0\.0\.1|localhost):\d+", self.headers.get("Host", "")):
                self.send_json(403, {"error": "로컬 미리보기에서 요청해 주세요."})
                return
            history = self.server.publications
            try:
                if is_progress:
                    current = self.server.comment_progress
                    self.send_json(200, current[1] if current and current[0] == progress_id else {})
                elif capture_id:
                    capture = history.capture(int(capture_id.group(1))) if history else None
                    if capture:
                        self.send_response(200)
                        self.send_header("Content-Type", "image/png")
                        self.send_header("Content-Length", str(len(capture)))
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                        self.end_headers()
                        self.wfile.write(capture)
                    else:
                        self.send_json(404, {"error": "저장된 실패 화면이 없습니다."})
                else:
                    self.send_json(200, {"items": history.recent() if history else [],
                                         "count": history.today_count() if history else 0})
            except sqlite3.Error:
                self.send_json(503, {"error": "게시 이력을 읽지 못했습니다."})
            return
        if self.path != "/api/videos":
            return super().do_GET()
        self.send_json(200, [seed_card(video) for video in VIDEOS.values()])

    def do_POST(self):
        if self.path not in ("/api/drafts", "/api/recommend", "/api/video", "/api/comment-input", "/api/comment-publish"):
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
        elif self.path == "/api/comment-publish":
            self.publish_comment(request)
        else:
            self.create_drafts(request)

    def enter_comment_draft(self, request):
        video_id, draft = request.get("video_id"), request.get("draft")
        resume = request.get("resume", False)
        progress_id = request.get("progress_id")
        if (set(request) - {"video_id", "draft", "resume", "progress_id"} or not isinstance(video_id, str)
                or not VIDEO_ID.fullmatch(video_id) or not isinstance(draft, str) or type(resume) is not bool):
            self.send_json(400, {"error": "영상을 불러와 생성된 초안을 선택해 주세요."})
            return
        if "progress_id" in request and (not isinstance(progress_id, str) or not PROGRESS_ID.fullmatch(progress_id)):
            self.send_json(400, {"error": "올바른 댓글 진행 식별자가 필요합니다."})
            return
        with self.server.draft_lock:
            exists = any(cached_id == video_id and draft in result["drafts"]
                         for (cached_id, *_), result in self.server.drafts.items())
        if not exists:
            self.send_json(400, {"error": "이 영상의 초안을 새로 생성한 뒤 다시 시도해 주세요."})
            return
        with self.server.publish_lock:
            self.server.prepared_publication = None
            def on_progress(change):
                if change.get("progress") in ("opening_video", "typing") and change.get("profile") in ("유튜브1", "유튜브2", "유튜브3"):
                    self.server.comment_progress = (progress_id, {"progress": change["progress"], "profile": change["profile"]})

            try:
                if progress_id:
                    result = self.server.chrome_input.enter(video_id, draft, resume, on_progress=on_progress)
                else:
                    result = self.server.chrome_input.enter(video_id, draft, resume)
            finally:
                current = self.server.comment_progress
                self.server.comment_progress = None
            capture = take_capture(result)
            video = VIDEOS.get(video_id) or self.server.discovered.get(video_id) or {}
            profile = result.get("profile") or (current[1]["profile"] if current else "선택 전")
            entry = {"video_id": video_id, "profile": profile, "draft": draft, "title": video.get("title", video_id)}
            if result.get("status") == "error" and self.server.publications:
                try:
                    self.server.publications.record_input_failure(entry, result["error"], capture)
                except sqlite3.Error:
                    result["history_error"] = "실패 이력을 저장하지 못했습니다."
            if result.get("status") == "entered" and result.pop("publish_ready", False) and self.server.publications:
                ticket = token_urlsafe(24)
                self.server.prepared_publication = {**entry, "ticket": ticket}
                result["ticket"] = ticket
            self.send_json(200, result)

    def publish_comment(self, request):
        ticket = request.get("ticket")
        if set(request) != {"ticket"} or not isinstance(ticket, str) or not self.server.publications:
            self.send_json(400, {"error": "게시할 초안의 확인 정보가 없습니다."})
            return
        history = self.server.publications
        with self.server.publish_lock:
            entry = self.server.prepared_publication
            if not entry or ticket != entry["ticket"]:
                self.send_json(409, {"error": "게시할 초안을 크롬에 다시 입력해 주세요."})
                return
            try:
                row_id = history.reserve(entry)
            except ValueError as error:
                self.send_json(409, {"error": str(error)})
                return
            except sqlite3.Error:
                self.send_json(503, {"error": "게시 이력을 저장하지 못했습니다. 잠시 뒤 시도해 주세요."})
                return
            self.server.prepared_publication = None
            result = self.server.chrome_input.publish(entry["video_id"], entry["draft"])
            capture = take_capture(result)
            if result.get("status") == "published":
                try:
                    url = urlsplit(result.get("url", "") if isinstance(result.get("url"), str) else "")
                except ValueError:
                    url = urlsplit("")
                query = parse_qs(url.query)
                if (url.scheme != "https" or url.netloc != "www.youtube.com" or url.path != "/watch"
                        or query.get("v") != [entry["video_id"]] or not query.get("lc")):
                    result = {}
            if result.get("status") not in ("published", "rejected", "unknown"):
                result = {"status": "unknown", "error": "게시 결과를 확인하지 못했습니다. 유튜브에서 먼저 확인해 주세요."}
            try:
                history.finish(row_id, result, capture if result["status"] != "published" else None)
            except sqlite3.Error:
                self.send_json(503, {"error": "게시 이력을 갱신하지 못했습니다. 유튜브에서 결과를 확인해 주세요."})
                return
            self.send_json(200, result)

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
        limit = request.get("limit", 1)
        if (set(request) - {"seen", "limit"} or type(limit) is not int
                or not 1 <= limit <= 3 or not isinstance(seen, list) or not all(
            isinstance(video_id, str) and VIDEO_ID.fullmatch(video_id) for video_id in seen
        )):
            self.send_json(400, {"error": "올바른 추천 영상 이력이 필요합니다."})
            return
        videos = []
        warning = ""
        try:
            for _ in range(limit):
                video = self.server.find_recommendation(seen)
                if video is None:
                    break
                video_id = video["video_id"]
                videos.append(video)
                seen.append(video_id)
                self.server.discovered[video_id] = video
        except (DemoError, YouTubeError) as error:
            warning = str(error)
        except sqlite3.Error:
            warning = "추천 이력을 읽거나 저장하지 못했습니다. 잠시 뒤 다시 시도해 주세요."
        if warning and not videos:
            self.send_json(503, {"error": warning})
            return
        if "limit" not in request:
            self.send_json(200, {"video": videos[0] if videos else None})
            return
        self.send_json(200, {"videos": videos, **({"warning": warning} if warning else {})})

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
                        material = {**video, "comments": popular_comments(video_id)}
                        result = generate_drafts(material, video_evidence=video_evidence, tone=tone, start_seconds=start,
                                                 evidence_cache=self.server.video_evidence_cache)
                    if result["status"] == "ready":
                        self.server.drafts[cache_key] = result
        except (DemoError, GeminiError) as error:
            self.send_json(502, {"error": str(error)})
            return
        self.send_json(200, result)


class PreviewServer(ThreadingHTTPServer):
    def __init__(self, port, demo_url=None, recommendation_history=None):
        self.drafts = {}
        self.video_evidence_cache = VideoEvidenceCache()
        self.discovered = {}
        self.discovery = VideoDiscovery()
        self.draft_lock = Lock()
        self.publish_lock = Lock()
        self.comment_progress = None
        self.prepared_publication = None
        self.chrome_input = ChromeCommentInput()
        self.demo = DemoClient(demo_url) if demo_url else None
        self.recommendation_history = RecommendationHistory(recommendation_history) if recommendation_history else None
        self.publications = PublicationHistory(recommendation_history) if recommendation_history else None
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
