import json
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen


VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SEARCH_TERMS = ("연애|커플|부부|결혼", "궁합")
MUSIC_CATEGORY_ID = "10"
RELATIONSHIP = re.compile(r"연애|커플|부부|소개팅|짝사랑|남친|여친|남자친구|여자친구|데이트|"
                          r"결혼.{0,8}(?:고민|상담|시기|생활|현실|갈등)|(?:고민|상담).{0,8}결혼")
RELATIONSHIP_CONTEXT = re.compile(
    r"고민|상담|심리|갈등|냉전|대화|싸[우울웠움]|이별|헤어|재회|재결합|짝사랑|썸|연락|고백|호감|"
    r"첫\s*데이트|소개팅|장거리|관계|연애\s*(?:예능|리얼리티)|결혼|권태기|설렘|사귀"
)
COMPATIBILITY = re.compile(r"사주|별자리|타로|인연|운세|결혼|남녀|띠|커플|연애|남친|여친|남자친구|여자친구")
OFF_TOPIC = re.compile(r"요리|레시피|반찬|겉절이|음식|와인|맥주|먹방|포스터|입덕|덕질|성범죄|범죄|미성년|형사|처벌|위법")
MUSIC_TITLE = re.compile(
    r"뮤직비디오|플레이리스트|가사|직캠|역주행|노래(?!방)|앨범|음원|커버곡|"
    r"(?<![a-z])(?:m/?v|ost|lyrics?|playlist|official\s+(?:music|audio|performance|video))(?![a-z])",
    re.IGNORECASE,
)
MUSIC_CREDIT = re.compile(r"^\s*Provided to YouTube by\b", re.IGNORECASE | re.MULTILINE)
HASHTAG = re.compile(r"#[\w-]+")
COMMENT_CONTACT = re.compile(
    r"@|(?:[a-z0-9-]+\.)+[a-z]{2,63}\b|https?\s*[:：]|\d(?:[\s().+\-]*\d){6,}|"
    r"(?:실명|본명|전화번호|주민등록번호|집\s*주소|카톡\s*아이디|이메일)\s*[:：]", re.IGNORECASE
)
CUE = re.compile(r"^((?:\d{1,2}:)?\d{1,3}:[0-5]\d)(?:\s+(.*))?$")
VIDEO_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")
KST = timezone(timedelta(hours=9))
MAX_TRANSCRIPT = 18000
VIDEOS = {}
for filename in ("sayuri-marriage.json", "couple-compatibility.json"):
    video = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    VIDEOS[video["video_id"]] = video


class YouTubeError(RuntimeError):
    pass


def get_youtube_key():
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        raise YouTubeError("YouTube Data API 키를 설정해 미리보기 서버를 다시 시작해 주세요.")
    return key


def youtube_json(resource, params, key):
    request = Request(f"https://www.googleapis.com/youtube/v3/{resource}?{urlencode(params)}")
    request.add_unredirected_header("X-Goog-Api-Key", key)
    try:
        with urlopen(request, timeout=8) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            unavailable = {403: "commentsDisabled", 404: "videoNotFound"}.get(error.code)
            if resource == "commentThreads" and unavailable:
                try:
                    reasons = json.load(error)["error"]["errors"]
                    if any(isinstance(item, dict) and item.get("reason") == unavailable for item in reasons):
                        return None
                except (OSError, KeyError, TypeError, ValueError):
                    pass
        raise YouTubeError(f"유튜브 검색에 실패했습니다(HTTP {error.code}). API 키, 서비스 설정과 할당량을 확인해 주세요.") from None
    except (URLError, TimeoutError, ValueError):
        raise YouTubeError("유튜브 검색 응답을 가져오지 못했습니다. 잠시 뒤 다시 시도해 주세요.") from None


def popular_comments(video_id):
    try:
        page = youtube_json("commentThreads", {
            "part": "snippet", "videoId": video_id, "order": "relevance", "maxResults": 15,
            "textFormat": "plainText", "fields": "items(snippet/topLevelComment/snippet(textDisplay,likeCount))",
        }, get_youtube_key())
    except YouTubeError:
        return []
    if not isinstance(page, dict) or not isinstance(items := page.get("items"), list):
        return []

    ranked = []
    for thread in items:
        try:
            snippet = thread["snippet"]["topLevelComment"]["snippet"]
            text = snippet["textDisplay"]
        except (KeyError, TypeError):
            continue
        if not isinstance(text, str):
            continue
        text = " ".join(text.split())
        if not 8 <= len(text) <= 300 or COMMENT_CONTACT.search(unicodedata.normalize("NFKC", text)):
            continue
        likes = snippet.get("likeCount")
        ranked.append((likes if type(likes) is int else 0, text))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return list(dict.fromkeys(text for _, text in ranked))[:5]


