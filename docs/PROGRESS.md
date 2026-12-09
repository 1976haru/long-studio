# PROGRESS — 단계별 진행 기록 (인수인계 장부)

작업을 시작하는 에이전트는 이 파일을 먼저 읽고, 끝낼 때 자기 단계 칸을 채운 뒤 push합니다.
상태 값: `대기` → `진행중` → `완료` | `막힘`

## 요약표
| 단계 | 상태 | 담당 | 마지막 커밋 | 테스트(통과/skip/실패) |
|---|---|---|---|---|
| S01 뼈대 | 완료 | claude | e474588 외 (git log `[S01]`) | 71 / 0 / 0 |
| S02 썸네일 | 대기 | | | |
| S03 자막·렌더 | 대기 | | | |
| S04 음성인식 | 대기 | | | |
| S05 컷 편집 | 대기 | | | |
| S06 기존 엔진 | 대기 | | | |
| S07 CapCut | 대기 | | | |
| S08 통합·v1.0 | 대기 | | | |

## 계약 변경 요청
(형식: 날짜 / 요청 단계 / 바꿀 계약 / 이유 / 제안 / 처리 결과)

- 2026-12-10 / S01 / CONTRACTS §4 JobContext / `.part` 출력처럼 workdir 밖 임시 파일을 워커 중단 시에도 지우려면 등록 수단이 필요 /
  `ctx.register_temp(path) -> Path`(S01에 구현됨)를 §4 목록에 추가 / 미처리(CONTRACTS는 수정하지 않음. 이후 단계는 이미 사용 가능)
- 2026-12-10 / S01 / (설계) 워커 분리 실행 방식 / 공식 MCP Python SDK 클라이언트는 서버를 breakaway 금지 Job Object에 넣어
  지시문 방식(`CREATE_BREAKAWAY_FROM_JOB`)으로는 분리되지 않음(`attached`) / Codex·Claude Code도 같다면 WMI `Win32_Process.Create`
  등 Job 밖에서 워커를 띄우는 방식 검토(지시문 범위 밖이라 구현 안 함) / 사용자 결정 대기

---

## 단계별 기록 (각 단계가 아래 형식으로 추가)

### S01 — 뼈대: 설정 · 경로 정책 · 폰트 색인 · 프로젝트 · 작업 큐 · 워커 · MCP 서버
- 상태: 완료
- 담당: claude
- 커밋: e474588 (코드), b50d398 (evidence·PROGRESS), 74e3610: 워커 CLI 비한국어 로캘 출력 수정(Windows CI에서 발견)
- 테스트: python -m pytest -q → 71 passed, 0 skipped, 0 failed (FFmpeg 없는 조건 모의: 57 passed, 14 skipped)
  · compileall OK · git diff --check OK
  · GitHub Actions run 48381272048: ubuntu(FFmpeg·Noto CJK) 66 passed / 5 skipped(windows 전용), windows(FFmpeg 없음) 57 passed / 14 skipped
- 통과 기준 증거:
  - 기준 1 깨끗한 설치 → docs/evidence/S01.md#기준-1 (이 경로 재설치 + 한글·공백·괄호 경로 클론, selfcheck 20/20 OK)
  - 기준 2 pytest → 위 수치, docs/evidence/S01.md#기준-2
  - 기준 3 MCP 통합 → tests/test_s01_mcp.py::test_mcp_initialize_list_and_status, 시작 0.72초(중앙값, 실제 설정)
  - 기준 4 selftest → tests/test_s01_mcp.py::test_mcp_selftest_and_korean_path_project (1.22초), 실제 설정 0.72초
  - 기준 5 취소·중단·단일 워커 → tests/test_s01_jobs_worker.py (cancel_running / worker_killed_then_job_interrupted / two_workers)
  - 기준 6 분리 실행 → docs/evidence/S01.md#기준-6 : breakaway 허용 클라이언트 `detached`·60초 작업 done,
    공식 Python SDK 클라이언트 `attached`(→ START_WORKER.bat 필요)
  - 기준 7 한글·공백·괄호 경로 → docs/evidence/S01.md#기준-7
