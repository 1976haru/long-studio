# 지시문 S06 — 기존 엔진 연결: long(플레이리스트 연결) · shorts(숏츠)

- 권장 담당: **Codex** (정해진 계약을 감싸는 일. 가짜 엔진으로 테스트 가능)
- 선행 조건: S01 `완료`
- 브랜치: `main` (병렬이면 `s06-engines`)

## 목표
이미 검증된 두 엔진을 **코드 수정 없이** MCP 도구로 부른다.
- `long`(github.com/1976haru/long): SET MP4를 회차/시간 기준으로 무재인코딩(`-c copy`) 연결
- `shorts`(github.com/1976haru/shorts): `shorts_cli.py`의 `shorts_job.v1`/`shorts_batch.v1` 계약(그 저장소의 `docs/CLI.md`)

## 수정 가능 파일
- 새로 작성: `studio/engines/` 아래(`long_bridge.py shorts_bridge.py`), `studio/tools/engine_tools.py`,
  `studio/jobs/handlers_engines.py`, `tests/test_s06_*.py`, `tests/fixtures/s06/*`, `docs/evidence/S06.md`
- `long`·`shorts` 저장소는 **읽기만**. 그 저장소 파일 수정·복사 금지(아래 import 방식 외).
- 그 외 수정 금지.

## 파트 A — long 연결 (`long_bridge.py`)
1. 설정 `long_repo_path`의 `app/core.py`를 `importlib.util.spec_from_file_location("long_core", ...)`로 불러온다
   (표준 라이브러리만 쓰는 모듈이라 이 방식으로 충분. `sys.path` 조작·`app` 패키지 import 금지 — 이름 충돌 방지).
2. **계약 확인**(불러올 때마다): 아래 이름과 인자 이름이 `inspect.signature`로 일치해야 한다. 다르면
   `engine_failed` + "long 저장소 버전이 바뀌었습니다(달라진 함수: …)".
   ```text
   probe_video(path, ffprobe)               strict_copy_compatibility(infos)
   build_round_plan(infos, rounds)          build_time_plan(infos, target)
   target_seconds(hours, minutes)           enough_disk_space(output_dir, expected_size)
   default_output_name_rounds(input_path, rounds)   default_output_name_time(input_path, hours, minutes)
   run_concat_copy(*, ffmpeg, ffprobe, infos, plan, output, cancel_event, progress_cb)
   classes: VideoInfo, BuildPlan, BuildResult, BuildError, BuildCancelled
   ```
3. 결과마다 long의 `VERSION` 파일 값과 커밋(`.git/HEAD` → ref 파일 읽기, git 명령 호출 금지)을 기록.
4. `plan_playlist(sets, mode, rounds, hours, minutes)`(즉시형): 각 SET probe(최대 50개) → 호환성 → 계획 →
   예상 길이(`HH:MM:SS`)·예상 용량·디스크 여유·기본 출력 이름. `mode`: `rounds`(1~100) | `time`(최대 12시간).
   `time` 모드면 "마지막 SET이 중간에서 끊길 수 있음" warning(long README의 규칙 그대로).
5. `build_playlist`(작업형 `playlist`): 같은 계산 후 `run_concat_copy` 호출.
   - 취소: `threading.Event`를 만들어 넘기고, 별도 스레드가 0.5초마다 `ctx` 취소 요청을 확인해 `set()`.
     (`progress_cb` 안에서 예외를 던지지 말 것 — long의 정리 코드가 건너뛰어질 수 있음)
   - `progress_cb(value, text)` → `ctx.progress`.
   - 출력: `exports_root/<날짜>/`(또는 프로젝트 `out/`)에 `paths.unique_path`로 정한 이름. long은 이미 있는 파일이면
     오류를 내므로 반드시 새 이름을 넘긴다.
   - `BuildError` → `engine_failed`(메시지 그대로), `BuildCancelled` → `cancelled`.

## 파트 B — shorts 연결 (`shorts_bridge.py`)
1. 실행: `[shorts_python, <shorts_repo>/shorts_cli.py, <명령>, ...]`, `cwd=shorts_repo`, stdout PIPE(줄 단위 JSON Lines),
   stderr는 작업 로그로, stdin PIPE(취소 시 `"cancel\n"` 전송 후 10초 대기, 안 끝나면 종료). Windows 콘솔창 숨김.
2. 시작 전 `version` 명령으로 `{"engine":"shorts","job_schema":"shorts_job.v1"}` 확인. 다르면 `engine_failed`.
3. 이벤트 처리: `progress` → `ctx.progress`, `result`/`batch_result` → 결과, `error` → 코드 매핑
   (`invalid_job`→`invalid_params`, `input_not_found`→`input_not_found`, 그 외 →`engine_failed`, 원래 코드는 message에 포함).
   JSON이 아닌 줄이 stdout에 오면 로그에 남기고 무시(계약 위반 warning).
4. 작업 JSON은 workdir에 만들고 경로는 전부 절대경로. `output`은 이 프로그램이 정한 경로(`exports_root` 또는 프로젝트 `out/`).
   `use_nvenc`가 null이면 설정 `encoder`(`auto`면 NVENC 감지 결과)를 따른다.
5. 작업형 3개: 도구 `shorts_highlights` → kind `shorts_highlights`(`analyze`),
   도구 `make_short` → kind `short`(`render`), 도구 `make_shorts_batch` → kind `shorts_batch`(`batch`).
   도구 인자는 CONTRACTS §10과 shorts의 `docs/CLI.md` 스키마 그대로(입력 경로는 경로 정책 통과 필수).

## 파트 C — 도구·상태 (`engine_tools.py`)
CONTRACTS §10의 S06 도구 5개. `status()`: 두 엔진의 경로 설정 여부·발견 여부·버전·계약 확인 결과.
설정이 비어 있으면 `engine_not_configured` + hint("SETTINGS.bat에서 long_repo_path를 C:/.../long 처럼 지정").

## 파트 D — 테스트 (`tests/test_s06_*.py`)
실제 저장소 없이 돌아가야 한다.
1. 가짜 long: 테스트가 임시 폴더에 `app/core.py`를 만든다(같은 이름·인자, 내부는 FFmpeg concat 또는 파일 복사로 단순 구현).
   계획·연결·진행률·취소·`BuildError` 매핑 확인. 인자 이름을 하나 바꾼 가짜 → 계약 불일치 오류.
2. 가짜 shorts: 임시 `shorts_cli.py`가 JSON Lines를 출력(진행·결과·오류·비JSON 줄 섞기·stdin cancel 처리).
3. (slow) 환경변수 `LONG_REPO_PATH`, `SHORTS_REPO_PATH`가 있으면 실제 엔진으로 짧은 통합 실행.

## 통과 기준
1. `pytest -q` 전체 통과.
2. `docs/evidence/S06.md` 실측(사용자 PC, 실제 저장소):
   - SET 2개 × 3회차 `build_playlist` → 길이가 `plan_playlist` 예상과 ±0.5초, 출력이 stream copy(재인코딩 없음)임을 long의 검증 결과로 확인
   - `make_short` 1개 → shorts의 SNS 호환 검증 통과 결과
3. long·shorts 저장소 `git status` 깨끗함(수정 0).

## 하지 말 것
- long·shorts 코드를 이 저장소로 복사하거나 수정.
- long 경로에 재인코딩 옵션 추가.

## 끝나면 사용자에게 출력할 것
1. `SETTINGS.bat`에서 `long_repo_path`, `shorts_repo_path` 지정
2. Codex에서: "D:\SET 폴더의 SET 2개로 10회차 플레이리스트 예상 길이 보여주고 만들어줘"
