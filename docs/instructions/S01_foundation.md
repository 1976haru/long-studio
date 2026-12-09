# 지시문 S01 — 뼈대: 설정 · 경로 정책 · 폰트 색인 · 프로젝트 · 작업 큐 · 워커 · MCP 서버

- 권장 담당: **Claude Code** (Windows 프로세스·stdio 처리가 까다로움)
- 선행 조건: 저장소에 키트(`AGENTS.md`, `CLAUDE.md`, `docs/`)가 커밋되어 있음
- 브랜치: `main`

## 이 단계의 성격
이후 7단계가 전부 이 위에 올라간다. 기능보다 **계약을 정확히 지키는 것**이 목표다.
`docs/CONTRACTS.md`의 스키마·도구 이름·에러 코드·폴더 구조를 그대로 구현한다.
CONTRACTS와 실제 구현이 충돌할 이유가 생기면(예: 라이브러리 제약) 구현을 맞추지 말고 멈추고 보고한다.

## 수정 가능 파일
- 이 단계는 저장소 대부분을 **새로 만든다**. `AGENTS.md` `CLAUDE.md` `README_START_HERE.md` `docs/MASTER_PLAN.md`
  `docs/instructions/*`는 수정 금지. `docs/PROGRESS.md`는 S01 칸과 요약표 S01 줄만.
- `docs/CONTRACTS.md`는 오타·명백한 모순 수정만 허용(수정 시 PROGRESS의 계약 변경 요청에 기록).

## 만들 구조
```text
long-studio/
  README.md  VERSION(0.1.0)  .gitignore  pytest.ini
  requirements.txt  requirements-dev.txt  requirements-stt.txt  requirements-capcut.txt
  settings.example.json
  INSTALL.bat  INSTALL_STT.bat  MCP_CONFIG.bat  START_WORKER.bat  STOP_WORKER.bat
  SETTINGS.bat  OPEN_DATA.bat  CHECK_BEFORE_PUSH.bat
  .github/workflows/tests.yml
  docs/evidence/S01.md
  fonts/README.md        inbox/.keep
  templates/thumbnail/lesson_basic.json  playlist_cafe.json  short_cover.json
  templates/subtitle/lesson_ko_en.json  lesson_ko_roman_en.json  short_vertical_ko_en.json
  studio/
    __init__.py            (__version__ = VERSION 파일 값)
    settings.py  paths.py  errors.py  ffmpeg.py  fonts.py  projects.py
    mcp_server.py  mcp_config.py  selfcheck.py  logging_setup.py
    jobs/__init__.py  registry.py  model.py  queue.py  worker.py
         handlers_core.py
         handlers_render.py handlers_stt.py handlers_edit.py handlers_engines.py handlers_capcut.py  (빈 파일)
    tools/__init__.py  core_tools.py
          thumbnail_tools.py subtitle_tools.py render_tools.py stt_tools.py edit_tools.py engine_tools.py capcut_tools.py  (빈 register)
    thumbnail/__init__.py  subtitles/__init__.py  render/__init__.py  stt/__init__.py
    edit/__init__.py  engines/__init__.py  capcut/__init__.py          (빈 패키지)
  tests/conftest.py  tests/test_s01_*.py
```
빈 모듈은 `def register(mcp): pass` 또는 빈 파일로 둔다. **이후 단계가 자기 파일만 채우게 하기 위함**이다.
`.gitignore`: `.venv/ data/ settings.json __pycache__/ *.part* mcp_config.txt`

## 파트 A — 설정 · 경로 · 에러 · 로그
1. `settings.py`: CONTRACTS §1의 `settings.v1`. 없는 키는 기본값으로 채우고, 모르는 키는 보존.
   저장소 루트는 `Path(__file__).resolve().parents[1]`로 구한다(**현재 작업 폴더에 의존 금지** —
   Claude Code는 cwd를 지정하지 않고 서버를 띄운다). 상대경로 설정값은 저장소 루트 기준.
   `data_root`, `exports_root`, `jobs/`, `projects/`, `logs/`, `cache/`, `inbox/`를 시작 시 생성.
   환경변수 `LONG_STUDIO_SETTINGS`가 있으면 그 경로의 설정 파일을 쓴다(테스트 격리용. 워커는 환경변수를 상속받으므로
   테스트가 띄운 워커도 같은 격리 설정을 쓴다).
