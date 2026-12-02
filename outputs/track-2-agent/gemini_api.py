import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class GeminiError(RuntimeError):
    def __init__(self, message, *, retryable=False):
        super().__init__(message)
        self.retryable = retryable


def generate_gemini(prompt, material, schema, *, api_key=None, video_url=None, video_clip=None, timeout=None):
    key = (api_key if api_key is not None else os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise GeminiError("GEMINI_API_KEY를 환경 변수에 설정해 주세요. 키 없이 확인하려면 --preview를 사용하세요.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", model):
        raise GeminiError("GEMINI_MODEL에는 모델 ID만 입력해 주세요.")

    parts = [{"text": json.dumps(material, ensure_ascii=False)}]
    if video_url:
        metadata = {"fps": 0.25}
        if video_clip is not None:
            start, end = video_clip
            metadata = {"fps": 1, "startOffset": f"{start}s", "endOffset": f"{end}s"}
        parts.insert(0, {"fileData": {"fileUri": video_url}, "videoMetadata": metadata})
    payload = {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseJsonSchema": schema,
            "maxOutputTokens": 2048,
        },
    }
    if model == "gemini-3.5-flash-lite":
        payload["generationConfig"]["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}
    if video_url:
        payload["generationConfig"]["mediaResolution"] = "MEDIA_RESOLUTION_LOW"
    request = Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    request.add_unredirected_header("X-goog-api-key", key)

    if timeout is None:
        timeout = 9 if video_clip is not None else 32 if video_url else 45
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
    except HTTPError as error:
        detail = {
            400: "요청 형식과 모델 지원 여부를 확인해 주세요.",
            401: "API 키를 확인해 주세요.",
            403: "API 키와 모델 접근 권한을 확인해 주세요.",
            404: "모델 ID와 프로젝트에서 사용 가능한 모델을 확인해 주세요.",
            429: "요청 한도에 도달했습니다. AI Studio에서 프로젝트 한도를 확인해 주세요.",
            503: "Gemini 모델을 일시적으로 사용할 수 없습니다. 잠시 뒤 다시 시도해 주세요.",
        }.get(error.code, "잠시 후 다시 시도해 주세요.")
        raise GeminiError(f"Gemini 요청 실패 (HTTP {error.code}). {detail}",
                          retryable=error.code in (500, 502, 503, 504)) from None
    except TimeoutError:
        message = ("영상 발화 분석이 오래 걸립니다. 자막을 직접 입력하거나 나중에 다시 시도해 주세요."
                   if video_url else "Gemini가 제한 시간 안에 응답하지 않았습니다. 잠시 뒤 다시 시도해 주세요.")
        raise GeminiError(message, retryable=True) from None
    except URLError:
        raise GeminiError("Gemini에 연결하지 못했습니다. 네트워크를 확인해 주세요.", retryable=True) from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise GeminiError("Gemini 응답을 JSON으로 읽을 수 없습니다.") from None

    try:
        candidate = result["candidates"][0]
        if candidate["finishReason"] != "STOP":
            raise GeminiError("Gemini 생성 결과가 중단되어 초안을 사용할 수 없습니다.")
        content = "".join(part.get("text", "") for part in candidate["content"]["parts"]
                          if not part.get("thought"))
        return json.loads(content)
    except (AttributeError, IndexError, KeyError, TypeError, json.JSONDecodeError):
        raise GeminiError("Gemini 응답에서 완전한 초안 생성 결과를 읽지 못했습니다.") from None
