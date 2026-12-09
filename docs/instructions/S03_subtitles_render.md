# 지시문 S03 — 자막 문서 · ASS/SRT · 폰트 적용 검증 · 미리보기 · 자막 입혀 렌더

- 권장 담당: **Claude Code** (FFmpeg·libass 동작을 실측하며 맞춰야 함)
- 선행 조건: S01 `완료`
- 브랜치: `main` (S02와 병렬이면 `s03-subtitles`)

## 목표
1. LLM이 30분 강의 자막(약 300~500구간)을 **40개씩 페이지로** 읽고 고치고 번역을 채울 수 있다.
2. 한국어/로마자/영어 여러 줄 자막과 상단 핵심표현 카드를 **지정 폰트 그대로** 영상에 입힌다.
3. 폰트가 대체되면(libass fallback) 조용히 넘어가지 않고 **실패로 잡는다**.
4. 유튜브 CC용 언어별 SRT와 CapCut용 합본 SRT를 함께 낸다.

## 수정 가능 파일
- 새로 작성: `studio/subtitles/` 아래(`model.py srt.py ass.py measure.py`), `studio/render/` 아래(`burn.py preview.py fontcheck.py encode.py`),
  `studio/tools/subtitle_tools.py`, `studio/tools/render_tools.py`, `studio/jobs/handlers_render.py`,
  `tests/test_s03_*.py`, `tests/fixtures/s03/*`, `docs/evidence/S03.md`, `docs/evidence/S03/*.jpg`
- 다듬기 허용: `templates/subtitle/*.json` (스키마는 CONTRACTS §7 그대로)
- 그 외 수정 금지. 새 의존성 금지.

## S05가 재사용할 공개 함수 (이름·시그니처 고정)
S05(컷 편집)는 아래 함수를 **수정 없이 import해서** 쓴다. 이 시그니처를 바꾸지 말 것.
```python
# studio/subtitles/model.py
load_doc(project_id) -> dict ; save_doc(project_id, doc, *, mark_edited: bool) -> dict
validate_segments(segments, duration) -> list[dict]        # issues

# studio/subtitles/ass.py
build_ass(segments: list[dict], style: dict, languages: list[str], width: int, height: int,
          extra_events: list[dict] | None = None) -> tuple[str, list[FontFace]]
#   segments는 이미 "출력 시간" 기준이라고 가정. extra_events는 S05의 타이틀 카드용
#   [{"start","end","kind":"key","text":{...}}]

# studio/subtitles/srt.py
write_srt(segments, langs: list[str], path: Path, *, include_kinds=("dialogue",)) -> Path
parse_srt(text: str) -> list[dict] ; parse_vtt(text: str) -> list[dict]

# studio/render/burn.py
prepare_fonts(faces: list[FontFace], workdir: Path) -> str        # 반환: fontsdir 상대경로("fonts")
subtitle_filter(ass_name: str, fontsdir: str) -> str              # "subtitles=subs.ass:fontsdir=fonts"

# studio/render/fontcheck.py
verify_fonts(stderr_lines: list[str], faces: list[FontFace]) -> list[dict]   # 문제 목록(빈 리스트 = 통과)

# studio/render/encode.py
video_encode_args(encoder: str, quality: str, probe: dict) -> list[str]
audio_encode_args(probe: dict) -> list[str]
```

## 파트 A — 자막 문서 (`model.py`)
1. CONTRACTS §6 `subtitle.v1` 저장/로드, `revision` 증가, `edited` 관리, 프로젝트 잠금 재사용.
2. 검증 규칙(CONTRACTS §6) + 시간은 밀리초 반올림. `dialogue` 겹침이 0.5초 이하면
   자동 보정(앞 구간 끝 = 뒤 구간 시작 − 0.04)하고 warning, 그 이상이면 `subtitle_invalid`.
