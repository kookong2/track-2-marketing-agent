import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class DemoError(RuntimeError):
    pass


class DemoClient:
    def __init__(self, url):
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.path != "/api/demo" or parts.query or parts.fragment):
            raise DemoError("심사 서버 주소를 확인해 주세요.")
        self.url = url

    def request(self, operation, **data):
        request = Request(
            self.url,
            data=json.dumps({"operation": operation, **data}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=60 if operation == "drafts" else 75) as response:
                result = json.loads(response.read(256_000))
            if not isinstance(result, dict):
                raise ValueError
            return result
        except HTTPError as error:
            if error.code == 429:
                raise DemoError("심사 서버의 요청 한도에 도달했습니다. 잠시 후 다시 시도해 주세요.") from None
            try:
                message = json.loads(error.read(4096)).get("error")
            except (ValueError, AttributeError, OSError):
                message = None
            if isinstance(message, str):
                raise DemoError(message) from None
            raise DemoError(f"심사 서버가 요청을 처리하지 못했습니다(HTTP {error.code}).") from None
        except TimeoutError:
            message = ("초안 생성 응답이 늦어지고 있습니다. 자막을 직접 입력하거나 나중에 다시 시도해 주세요."
                       if operation == "drafts" else "심사 서버 응답이 늦어지고 있습니다. 잠시 뒤 다시 시도해 주세요.")
            raise DemoError(message) from None
        except (URLError, OSError, ValueError):
            raise DemoError("심사 서버에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None
