# 지시문 S08 — 통합·스트레스 테스트 · LLM 운영 지침 · 사용 설명서 · v1.0

- 권장 담당: **Claude Code**
- 선행 조건: S01~S07 모두 `완료` (S07 초안 기능은 `unsupported`여도 완료로 봄)
- 브랜치: `main`

## 목표
각 단계가 따로는 되는데 이어 붙이면 깨지는 곳을 찾아 고치고, ChatGPT(Codex)/Claude Code가
**사람처럼 순서를 지켜** 도구를 쓰게 만드는 운영 지침을 완성한다. 끝나면 v1.0.

## 수정 가능 파일
- 새로 작성: `tests/test_s08_*.py`, `tests/e2e/*`, `docs/USAGE_KO.md`, `docs/AGENT_PLAYBOOK.md`, `docs/evidence/S08.md`, `CHANGELOG.md`
- 수정 허용: `studio/mcp_server.py`의 `instructions` 문자열, `README.md`, `VERSION`(1.0.0)
- **버그 수정**: 통합 중 발견한 버그는 해당 모듈을 고쳐도 된다. 단, 고칠 때마다 ① 재현 테스트를 먼저 추가하고
  ② 그 모듈 단계의 기존 테스트가 모두 통과하며 ③ PROGRESS의 S08 기록에 "어느 단계 파일, 왜"를 남긴다.
  CONTRACTS의 도구 이름·스키마는 바꾸지 않는다.

## 파트 A — 끝까지 흐름 테스트 (MCP 클라이언트로, `tests/e2e/`)
S01 통합 테스트처럼 SDK stdio 클라이언트로 서버를 띄워 **도구 호출만으로** 진행한다. 음성인식은
`LONG_STUDIO_STT_FAKE`(S04)로 고정 transcript를 쓴다.
1. 강의 흐름: `create_project`(lavfi 90초 영상, 한글 경로) → `transcribe` → `wait_job` → `get_segments` 페이지 순회 →
   `update_segments`(영어 채우기, 40개씩) → `romanize` → `update_project(subtitle_languages=["ko","roman","en"])` →
   `validate_subtitles` → `preview_frames` → `render_video` → `wait_job` → 출력 MP4·SRT·폰트 검사 확인.
2. 편집 흐름: `suggest_cuts` → `set_edit_plan` → `render_edit` → 편집본 SRT 시간 확인.
3. 썸네일: `suggest_frames` → `make_thumbnail(variants=3, background=video_frame)`.
4. 키트: `export_capcut_kit` 파일 구성.
5. 엔진: 가짜 long/shorts로 `plan_playlist` → `build_playlist`, `make_short`.

## 파트 B — 스트레스·회복
1. 작업 5개 연속 등록 → 2번째 취소 → 나머지 순서대로 완료, FFmpeg 동시 1개(워커 로그로 확인).
2. 렌더 중 워커 강제 종료 → 다음 등록 때 새 워커 → 이전 작업 `interrupted`, 임시물 없음.
3. MCP 서버 2개 동시 실행(Codex + Claude Code 상황) → 워커 1개 공유, 작업 파일 손상 없음, 프로젝트 동시 수정 시 `revision` 일관.
4. 500구간 자막 문서로 전체 페이지 순회·수정, 응답 크기 전부 20KB 이하.
5. 한글·공백·괄호·긴 경로(200자 근처) 전 흐름.
6. 잘못된 입력 모음(없는 파일·허용 밖 경로·없는 폰트·깨진 SRT·0초 구간·거꾸로 된 keep) → 전부 정해진 에러 코드, `internal_error` 0건.
7. 모든 도구 응답 시간: 즉시형 30초 이내(`wait_job` 제외) — 도구별 최대치를 evidence에 표로.

## 파트 C — LLM 운영 지침
1. `docs/AGENT_PLAYBOOK.md`(사람이 읽는 상세판)와 `mcp_server.py`의 `instructions`(요약판, 3,000자 이내, 영어)를 같은 내용으로.
   포함할 것:
   - 시작: `studio_status`로 상태 확인, 허용 폴더 밖 파일이면 사용자에게 폴더 추가 요청(임의 경로 추측 금지)
   - 유형별 순서: 강의(음성인식 → 교정 → 번역 → 로마자 → 검사 → 미리보기 → **사용자 확인** → 렌더),
     편집(컷 후보 → 사용자 확인 → 계획 저장 → 60초 미리보기 → 본 렌더), 플레이리스트(`plan_playlist` 먼저 보여주고 확인 후 `build_playlist`),
     썸네일(프레임 후보 → 문구 2~3안 제안 → 생성 → 미리보기 이미지 보여주기)
   - 자막 작업은 반드시 `get_segments` 40개 단위, 고친 것만 `update_segments`로 보낸다. 시간은 꼭 필요할 때만 바꾼다.
   - 번역 지침(강의 채널): 자연스러운 영어, 문법 포인트가 되는 한국어 어미·조사는 `key` 구간으로 따로 설명,
     존댓말 차이는 번역에 드러나게(예: "Please …" vs 반말). 한 줄 영어 42자 안팎.
   - 오래 걸리는 작업은 `wait_job`을 반복 호출하며 진행률을 짧게 보고. 실패하면 `message`·`hint`를 그대로 사용자에게.
   - 덮어쓰기·초안 쓰기 같은 되돌리기 어려운 일은 실행 전에 사용자에게 한 줄로 확인.
   - 사용자에게는 한국어로 답한다.
2. 지침 효과 확인: 실제 Codex(또는 Claude Code)에서 아래 3개 요청을 그대로 해 보고 대화 요약을 evidence에(사용자와 함께):
   - "inbox의 lesson01.mp4로 한국어+영어 자막 영상 만들어줘. 폰트는 Pretendard Bold."
   - "같은 영상에서 무음 1초 넘는 곳 잘라서 다시 만들어줘. 로고는 오른쪽 위."
   - "썸네일 3안 만들어줘. 문구는 네가 제안해."

## 파트 D — 문서
1. `docs/USAGE_KO.md`: 설치 → 폰트 넣기 → Codex·Claude Code 연결 → 영상 유형별 말하는 예시(위 3개 + 플레이리스트·숏츠·CapCut 키트) →
   자주 나는 문제(FFmpeg 못 찾음, `path_not_allowed`, 폰트 미적용 `font_fallback`, 워커 안 뜸·`attached`, GPU 음성인식 오류, CapCut 초안 `blocked`).
2. `README.md`: 한 화면 요약 + USAGE 링크. `CHANGELOG.md`: 단계별 요약. `VERSION` → `1.0.0`.

## 통과 기준
1. `pytest -q` 전체 통과(e2e 포함).
2. 파트 B 7개 항목 결과표가 `docs/evidence/S08.md`에.
3. MASTER_PLAN "완료 정의" 4개 항목 각각에 증거 링크.
4. **장시간 분리 실행(Windows 실측)**: 30분 원본 렌더를 Codex에서 시작한 뒤 Codex를 완전히 종료 → 렌더 완료 →
   Codex 재시작 후 `list_jobs`로 `done` 확인. (`attached` 환경이면 `START_WORKER.bat`을 켠 상태로 같은 실험)

## 하지 말 것
- 새 기능 추가(v1.1 후보는 CHANGELOG의 "다음 후보"에만 적는다).
- 도구 이름·스키마 변경.

## 끝나면 사용자에게 출력할 것
1. `docs/USAGE_KO.md`의 "말하는 예시"를 Codex에서 그대로 따라 해 보기
2. 불편했던 점을 Claude 채팅에 보내면 v1.1 지시문으로 정리