3. 도구:
   - `get_segments(project_id, offset, limit≤60, langs)`: `langs`가 있으면 그 언어 텍스트만 담아 응답을 줄인다.
     응답에 `total`, `next_offset`(끝이면 null). **40구간 한 페이지가 20KB를 넘지 않아야 한다**(테스트로 확인).
   - `update_segments(project_id, updates)`: id 기준 부분 병합. `text`는 언어 키 단위 병합(보낸 언어만 바뀜).
     모르는 id는 무시하지 말고 응답의 `not_found`에 나열.
   - `add_segments`(id 없으면 자동 부여), `delete_segments`.
   - `import_subtitles(project_id, path, lang, mode)`: SRT/VTT 파서(BOM·CRLF·빈 줄 누락·`,`/`.` 밀리초·VTT 헤더/큐 설정/태그 제거).
     `replace`: 새 문서. `merge_by_time`: 기존 구간과 겹침 50% 이상이면 그 구간의 `text[lang]`에 넣고, 아니면 새 구간.
     도구 설명에 "CapCut 자동 자막을 SRT로 내보내 가져올 수 있다"고 적는다.

## 파트 B — 픽셀 폭 측정과 검사 (`measure.py`, `validate_subtitles`)
1. 스타일의 폰트·크기(영상 높이 비례 환산)로 Pillow 측정. 허용 폭 = 영상 폭 − 2×`margin_h` − 3% 여유.
2. 언어별로 어절 기준 줄바꿈(한 어절이 넘치면 글자 단위) 후 줄 수가 `max_lines_per_language` 초과면 `line_overflow`.
3. 글꼴에 없는 글자 → `glyph_missing`(구간 id와 글자).
4. 읽기 속도 경고: ko·ja 초당 14자, en 초당 20자 초과면 `reading_speed`.
5. 응답: 유형별 개수 + 문제 목록(최대 100개, 넘으면 truncated) — LLM이 해당 구간만 고치게 id 포함.

## 파트 C — ASS 생성 (`ass.py`)
1. `[Script Info]`: `ScriptType: v4.00+`, `PlayResX/PlayResY` = 영상 크기, `WrapStyle: 2`(자동 줄바꿈 끔 —
   줄바꿈은 파트 B의 측정 결과로 직접 `\N`을 넣는다), `ScaledBorderAndShadow: yes`, `YCbCr Matrix: TV.709`.
2. 스타일: 언어별 `L_<lang>`, `KEY`, `KEYSUB`, `NOTE`. 크기·외곽선·그림자·여백은 `ref_height` 대비 비례 환산.
   색은 ASS `&HAABBGGRR`(알파는 반전: 00=불투명).
3. `dialogue` 구간 = 이벤트 1개: `{\rL_ko}천천히 말해 주세요\N{\rL_roman}...\N{\rL_en}Please speak slowly`
   (`project.subtitle_languages` 순서, 빈 언어 생략, Alignment 2). 한 이벤트로 묶어야 줄 순서가 뒤섞이지 않는다.
4. `key` = 상단 중앙(Alignment 8) 카드, 둘째 언어는 `KEYSUB`. `note` = 상단(Alignment 8) 작은 상자.
   `box.enabled`면 `BorderStyle 3`(불투명 상자). 상자 색이 어느 색 필드로 그려지는지 **미리보기로 실측해 확정**하고 테스트로 고정.