- 실측 기록(실행 환경): Windows 10 Pro 19045 / RTX 3060 (NVENC 사용 가능) / FFmpeg 7.1 gyan full / Python 3.12.10 / mcp 2.3.0
- 남은 문제:
  - 공식 MCP Python SDK 클라이언트 조건에서는 워커가 분리되지 않음(`attached`). Codex·Claude Code 실제 값은 미확인 —
    연결 후 `studio_status.detached_mode`로 확인 필요. `attached`면 START_WORKER.bat을 먼저 켜 두면 됨(위 계약 변경 요청 참고).
  - 없음(CI 통과). 참고: Actions가 Node 20 지원 종료 경고를 냄(checkout@v4·setup-python@v5) — 동작에는 영향 없음.
- 다음 단계에 알릴 것:
  - **mcp 2.x**: `FastMCP`는 `mcp.server.MCPServer`로 이름이 바뀜(`mcp.server.fastmcp`는 import 오류). 이미지 반환 타입은
    `from mcp.server.mcpserver import Image`. 동기 도구는 SDK가 스레드에서 실행함. dict 반환은 TextContent(JSON)로 감.
  - 도구 모듈: `studio/tools/<모듈>.py`의 `register(mcp)`에서 `mcp.tool(description=...)(fn)`로 등록, 선택적으로 `status() -> dict`.
    도구 함수는 `@tool_safe`(studio/errors.py). 처리기는 `studio/jobs/handlers_<area>.py`에 `@job_handler("kind")`.
  - 워커 실행 모듈은 `python -m studio.jobs.worker`(지시문의 `-m studio.worker` 대신 구조표의 `studio/jobs/worker.py`를 따름).
  - `JobContext.register_temp(path)`: workdir 밖 임시 파일(`out.part.mp4` 등) 등록 → 실패·취소·중단 시 자동 삭제.
    출력은 `.part`로 쓰고 검증 후 `os.replace`. `registry.sleep_with_cancel(ctx, sec)` 도우미도 있음.
  - FFmpeg 자식 프로세스는 워커의 kill-on-close Job Object에 들어감(워커가 죽으면 같이 종료).
  - selftest params에 테스트 보조 `realtime: true`(-re) 있음. 테스트 격리용 환경변수: `LONG_STUDIO_SETTINGS`,
    `LONG_STUDIO_WORKER_IDLE_SEC`, `LONG_STUDIO_TEST_NO_FFMPEG`, 배치 자동화용 `LONG_STUDIO_NOPAUSE`.
  - 테스트 fixture: `studio_env`(격리 설정, 워커 자동 정지), `make_test_video(path, seconds, size)`, `conftest.wait_until`.
  - venv의 `Scripts\python.exe`는 런처라 실제 PID가 다름(워커는 worker.json의 pid 사용). INSTALL.bat이 `.pth`로 저장소를
    등록하므로 cwd 없이 `-m studio...` 실행 가능.
  - `.gitignore`에 지시문 목록 외 `fonts/*.ttf|otf|ttc|otc`, `inbox/*`, `bin/`, `.pytest_cache/` 추가(영상·폰트·FFmpeg 바이너리 커밋 방지).
- 사용자가 직접 확인할 것:
  1. `MCP_CONFIG.bat` → Codex `config.toml`에 붙여넣고 재시작 → "long_studio 도구로 studio_status 보여줘"
  2. `fonts\`에 Pretendard 등 폰트 넣기
  3. `studio_status`의 `detached_mode`가 `attached`면 앞으로 `START_WORKER.bat`을 먼저 켜 둘 것

<!--
### S0N — 제목
- 상태:
- 담당: claude | codex
- 커밋:
- 테스트: python -m pytest -q → N passed, N skipped, 0 failed
- 통과 기준 증거:
  - 기준 1 → tests/test_s0N_xxx.py::test_yyy
  - 기준 2 → docs/evidence/S0N.md#항목
- 실측 기록(실행 환경: Windows 버전 / GPU / FFmpeg 버전):
- 남은 문제:
- 다음 단계에 알릴 것:
- 사용자가 직접 확인할 것:
-->
