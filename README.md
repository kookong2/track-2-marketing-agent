# 트랙 2 마케팅 에이전트

유튜브 연애·궁합 영상의 맥락을 확인하고, 댓글 초안을 검토한 뒤 선택한 크롬 프로필로 게시하는 Windows 데스크톱 프로그램입니다.

## Windows에서 실행

1. [Windows x64 설치 파일 다운로드](https://github.com/kookong2/track-2-marketing-agent/releases/download/v1.0.7/Track2MarketingAgent-1.0.7-win-x64.msi)를 선택하고 설치 파일을 실행한 뒤 **설치**를 누릅니다.
2. 설치 완료 화면에서 **대시보드 실행**을 누르면 Windows 앱 창이 열립니다. 심사용 설치판은 서버에 연결하므로 API 키를 입력할 필요가 없습니다. 이후에는 바탕화면의 **트랙 2 마케팅 에이전트**를 열면 됩니다.
3. 앱을 열면 최근 연애·궁합 영상을 최대 3편 추천합니다. 같은 PC에서 앞서 표시한 영상은 최근 1,000개까지 이력에 저장해 다음 추천에서 제외합니다. `새 영상 추천`으로 목록을 갱신하거나 `유튜브 링크로 불러오기`로 영상을 추가할 수 있습니다. 원하는 영상을 선택하고 `초안 검토로`를 눌러 초안과 재생 근거를 확인합니다.
4. Google Chrome을 설치한 뒤 **댓글 달기**를 누릅니다. 계정을 고르면 선택한 초안이 유튜브에 게시됩니다. 처음 쓰는 계정은 앱이 연 크롬 창에서 로그인하고 창을 닫은 뒤 **로그인 후 계속**을 누릅니다. [자세한 실행 안내](outputs/track-2-agent/README.md)
5. 댓글을 입력하는 동안 크롬이 화면 앞으로 오고, 대시보드에 프로필 열기·입력·게시 확인 상태가 표시됩니다. **게시 이력**의 행을 누르면 댓글, 결과 링크, 저장된 실패 화면을 볼 수 있습니다. 이 PC에서 영상당 한 번, 한국 시간 기준 하루 10건까지 진행할 수 있습니다.

v0.1.5부터 우측 상단의 **버전 업데이트**를 누르면 GitHub에 공개된 새 버전을 확인합니다. 설치 파일 검증이 끝나면 설치 여부를 묻습니다. **예**를 선택하면 앱이 닫히고 Windows 설치 화면이 열립니다.

앱 창을 닫으면 로컬 대시보드도 종료됩니다. 설치 파일에는 Python, Node.js, Playwright가 포함됩니다. 앱 창은 Windows의 .NET Framework 4.8 및 WebView2 Runtime에서 실행됩니다. WebView2가 없는 PC에서는 Microsoft 설치 파일을 사용하세요. 프로그램을 제거하려면 Windows 설정의 **설치된 앱**에서 `트랙 2 마케팅 에이전트`를 선택하세요. [WebView2 Runtime 다운로드](https://developer.microsoft.com/microsoft-edge/webview2/#download)

## 제작 의도

영상 선택, 근거 확인, 댓글 입력을 한 화면에 두어 초안의 내용과 입력할 계정을 확인할 수 있게 했습니다. 근거 시점이 있는 초안은 시간 링크로 해당 장면을 열 수 있습니다. 전용 크롬 프로필로 계정 입력 테스트를 독립적으로 진행합니다.

## 소스로 실행 및 테스트

개발용 브라우저 미리보기는 Python 3.13 이상과 Node.js 24 이상을 준비한 뒤 프로젝트 루트에서 실행합니다. 댓글 입력 테스트에는 Google Chrome이 필요합니다.

```powershell
npm ci
.\Start-Track2.cmd
```

```powershell
python -B -m unittest discover -s outputs/track-2-agent
```

대시보드 브라우저 테스트는 첫 콘솔에서 `python -B outputs/track-2-agent/preview_server.py --port 4187`을 실행한 뒤, 두 번째 콘솔에서 `node work/check_track2_prototype.cjs`를 실행합니다. 외부 기능은 테스트 응답으로 대체합니다.

설치 파일을 다시 빌드하려면 Windows x64에서 Python, Node.js/npm, .NET SDK를 설치한 뒤 `python -B work/build_windows_release.py`를 실행합니다. 심사용 설치판을 만들 때는 `--demo-api-url https://<심사-서버>/api/demo`를 함께 지정합니다. 결과는 `dist/`에 생성됩니다.

심사 서버에서는 `YOUTUBE_API_KEY`, `GEMINI_API_KEY`를 비밀 환경 변수로 설정합니다. 전체 사용량은 Google 프로젝트의 API 할당량으로 관리하고, 서버는 실행 인스턴스마다 분당 전체 24건과 IP별 8건으로 제한합니다. 할당량을 확인한 뒤 `TRACK2_DEMO_ENABLED=1`로 활성화합니다. 설치 파일에는 서버 주소만 포함됩니다.

## 사용 기술 및 출처

- [Python](https://www.python.org/)과 [Node.js](https://nodejs.org/)는 로컬 실행에, [Playwright](https://playwright.dev/)는 전용 Chrome 프로필에서 초안을 입력하는 데 사용합니다. 실행 패키지에 각 배포물의 라이선스 파일을 포함합니다.
- 영상 검색과 메타데이터는 [YouTube Data API](https://developers.google.com/youtube/v3), 초안 생성은 [Gemini API](https://ai.google.dev/gemini-api/docs)를 사용합니다.
- Windows 설치 파일은 [WiX Toolset](https://wixtoolset.org/)으로 빌드합니다.
- 데스크톱 창은 Windows Forms에서 실행하며 [Microsoft Edge WebView2](https://learn.microsoft.com/microsoft-edge/webview2/gettingstarted/winforms)로 대시보드를 표시합니다.
