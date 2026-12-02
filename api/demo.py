import json
import os
import sys
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler
from ipaddress import ip_address
from pathlib import Path
from threading import Lock
from time import monotonic


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outputs" / "track-2-agent"))

from draft_generator import VideoEvidenceCache, draft_options, generate_drafts
from gemini_api import GeminiError
from youtube_discovery import (MAX_TRANSCRIPT, VIDEO_ID, VIDEOS, VideoDiscovery,
                               YouTubeError, lookup_video, parse_transcript, popular_comments)


discovery = VideoDiscovery()
INVALID = (400, {"error": "올바른 영상 요청이 필요합니다."})
automatic_drafts = OrderedDict()
automatic_drafts_lock = Lock()
video_evidence_cache = VideoEvidenceCache()
DRAFT_CACHE_SECONDS = 600
DRAFT_CACHE_LIMIT = 64


class DemoRateLimit:
    def __init__(self):
        self.lock = Lock()
        self.window = -1
        self.total = 0
        self.by_ip = {}

    def allow(self, client):
        with self.lock:
            window = int(monotonic() // 60)
            if window != self.window:
                self.window = window
                self.total = 0
                self.by_ip.clear()
            if self.total >= 24 or self.by_ip.get(client, 0) >= 8:
                return False
            self.total += 1
            self.by_ip[client] = self.by_ip.get(client, 0) + 1
            return True


rate_limit = DemoRateLimit()


def cached_analysis(key):
    with automatic_drafts_lock:
        entry = automatic_drafts.pop(key, None)
        if entry is None or entry[0] <= monotonic():
            return None
        automatic_drafts[key] = entry
        return entry[1]


def remember_analysis(key, result):
    with automatic_drafts_lock:
        automatic_drafts[key] = (monotonic() + DRAFT_CACHE_SECONDS, result)
        automatic_drafts.move_to_end(key)
        if len(automatic_drafts) > DRAFT_CACHE_LIMIT:
            automatic_drafts.popitem(last=False)


def dispatch(request):
    operation = request.get("operation")
    if operation == "recommend":
        seen = request.get("seen")
        if (set(request) != {"operation", "seen"} or not isinstance(seen, list) or len(seen) > 1000
                or not all(isinstance(item, str) and VIDEO_ID.fullmatch(item) for item in seen)):
            return INVALID
    elif operation in ("video", "drafts"):
        video_id = request.get("video_id")
        allowed = {"operation", "video_id"}
        if operation == "drafts":
            allowed.update(("transcript", "refresh", "tone", "start_seconds"))
        if set(request) - allowed or not isinstance(video_id, str) or not VIDEO_ID.fullmatch(video_id):
            return INVALID
        if "refresh" in request and type(request["refresh"]) is not bool:
            return INVALID
        try:
            tone, start = draft_options(request)
        except ValueError:
            return INVALID
    else:
        return INVALID

    captions = None
    if "transcript" in request:
        transcript = request["transcript"]
        if not isinstance(transcript, str) or not 0 < len(transcript) <= MAX_TRANSCRIPT:
            return INVALID
        try:
            transcript.encode("utf-8")
        except UnicodeError:
            return INVALID
        captions = parse_transcript(transcript)
        if not captions:
            return INVALID

    if (os.getenv("TRACK2_DEMO_ENABLED") != "1"
            or not all(os.getenv(name, "").strip() for name in ("YOUTUBE_API_KEY", "GEMINI_API_KEY"))):
        return 503, {"error": "심사 서버의 YouTube·Gemini 연결 설정이 필요합니다."}
    try:
        if operation == "recommend":
            return 200, {"video": discovery.recommend(set(seen) | VIDEOS.keys())}
        cache_key = (video_id, tone, start)
        cacheable = operation == "drafts" and "refresh" in request and captions is None
        if cacheable and not request["refresh"]:
            cached = cached_analysis(cache_key)
            if cached is not None:
                return 200, cached
        video = VIDEOS.get(video_id) or lookup_video(video_id)
        if not video:
            return 404, {"error": "한국에서 볼 수 있는 공개 유튜브 영상인지 확인해 주세요."}
        if operation == "video":
            return 200, {"video": {key: value for key, value in video.items() if key != "captions"}}
        if video.get("needs_transcript") and captions:
            video = {**video, "captions": captions}
        video_evidence = bool(video.get("needs_transcript") and captions is None)
        material = {**video, "comments": popular_comments(video_id)}
        result = generate_drafts(material, video_evidence=video_evidence, tone=tone, start_seconds=start,
                                 evidence_cache=video_evidence_cache)
        if cacheable and video_evidence and result["status"] == "ready":
            remember_analysis(cache_key, result)
        return 200, result
    except (GeminiError, YouTubeError) as error:
        return 502, {"error": str(error)}


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get_content_type() != "application/json":
            self.send_json(415, {"error": "JSON 요청이 필요합니다."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 128_000:
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, OSError):
            self.send_json(*INVALID)
            return
        try:
            client = str(ip_address(self.headers.get("x-vercel-forwarded-for", "").strip()))
        except ValueError:
            client = "unknown"
        if not rate_limit.allow(client):
            self.send_json(429, {"error": "요청이 많습니다. 잠시 뒤 다시 시도해 주세요."})
            return
        self.send_json(*dispatch(body))

    def send_json(self, status, result):
        body = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
