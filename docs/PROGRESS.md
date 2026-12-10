# PROGRESS — 단계별 진행 기록 (인수인계 장부)

작업을 시작하는 에이전트는 이 파일을 먼저 읽고, 끝낼 때 자기 단계 칸을 채운 뒤 push합니다.
상태 값: `대기` → `진행중` → `완료` | `막힘`

## 요약표
| 단계 | 상태 | 담당 | 마지막 커밋 | 테스트(통과/skip/실패) |
|---|---|---|---|---|
| S01 뼈대 | 완료 | claude | e474588 외 (git log `[S01]`) | 71 / 0 / 0 |
| S02 썸네일 | 완료 | claude | (git log `[S02]`) | 139 / 0 / 0 |
| S03 자막·렌더 | 완료 | claude | 2106444 | 119 / 0 / 0 |
| S03-fix1 자막 카드·크기 | 완료 | codex | e3f6f27, 204c653 | 156 / 2 / 0 |
| S04 음성인식 | 완료 (실제 강의 확인 대기) | codex | 52ddbdf | 173 / 2 / 0 |
| S05 컷 편집 | 완료 (실제 강의 확인 대기) | codex | cd809ae | 192 / 2 / 0 |
| S06 기존 엔진 | 완료 | claude | 7ab69b3 | 155 / 2 / 0 |
| S07 CapCut | 완료 (CapCut 앱 확인 대기) | codex | 390f161 | 203 / 2 / 0 |
| S08 통합·v1.0 | 막힘 (Windows 실측 대기) | codex | `git log --grep='^\[S08\]'` | 211 / 2 / 0 (재실행) |

## 계약 변경 요청
(형식: 날짜 / 요청 단계 / 바꿀 계약 / 이유 / 제안 / 처리 결과)

- 2026-12-10 / S01 / CONTRACTS §4 JobContext / `.part` 출력처럼 workdir 밖 임시 파일을 워커 중단 시에도 지우려면 등록 수단이 필요 /
  `ctx.register_temp(path) -> Path`(S01에 구현됨)를 §4 목록에 추가 / **승인·반영** (S01-fix1: CONTRACTS §4에
  `ctx.register_temp`와 `registry.sleep_with_cancel(ctx, sec)` 추가)
- 2026-12-10 / S01 / (설계) 워커 분리 실행 방식 / 공식 MCP Python SDK 클라이언트는 서버를 breakaway 금지 Job Object에 넣어
  지시문 방식(`CREATE_BREAKAWAY_FROM_JOB`)으로는 분리되지 않음(`attached`) / Codex·Claude Code도 같다면 WMI `Win32_Process.Create`
  등 Job 밖에서 워커를 띄우는 방식 검토(지시문 범위 밖이라 구현 안 함) / **보류** — Codex/Claude Code 실측 후 결정,
  WMI는 채택 안 함(보안 프로그램 차단 위험), attached면 작업 스케줄러 방식 검토

---

## 단계별 기록 (각 단계가 아래 형식으로 추가)

### S08 — 통합·복구 검증과 사용 문서

