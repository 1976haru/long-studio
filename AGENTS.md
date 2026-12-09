# AGENTS.md — Long Studio 공통 작업 규칙 (Codex · Claude Code 공용)

이 파일이 **유일한 규칙 원본**입니다. Codex는 이 파일을 자동으로 읽고,
Claude Code는 `CLAUDE.md`가 이 파일을 불러옵니다. 두 에이전트는 같은 규칙을 따릅니다.

## 프로젝트 한 줄 요약
ChatGPT(Codex)·Claude Code가 **로컬 MCP 서버**를 통해 영상 썸네일·자막·폰트·편집·렌더를
지시하는 Windows 도구. 실제 처리는 FFmpeg/Pillow가 하고, CapCut은 마무리 손질용 선택 경로다.

## 작업 시작 전 (매번, 예외 없음)
1. `git pull` 로 최신 main 받기.
2. 읽기: 이 파일 → `docs/PROGRESS.md` → `docs/CONTRACTS.md` → 지시받은 `docs/instructions/S0N_*.md`.
3. `python -m pytest -q` 실행. **이미 실패하는 테스트가 있으면 작업을 시작하지 말고**
   PROGRESS.md의 해당 단계 "막힘"에 기록한 뒤 보고한다.
4. 지시문의 "선행 조건" 단계가 PROGRESS.md에서 `완료`인지 확인한다. 아니면 중단·보고.

## 수정 범위 규칙 (두 에이전트가 번갈아 작업하므로 가장 중요)
- 각 지시문의 **"수정 가능 파일"** 목록 밖은 고치지 않는다.
- `docs/CONTRACTS.md`(스키마·도구 이름·에러 코드)와 `studio/` 공용 모듈
  (`settings.py` `paths.py` `errors.py` `ffmpeg.py` `fonts.py` `projects.py` `jobs/model.py`
  `jobs/queue.py` `jobs/worker.py` `mcp_server.py`)은 **지시문이 명시적으로 허용할 때만** 수정한다.
  필요하면 고치지 말고 PROGRESS.md의 "계약 변경 요청"에 이유와 제안을 적는다.
- 다른 단계의 테스트를 통과시키려고 그 테스트를 고치거나 skip하지 않는다.
- 의존성 추가는 해당 단계 지시문이 허용한 requirements 파일에만, 버전 범위를 고정해서.

## 절대 원칙
1. **MCP 서버의 stdout에는 MCP 프로토콜 외에 한 글자도 쓰지 않는다.** `print` 금지.
   로그는 `data/logs/` 파일과 stderr로만. 하위 프로세스(FFmpeg 등)의 stdout/stderr는 항상
   PIPE 또는 DEVNULL로 받는다(부모 stdout 상속 금지).
2. MCP 도구 호출은 **30초 안에 반환**한다(Codex 기본 도구 제한 60초). 더 걸릴 수 있는 작업은
   전부 작업 큐(job)로 보내고 job_id를 즉시 돌려준다. 예외는 `wait_job` 하나(최대 50초 대기).
3. 원본 파일은 읽기 전용. 덮어쓰기·이동·삭제 금지. 출력은 `data_root`/`exports_root` 아래에만.
4. 입력 경로는 `settings.json`의 `input_roots` 또는 `data_root` 아래만 허용(경로 정책은 `studio/paths.py`).
5. 출력은 `.part` 임시 파일로 만들고 검증 통과 후 `os.replace`로 확정. 실패·취소 시 임시물 정리.
6. FFmpeg는 동시에 1개만(작업 워커가 순차 실행). Python으로 영상 프레임을 대량 디코딩하지 않는다.
7. 한글·공백·괄호가 들어간 Windows 경로에서 동작해야 한다. `pathlib` + 인자 리스트 방식
   `subprocess` 사용, `shell=True` 금지. FFmpeg 필터 안에 절대경로를 넣지 말고
   작업 폴더(cwd) 기준 상대경로를 쓴다(드라이브 문자 `C:` 이스케이프 문제 회피).
8. 도구는 예외를 던지지 않고 `{"ok": false, "code": ..., "message": ..., "hint": ...}`를 반환한다
   (`studio/errors.py`의 공용 래퍼 사용). 메시지는 한국어, 도구 설명(description)은 영어.
9. 도구 응답은 20KB 이하. 긴 목록은 페이지 단위(offset/limit)로 나눈다.
10. 배치 파일(.bat)은 **순수 ASCII 영어로만** 작성(한글 배치 인코딩 깨짐 이력).
11. 무거운 라이브러리(faster-whisper, pycapcut 등)는 함수 안에서 지연 import.
    MCP 서버 시작은 5초 안에 끝나야 한다(Codex 기본 시작 제한 10초).

## 작업 후 필수 검증
```text
python -m pytest -q
python -m compileall -q studio tests
git diff --check
```
- FFmpeg가 필요한 테스트는 `@pytest.mark.ffmpeg`, Windows 전용은 `@pytest.mark.windows`,
  GPU/모델 다운로드가 필요한 테스트는 `@pytest.mark.slow`로 표시한다.
  환경에 해당 도구가 없으면 **skip되어야지 fail하면 안 된다**(Codex 클라우드 대비).
- 지시문의 "통과 기준" 각 항목은 테스트 또는 `docs/evidence/S0N.md`의 실측 기록으로 증명한다.
  "될 것이다"는 증거가 아니다. 실행한 명령과 출력 요약을 남긴다.

## 인수인계 (반드시)
작업을 마치면(완료든 중단이든):
1. `docs/PROGRESS.md`의 해당 단계 칸을 채운다: 상태 / 담당 에이전트 / 커밋 / 테스트 결과 수치 /
   통과 기준별 증거 위치 / 남은 문제 / 다음 단계에 알릴 것.
2. 커밋 메시지 형식: `[S0N][claude] 요약` 또는 `[S0N][codex] 요약`.
3. **push까지 완료**한다. 로컬에만 남은 작업은 다음 에이전트가 볼 수 없다.

## 하지 말 것
- 지시문에 없는 기능 추가, 리팩터링, 폴더 구조 변경.
- 실패를 숨기는 넓은 `except: pass`. 잡은 예외는 반드시 로그와 에러 코드로 남긴다.
- 테스트를 통과시키기 위한 판정 기준 완화.
- CapCut 프로젝트(초안) 폴더에 쓰기 — S07의 기능 플래그가 켜진 경우만 예외.
- 사용자 PC 설정(레지스트리·폰트 설치·config.toml) 자동 변경 — 사용자가 직접 실행하는 .bat로만.
