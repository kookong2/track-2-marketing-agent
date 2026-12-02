# 트랙 2 Gemini 댓글 초안 생성기

영상 자료를 JSON으로 입력하면 Gemini에서 **연애 고민 한 줄, 확인 가능한 근거, 한국어 댓글 초안**을 받아 검증합니다. 이 단계는 초안 생성기이며 유튜브 로그인이나 댓글 게시 기능을 포함하지 않습니다. Python 3 표준 라이브러리로 실행합니다.

## 바로 실행하기

이 폴더에서 로컬 서버를 시작합니다. **새 영상 추천**에는 YouTube Data API v3를 활성화한 Google Cloud 프로젝트의 API 키가 필요하고, **초안 생성**에는 Gemini 키가 필요합니다. 키는 현재 PowerShell 세션에 마스킹해서 입력합니다. [YouTube Data API 준비](https://developers.google.com/youtube/data/getting-started)

```powershell
$env:YOUTUBE_API_KEY = Read-Host 'YouTube Data API 키' -MaskInput
$env:GEMINI_API_KEY = Read-Host 'Gemini API 키' -MaskInput
python -B .\preview_server.py --port 4188
```

[로컬 대시보드](http://127.0.0.1:4188/index.html)를 열거나 **새 영상 추천**을 누르면 최근 30일 내 공개 영상 중 자막이 있고 한국에서 재생할 수 있는 연애·커플·부부·결혼·궁합 후보를 찾습니다. 공개 댓글이 허용된 영상 중 조회수가 높은 영상을 먼저 추천하고, 조회수가 같으면 최신 영상을 우선합니다. 브라우저 미리보기는 같은 주소의 검색 이력을 브라우저에 저장합니다. Windows 앱은 화면 주소가 바뀌어도 추천 이력을 사용자 폴더에 저장해 다음 실행에서 재사용합니다.

추천 목록 밖의 영상은 **유튜브 링크로 불러오기**에 주소를 입력합니다. 한국에서 재생할 수 있는 공개 영상이라면 업로드 날짜에 관계없이 불러올 수 있으며, 일반 영상·Shorts·공유 링크를 지원합니다.

시각이 있는 자막이 있으면 이를 먼저 사용합니다. 자막이 없으면 Gemini가 공개 영상에서 후보 위치를 고릅니다. 후보가 부족하면 관련 챕터나 영상의 다른 구간을 확인하고, 일시적인 오류가 나면 남은 후보로 넘어갑니다. 최대 20초씩 두 구간을 분석해 확인한 발언을 바탕으로 한국어 초안을 최대 3개 작성합니다. 재생 링크와 댓글 앞 시간은 자막 시각이나 분석 구간 시작점을 사용합니다. [Gemini 영상 구간 분석](https://aistudio.google.com/docs/video-understanding#clipping-intervals)

근거는 확인했는데 문장만 검사를 통과하지 못하면 같은 발언으로 텍스트 초안을 한 번 다시 작성합니다. 같은 서버에서 확인한 영상 발언은 10분 동안 말투 변경과 **초안 다시 생성**에 재사용합니다. 자동 분석에 실패하면 **자막 직접 입력**에 유튜브의 **스크립트 표시**에서 가져온 자막을 넣을 수 있습니다. [유튜브 스크립트 보기](https://support.google.com/youtube/answer/15930243?hl=ko)

Gemini는 시청자 반응을 파악할 때 관련도 상위 공개 댓글 중 좋아요가 많은 본문을 최대 5개 참고합니다. 작성자 정보는 조회하지 않으며 연락처, 계정 멘션, 링크가 감지된 댓글은 제외합니다. 영상 발언과 시각은 자막이나 영상에서 가져옵니다. 기존 댓글과 문장이 너무 비슷한 초안은 걸러내고 모든 후보가 탈락하면 영상 근거만으로 한 번 다시 쓴 뒤 같은 검사를 적용합니다. 댓글을 가져올 수 없는 영상도 초안 생성은 계속합니다. [YouTube 댓글 조회](https://developers.google.com/youtube/data/reference/rest/v3/commentThreads/list)

**초안 검토**에서 **담백한 해요체** 또는 **편한 댓글체**를 고를 수 있습니다. 편한 댓글체는 장면에 따라 `ㅋㅋ` 또는 `ㅠㅠ`를 가볍게 섞습니다. 초안이 생성된 뒤 말투를 바꾸면 기존 재생 위치로 다시 작성하며, 앱을 다시 열면 마지막 선택을 사용합니다.

## 크롬 계정 선택과 댓글 게시

처음 쓰는 계정을 선택하면 앱이 해당 프로필의 일반 크롬 창을 엽니다. 열린 유튜브 창에서 직접 로그인하고 그 창을 닫은 뒤 대시보드의 **로그인 후 계속**을 누릅니다. Google은 소프트웨어가 자동 제어하는 브라우저에서 로그인을 제한할 수 있습니다. [Google 로그인 안내](https://support.google.com/accounts/answer/7675428?hl=ko&co=GENIE.Platform%3DDesktop)

초안을 선택한 다음 **댓글 달기**를 누르면 크롬에 계정 선택 화면이 뜹니다. 계정을 고르면 해당 프로필에서 영상이 열리고 앱이 초안을 입력해 게시합니다. 처음 쓰는 계정은 **로그인 후 계속**을 눌렀을 때 게시가 이어집니다. 유튜브 입력란에 다른 글이 있으면 기존 내용을 보존합니다.

댓글을 입력할 때 앱이 연 크롬 창이 화면 앞으로 옵니다. 대시보드는 프로필을 여는 단계, 실제 댓글 입력, 게시 확인을 차례로 표시합니다. 유튜브에서 댓글 링크를 확인하면 앱이 연 댓글 화면을 닫고 대시보드와 이력에 댓글 링크를 표시합니다. 댓글창을 열거나 입력하다 실패하면 실패 이유와 캡처 가능한 영상 화면을 이력에 저장합니다. 이미 게시했거나 게시 여부를 확인 중인 영상은 중복 전송을 막고, 게시 전 입력 실패는 재시도할 수 있습니다. 이력은 현재 Windows 사용자 폴더에 저장되며 한국 시간 기준으로 하루 10건을 적용합니다. **모의 게시**는 화면 동작을 확인하는 테스트 기능입니다.

개발용 브라우저 미리보기에서 게시 흐름을 사용하려면 서버 실행 시 `--recommendation-history`에 로컬 SQLite 경로를 지정합니다.

전용 프로필은 `%LOCALAPPDATA%\Track2MarketingAgent\Chrome` 안에 계정별로 저장됩니다. 이 기능에는 Node.js, 설치된 Google Chrome과 Playwright가 필요합니다. Playwright를 다른 위치에 설치했다면 서버를 시작하는 PowerShell에서 `NODE_PATH`에 해당 `node_modules` 경로를 지정합니다. [Playwright 프로필 안내](https://playwright.dev/docs/api/class-browsertype#browser-type-launch-persistent-context)

## 명령줄에서 실행하기

PowerShell에서 이 폴더를 연 다음 가상 영상 자료를 미리 봅니다. `--preview`는 프롬프트와 입력만 표시하며 키가 필요 없습니다.

```powershell
python -B .\draft_generator.py .\sample-video.json --preview
```

실제 초안을 생성할 때는 Google AI Studio에서 사용할 프로젝트가 **Free Tier**인지 확인하고, 키를 현재 PowerShell 세션의 환경 변수에 넣습니다. 아래 입력은 마스킹됩니다. 키는 입력 JSON이나 소스 파일에 넣지 않습니다.

```powershell
$env:GEMINI_API_KEY = Read-Host 'Gemini API 키' -MaskInput
python -B .\draft_generator.py .\sample-video.json
```

기본 모델은 `gemini-3.5-flash-lite`입니다. 같은 정형 출력을 지원하는 모델로 바꿀 때는 `GEMINI_MODEL` 환경 변수에 모델 ID를 지정합니다. 프로그램이 실패한 요청을 자동으로 재시도하지 않으므로 무료 할당량 사유의 오류는 AI Studio에서 확인한 뒤 직접 다시 실행합니다. [모델과 요금 안내](https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing)

## 영상 자료와 결과

`sample-video.json`을 복사해서 `title`, `description`, `captions`, `comments`를 채웁니다. `title`은 필수입니다. 자막은 발언 순서대로 고유한 `id`와 `text`를 넣고, 시간이 확인되면 `start_seconds`에 초 단위 정수를 넣습니다. 자막이 없으면 `captions`를 비워 제목·설명으로 검토합니다. `comments`는 닉네임을 제외한 댓글 문자열을 적고, 최대 5개를 모델에 전달합니다. 무료 API로 테스트할 때는 공개 자료의 필요한 부분만 사용합니다.

- `ready`에는 확인된 근거와 초안이 나옵니다. 근거 시간은 모델의 추정값 대신 입력의 시간을 붙입니다. 글자 수와 금지 요소를 검사한 상태이므로 초안이 영상 내용과 맞고 자연스러운지는 사람이 확인합니다.
- `needs_review` 또는 `off_topic`이면 초안은 비어 있고 이유를 반환합니다.

API 전송과 공통 프롬프트·검증을 분리했습니다. 로컬 Ollama를 연결할 때는 `generate_draft`에 같은 입력과 결과 형식을 따르는 호출 함수를 전달할 수 있습니다. 현재 CLI의 생성 호출은 Gemini를 사용합니다. 실행할 때마다 새 요청을 보내며 결과 보관은 CLI의 JSON 출력을 파일로 저장할 수 있습니다.

```powershell
python -B -m unittest discover -v
```
