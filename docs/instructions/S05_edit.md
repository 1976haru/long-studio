# 지시문 S05 — 컷 편집(EDL): 구간 유지/삭제 · 인트로·아웃트로 · 로고 · BGM 덕킹 · 자막 시간 재계산

- 권장 담당: **Claude Code** (FFmpeg filter_complex를 실측하며 맞춰야 함)
- 선행 조건: S03 `완료` (S04는 있으면 군말 후보에 사용, 없어도 동작)
- 브랜치: `main`

## 목표
LLM이 "말 더듬은 곳·긴 무음 빼고, 인트로·로고·잔잔한 BGM 넣어줘"를 **편집 계획(edl.v1) 한 장**으로 표현하면,
한 번의 렌더로 컷 편집 + 자막 입히기 + 언어별 SRT(편집본 시간 기준)까지 나온다.
자막 문서는 항상 원본 시간 기준으로 남고, 출력할 때만 변환한다.

## 수정 가능 파일
- 새로 작성: `studio/edit/` 아래(`edl.py remap.py graph.py cuts.py`), `studio/tools/edit_tools.py`,
  `studio/jobs/handlers_edit.py`, `tests/test_s05_*.py`, `docs/evidence/S05.md`
- 사용만(수정 금지): S03 공개 함수(`build_ass`, `write_srt`, `prepare_fonts`, `subtitle_filter`, `verify_fonts`,
  `video_encode_args`, `audio_encode_args`, `load_doc`), `studio.ffmpeg`, `studio.projects`, `studio.paths`
- S03 함수에 부족한 게 있으면 고치지 말고 PROGRESS의 "계약 변경 요청"에 적고 우회 구현.

## 파트 A — 편집 계획 (`edl.py`)
1. CONTRACTS §9 검증: `keep` 오름차순·겹침 없음·원본 길이 안·각 0.2초 이상, 파일 경로는 입력 경로 정책 통과,
   로고는 PNG(투명도 유지), `volume_db`·`duck_db`는 −60~0.
2. 정규화: 빈 `keep` = 전체. 0.05초 미만 틈으로 떨어진 인접 구간은 합친다.
3. 도구 `set_edit_plan`(검증 후 저장, 예상 출력 길이·잘려 나가는 총 시간 반환) / `get_edit_plan`.

## 파트 B — 시간 재계산 (`remap.py`, 순수 함수)
1. `build_map(keep, intro_duration) -> TimeMap`: 원본 시간 → 출력 시간. 인트로가 있으면 본편은 인트로 길이만큼 뒤.
2. 자막 구간 변환 규칙:
   - 시작·끝이 모두 유지 구간 안 → 그대로 변환(사이에 잘린 부분이 있으면 그만큼 짧아짐).
   - 시작이 잘린 곳에 있으면 다음 유지 구간 시작으로, 끝이 잘린 곳이면 이전 유지 구간 끝으로 당긴다.
   - 변환 후 0.3초 미만이면 버린다. `key`/`note`도 같은 규칙.
3. `title_cards`는 출력 시간 기준이므로 변환하지 않고 `extra_events`로 `build_ass`에 넘긴다.
4. 결과와 함께 `edit_map.json`(유지 구간별 원본↔출력 대응표)을 출력 폴더에 저장.

## 파트 C — 필터 그래프 (`graph.py`)
입력 순서: `[0]` 원본, `[1]` 인트로, `[2]` 아웃트로, `[3]` 로고(`-loop 1`), `[4]` BGM(`loop`면 `-stream_loop -1`). 없는 입력은 번호를 당긴다.
1. 본편: 유지 구간마다 `trim`/`atrim` + `setpts=PTS-STARTPTS`/`asetpts=PTS-STARTPTS`,
   오디오 양 끝 `audio_crossfade_ms`(기본 10ms) 페이드로 컷 지점 딸깍 소리 제거. 원본이 가변 프레임(VFR)이면 먼저 `fps=<원본 평균 fps>`.
2. 인트로·아웃트로 규격 통일: `scale=W:H:force_original_aspect_ratio=decrease,pad=W:H:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=<fps>,format=yuv420p`,
   오디오 `aresample=48000,aformat=channel_layouts=stereo`. 소리 없는 클립은 `anullsrc`로 같은 길이 무음.
3. `concat` → (자막 있으면) `subtitle_filter` → (로고 있으면) 크기 `scale=W*scale:-1`, 투명도, 모서리+margin 위치로 `overlay`.
4. BGM: `volume`, 앞뒤 페이드, 출력 길이에 맞춰 자름. `duck=true`면 본편 음성을 `asplit`해 사이드체인으로
   `sidechaincompress`(말할 때 BGM이 `duck_db`만큼 내려가도록 threshold·ratio·attack/release를 실측 조정) → `amix=normalize=0`.