2. `paths.py`: CONTRACTS §1 경로 정책 함수 4개. `path_not_allowed`의 hint는
   `SETTINGS.bat을 열어 input_roots에 "D:/강의" 처럼 폴더를 추가하세요` 형태로 구체적으로.
   대소문자·`..`·심볼릭 링크를 `resolve()` 후 비교해 우회를 막는다.
3. `errors.py`: `StudioError(code, message, hint="")`, `Cancelled`, 그리고 `@tool_safe` 데코레이터:
   - `StudioError` → 실패 dict, 그 외 예외 → `internal_error`(hint에 로그 파일 경로), 둘 다 로그 기록
   - 응답을 JSON 직렬화해 20KB 초과 시 가장 긴 리스트를 잘라 `"truncated": true` 추가
   - `functools.wraps`로 원래 함수의 시그니처·타입 힌트·docstring을 보존(FastMCP가 함수 시그니처로 인자 스키마를 만든다).
     이미지 콘텐츠를 함께 반환하는 도구(S02·S03)를 위해 dict 외 반환값(SDK의 이미지 타입·리스트)은 그대로 통과시킨다.
4. `logging_setup.py`: `data/logs/server.log`, `worker.log` (RotatingFileHandler 5MB×3, UTF-8) +
   stderr(WARNING 이상). **stdout 핸들러 절대 금지.**

## 파트 B — FFmpeg (`ffmpeg.py`)
1. 탐색 순서는 `long/app/tooling.py`의 `discover_ffmpeg`와 같게 이식(복사 후 출처 주석):
   설정값 → `<repo>/bin` → PATH → `%LOCALAPPDATA%\Microsoft\WinGet\Packages\*FFmpeg*\**\bin` →
   `C:\ProgramData\chocolatey\bin` → `C:\ffmpeg\bin`. ffprobe가 같은 폴더에 있어야 유효. 찾으면 설정에 기록.
2. `probe(path) -> dict`: CONTRACTS §3 `probe` 형식. ffprobe `-of json`, 15초 타임아웃.
3. `detect_nvenc() -> bool`: `-f lavfi -i color=c=black:s=256x256:d=0.2 -c:v h264_nvenc -f null -` 성공 여부.
   결과는 `cache/ffmpeg.json`에 FFmpeg 경로·수정시각과 함께 캐시.
4. `parse_progress(lines)`: `-progress pipe:1`의 `out_time_us`/`out_time_ms`/`progress=end` 파싱.
   (`out_time_ms`는 실제로 마이크로초 단위인 FFmpeg 버전이 있으니 `out_time_us` 우선)
5. Windows에서 모든 하위 프로세스는 `creationflags=CREATE_NO_WINDOW`, stdout/stderr는 PIPE,
   stdin은 PIPE(취소용) 또는 DEVNULL. stderr는 별도 스레드로 읽어 교착 방지.
   종료는 `terminate()` → 5초 대기 → `kill()` (`long/app/core.py`의 `_terminate_process` 참고).

## 파트 C — 폰트 색인 (`fonts.py`, fontTools)
1. 대상: `font_dirs` + (`include_system_fonts`면) `C:\Windows\Fonts`, `%LOCALAPPDATA%\Microsoft\Windows\Fonts`.
   확장자 `.ttf .otf .ttc .otc`. TTC/OTC는 글꼴마다 `index` 구분.
2. 글꼴마다 기록: `path, index, family`(nameID 16 없으면 1, 영어 0x0409 우선), `aliases`(다른 언어 이름들 —
   예: "나눔고딕"), `subfamily`, `legacy_family`(nameID 1), `full_name`(nameID 4), `ps_name`(nameID 6),
   `weight`(OS/2 usWeightClass), `italic`, `coverage`(cmap에 U+AC00→`ko`, U+3042→`ja`, U+0041→`latin`), `source`(`repo`|`system`).
3. 캐시 `cache/fonts.json`: 경로+수정시각+크기가 같으면 재해석하지 않음. 깨진 폰트는 건너뛰고 로그.
4. `resolve(font, weight="Regular", italic=False) -> FontFace`: 패밀리 또는 별칭을 대소문자 무시로 매칭,
   굵기 이름(Thin=100 … Black=900)과 가장 가까운 글꼴. 차이가 100 초과면 warning 문자열 동반.
   없으면 `font_not_found` + 이름이 비슷한 후보 3개(difflib).
5. 저장소 `fonts/` 글꼴이 시스템 글꼴보다 우선.
6. `fonts/README.md`: 권장 폰트(Pretendard, Noto Sans KR, Noto Sans JP, Noto Serif KR, 나눔명조 — 모두 OFL)와
   "TTF/OTF를 이 폴더에 넣으면 끝, 시스템 설치 불필요" 안내. 폰트 파일 자체는 커밋하지 않음(`.gitignore`에 `fonts/*.ttf` 등).