5. 본문 안의 `{` `}` `\`는 전각 `｛ ｝ ＼`로 치환, 줄바꿈 문자는 `\N`.
6. 시간 형식 `H:MM:SS.cc`, 반올림 후 `end > start` 보장.
7. **폰트 이름 결정(실측 필수)**: FontFace의 `full_name`(nameID 4)을 `Fontname`으로 쓰고 Bold/Italic=0으로 두는 방식과,
   `legacy_family` + Bold 플래그 방식 중, 이 PC의 FFmpeg(libass)에서 **요청한 그 파일이 선택되는 방식**을 파트 E의
   로그로 확인해 채택한다. Pretendard(굵기별 static 파일)와 TTC 1종(예: `malgun.ttf`/Noto CJK)으로 확인하고
   결과를 `docs/evidence/S03.md`에 기록.

## 파트 D — SRT (`srt.py`)
- 언어별 `<이름>.<lang>.srt`(유튜브 CC 업로드용, `dialogue`만), 합본 `<이름>.<lang1>_<lang2>.srt`(CapCut용, 줄 쌓기).
- UTF-8 **BOM 없음**, 줄바꿈 CRLF, 번호 1부터, `HH:MM:SS,mmm`. 저장→다시 파싱 시 내용 동일(왕복 테스트).

## 파트 E — 폰트 적용 검증 (`burn.py`, `fontcheck.py`)
1. `prepare_fonts`: 사용 폰트 파일만 `workdir/fonts/`로 복사(TTC는 통째로). FFmpeg는 `cwd=workdir`로 실행하고
   필터는 상대경로 `subtitles=subs.ass:fontsdir=fonts` — **필터 안에 절대경로를 넣지 않는다**(Windows `C:` 이스케이프 회피).
2. libass는 FFmpeg 로그(기본 info 수준)에 `fontselect: (요청이름, 굵기, 기울임) -> 선택된 파일 경로, 인덱스, PS이름` 형식의 줄과
   글자가 없을 때 `Glyph 0x.... not found` 경고를 남긴다. **이 형식을 추측하지 말고** 이 PC의 FFmpeg로 짧은 렌더를 실제로 돌려
   stderr를 `tests/fixtures/s03/libass_log_*.txt`로 저장한 뒤 그걸로 파서를 만든다.
3. `verify_fonts`: 요청한 각 폰트가 기대한 파일(경로·인덱스)로 선택됐는지. 다르면 `font_fallback`, 글리프 경고는 `glyph_missing`.
   로그에 `fontselect` 줄이 아예 없으면(빌드 차이) warning `font_check_unavailable`로 남기고 실패시키지는 않는다.
4. 렌더·미리보기 모두 이 검사를 통과해야 성공. 실패하면 `.part` 삭제.

## 파트 F — 미리보기 (`preview.py`)
1. `preview_frames(project_id, style, times=[], count=4, return_images=true)`: `times`가 비면 문서 전체에 고르게 퍼진
   구간 중 텍스트가 가장 긴 `count`개의 중간 시점. 프레임당 6초 타임아웃, 전체 25초 이내, 최대 8장.
2. **시간 정렬 주의**: 입력 앞 탐색(`-ss` before `-i`)을 쓰면 프레임 시간이 0부터 다시 시작해 자막이 어긋난다.
   다음 중 하나로 원본 시간을 유지하고, 어느 쪽을 썼는지 테스트로 증명한다:
   (a) `-ss T -copyts -i src ... -vf subtitles=...` /
   (b) `-ss T -i src -vf "setpts=PTS+T/TB,subtitles=...,setpts=PTS-STARTPTS"`.
3. 결과 PNG(원본 크기)는 프로젝트 `out/preview/`, 반환 이미지는 가로 960px JPEG(장당 150KB 이하, 최대 4장).
4. `render_preview_clip`(작업형, kind `render_preview`. 본 렌더는 kind `render`): 같은 시간 정렬 방식으로 `start`부터 `duration`(최대 30초) 렌더.

## 파트 G — 본 렌더 (`handlers_render.py`, `encode.py`)
1. `render` 작업: 검증(오류면 중단, 경고는 결과에 포함) → ASS·폰트 준비 → FFmpeg:
   `-i <원본 절대경로> -vf <subtitle_filter> -map 0:v:0 -map 0:a:0? <영상 인코딩> <오디오> -movflags +faststart -fps_mode passthrough <출력.part.mp4>`
2. 영상 인코딩(`video_encode_args`):
   | encoder / quality | standard | high |
   |---|---|---|
   | x264 | `-c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p` | `-preset slow -crf 17` |
   | nvenc | `-c:v h264_nvenc -preset p5 -rc vbr -cq 19 -b:v 0 -pix_fmt yuv420p` | `-preset p7 -cq 18` |
   `auto` = NVENC 감지되면 nvenc. 원본의 색 메타데이터(bt709 등)가 있으면 유지. 10bit/HDR 원본이면 warning("색이 달라질 수 있음").
3. 오디오(`audio_encode_args`): 원본이 AAC면 `-c:a copy`, 아니면 `-c:a aac -b:a 192k`. 오디오 없으면 `-an`.
4. 완료 검증: 길이 차이 0.2초 또는 0.1% 이내, H.264, 원본에 오디오가 있었으면 출력에도 있음, 폰트 검사 통과.
5. 출력 `<out_name 또는 원본이름>_<style>.mp4` + 같은 이름의 `.ass`와 SRT들을 프로젝트 `out/`에. `add_output` 기록.
6. result에 `speed_x`(원본 길이 ÷ 처리 시간), 사용 인코더, 폰트 검사 결과 요약.
7. `build_subtitles` 도구는 렌더 없이 ASS·SRT만 만든다(CapCut 키트·유튜브 업로드용).

## 파트 H — 템플릿 다듬기
`lesson_ko_en`, `lesson_ko_roman_en`, `short_vertical_ko_en` 3종을 실제 미리보기로 보며 조정한다.
기준: 1080p에서 한국어 줄이 화면 높이의 5.5~6.5%, 영어는 그 65% 안팎, 하단 여백이 유튜브 진행 바와 겹치지 않음(아래 7% 이상).
세로형은 화면 하단 20~30% 구간(숏츠 UI 버튼 피함).

## 파트 I — 테스트 (`tests/test_s03_*.py`, ffmpeg 마커 적극 사용)
1. 문서: 페이지·병합·추가·삭제·겹침 자동 보정·`edited` 갱신·`not_found`.
2. 400구간(한국어 25자 + 영어 60자) 문서: `get_segments` limit 40 응답이 각각 20KB 이하, 10페이지.
3. SRT/VTT 파싱(BOM·CRLF·누락 빈 줄) + 왕복 동일.
4. ASS: 색 변환, 비례 환산, 전각 치환, 이벤트 줄 순서, 시간 형식.
5. 측정: 긴 한국어 문장이 `line_overflow`로 잡히고 짧은 문장은 통과.
6. (ffmpeg) 폰트 검증: 정상 렌더 → 문제 0 / ASS에 fontsdir에 없는 폰트 이름 → `font_fallback` /
   한글 없는 라틴 전용 폰트로 한국어 → `glyph_missing`. 저장한 실제 로그 fixture로 파서 단위 테스트도.
7. (ffmpeg) **싱크**: 60초 lavfi 영상에 10.0~12.0초, 45.0~47.0초 구간 자막. 각 구간 시작+0.2초 프레임의
   자막 영역이 자막 없는 프레임과 픽셀 차이가 크고, 시작−0.3초 프레임은 차이가 거의 없음. `preview_frames`와
   `render_preview_clip(start=44)` 둘 다 확인.
8. (ffmpeg) 렌더: 20초 영상 x264로 완료·검증, AAC 원본은 오디오 copy 확인, 비AAC는 재인코딩 확인.
9. (ffmpeg) 렌더 3초 후 취소 → `cancelled`, `.part` 없음.
10. 한글·공백·괄호 경로의 원본과 프로젝트.

## 통과 기준
1. `pytest -q` 전체 통과.
2. `docs/evidence/S03.md`에 실측 기록:
   - 폰트 이름 방식 결정 근거(로그 발췌)
   - 30분 1080p30 영상(사용자 강의 영상이 `inbox`에 있으면 그것, 없으면 lavfi 30분 + 450구간 합성 문서) 렌더:
     NVENC·x264 각각 처리 시간과 `speed_x`. NVENC가 있는데 `speed_x < 1.0`이면 원인 조사.
   - 스타일 3종 미리보기 JPEG(`docs/evidence/S03/`, 각 150KB 이하)
3. MCP 클라이언트로 `get_segments`→`update_segments`(영어 40개 채우기)→`preview_frames`→`render_video`→`wait_job` 흐름 성공.

## 하지 말 것
- 자막을 자동 번역하는 코드(번역은 LLM이 도구로 채운다).
- 폰트 대체를 경고로만 넘기기(파트 E-3의 "로그 자체가 없음" 경우만 예외).
- `-ss`를 입력 앞에 두고 시간 보정 없이 자막 입히기.
- S05·S07 기능, CONTRACTS·S01 공용 파일 수정.

## 끝나면 사용자에게 출력할 것
1. `docs/evidence/S03/` 스타일 미리보기 보고 글자 크기·색 의견 주기
2. 연결된 Codex에서: "inbox의 강의.mp4 프로젝트 만들고, 내가 준 SRT 가져와서 영어 번역 채운 다음 미리보기 4장 보여줘"
