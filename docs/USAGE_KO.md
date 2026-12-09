# Long Studio Windows 사용 설명서

## 설치와 연결

1. Python 3.12 또는 3.13 64비트와 FFmpeg를 설치한다. `INSTALL.bat`을 실행해 가상환경과 자가 점검을 완료한다. 음성인식에는 `INSTALL_STT.bat`을 추가로 실행한다. 모델은 첫 실행에서 내려받는다.
2. Pretendard 등 사용할 TTF·OTF를 `fonts\`에 넣는다. CapCut에서 같은 글꼴을 쓰려면 `INSTALL_FONTS_FOR_CAPCUT.bat`을 실행하고 CapCut을 다시 시작한다.
3. `MCP_CONFIG.bat`을 실행한다. Codex는 출력한 TOML을 사용자 설정에 직접 붙여넣고 다시 시작한다. Claude Code는 출력한 `claude mcp add` 명령을 사용한다.
4. Codex 또는 Claude Code에서 “Long Studio 상태를 보여줘”라고 해 `studio_status`가 호출되는지 확인한다. `attached`이면 별도 창에서 `START_WORKER.bat`을 먼저 실행하고 창을 유지한다.
5. 원본을 `inbox\`에 둔다. 기존 폴더를 그대로 쓰려면 `SETTINGS.bat`으로 `input_roots`를 설정한다. 결과물과 작업 로그는 `OPEN_DATA.bat`으로 찾을 수 있다.

## 말하는 예시

- “inbox의 lesson01.mp4로 한국어+영어 자막 영상 만들어줘. 폰트는 Pretendard Bold.”
- “같은 영상에서 무음 1초 넘는 곳 잘라서 다시 만들어줘. 로고는 오른쪽 위.”
- “썸네일 3안 만들어줘. 문구는 네가 제안해.”
- “SET 영상 두 편을 3회 반복하는 플레이리스트의 길이와 예상 용량을 먼저 보여줘.”
- “inbox에 둔 노래와 배경으로 30초 음악 숏츠를 만들어줘.”
- “이 강의 프로젝트에서 CapCut 키트를 내보내고 합본 SRT 경로를 알려줘.”

자막 미리보기 및 컷 후보를 확인하고 본 작업을 승인한다. 작업 창을 닫기 전에 `job_id`를 기록해 두면 재접속 후 `list_jobs`에서 찾을 수 있다.

## 문제가 생겼을 때

| 증상 | 확인할 항목 |
|---|---|
| FFmpeg를 찾지 못함 | 새 터미널에서 `ffmpeg -version`, `ffprobe -version`을 확인하거나 설정의 `ffmpeg_path`를 지정한다. |
| `path_not_allowed` | 원본 폴더를 `input_roots`에 추가하거나 `inbox`의 원본을 지정한다. |
| `font_fallback` | 프로젝트가 요구하는 가족명과 굵기의 글꼴이 `fonts`에 있는지 확인한다. `list_fonts`와 작업 로그의 실제 선택 파일을 비교한다. |
| 워커가 뜨지 않거나 `attached` | 별도 창에서 `START_WORKER.bat`을 실행하고 상태를 다시 조회한다. |
| GPU 음성인식 오류 | 설치 배치를 확인하고 오류 상세와 CUDA 라이브러리 안내를 읽는다. 자동 CPU 대체 결과는 작업의 장치·모델 필드에서 확인한다. |
| CapCut 초안 `blocked` | 키트의 SRT를 CapCut에서 가져오고 글꼴을 적용한다. 새 앱 버전에서 쓰기를 활성화하려면 스모크 초안이 열리고 재생되며 글자가 보이는지 먼저 확인한다. |
