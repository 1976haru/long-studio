# Long Studio

ChatGPT(Codex)·Claude Code가 **로컬 MCP 서버**를 통해 영상 썸네일·자막·폰트·편집·렌더를 지시하는 Windows 도구입니다.
실제 처리는 FFmpeg/Pillow가 하고, 오래 걸리는 작업은 별도 워커 프로세스가 작업 큐에서 하나씩 처리합니다.

- 처음 시작: [`README_START_HERE.md`](README_START_HERE.md)
- 작업 규칙: [`AGENTS.md`](AGENTS.md) · 공용 계약: [`docs/CONTRACTS.md`](docs/CONTRACTS.md) · 진행 장부: [`docs/PROGRESS.md`](docs/PROGRESS.md)

## 설치 (Windows)
1. Python 3.12(없으면 3.13) 64-bit, FFmpeg(`winget install Gyan.FFmpeg`) 설치
2. `INSTALL.bat` 실행 → `.venv` 생성, 패키지 설치, 자가 점검(`python -m studio.selfcheck`) 전 항목 OK 확인
3. `MCP_CONFIG.bat` 실행 → Codex `config.toml`에 붙여넣거나 Claude Code용 `claude mcp add ...` 명령 실행
4. 폰트: `fonts\`에 TTF/OTF를 넣으면 끝(시스템 설치 불필요). [`fonts/README.md`](fonts/README.md)

## 배치 파일
| 파일 | 하는 일 |
|---|---|
| `INSTALL.bat` | 가상환경·패키지 설치 + 자가 점검 |
| `INSTALL_STT.bat` | 음성인식 패키지 설치(S04 이후) |
| `MCP_CONFIG.bat` | MCP 클라이언트 설정 문구 출력(`mcp_config.txt`). config.toml은 직접 붙여넣기 |
| `START_WORKER.bat` | 워커를 이 창에서 실행(로그 표시). 클라이언트와 무관하게 작업을 계속하려면 먼저 켜 두기 |
| `STOP_WORKER.bat` | 현재 작업이 끝나면 워커 종료(`STOP_WORKER.bat now`: 현재 작업 취소 후 종료) |
| `SETTINGS.bat` | `settings.json` 열기(입력 허용 폴더 `input_roots` 추가 등) |
| `OPEN_DATA.bat` | 데이터 폴더(프로젝트·작업·로그·내보내기) 열기 |
| `CHECK_BEFORE_PUSH.bat` | pytest + compileall + `git diff --check` |

자동화에서 마지막 `pause`를 건너뛰려면 `LONG_STUDIO_NOPAUSE=1`을 설정합니다.

## 폴더
- `studio/` 서버·워커 코드, `templates/` 썸네일·자막 스타일, `fonts/` 사용자 폰트, `inbox/` 기본 입력 폴더
- `data/` (git 제외) 프로젝트·작업·로그·캐시, `data/exports/` 프로젝트 없는 출력
