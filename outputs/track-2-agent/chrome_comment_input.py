import json
import os
import subprocess
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread


class ChromeCommentInput:
    def __init__(self):
        self.process = None
        self.lock = Lock()

    def enter(self, video_id, draft, resume=False):
        return self.request(video_id, draft, resume=resume)

    def publish(self, video_id, draft):
        return self.request(video_id, draft, publish=True)

    def request(self, video_id, draft, *, resume=False, publish=False):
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
            return self.responses.get(timeout=35 if publish else 190)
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