def video_id_from_url(url):
    if not isinstance(url, str) or not 0 < len(url) <= 2048:
        raise ValueError("유튜브 영상 링크를 입력해 주세요.")
    url = url.strip()
    parsed = urlsplit(url if "://" in url else f"https://{url}")
    host = parsed.hostname
    path = parsed.path.rstrip("/").split("/")
    video_id = ""
    if parsed.scheme in ("http", "https") and host == parsed.netloc.lower():
        if host == "youtu.be" and len(path) == 2:
            video_id = path[1]
        if host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            if path == ["", "watch"]:
                ids = parse_qs(parsed.query, max_num_fields=32).get("v", [])
                video_id = ids[0] if len(ids) == 1 else ""
            elif len(path) == 3 and path[1] in ("shorts", "live", "embed"):
                video_id = path[2]
    if not VIDEO_ID.fullmatch(video_id):
        raise ValueError("유튜브 동영상, Shorts 또는 공유 링크를 입력해 주세요.")
    return video_id


def fetch_video_details(ids, key):
    return youtube_json("videos", {
        "part": "snippet,contentDetails,status,statistics", "id": ",".join(ids),
        "fields": ("items(id,snippet(title,description,categoryId,channelTitle,publishedAt,liveBroadcastContent),"
                   "contentDetails(caption,duration,regionRestriction),status(privacyStatus,embeddable),statistics(viewCount))"),
    }, key).get("items", [])


def available_in_korea(details):
    region = details.get("regionRestriction", {})
    return "KR" not in region.get("blocked", []) and ("allowed" not in region or "KR" in region["allowed"])


def duration_in_seconds(duration):
    match = VIDEO_DURATION.fullmatch(duration) if isinstance(duration, str) else None
    if not match:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds or None


def video_card(item, published):
    snippet = item["snippet"]
    views = item.get("statistics", {}).get("viewCount", "")
    duration = duration_in_seconds(item.get("contentDetails", {}).get("duration"))
    chapters = []
    if duration is not None:
        for line in snippet.get("description", "").splitlines():
            match = CUE.fullmatch(line.strip())
            if not match or not match[2]:
                continue
            title = HASHTAG.sub("", match[2])
            if not (RELATIONSHIP.search(title) or RELATIONSHIP_CONTEXT.search(title) or COMPATIBILITY.search(title)):
                continue
            seconds = timestamp_seconds(match[1])
            if 0 < seconds < duration and seconds not in chapters:
                chapters.append(seconds)
                if len(chapters) == 4:
                    break
    card = {
        "video_id": item["id"], "title": snippet["title"], "channel": snippet.get("channelTitle", ""),
        "published": published.astimezone(KST).strftime("%Y.%m.%d"),
        "caption_language": "", "excerpt_start": 0, "needs_transcript": True,
        "view_count": int(views) if isinstance(views, str) and views.isdecimal() else 0,
        "duration_seconds": duration,
        "embeddable": item.get("status", {}).get("embeddable") is True,
    }
    if chapters:
        card["chapter_seconds"] = chapters
    return card


def lookup_video(video_id):
    items = fetch_video_details([video_id], get_youtube_key())
    for item in items:
        if (item.get("id") == video_id and item.get("status", {}).get("privacyStatus") == "public"
                and available_in_korea(item.get("contentDetails", {}))):
            try:
                return video_card(item, datetime.fromisoformat(item["snippet"]["publishedAt"]))
            except (KeyError, TypeError, ValueError):
                return None
    return None


