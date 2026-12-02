import json
import os
import re
import subprocess
import sys
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic, sleep


def raise_chrome_window(marker):
    if os.name != "nt" or not re.fullmatch(r"Track2Chrome-[0-9a-f]{32}", marker):
        return False

    from ctypes import WINFUNCTYPE, WinDLL, create_unicode_buffer, wintypes

    win = WinDLL("user32")
    window_callback = WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    win.EnumWindows.argtypes = (window_callback, wintypes.LPARAM)
    win.GetClassNameW.argtypes = win.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, wintypes.INT)
    win.IsWindowVisible.argtypes = win.IsIconic.argtypes = win.SetForegroundWindow.argtypes = (wintypes.HWND,)
    win.ShowWindowAsync.argtypes = win.GetWindowLongW.argtypes = (wintypes.HWND, wintypes.INT)
    win.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, wintypes.INT, wintypes.INT,
                                 wintypes.INT, wintypes.INT, wintypes.UINT)
    matches = []
    title = create_unicode_buffer(256)
    kind = create_unicode_buffer(64)

    @window_callback
    def find_window(hwnd, _):
        if (win.IsWindowVisible(hwnd) and win.GetClassNameW(hwnd, kind, len(kind))
                and kind.value == "Chrome_WidgetWin_1" and win.GetWindowTextW(hwnd, title, len(title))
                and (title.value == marker or title.value.startswith(marker + " - "))):
            matches.append(hwnd)
        return True

    deadline = monotonic() + 1.5
    while monotonic() < deadline:
        win.EnumWindows(find_window, 0)
        if matches:
            break
        sleep(0.05)
    if len(matches) != 1:
        return False

    hwnd = matches[0]
    if win.IsIconic(hwnd):
        win.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
    if win.SetForegroundWindow(hwnd) or win.GetWindowLongW(hwnd, -20) & 0x8:  # GWL_EXSTYLE, WS_EX_TOPMOST
        return True

    # Briefly raise the window when Windows reserves keyboard focus for another process.
    flags = 0x1 | 0x2 | 0x10 | 0x200  # Preserve size, position, focus and owner order.
    if not win.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags):  # HWND_TOPMOST
        return False
    try:
        win.SetForegroundWindow(hwnd)
    finally:
        win.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST
    return True


class ChromeCommentInput:
    def __init__(self):
        self.process = None
        self.lock = Lock()

    def enter(self, video_id, draft, resume=False, *, on_progress=None):
        return self.request(video_id, draft, resume=resume, on_progress=on_progress)

    def publish(self, video_id, draft):
        return self.request(video_id, draft, publish=True)

    def request(self, video_id, draft, *, resume=False, publish=False, on_progress=None):
        if not self.lock.acquire(blocking=False):
            return {"status": "rejected" if publish else "error", "error": "다른 초안을 처리 중입니다. 완료 후 다시 시도해 주세요."}
        try:
            if self.process is None or self.process.poll() is not None:
                if publish:
                    return {"status": "rejected", "error": "크롬에서 초안을 다시 입력해 주세요."}
                self.start()
            self.process.stdin.write(json.dumps({"video_id": video_id, "draft": draft,
                                                 "resume": resume, "publish": publish}) + "\n")
            self.process.stdin.flush()
            deadline = monotonic() + (42 if publish else 190)
            while True:
                response = self.responses.get(timeout=max(0, deadline - monotonic()))
                if "progress" not in response:
                    return response
                if on_progress:
                    on_progress(response)
        except FileNotFoundError:
            return {"status": "error", "error": "크롬 입력 테스트에 필요한 Node.js를 찾지 못했습니다."}
        except (Empty, OSError, ValueError):
            self.stop()
            return {"status": "error", "error": "전용 크롬 창에 연결하지 못했습니다. 다시 시도해 주세요."}
        finally:
            self.lock.release()

    def start(self):
        self.stop()
        env = {key: value for key, value in os.environ.items()
               if key not in {"YOUTUBE_API_KEY", "GEMINI_API_KEY"}}
        env["TRACK2_PYTHON_EXE"] = sys.executable
        self.process = subprocess.Popen(
            [os.getenv("TRACK2_NODE_EXE") or "node", str(Path(__file__).with_suffix(".cjs"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, encoding="utf-8", env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.responses = Queue()
        Thread(target=self.read_responses, args=(self.process.stdout, self.responses), daemon=True).start()

    @staticmethod
    def read_responses(stream, responses):
        try:
            for line in stream:
                responses.put(json.loads(line))
        except (OSError, ValueError):
            pass
        responses.put({"status": "error", "error": "크롬 입력 프로그램이 종료되었습니다. 다시 시도해 주세요."})

    def stop(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()

    def close(self):
        process = self.process
        if process is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        with self.lock:
            self.stop()


if __name__ == "__main__":
    sys.exit(0 if len(sys.argv) == 2 and raise_chrome_window(sys.argv[1]) else 1)