- Linux에서 MCP SDK stdio로 `studio_status`와 `list_jobs`를 호출하고, 합성 30분 영상 렌더 중 MCP 세션을 다시 연결해 동일 작업 ID의 `done`을 확인했다. 전체 pytest 204 / 10 / 0, Pretendard 설치 후 자막·썸네일 MCP 및 숏츠 stderr 회귀 3 / 0 / 0. Windows 사용자 Codex·CapCut 앱 및 실제 강의 판정은 대기. [실측](evidence/S08.md#linux-mcp-재연결과-합성-30분-렌더)

- Windows 최종 검증 시작점 `647dc01`: 첫 전체 pytest 210 / 2 / 1, 전체 재실행 211 / 2 / 0. `test_make_short_success_with_noise_lines`가 숏츠 작업 로그에서 가짜 엔진의 stderr 줄을 찾지 못하는 문제가 단독 실행에서도 재현됐다. [Windows 재확인](evidence/S08.md#windows-최종-검증-재확인)
- S06 숏츠 브리지에서 두 파이프의 로그 기록을 작업 스레드 한 곳으로 옮기고, stdout이 먼저 닫힌 뒤 도착한 stderr까지 기록하도록 수정했다. 재현 테스트와 판정은 [숏츠 작업 로그 회귀 검증](evidence/S08.md#숏츠-작업-로그-회귀-검증)에 남겼다.

- 상태: 자동 검증 완료. 실제 Codex 연결 및 30분 렌더 종료·재시작 검증을 기다리고 있어 v1.0 확정은 막힘. 담당 codex.
- 기준선 203 / 2 / 0, 작업 후 209 / 2 / 0. 기존 외부 엔진 경로 미설정 2건을 건너뛰었다. compileall 및 git diff --check 통과.
- 통과 기준 증거: [S08 실측](evidence/S08.md)의 통합 흐름, 스트레스 7항목, 도구별 최대 응답 시간, MASTER_PLAN 완료 정의 4항목. MCP 명령 처리 모듈 변경은 없으며 서버 지침 문자열만 수정했다.
- 확인 대기: Codex의 `long_studio` 사용자 등록과 요청 3개, 30분 본 렌더의 작업 ID·종료·재시작 후 `done`. inbox에 실제 강의·에셋이 없어 S04와 S05의 실제 영상 계측을 기다린다.
- CapCut 9.9.7.4282에서 기존 smoke 폴더, 한글 키트와 쓰기 플래그 꺼짐을 확인했다. 앱 안에서 한글 가져오기, 사용자 폰트 설치 후 Pretendard 표시, smoke 목록·열기·재생·글자 표시를 기다린다.
- 인수인계: `VERSION`은 0.1.0. [사용 설명서](USAGE_KO.md)와 [에이전트 지침](AGENT_PLAYBOOK.md)을 사용해 수동 검증을 이어간다.

### S08 — 최종 UI 점검 전 독립 코드 검증

- `get_segments`의 길이 제한에서 다국어 자막 일부가 잘린 뒤 `next_offset`이 잘린 구간을 건너뛰는 문제를 재현했다. UTF-8 MCP 응답 크기를 기준으로 페이지를 줄이고, 다음 페이지를 실제 반환한 구간 바로 뒤에서 시작한다. 구간 하나가 너무 크면 언어별 조회 안내를 반환한다.
- `VERSION=1.0.0`을 적용한 임시 작업본에서 기존 S01 버전 테스트 두 개의 실패를 재현했다. 패키지·MCP 초기 응답·`studio_status`가 `VERSION`과 일치하도록 검사한다. 실제 Windows 실측을 위한 출시 보류 상태와 `VERSION=0.1.0`은 유지한다.
- Linux 기준선 201 / 10 / 0. 새 회귀·MCP 검증 14 / 0 / 0. 한국어·영어·로마자 500구간을 모두 다시 읽었으며 페이지 최대 크기는 19,767 UTF-8 바이트였다. `compileall` 및 `git diff --check` 통과.

### S04 — 음성인식과 로마자

- 상태: 완료 (실제 강의 실측 대기). 담당 codex, 커밋 52ddbdf.
- 전체 pytest 173 / 2 / 0, compileall 및 diff 검사 통과. GitHub Actions 48413020920 성공.
- 통과 기준별 증거: `docs/evidence/S04.md`, `tests/test_s04_stt.py`.
- 다음 단계: S05는 있으면 `transcript.json` 단어 타임스탬프를 사용한다. 실제 음성인식 시간과 싱크 검증에는 강의 원본이 필요하다.

### S05 — 컷 편집

- 상태: 완료 (실제 강의 실측 대기). 담당 codex, 커밋 cd809ae.
- 전체 pytest 192 / 2 / 0, compileall 및 diff 검사 통과. GitHub Actions 48414333968 성공.
- 통과 기준별 증거: `docs/evidence/S05.md`, `tests/test_s05_edit.py`.
- 다음 단계: 자막 문서는 원본 기준이며 편집 렌더와 언어별 SRT에서 출력 시간으로 변환한다. 실제 30분 원본 성능·메모리·청취 검증 및 에셋 반영은 확인 대기다.

### S07 — CapCut 키트와 초안

- 상태: 자동 검증 완료 (CapCut 앱 확인 대기). 담당 codex, 커밋 390f161.
- 전체 pytest 203 / 2 / 0, compileall 및 diff 검사 통과. GitHub Actions 48415490697 성공 (Ubuntu 195 / 10 / 0, Windows 160 / 45 / 0).
- 증거: `docs/evidence/S07.md`, `tests/test_s07_capcut.py`. CapCut 9.9.7.4282 종료 상태, 기본 키트 정상, smoke 초안 생성 및 평문 JSON 확인.
- 사용자 확인 대기: CapCut에서 합본 SRT 한글 표시, Pretendard 설치·재시작 뒤 글꼴 목록, smoke 초안 열기·재생·글자 표시. 확인 후에만 초안 플래그 활성화.
- 다음 단계: 기본 경로는 키트 내보내기다. 버전이 바뀌면 초안 기능을 재검증한다.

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
- S01-fix1 (2026-12-10, claude): 읽기 경로 워커 되살리기 + 유휴 종료 경쟁 수정 — 아래 "S01-fix1" 참고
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

### S01-fix1 — 워커가 죽은 뒤 읽기만 하는 클라이언트에서 작업이 영원히 멈춤
- 상태: 완료
- 담당: claude
- 배경: 독립 검증에서 재현 — 실행 중 워커 강제 종료 후 새 작업 없이 `queue.wait`만 호출하면 계속 `running`, 워커 없음.
- 변경:
  1. `queue.get` / `queue.wait`(시작 시 + 10초마다) / `queue.list_jobs` / `studio_status`가 queued·running 작업을 보는데
     워커가 살아 있지 않으면 `ensure_worker()` 호출(새 워커가 running→interrupted 처리, queued 실행).
     실패해도 도구는 `ok: true`, `warnings`에 `worker_unavailable: …` 안내. data 폴더별 5초 쿨다운(같은 프로세스).
     (`job_status`·`list_jobs`·`wait_job`·`studio_status` 응답에 warnings 추가)
  2. 유휴 종료: heartbeat 정지 → `worker.json` 먼저 삭제 → 대기열 한 번 더 확인 → 작업이 있으면 정보 파일을 다시 쓰고 실행 계속.
     새로 뜬 워커가 종료 중인 워커의 잠금 해제를 기다리도록 잠금 재시도를 1초→4초로 늘림.
  3. CONTRACTS §4에 `ctx.register_temp`, `registry.sleep_with_cancel` 반영. 계약 변경 요청 1번 승인·반영, 2번(WMI) 보류 기록.
- 테스트(추가): `tests/test_s01_jobs_worker.py`
  - (a) `test_worker_killed_then_wait_alone_recovers_interrupted` — 강제 종료 후 `queue.wait`만 → 12초 안에 interrupted
  - (b) `test_second_job_finishes_after_worker_killed_using_wait_only` — 두 번째 작업에 wait만 반복 → done
  - (c) `test_job_arriving_during_idle_exit_is_run` — 유휴 종료 중 worker.json 삭제 순간 작업 파일 생성(monkeypatch) → done
  - `test_revive_failure_is_a_warning_with_cooldown` — ensure_worker 실패 시 도구는 성공 + warnings, 5초 안 재시도 없음
  - 수정 전 코드로 (a)(b)(c)를 돌려 모두 실패함을 확인한 뒤 수정 코드에서 통과 확인.
  - 기존 테스트 조정: 읽기가 워커를 되살리므로 "워커 없음" 상태를 보는 테스트는 `model.load_job`(원시 읽기) 또는
    `no_revive` fixture 사용. `test_breakaway_refused_falls_back_to_attached`는 `ensure_worker` 직접 호출 대신 `queue.wait`만으로 복구 확인.
- 테스트 결과: python -m pytest -q → 74 passed, 0 skipped, 0 failed (FFmpeg 없는 조건 모의: 59 passed, 15 skipped) · compileall OK · git diff --check OK
  · 커밋 0ea96a4, GitHub Actions run 48384197116: ubuntu 69 passed / 5 skipped, windows(FFmpeg 없음) 59 passed / 15 skipped
- 다음 단계에 알릴 것: 작업 상태를 "워커 없이" 검사해야 하는 테스트는 `queue.get` 대신 `model.load_job`을 쓸 것
  (queue.get/wait/list_jobs는 필요하면 워커를 띄움).

### S03-fix1 — 자막 카드와 글자 크기

- 담당: codex
- 상태: 완료. 전체 pytest 156 통과, 외부 엔진 경로 미설정으로 2 건너뜀, 실패 0. compileall 및 git diff --check 통과. GitHub Actions 48411824930 성공(Windows·Ubuntu).
- 미리보기 3장의 UTF-8 한글을 확인하고 204c653에서 증거를 교체했다. GitHub Actions 48415403829 성공.
- 통과 기준 증거: `docs/evidence/S03-fix1.md`, `docs/evidence/S03/*.jpg`, `tests/test_s03_ass.py::test_box_colour_field`.
- 작업 트리에 있던 카드 감지·ASS 변경을 이어서 검증했다. 이 PC의 FFmpeg는 BorderStyle 4의 이벤트 단위 BackColour 상자를 지원한다. 구형 환경에서는 BorderStyle 3으로 렌더한다.
- 다음 단계: 기존 `build_ass` 호출 방식과 기존 `_assign_to_job` 별칭 사용 가능. 새 호출부는 `assign_to_job`을 사용한다.

### S02 — 썸네일: 템플릿 · 한글/일본어 조판 · 자동 축소 · 강조색 · 프레임 후보
- 상태: 완료 (사용자 확인 대기 1건 — 아래)
- 담당: claude (권장 담당은 Codex였으나 묶음 A 지시로 수행)
- 커밋: d28db24 · GitHub Actions run 48396816561 success
- 테스트: python -m pytest -q → 139 passed, 0 skipped, 0 failed (FFmpeg 없는 조건 모의: 109 passed, 30 skipped)
  · compileall OK · git diff --check OK
- 통과 기준 증거:
  1. `tests/test_s02_thumbnail.py`(19개): 조판 3제목 상자 안 / 40자 자동 축소 / 200자 `text_too_long` + N자 통과·N+3자 실패 /
     균형(마지막 줄 ≥ 35%) / 일본어 금칙 / 한국어 문장부호 줄머리 금지 / 강조 스팬 / 이모지 `glyph_missing` /
     잡음 배경 2MB 이하 JPEG / safe_area 경고 / auto_color / (ffmpeg) video_frame 배경 + suggest_frames 12개·25초 /
     한글·공백·괄호 경로 + 같은 이름 `_1` / 성능(1장 < 1.5초, 3안+미리보기 < 6초)
  2. `docs/evidence/S02.md` + `docs/evidence/S02/*.jpg` 6장(640px, 12~43KB), 폰트·제목 기록
  3. `tests/test_s02_mcp.py::test_mcp_make_thumbnail`(실제 MCP 세션, 응답 20KB 이하) — Pretendard 있을 때만 실행
- 구현 메모:
  - 모듈: `studio/thumbnail/{templates,markup,layout,render,frames}.py`, 도구 `make_thumbnail`·`suggest_frames`(즉시형).
  - 템플릿의 `scrim.type: "top"`, `safe_area.avoid_bottom`(short_cover)도 지원. `fill`이 없는 badge(playlist_cafe)는 글자만.
  - 배경을 비우면: 프로젝트가 있으면 원본 30% 지점 프레임, 없으면 어두운 그라디언트.
  - 테스트는 S03의 OFL 테스트 폰트("StudioTest Sans")로 템플릿 폰트를 바꿔 실행 → CI에서도 한글 조판 검사가 돈다.
- 사용자 확인 대기: `docs/evidence/S02/` 6장을 보고 템플릿 디자인 의견
- 다음 단계에 알릴 것: 썸네일 파일은 덮어쓰지 않는다(`_1`, `_2`…). 프로젝트가 있으면 `outputs`에 `thumbnail`로 기록됨.

### S03 — 자막 문서 · ASS/SRT · 폰트 적용 검증 · 미리보기 · 자막 입혀 렌더
- 상태: 완료 (사용자 확인 대기 2건 — 아래)
- 담당: claude
- 커밋: 2106444
- 테스트: python -m pytest -q → 119 passed, 0 skipped, 0 failed (FFmpeg 없는 조건 모의: 90 passed, 29 skipped)
  · compileall OK · git diff --check OK
  · GitHub Actions run 48395720210: ubuntu(FFmpeg·fontconfig) 113 passed / 6 skipped, windows(FFmpeg 없음) 90 passed / 29 skipped
- 통과 기준 증거:
  1. pytest 전체 통과 — 위 수치. S03 테스트: `tests/test_s03_doc.py`(문서·400구간 20KB·가져오기), `test_s03_srt.py`,
     `test_s03_ass.py`(색·비례·전각·줄 순서·시간·넘침·글리프·상자 색 실측), `test_s03_fontcheck.py`(실제 로그 fixture 파서 +
     FFmpeg 정상/`font_fallback`/`glyph_missing`), `test_s03_render.py`(싱크: preview_frames·render_preview_clip(44)·보정 없는 대조군,
     x264 렌더 AAC copy/비AAC 재인코딩, 3초 후 취소 → `.part` 없음, 한글·공백·괄호 경로), `test_s03_mcp.py`(MCP 흐름)
  2. `docs/evidence/S03.md`: 폰트 이름 방식(legacy_family + Bold 채택, full_name 방식은 Arial로 대체됨 — 로그 발췌),
     30분 1080p30(lavfi, 450구간) NVENC 180.5초 speed_x 9.97 / x264 151.7초 speed_x 11.86,
     스타일 3종 미리보기 `docs/evidence/S03/*.jpg`(13~48KB)
  3. MCP 흐름 `tests/test_s03_mcp.py::test_mcp_subtitle_flow`(get_segments → update_segments 영어 40개 → preview_frames
     → render_video → wait_job done). Pretendard가 `fonts/`에 있을 때만 실행(CI skip), 이 PC 통과.
- 결정·실측:
  - 폰트 이름: ASS `Fontname` = legacy family(nameID 1) + Bold 플래그. TTC(batang.ttc #2 Gungsuh) 포함 9종 모두 요청 파일 선택.
  - libass Fontsize = usWinAscent+usWinDescent 높이(em 아님) → Pillow 측정은 환산해서 씀.
  - `BorderStyle 3` 상자는 OutlineColour로 칠해지고 여백 = Outline. BackColour는 상자 그림자.
  - 미리보기/클립 시간 정렬은 방식 (b) `setpts=PTS+T/TB,subtitles=…,setpts=PTS-STARTPTS`.
  - `render`/`render_preview` 작업 params의 `style`에는 템플릿 이름이 아니라 **불러온 스타일 dict 스냅샷**이 들어간다
    (대기 중 템플릿이 바뀌어도 결과 동일, 테스트용 스타일 사용 가능).
  - 검사 심각도: 규칙 위반·`glyph_missing` = 오류(렌더 중단), `line_overflow`·`reading_speed` = 경고(결과에 포함).
  - 템플릿 조정: 하단 여백 7% 기준에 맞춰 `margin_v` 56→84, 48→84, 세로형 480→420.
- 범위 밖 수정(보고): `tests/test_s01_repo_files.py::test_empty_tool_modules_register_nothing`가 "S01 이후 모듈은 도구를 등록하지
  않는다"를 검사해 S03 도구 등록과 충돌. 판정 의도(아직 비어 있는 스텁 모듈은 등록 0개)를 유지한 채 "Intentionally empty in S01"
  표시가 남은 모듈만 검사하도록 좁혔다(다른 판정 완화 없음).
- 테스트 폰트: `tests/fixtures/s03/fonts/` — Pretendard 서브셋을 "StudioTest Sans"/"LatinOnly Test"로 개명(OFL 예약 글꼴명 준수).
- 사용자 확인 대기:
  - `docs/evidence/S03/` 스타일 미리보기 3장의 글자 크기·색 의견
  - 실제 강의 영상으로 30분 렌더(이번 실측은 inbox가 비어 lavfi 합성 영상 사용)
- 다음 단계에 알릴 것:
  - S05가 쓸 공개 함수는 지시문 시그니처 그대로(`build_ass`는 키워드 전용 `settings`/`faces` 추가 인자만 있음).
  - 미리보기용 프레임 추출 시 시간 보정은 `studio.render.burn.aligned_filter(start)` 사용.
  - 폰트 검사 실패는 `burn.raise_on_font_problems(fontcheck.verify_fonts(stderr_lines, faces))`.
  - 자막 문서 쓰기는 `model.modify_doc`(프로젝트 잠금 안에서 읽고-고치고-쓰기).

### S06 — 기존 엔진 연결: long(플레이리스트 무재인코딩) · shorts(숏츠 CLI)
- 상태: 완료 (사용자 확인 대기 1건 — 사용자 PC 실제 저장소 실측)
- 담당: claude
- 커밋: 7ab69b3
- 테스트: python -m pytest -q → 155 passed, 2 skipped(실제 엔진 opt-in: LONG_REPO_PATH/SHORTS_REPO_PATH 없음), 0 failed
  · compileall OK · git diff --check OK · 실제 엔진 clone으로 `-k real` 2 passed
  · GitHub Actions run 48400212371: ubuntu 148 passed / 9 skipped, windows(FFmpeg 없음) 119 passed / 38 skipped
- 통과 기준 증거:
  1. pytest 전체 통과 — 위 수치. `tests/test_s06_engines.py` 16개(가짜 long core·가짜 shorts_cli, `tests/fixtures/s06/`)
  2. `docs/evidence/S06.md`: 공개 저장소 읽기 전용 clone(long cbbcf18 / shorts 4e97303 v0.8.0)으로 실측 —
     SET 2×3회차 예상 225.000 s / 실제 225.021 s, long 검증 `stream_copy_verified`; make_short 45.021 s, SNS 검증 통과
     (High 4.1, 1080x1920, 30fps, BT.709, AAC 48k 2ch)
  3. 실측 후 두 clone `git status --porcelain` 빈 출력
- 구현 메모:
  - `studio/engines/long_bridge.py`: 매번 `spec_from_file_location("long_core", <long>/app/core.py)`로 새로 읽고
    `inspect.signature`로 9개 함수 인자 이름(+`run_concat_copy` 키워드 전용)과 5개 클래스를 확인. 다르면 `engine_failed`
    "long 저장소 버전이 바뀌었습니다(달라진 함수: …)". VERSION·커밋은 `.git/HEAD`(ref·packed-refs)에서 읽음(git 명령 없음).
    취소는 0.5초 감시 스레드가 `threading.Event`를 세움. 출력 이름은 long 기본 이름 + `unique_path`(long은 기존 파일 거부).
  - `studio/engines/shorts_bridge.py`: `[shorts_python, shorts_cli.py, cmd]`, cwd=shorts 저장소, stdin PIPE 유지, stdout JSON Lines,
    stderr는 작업 로그. 작업 시작 시 `version`으로 engine/job_schema 확인. 취소 = `cancel\n` → 10초 대기 → 강제 종료.
    오류 코드: invalid_job→invalid_params, input_not_found→input_not_found, cancelled→cancelled, 그 밖→engine_failed
    (메시지에 `[shorts:<원래 코드>]`). JSON 아닌 stdout 줄은 무시하고 결과에 `contract_warnings`로 남김.
  - `shorts_python`이 비면 `<shorts>/.venv/Scripts/python.exe` → 없으면 Long Studio의 Python(이 경우 numpy 등이 없어 실패할 수 있음).
  - 작업 kind: `playlist`, `shorts_highlights`, `short`, `shorts_batch`. 출력은 exports 날짜 폴더(batch는 그 아래 `shorts/`).
  - `use_nvenc=null` → settings `encoder`(auto면 NVENC 감지 결과).
  - `studio_status`의 엔진 항목: long은 계약까지 확인, shorts는 빠른 응답을 위해 파일 존재만(계약은 작업 시작 때).
- 남은 문제: shorts 작업은 엔진 내부 FFmpeg가 돌므로 Long Studio 워커가 FFmpeg 1개 규칙을 지키려면 엔진 작업도 같은 큐에서
  순차 실행됨(현재 그렇게 동작). shorts 엔진 프로세스는 `ffmpeg._assign_to_job`(내부 함수)으로 워커 Job Object에 묶음.
- 다음 단계에 알릴 것: 엔진 결과의 `engine` 필드(version·commit)로 어떤 엔진 버전이 만들었는지 추적 가능.
- 사용자 확인 대기: 사용자 PC 실제 저장소 경로를 SETTINGS.bat에 넣고 같은 실측(evidence S06 끝 참고)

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