## 파트 D — 프로젝트 (`projects.py`)
CONTRACTS §3 그대로. `create`(원본 probe 포함), `get`(transcript/subtitle/edl 파일 존재 여부와
자막 구간 수를 덧붙여 반환), `list`(최신순 페이지), `update`(허용 필드만), `add_output`.
`project.json` 쓰기는 파일 잠금(`project.lock`, 2초 재시도)으로 MCP 서버와 워커의 동시 쓰기를 막는다.

## 파트 E — 작업 큐 · 워커 (`jobs/`)
1. `model.py`: CONTRACTS §4 `job.v1`, 원자적 저장/읽기. ID: `YYYYMMDD-HHMMSS-<kind>-<4hex>`.
2. `registry.py`: `@job_handler(kind)`, `JobContext`(CONTRACTS §4 항목 전부). `run_ffmpeg`는 진행률을
   `expected_duration` 대비로 계산해 `progress_range` 구간에 매핑하고, 0.5초마다 취소 파일을 확인한다.
   `ctx.workdir`는 `jobs/work/<id>/`, 성공 시 삭제·실패 시 보존(디버깅용, 최근 5개만 유지).
3. `queue.py`: `enqueue(kind, params, project_id=None)` → 파일 생성 후 `ensure_worker()`;
   `get`, `list`, `cancel`(cancel 파일 생성, queued면 워커가 집어가기 전에 바로 `cancelled` 처리 가능),
   `wait(job_id, timeout)`(0.5초 간격 폴링, 최대 50초).
4. `worker.py` — **가장 중요**:
   - 단일 실행: `worker.lock`을 Windows `msvcrt.locking` / POSIX `fcntl.flock`로 비차단 잠금. 실패하면 조용히 종료.
   - 1초마다 `worker.json`에 `{pid, started_at, heartbeat_at, version, current_job, detached_mode}` 기록.
     살아 있음 판정 = heartbeat가 10초 이내.
   - 시작 시 `running` 상태로 남은 작업 → `interrupted`, 해당 workdir와 기록된 임시 파일 삭제.
   - 대기열에서 `created_at` 가장 오래된 `queued` 작업을 하나씩 실행. 작업 중 `prevent_sleep`(long의
     `SetThreadExecutionState` 방식 이식). 처리기 예외는 `failed` + error 기록, `Cancelled`는 `cancelled`.
   - 60분 동안 할 일이 없으면 종료(다음 enqueue 때 다시 뜸).
   - `--foreground`(콘솔 로그 표시), `--stop`(현재 작업 끝나면 종료), `--stop --now`(현재 작업 취소 후 종료).
5. `ensure_worker()`: 살아 있지 않으면 워커를 **분리 실행**한다.
   - Windows: `sys.executable`과 같은 폴더의 `pythonw.exe`(없으면 `python.exe`)로 `-m studio.worker`,
     `creationflags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB`,
     stdin/stdout/stderr 모두 `DEVNULL`, `close_fds=True`.
     클라이언트(Codex 등)가 작업 객체(Job Object)로 하위 프로세스를 묶어 두면 `CREATE_BREAKAWAY_FROM_JOB`이
     거부될 수 있다(OSError). 그때는 플래그 없이 재시도하고 `detached_mode: "attached"`로 기록,
     `studio_status`에 "클라이언트를 닫으면 작업이 멈출 수 있음 — START_WORKER.bat 사용 권장" 경고를 띄운다.
   - POSIX(테스트용): `start_new_session=True`.
   - 5초 안에 heartbeat가 안 생기면 `worker_unavailable`(작업은 queued로 남김, hint: START_WORKER.bat).
6. `handlers_core.py`: `selftest` 처리기. params `{"duration": 2, "encoder": "auto"}`(duration 1~120).
   lavfi `testsrc2=size=1280x720:rate=30` + `sine=frequency=440` → H.264(설정 인코더) + AAC →
   `.part.mp4` → probe 검증(길이 ±0.1초, h264, aac) → `exports_root/<날짜>/selftest_<시각>.mp4`.