def eligible_video(item, cutoff, now):
    snippet = item.get("snippet", {})
    details = item.get("contentDetails", {})
    status = item.get("status", {})
    title = snippet.get("title", "")
    description = snippet.get("description", "")
    subject = HASHTAG.sub("", title)
    context = f"{subject} {HASHTAG.sub('', description[:600])}"
    fits_topic = (RELATIONSHIP.search(subject) and RELATIONSHIP_CONTEXT.search(context)
                  or "궁합" in subject and COMPATIBILITY.search(context))
    if (details.get("caption") != "true" or status.get("privacyStatus") != "public"
            or status.get("embeddable") is not True or snippet.get("liveBroadcastContent", "none") != "none"
            or snippet.get("categoryId") == MUSIC_CATEGORY_ID or MUSIC_TITLE.search(title)
            or MUSIC_CREDIT.search(description) or OFF_TOPIC.search(title) or not fits_topic):
        return None
    if not available_in_korea(details):
        return None
    try:
        published = datetime.fromisoformat(snippet["publishedAt"])
        if not cutoff <= published <= now:
            return None
    except (KeyError, ValueError, TypeError):
        return None
    return video_card(item, published)


class VideoDiscovery:
    def __init__(self):
        self.lock = Lock()
        self.expires = 0
        self.pages = dict.fromkeys(SEARCH_TERMS, "")
        self.candidates = {}
        self.unavailable_comments = set()

    def recommend(self, seen):
        key = get_youtube_key()
        with self.lock:
            now = datetime.now(timezone.utc)
            cutoff = now - timedelta(days=30)
            if monotonic() >= self.expires:
                self.expires = monotonic() + 600
                self.pages = dict.fromkeys(SEARCH_TERMS, "")
                self.candidates.clear()
                self.unavailable_comments.clear()

            choice = self.first_unseen(seen, cutoff, key)
            for _ in range(2):
                pending = [query for query, page in self.pages.items() if page is not None]
                if choice or not pending:
                    break
                for query in pending:
                    self.read_page(key, query, cutoff, now)
                choice = self.first_unseen(seen, cutoff, key)
            return choice

    def first_unseen(self, seen, cutoff, key):
        for video_id, (video, published) in self.candidates.items():
            if video_id in seen or video_id in self.unavailable_comments or published < cutoff:
                continue
            status = youtube_json("commentThreads", {
                "part": "id", "videoId": video_id, "maxResults": 1, "fields": "kind",
            }, key)
            if status is not None:
                return video
            self.unavailable_comments.add(video_id)
        return None

    def read_page(self, key, query, cutoff, now):
        params = {
            "part": "snippet", "type": "video", "order": "viewCount", "maxResults": 50,
            "q": query,
            "publishedAfter": cutoff.isoformat(timespec="seconds").replace("+00:00", "Z"),
            "videoCaption": "closedCaption", "videoEmbeddable": "true",
            "regionCode": "KR", "relevanceLanguage": "ko", "safeSearch": "moderate",
            "fields": "nextPageToken,items(id/videoId)",
        }
        if self.pages[query]:
            params["pageToken"] = self.pages[query]
        page = youtube_json("search", params, key)
        ids = [item.get("id", {}).get("videoId", "") for item in page.get("items", [])]
        ids = list(dict.fromkeys(video_id for video_id in ids if VIDEO_ID.fullmatch(video_id)))
        if ids:
            matches = {}
            for item in fetch_video_details(ids, key):
                if item.get("id") in ids and (video := eligible_video(item, cutoff, now)):
                    matches[video["video_id"]] = (video, datetime.fromisoformat(item["snippet"]["publishedAt"]))
            self.candidates.update(matches)
            self.candidates = dict(sorted(self.candidates.items(),
                                          key=lambda entry: (entry[1][0]["view_count"], entry[1][1]), reverse=True))
        self.pages[query] = page.get("nextPageToken")


def timestamp_seconds(timestamp):
    return sum(int(part) * 60**index for index, part in enumerate(reversed(timestamp.split(":"))))


def parse_transcript(transcript):
    captions = []
    seconds = None
    lines = []
    for line in transcript.splitlines():
        line = line.strip()
        if not line:
            continue
        match = CUE.fullmatch(line)
        if match:
            if lines:
                captions.append({"id": f"s{len(captions) + 1}", "start_seconds": seconds, "text": " ".join(lines)})
            seconds = timestamp_seconds(match[1])
            lines = [match[2]] if match[2] else []
        else:
            lines.append(line)
    if lines:
        captions.append({"id": f"s{len(captions) + 1}", "start_seconds": seconds, "text": " ".join(lines)})
    return captions