5. **명령줄 길이**: 그래프는 항상 파일(`graph.txt`, cwd=workdir)로 넘긴다. FFmpeg 7 이상은 `-/filter_complex graph.txt`,
   그 미만은 `-filter_complex_script graph.txt`(버전 감지). Windows 명령줄 32K자 제한 회피.
6. **컷이 많을 때**: 30분 원본·150컷으로 실측해 처리 시간이 같은 영상 일반 렌더의 2배를 넘거나 메모리가 2GB를 넘으면,
   50구간씩 중간 파일(고화질 `-crf 14` 또는 `-cq 14`, PCM 오디오, MKV)로 나눈 뒤 이어 붙이고 마지막에 자막·로고·BGM을 입히는
   2단계 방식으로 바꾼다. 어느 방식을 택했는지와 수치를 evidence에 기록.

## 파트 D — 컷 후보 `suggest_cuts` (작업형, `cuts.py`)
1. 무음: `silencedetect=noise=-35dB:d=<min_silence>`의 `silence_start`/`silence_end` 파싱(로그 형식은 실측 fixture로).
2. 군말: transcript가 있으면 `fillers`(기본 한국어 `["음","어","아","그","저기"]`) 중 **단독 단어이고 앞뒤 0.2초 이상 쉼**인 것만.
   "그"처럼 일반 단어와 겹치는 건 이 조건으로 거른다.
3. 말 앞뒤 여유 0.15초는 남기고 후보 구간을 잡는다. 결과: 후보 목록 `[{start,end,reason,confidence}]`을
   `projects/<id>/cut_candidates.json`에 저장, 응답에는 요약(개수·총 길이·상위 20개)과 "제안 keep 목록" 경로.
4. **자동 적용하지 않는다.** LLM/사용자가 보고 `set_edit_plan`으로 확정.

## 파트 E — 작업 `render_edit` (`handlers_edit.py`)
1. 계획 검증 → 자막 변환(파트 B) → `build_ass(변환된 구간, 스타일, 언어, W, H, extra_events=타이틀카드)` →
   `prepare_fonts` → 그래프 → 인코딩(S03 함수) → `verify_fonts` → 길이 검증(예상 길이 ± (0.04초×구간 수, 최대 1초)).
2. `burn_subtitles=false`면 자막 없이 편집만. `preview_seconds>0`이면 출력 앞부분만(`-t`).
3. 출력: `<이름>_edit.mp4`, 편집본 시간 기준 `<이름>_edit.<lang>.srt`(유튜브 CC용), `edit_map.json`. `add_output(type="edit")`.

## 파트 F — 테스트 (`tests/test_s05_*.py`)
1. `remap` 단위 10개 이상: 구간 안/걸침/완전 삭제/인트로 오프셋/0.3초 미만 버림/key 구간.
2. EDL 검증: 겹침·역순·범위 밖·없는 파일·경로 정책.
3. (ffmpeg) **컷 정확도**: 시간을 픽셀 밝기로 새긴 60초 lavfi 원본(예: `geq=lum='mod(T*8\,256)'` 계열)을
   5개 유지 구간으로 편집 → 출력 길이 ±0.1초, 출력 여러 시점의 프레임 밝기로 역산한 원본 시간이 기대값과 1프레임 이내.
4. (ffmpeg) 편집본 자막: 원본 30초 자막이 편집 후 기대 출력 시간에 보임(S03 싱크 테스트 방식).
5. (ffmpeg) **덕킹**: 0~10초 1kHz(음성 역할)·10~20초 무음인 원본 + 200Hz BGM → 출력의 200Hz 대역 음량이
   0~10초 구간이 10~20초 구간보다 6dB 이상 낮음(`bandpass` + `astats`/`volumedetect`로 측정).
6. (ffmpeg) 300개 유지 구간 그래프도 명령줄 오류 없이 렌더(짧은 원본으로).
7. (ffmpeg) 인트로(다른 해상도·소리 없음) + 로고 PNG 합성 성공.

## 통과 기준
1. `pytest -q` 전체 통과.
2. `docs/evidence/S05.md`: 30분 1080p 원본 + 150컷 + 자막 + 로고 + BGM 렌더 시간·메모리 최대치·선택한 방식(파트 C-6),
   컷 지점 딸깍 소리 여부를 직접 들어본 결과(3곳).
3. MCP 클라이언트로 `suggest_cuts` → `set_edit_plan` → `render_edit(preview_seconds=60)` → `render_edit` 흐름 성공.

## 하지 말 것
- 자막 문서(`subtitle.json`)를 편집본 시간으로 바꿔 저장하기(항상 원본 기준 유지).
- 컷 후보 자동 적용.
- S03 파일 수정.

## 끝나면 사용자에게 출력할 것
1. 실제 강의 영상으로 `suggest_cuts` 결과를 보고 컷 기준(무음 길이) 의견 주기
2. 인트로·로고·BGM 파일을 `inbox\assets\`에 넣어 두기