## 파트 F — MCP 서버 (`mcp_server.py`)
1. 공식 `mcp` 파이썬 SDK의 `FastMCP` 사용(설치된 버전의 README로 API 확인 후 작성, 버전 `==` 고정).
   서버 이름 `long_studio`, 전송 stdio. `instructions`에 서버 운영 요약(아래)을 넣는다:
   ```text
   Long Studio edits videos on the user's Windows PC. Long tasks return job_id: poll with wait_job.
   Paths must be inside allowed folders (see studio_status.input_roots). Work per project:
   create_project -> (S04 transcribe) -> get_segments/update_segments in pages of 40 -> build/preview -> render.
   Never invent file paths; ask the user or use probe_media. Reply to the user in Korean.
   ```
   (S08에서 최종 다듬음)
2. 시작 시: 로그 설정 → 설정 로드 → `studio.tools`의 모든 모듈 `register(mcp)` → `mcp.run()`.
   폰트 색인·NVENC 감지·워커 기동은 시작 시 하지 않는다(첫 사용 때 지연 수행). **시작 5초 이내.**
3. 도구 모듈 확장 지점: 각 `studio/tools/<module>.py`는 `register(mcp)`와 선택적으로 `status() -> dict`를 가진다.
   `studio_status`는 모든 모듈의 `status()`를 모아 `modules.<모듈이름>`에 담는다(예외는 그 모듈 항목에 error로).
   이렇게 해서 이후 단계가 `core_tools.py`를 고치지 않고도 상태 정보를 추가할 수 있게 한다.
   `implemented` 필드에는 도구를 1개 이상 등록한 모듈 이름 목록.
4. `core_tools.py`: CONTRACTS §10의 S01 도구 13개(`studio_status`, `list_fonts`, `list_templates`, `probe_media`,
   `create_project`, `get_project`, `list_projects`, `update_project`, `job_status`, `list_jobs`, `cancel_job`,
   `wait_job`, `run_selftest`). 모두 `@tool_safe`. description은 영어 1~3문장 + 인자 예시.
5. `mcp_config.py` + `MCP_CONFIG.bat`: 실제 절대경로로 아래 두 개를 출력하고 `mcp_config.txt`에도 저장 후 메모장으로 연다.
   ```toml
   [mcp_servers.long_studio]
   command = "C:\\long-studio\\.venv\\Scripts\\python.exe"
   args = ["-m", "studio.mcp_server"]
   cwd = "C:\\long-studio"
   startup_timeout_sec = 30
   tool_timeout_sec = 120
   ```
   ```text
   claude mcp add long-studio --scope user -- "C:\long-studio\.venv\Scripts\python.exe" -m studio.mcp_server
   ```
   설명 문구: "Codex: %USERPROFILE%\.codex\config.toml 에 붙여넣고 Codex 재시작".
   **config.toml을 자동으로 수정하지 않는다.**

## 파트 G — 기본 템플릿 데이터
CONTRACTS §7·§8 예시를 바탕으로 만든다. 세로형은 1080×1920 기준으로 크기·여백을 다시 잡는다.
- 썸네일: `lesson_basic`(강의, 왼쪽 문구·오른쪽 인물 프레임), `playlist_cafe`(감성 사진, 얇은 세리프 Noto Serif KR,
  왼쪽 1/3 문구, 하단 작은 브랜드 줄), `short_cover`(1080×1920, 상단 1/3 큰 문구).
- 자막: `lesson_ko_en`, `lesson_ko_roman_en`(로마자 줄 포함), `short_vertical_ko_en`(세로, 화면 하단 25% 위치, 글자 크게).
`list_templates`는 `templates/<kind>/*.json`의 `name`·`description`을 읽는다. 스키마가 틀린 파일은 목록에 `error`로 표시.

## 파트 H — 설치 · 배치 파일 (전부 순수 ASCII 영어)
- `INSTALL.bat`: `py -3.12` 없으면 `py -3.13` → `.venv` 생성 → `pip install -r requirements.txt -r requirements-dev.txt`
  → `python -m studio.selfcheck` → pause. 실패 시 원인 한 줄과 함께 종료 코드 1.
- `INSTALL_STT.bat`: `pip install -r requirements-stt.txt`(내용은 S04가 채움. 지금은 주석만).
- `START_WORKER.bat`(`--foreground`), `STOP_WORKER.bat`(`--stop`), `SETTINGS.bat`(없으면 예시 복사 후 메모장),
  `OPEN_DATA.bat`(탐색기), `CHECK_BEFORE_PUSH.bat`(pytest + compileall + `git diff --check`).
- `selfcheck.py`: Python 버전, 패키지, FFmpeg·ffprobe 경로와 버전, NVENC, 폰트 수(저장소/시스템, 한글 지원 수),
  폴더 쓰기 권한, 설정 유효성 → 항목별 OK/FAIL 한국어 출력(콘솔용이므로 print 허용 — MCP 서버와 무관).
