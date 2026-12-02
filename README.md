# 트랙 2 마케팅 에이전트

> [!IMPORTANT]
> **[Windows x64 설치 파일 다운로드 · v1.0.7](https://github.com/kookong2/track-2-marketing-agent/releases/download/v1.0.7/Track2MarketingAgent-1.0.7-win-x64.msi)**
>
> 설치 화면에서 **대시보드 실행**을 누르면 시작됩니다. 심사용 설치판은 API 키 입력 없이 실행할 수 있습니다.

유튜브 연애·궁합 영상에 맞는 댓글을 만들고, 근거 구간을 검토한 뒤 Chrome에서 게시 결과까지 확인하는 Windows 데스크톱 앱입니다.

[기술 스택](#사용-기술-스택) · [기능과 화면](#기능) · [제작 의도](#제작-의도와-설계-선택) · [실행 방법](#windows에서-실행)

---

## 사용 기술 스택

| 영역 | 사용 기술 | 선택 이유 |
| --- | --- | --- |
| Windows 앱과 화면 | C#, Windows Forms (.NET Framework 4.8), WebView2, HTML·CSS·JavaScript | 바탕화면에서 실행하는 독립 창에 반응형 대시보드를 표시하고, 같은 화면에서 로컬 Chrome을 열 수 있습니다. |
| 로컬 기능 | Python 표준 라이브러리, SQLite | 영상 선택부터 초안 검증, 게시 상태와 이력까지 한 PC에서 연결하고, 앱을 다시 열어도 기록을 유지합니다. |
| 영상과 댓글 조회 | YouTube Data API v3 | 영상의 썸네일·제목·채널·업로드일과 공개 댓글 본문을 가져옵니다. |
| AI 초안 | Gemini API, 프롬프트, 정형 JSON 응답 | 자막과 공개 영상의 발화를 바탕으로 고민·근거·초안을 만들고, 결과를 앱에서 검사할 수 있습니다. |
| Chrome 제어 | Node.js, Playwright, 전용 Chrome 프로필 | 로그인 상태를 프로필별로 분리하면서 실제 Chrome에서 입력과 게시 결과 확인을 시연할 수 있습니다. |
| 심사용 API | Vercel Python Functions | API 키를 서버 환경 변수에 보관해 설치판이 키 입력 없이 동작하게 합니다. |
| 설치와 업데이트 | WiX Toolset, Windows MSI, GitHub Releases | 바탕화면 바로가기를 설치하고, 공개 릴리스에서 내려받은 업데이트 파일의 크기와 SHA-256을 검증합니다. |

---

## 기능

**추천 영상 → 초안 검토 → 댓글 달기** 순서로 진행합니다.

*화면 캡처에는 예시 영상과 테스트 데이터를 사용했습니다.*

### 영상 불러오기

#### 1. 최근 영상 추천

최근 30일의 연애·궁합 키워드 검색 결과에서 자막과 댓글 사용 여부 등을 확인해 **후보 최대 3편**을 보여줍니다. 썸네일·제목·채널·업로드일을 카드에서 비교할 수 있고, **새 영상 추천**을 누르면 최근에 표시한 후보를 건너뛰고 다음 영상을 찾습니다.

![추천 영상 3편과 새 영상 추천 버튼](docs/screenshots/01-recommendations.png)

#### 2. 유튜브 링크로 영상 불러오기

**유튜브 링크로 불러오기**에서 직접 고른 공개 영상이나 Shorts를 추가할 수 있습니다. 영상을 선택하고 **초안 검토로**를 누르면 해당 영상의 초안을 요청합니다.

![유튜브 링크 입력창과 불러온 영상 카드](docs/screenshots/02-video-link.png)

### 초안 만들기와 검토

#### 3. 영상에 근거한 AI 댓글 초안

**고민 한 줄, 근거 구간, 초안 최대 3개**를 함께 표시합니다. 자막이나 확인한 발화를 바탕으로 40~120자의 문장을 만들고, 공개 댓글 최대 5개에서 시청자 반응을 참고합니다. 기존 댓글과 표현이 지나치게 비슷한 후보는 걸러냅니다.

![영상 속 고민과 근거 자막, 댓글 초안 세 가지](docs/screenshots/03-ai-drafts.png)

#### 4. 근거 재생과 말투 선택

**근거 시각을 누르면 해당 구간부터 재생**되어 초안이 영상에 어울리는지 확인할 수 있습니다. **담백한 해요체**와 **편한 댓글체**를 오갈 때는 같은 발언을 근거로 문장을 다시 씁니다.

![편한 댓글체 설정과 근거 시각 및 자막 원문](docs/screenshots/04-evidence-and-tone.png)

### Chrome 게시와 결과 확인

#### 5. Chrome 프로필 선택과 댓글 게시

**댓글 달기**에서 과제용 프로필 `유튜브1`~`유튜브3` 중 하나를 고릅니다. 앱은 Chrome 창을 앞으로 가져와 선택한 초안을 **한 글자씩 입력하고 게시**합니다. 영상과 로그인 계정을 확인하고, 게시한 댓글의 링크를 찾으면 앱이 연 영상 창을 닫습니다.

![유튜브1부터 유튜브3까지 Chrome 게시 계정 선택 화면](docs/screenshots/05-chrome-profile.png)

#### 6. 진행 상태와 실패 화면

대시보드는 **프로필 열기 → 댓글 입력 → 게시 확인**을 표시합니다. 게시가 확인되면 댓글 링크를 보여주고, 실패하면 사유와 캡처 가능한 화면을 이력에 저장합니다. 게시 여부가 불확실한 영상은 확인이 필요하다고 표시해 중복 전송을 막습니다.

![댓글 입력 중 상태와 게시 이력의 예시 실패 캡처](docs/screenshots/06-progress-and-capture.png)

#### 7. 게시 이력과 운영 제한

**영상당 한 번, 한국 시간 기준 하루 최대 10건**을 적용합니다. 게시 전 입력 실패는 사유가 기록되고 재시도할 수 있습니다. 목록 안에서 이력을 스크롤하고, 행을 누르면 **제목·시간·프로필·댓글 전문·결과 링크**를 상세 팝업에서 볼 수 있습니다.

![제목과 게시 시각, 댓글 전문 및 결과 링크가 담긴 게시 이력 상세](docs/screenshots/07-publication-history.png)

### 설치판 관리

#### 8. 앱에서 버전 업데이트

우측 상단의 **버전 업데이트**로 GitHub의 새 설치판을 확인할 수 있습니다. 다운로드한 파일을 검증한 뒤 사용자 확인을 받아 Windows 설치 화면을 엽니다.

![현재 버전, 버전 업데이트 버튼, 새 버전 조회 결과](docs/screenshots/08-version-update.png)

---

## 제작 의도와 설계 선택

- **시청자가 본 장면에서 궁합 이야기로 이어집니다.** 붉은실 운명원의 연애 사주·궁합을 언급하기 전에 영상 속 구체적인 말이나 상황에 반응하도록 구성했습니다. 사용자는 게시 전 근거와 말투를 확인하고 게시 후 결과 링크를 확인할 수 있습니다.
- **한 영상의 자료를 모아 프롬프트에 담습니다.** 초안에 필요한 맥락은 선택한 영상의 자막·발화와 공개 댓글에서 얻습니다. Gemini 응답을 정형 JSON으로 받아 근거, 길이, 금지 요소를 검사합니다.
- **반복 생성의 비용 부담을 줄입니다.** 말투 변경이나 다시 생성에는 확인한 발언을 재사용합니다. 생성 호출을 공통 프롬프트·검증과 분리해, 향후 자막 기반 생성에 Ollama를 연결할 수 있도록 했습니다.

## Windows에서 실행

1. 위 설치 파일을 실행하고 **설치 → 대시보드 실행**을 누릅니다. 이후에는 바탕화면의 **트랙 2 마케팅 에이전트**를 열면 됩니다.
2. 추천 영상이나 직접 입력한 링크에서 영상을 고르고 **초안 검토로**를 눌러 근거와 초안을 확인합니다.
3. 실제 게시에는 Google Chrome이 필요합니다. 처음 연결하는 과제용 프로필은 앱이 연 Chrome 창에서 로그인한 뒤 창을 닫고 **로그인 후 계속**을 누릅니다. [자세한 실행 안내](outputs/track-2-agent/README.md)

설치 파일에는 Python, Node.js, Playwright가 포함됩니다. Windows에 WebView2 Runtime이 필요한 경우 Microsoft 설치 파일을 사용하세요. 제거는 Windows 설정의 **설치된 앱**에서 할 수 있습니다. [WebView2 Runtime 다운로드](https://developer.microsoft.com/microsoft-edge/webview2/#download)

## 소스로 실행 및 테스트

<details>
<summary>로컬 실행과 자동 테스트</summary>

개발용 브라우저 미리보기는 Python 3.13 이상과 Node.js 24 이상을 준비한 뒤 프로젝트 루트에서 실행합니다. 댓글 입력 테스트에는 Google Chrome이 필요합니다.

```powershell
npm ci
.\Start-Track2.cmd
```

```powershell
python -B -m unittest discover -s outputs/track-2-agent
```

대시보드 브라우저 테스트는 첫 콘솔에서 `python -B outputs/track-2-agent/preview_server.py --port 4187`을 실행한 뒤, 두 번째 콘솔에서 `node work/check_track2_prototype.cjs`를 실행합니다. 외부 기능은 테스트 응답으로 대체합니다.

</details>

<details>
<summary>Windows 설치 파일 빌드와 심사 서버 설정</summary>

설치 파일을 다시 빌드하려면 Windows x64에서 Python, Node.js/npm, .NET SDK를 설치한 뒤 `python -B work/build_windows_release.py`를 실행합니다. 심사용 설치판을 만들 때는 `--demo-api-url https://<심사-서버>/api/demo`를 함께 지정합니다. 결과는 `dist/`에 생성됩니다.

심사 서버에서는 `YOUTUBE_API_KEY`, `GEMINI_API_KEY`를 비밀 환경 변수로 설정하고 `TRACK2_DEMO_ENABLED=1`로 활성화합니다. 요청량은 심사 서버와 Google 프로젝트의 API 할당량에서 관리합니다. 설치 파일에는 심사 서버 주소만 포함됩니다.

</details>

## 기술 문서 및 출처

- 로컬 실행과 Chrome 제어에 사용하는 배포물의 라이선스 파일은 설치판에 포함됩니다. [Python](https://www.python.org/) · [Node.js](https://nodejs.org/) · [Playwright](https://playwright.dev/)
- API 문서. [YouTube Data API v3](https://developers.google.com/youtube/v3) · [Gemini API](https://ai.google.dev/gemini-api/docs) · [Vercel Functions](https://vercel.com/docs/functions)
- Windows 화면과 설치 도구. [Microsoft Edge WebView2](https://learn.microsoft.com/microsoft-edge/webview2/gettingstarted/winforms) · [WiX Toolset](https://wixtoolset.org/)