- `requirements.txt`: `mcp`, `pillow`, `fonttools`. `requirements-dev.txt`: `pytest`, `pytest-timeout`.
  **설치 후 실제 설치된 버전으로 `==` 고정.**
- CI(`tests.yml`): ubuntu(파이썬 3.12, `apt install ffmpeg fonts-noto-cjk`) + windows-latest(FFmpeg 없이, ffmpeg 테스트 skip).

## 파트 I — 테스트 (`tests/test_s01_*.py`)
`conftest.py`: 임시 `data_root`·`input_roots`를 쓰는 격리 설정 fixture, FFmpeg 유무 감지 → 마커 skip,
lavfi로 테스트 영상 만드는 `make_test_video(path, seconds, size)` fixture(한글·공백·괄호 경로 포함).
1. 설정: 기본값 채움, 모르는 키 보존, 상대경로 해석, cwd를 바꿔도 같은 결과.
2. 경로: 허용/거부, `..` 우회 거부, `unique_path` 번호 붙임, `safe_name` 한글 유지.
3. `@tool_safe`: StudioError → 실패 dict, 일반 예외 → internal_error, 20KB 절단.
4. 폰트: 색인·캐시 재사용(두 번째 스캔 0.5초 이내), resolve 별칭 매칭, 없는 폰트 후보 제시.
5. 프로젝트: 생성·조회·수정·동시 쓰기 잠금.
6. 큐·워커(ffmpeg): selftest 완료 / 60초 selftest 2초 후 취소 → 5초 안에 `cancelled`, `.part` 없음 /
   실행 중 워커 강제 종료 → 재기동 후 `interrupted`, workdir 삭제 / 워커 2개 동시 기동 시 1개만 생존.
7. **MCP 통합**: SDK의 stdio 클라이언트로 `python -m studio.mcp_server`를 띄워 initialize → tools/list → `studio_status` 호출.
   initialize 응답까지 5초 이내, S01 도구 13개가 **모두 포함**(이후 단계가 도구를 추가해도 깨지지 않게 '포함' 검사.
   각 단계는 자기 도구가 목록에 있는지를 자기 테스트에서 확인한다). stdout에 다른 글자가 섞이면 클라이언트가 실패하므로 그 자체가 순도 검증.
8. stdout 순도: 모든 S01 도구 함수를 `capsys`로 감싸 호출 → stdout 빈 문자열.

## 통과 기준 (전부 증거 필요)
1. 깨끗한 클론에서 `INSTALL.bat` 성공, `selfcheck` 전 항목 OK — `docs/evidence/S01.md`에 출력 요약.
2. `pytest -q` 전부 통과(이 PC에서 skip 0개가 목표, skip이 있으면 이유 기록).
3. MCP 통합 테스트 통과 + 서버 시작 시간 실측값 기록.
4. selftest: `run_selftest` → `wait_job` → `done`까지 30초 이내, 출력 MP4 검증 통과.
5. 취소·중단 복구·단일 워커 테스트 통과.
6. **분리 실행 실측(Windows)**: MCP 클라이언트로 60초 selftest 시작 → 3초 후 MCP 서버 프로세스 강제 종료 →
   작업이 `done`으로 끝나는지. `detached_mode` 값과 함께 evidence에 기록. 실패(attached)면 막힘이 아니라
   "START_WORKER.bat 필요"로 기록하고 진행.
7. 한글·공백·괄호 경로(`inbox/테스트 폴더/강의 (1).mp4`)로 `probe_media`·`create_project` 성공.

## 하지 말 것
- S02~S07 기능 구현(빈 모듈만). 썸네일 렌더·자막·STT 코드 금지.
- `long`·`shorts` 저장소 import(S06 몫). FFmpeg 탐색 로직은 복사·이식만.
- 사용자 `config.toml`, 레지스트리, 시스템 폰트 폴더 쓰기.
- MCP 서버 시작 시 무거운 작업(폰트 전체 스캔, NVENC 감지, 워커 기동).

## 끝나면 사용자에게 출력할 것 (3줄 이내)
1. `MCP_CONFIG.bat` 실행 → Codex `config.toml`에 붙여넣고 재시작 → "long_studio 도구로 studio_status 보여줘"
2. `fonts\`에 Pretendard 등 폰트 넣기
3. `studio_status`의 `detached_mode`가 `attached`면 앞으로 `START_WORKER.bat`을 먼저 켜 둘 것
