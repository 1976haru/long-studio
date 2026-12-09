# CONTRACTS — 공용 계약 (스키마 · 도구 이름 · 에러 코드)

이 문서는 단계·에이전트 사이의 약속입니다. **S01 외 단계는 이 문서를 바꾸지 않습니다.**
바꿔야 하면 `docs/PROGRESS.md`의 "계약 변경 요청"에 적습니다.
모든 시간 값은 초(float, 소수 3자리), 모든 경로는 JSON에 `/` 구분자로 저장하고 읽을 때 `Path`로 변환합니다.
모든 JSON 파일은 UTF-8(BOM 없음)이며, 쓰기는 임시 파일에 쓴 뒤 `os.replace`(원자적 교체)로 합니다.

---

## 1. 폴더 구조와 설정 `settings.v1`

`<repo>/settings.json` (git 제외). 없으면 `settings.example.json`의 기본값으로 동작하고 처음 실행 때 생성합니다.

| 키 | 기본값 | 설명 |
|---|---|---|
| `schema` | `"settings.v1"` | |
| `data_root` | `""` → `<repo>/data` | 프로젝트·작업·로그·캐시 |
| `exports_root` | `""` → `<data_root>/exports` | 프로젝트 없는 출력(플레이리스트 등). 큰 파일용으로 다른 드라이브 지정 가능 |
| `input_roots` | `[]` → `[<repo>/inbox]` | 읽기 허용 폴더. 사용자가 직접 추가 |
| `ffmpeg_path` | `""` | 비우면 자동 탐색 후 기록(ffprobe는 같은 폴더) |
| `font_dirs` | `[]` → `[<repo>/fonts]` | 폰트 폴더 |
| `include_system_fonts` | `true` | `C:\Windows\Fonts`, `%LOCALAPPDATA%\Microsoft\Windows\Fonts` 포함 |
| `encoder` | `"auto"` | `auto` \| `nvenc` \| `x264` |
| `prevent_sleep` | `true` | 작업 중 Windows 절전 방지 |
| `long_repo_path` | `""` | S06. `long` 저장소 폴더 |
| `shorts_repo_path` | `""` | S06. `shorts` 저장소 폴더 |
| `shorts_python` | `""` → `<shorts_repo>/.venv/Scripts/python.exe` | S06 |
| `stt.model` | `"large-v3"` | S04 |
| `stt.device` | `"auto"` | `auto` \| `cuda` \| `cpu` |
| `stt.compute_type` | `"auto"` | cuda→`float16`, cpu→`int8` |
| `stt.cpu_fallback_model` | `"medium"` | GPU가 없을 때 |
| `capcut.drafts_root` | `""` | S07. 비우면 자동 탐색 |
| `capcut.draft_write_enabled` | `false` | S07. 사용자가 배치파일로만 켬 |
| `capcut.verified_app_version` | `""` | S07 |

```text
<data_root>/
  projects/<project_id>/project.json  transcript.json  subtitle.json  edl.json
                        work/          ← 프로젝트 임시물
                        out/           ← 결과물(렌더·썸네일·SRT·키트)
  jobs/<job_id>.json  <job_id>.log  <job_id>.cancel
       work/<job_id>/                 ← 작업 임시 폴더(성공 시 삭제)
       worker.json  worker.lock
  logs/server.log  worker.log
  cache/fonts.json
<exports_root>/<YYYYMMDD>/...
```

경로 정책(`studio/paths.py`):
- `resolve_input(p)`: 존재해야 하고, `input_roots` 또는 `data_root` 또는 `exports_root` 아래여야 함. 아니면 `path_not_allowed`.
- `resolve_output_dir(project_id|None)`: 프로젝트 있으면 `projects/<id>/out/`, 없으면 `exports_root/<YYYYMMDD>/`.
- `unique_path(dir, name)`: 같은 이름이 있으면 `_1`, `_2`… 를 붙임(덮어쓰기 금지).
- `safe_name(text)`: 파일명 금지문자 제거, 공백→`_`, 최대 60자. 한글 유지.

---

## 2. 도구 응답 규약과 에러 코드

성공: `{"ok": true, ...필드, "warnings": [...]}` (warnings는 있을 때만)
실패: `{"ok": false, "code": "<에러코드>", "message": "<한국어 설명>", "hint": "<한국어 해결법, 선택>"}`
작업 시작형: `{"ok": true, "job_id": "...", "status": "queued", "message": "..."}`

모든 도구 함수는 `studio/errors.py`의 `@tool_safe` 래퍼를 거칩니다(예외 → 실패 응답, 로그 기록, 20KB 제한).

| 코드 | 의미 |
|---|---|
| `invalid_params` | 인자 형식·범위 오류 |
| `path_not_allowed` | 허용 폴더 밖 경로. hint에 `settings.json`의 `input_roots` 추가 방법 |
| `input_not_found` | 파일 없음 |
| `project_not_found` / `job_not_found` | ID 없음 |
| `ffmpeg_not_found` / `ffmpeg_failed` | FFmpeg 탐색 실패 / 실행 실패(로그 꼬리 포함) |
| `font_not_found` | 요청한 폰트 패밀리·굵기 없음. hint에 비슷한 후보 3개 |
| `font_fallback` | 렌더 중 libass가 다른 폰트로 대체함(폰트 미적용) |
| `glyph_missing` | 폰트에 해당 글자(예: 한글) 없음 |
| `text_too_long` | 최소 크기로도 영역에 안 들어감. hint에 권장 글자 수 |
| `subtitle_invalid` | 자막 문서 규칙 위반(겹침·시간 범위 등) |
| `subtitle_edited` | 사람이 고친 자막을 자동으로 덮어쓰려 함(`force`/`overwrite` 필요) |
| `worker_unavailable` | 워커 기동 실패 |
| `engine_not_configured` / `engine_failed` | S06 외부 엔진 경로 미설정 / 실행 실패 |
| `stt_unavailable` | 음성인식 패키지 미설치(`INSTALL_STT.bat` 안내) |
| `capcut_not_found` / `capcut_running` / `capcut_draft_disabled` / `capcut_unsupported` | S07 |
| `disk_space` | 디스크 여유 부족 |
| `cancelled` | 사용자가 취소 |
| `internal_error` | 그 외. 로그 파일 위치를 hint에 |

---

## 3. 프로젝트 `project.v1` (`projects/<id>/project.json`)

```json
{
  "schema": "project.v1",
  "id": "20261209_korean-lesson-03",
  "name": "한국어 강의 3강",
  "kind": "lesson",
  "created_at": "2026-12-09T21:30:00+09:00",
  "source": {
    "path": "D:/강의/03.mp4",
    "probe": {"duration": 1745.32, "width": 1920, "height": 1080, "fps": 29.97,
              "vcodec": "h264", "acodec": "aac", "has_audio": true, "size": 1234567890}
  },
  "spoken_language": "ko",
  "subtitle_languages": ["ko", "en"],
  "glossary": [],
  "outputs": [
    {"type": "render", "path": ".../out/03_ko_en.mp4", "job_id": "...", "created_at": "..."}
  ]
}
```
- `id` = `<YYYYMMDD>_<safe_name(name)>`, 중복 시 `_2`…
- `kind`: `lesson` | `short` | `playlist` | `other`
- `spoken_language`: `ko` | `en` | `ja` | `auto`
- `subtitle_languages`: 화면 **위→아래** 줄 순서. 언어코드 또는 `"roman"`(로마자 줄). 예: `["ko","roman","en"]`
- `outputs[].type`: `render` | `preview` | `thumbnail` | `ass` | `srt` | `kit` | `edit` | `draft`

---

## 4. 작업 `job.v1` (`jobs/<job_id>.json`)

```json
{
  "schema": "job.v1",
  "id": "20261209-213000-render-a1b2",
  "kind": "render",
  "project_id": "20261209_korean-lesson-03",
  "params": {},
  "status": "queued",
  "progress": 0.0,
  "message": "",
  "created_at": "...", "started_at": null, "finished_at": null,
  "result": null,
  "error": null
}
```
- `status`: `queued` → `running` → `done` | `failed` | `cancelled`.
  워커가 죽은 채 `running`으로 남은 작업은 다음 워커 시작 때 `interrupted`로 바꾸고 임시물을 정리.
- 쓰기 권한: 생성은 `queue.enqueue`(MCP 서버). 그 뒤로는 **워커만** 씀. 취소는 `<job_id>.cancel` 파일 생성으로 요청.
- `result` 성공 형식: `{"outputs": [{"type": "...", "path": "..."}], ...작업별 필드}`
- 로그: `jobs/<job_id>.log` (FFmpeg stderr 포함, UTF-8, errors=replace)

작업 종류(kind)와 담당 단계:

| kind | 단계 | kind | 단계 |
|---|---|---|---|
| `selftest` | S01 | `render_edit` / `suggest_cuts` | S05 |
| `render` / `render_preview` | S03 | `playlist` / `short` / `shorts_batch` / `shorts_highlights` | S06 |
| `transcribe` | S04 | `capcut_draft` | S07 |

### 작업 처리기 규약 (`studio/jobs/`)
```python
from studio.jobs.registry import job_handler, JobContext

@job_handler("render")
def handle_render(ctx: JobContext) -> dict:   # result 반환. 실패는 StudioError 발생
    ...
```
`JobContext` 제공 항목 (S01 구현, 이후 단계는 사용만):
- `ctx.job_id`, `ctx.params: dict`, `ctx.project: dict | None`, `ctx.settings`, `ctx.workdir: Path`
- `ctx.ffmpeg: Path`, `ctx.ffprobe: Path`
- `ctx.progress(value: float, message: str = "")` — 0.0~1.0, 단조 증가, 0.01 이상 변할 때만 기록
- `ctx.check_cancel()` — 취소 요청이면 `Cancelled` 발생
- `ctx.log(text: str)`
- `ctx.run_ffmpeg(args: list[str], *, cwd: Path, expected_duration: float | None, progress_range=(0.0, 1.0)) -> FfmpegRun`
  (`-progress pipe:1 -nostats` 자동 추가, 진행률·취소·로그 처리, Windows 콘솔창 숨김, 실패 시 `ffmpeg_failed`)
  `FfmpegRun`: `returncode`, `stderr_lines: list[str]`(전체), `elapsed: float`
- `ctx.add_output(type: str, path: Path)` — result와 project.outputs에 함께 기록
- `ctx.register_temp(path: Path) -> Path` — workdir 밖 임시 파일(예: `<out>.part.mp4`) 등록. 실패·취소·워커 중단(interrupted) 때
  워커가 자동 삭제. 등록한 경로를 그대로 돌려줌
- `registry.sleep_with_cancel(ctx, seconds: float)` — 0.5초 단위로 취소를 확인하며 대기(취소면 `Cancelled`)

---

## 5. 음성인식 결과 `transcript.v1` (`projects/<id>/transcript.json`)
```json
{
  "schema": "transcript.v1", "language": "ko", "model": "large-v3", "created_at": "...",
  "segments": [
    {"start": 0.0, "end": 3.2, "text": "안녕하세요 여러분",
     "words": [{"start": 0.0, "end": 0.42, "word": "안녕하세요", "prob": 0.98}]}
  ]
}
```

---

## 6. 자막 문서 `subtitle.v1` (`projects/<id>/subtitle.json`)
```json
{
  "schema": "subtitle.v1",
  "time_base": "source",
  "revision": 12,
  "edited": true,
  "segments": [
    {"id": "s0001", "start": 12.340, "end": 15.020, "kind": "dialogue",
     "text": {"ko": "천천히 말해 주세요", "roman": "cheoncheonhi malhae juseyo", "en": "Please speak slowly"}},
    {"id": "s0002", "start": 12.340, "end": 18.000, "kind": "key",
     "text": {"ko": "-아/어 주세요", "en": "please do ~ (polite request)"}}
  ]
}
```
- `time_base`는 항상 `"source"`: **원본 영상 시간 기준**. 컷 편집(S05) 후에도 원본 기준으로 저장하고, 출력 때 변환.
- `revision`: 변경마다 +1. `edited`: 도구 호출(update/add/delete/import)로 한 번이라도 바뀌면 `true`.
  음성인식·구간 재분할이 `edited: true` 문서를 덮어쓰려 하면 `subtitle_edited` (force 필요).
- `id`: `s` + 4자리 이상 숫자, 고유. 새 구간은 현재 최대 번호 다음.
- `kind`: `dialogue`(하단, `subtitle_languages` 순서로 줄 쌓기) | `key`(상단 핵심표현 카드) | `note`(상단 작은 보충).
- `text`: 언어코드/`roman` → 문자열. 빈 문자열은 표시 안 함.
- 규칙: `0 ≤ start < end ≤ 영상길이 + 0.05`, 길이 ≥ 0.5초, `dialogue`끼리 시간 겹침 금지(`key`/`note`는 겹쳐도 됨).

---

## 7. 자막 스타일 `subtitle_style.v1` (`templates/subtitle/<name>.json`)
```json
{
  "schema": "subtitle_style.v1",
  "name": "lesson_ko_en",
  "description": "16:9 lesson, Korean big white, English yellow below",
  "ref_height": 1080,
  "lines": {
    "ko":    {"font": "Pretendard", "weight": "Bold",    "size": 64, "color": "#FFFFFF",
              "outline": 4, "outline_color": "#000000", "shadow": 1, "shadow_color": "#00000080"},
    "roman": {"font": "Pretendard", "weight": "Regular", "italic": true, "size": 36, "color": "#CFE8FF",
              "outline": 3, "outline_color": "#000000", "shadow": 0},
    "en":    {"font": "Pretendard", "weight": "Medium",  "size": 42, "color": "#FFE27A",
              "outline": 3, "outline_color": "#000000", "shadow": 0},
    "*":     {"font": "Noto Sans JP", "weight": "Medium", "size": 42, "color": "#FFFFFF",
              "outline": 3, "outline_color": "#000000", "shadow": 0}
  },
  "dialogue": {"align": "bottom", "margin_v": 56, "margin_h": 96, "max_lines_per_language": 2,
               "box": {"enabled": false, "color": "#000000", "opacity": 0.5, "padding": 16}},
  "key":  {"align": "top", "margin_v": 48, "margin_h": 96, "font": "Pretendard", "weight": "ExtraBold",
           "size": 54, "color": "#111111", "sub_size": 34,
           "box": {"enabled": true, "color": "#FFE27A", "opacity": 1.0, "padding": 20}},
  "note": {"align": "top", "margin_v": 48, "margin_h": 96, "font": "Pretendard", "weight": "Medium",
           "size": 36, "color": "#FFFFFF", "box": {"enabled": true, "color": "#000000", "opacity": 0.55, "padding": 14}}
}
```
- `font`는 `list_fonts`가 보여주는 패밀리 이름, `weight`는 `Thin|ExtraLight|Light|Regular|Medium|SemiBold|Bold|ExtraBold|Black`.
- 크기·여백은 `ref_height` 기준. 실제 영상 높이에 비례해 조정(세로 1080×1920도 높이 기준).
- `"*"`는 `lines`에 없는 언어(ja 등)의 기본값. 색은 `#RRGGBB` 또는 `#RRGGBBAA`.

---

## 8. 썸네일 템플릿 `thumbnail_template.v1` (`templates/thumbnail/<name>.json`)
```json
{
  "schema": "thumbnail_template.v1",
  "name": "lesson_basic",
  "description": "Korean lesson: big phrase left, English line, face frame right",
  "canvas": [1280, 720],
  "background": {"fit": "cover", "blur": 0, "darken": 0.0, "focus": [0.7, 0.5]},
  "scrim": {"type": "left", "opacity": 0.55, "color": "#000000"},
  "safe_area": {"avoid_bottom_right": [0.18, 0.14]},
  "blocks": [
    {"role": "title", "box": [64, 110, 720, 380], "font": "Pretendard", "weight": "Black",
     "size_max": 118, "size_min": 56, "color": "#FFFFFF", "accent_color": "#FFE27A",
     "stroke": {"width": 6, "color": "#000000"}, "shadow": {"offset": [0, 6], "blur": 12, "color": "#00000099"},
     "align": "left", "valign": "middle", "line_spacing": 1.1, "max_lines": 3, "auto_color": false},
    {"role": "subtitle", "box": [64, 500, 720, 90], "font": "Pretendard", "weight": "SemiBold",
     "size_max": 44, "size_min": 28, "color": "#FFFFFF", "align": "left", "valign": "top", "max_lines": 2},
    {"role": "badge", "box": [64, 48, 300, 56], "font": "Pretendard", "weight": "Bold",
     "size_max": 30, "size_min": 22, "color": "#FFFFFF", "fill": "#E53935", "padding": [14, 8], "align": "left"}
  ],
  "variants": [
    {"name": "B", "overrides": {"scrim.type": "bottom", "blocks.title.color": "#FFE27A", "blocks.title.accent_color": "#FFFFFF"}},
    {"name": "C", "overrides": {"background.darken": 0.35, "scrim.type": "none", "blocks.title.stroke.width": 10}}
  ]
}
```
- `box` = `[x, y, w, h]` 캔버스 픽셀. 텍스트 표기: `*강조*` → `accent_color`, `\n` → 강제 줄바꿈.
- `overrides` 키는 점 표기. `blocks.<role>.<field>`로 블록 지정.
- 출력은 1280×720 기준 2MB 이하(유튜브 제한). PNG가 넘으면 JPG(품질 92부터 낮춤).

---

## 9. 편집 계획 `edl.v1` (`projects/<id>/edl.json`)
```json
{
  "schema": "edl.v1",
  "keep": [{"start": 0.0, "end": 95.2}, {"start": 97.8, "end": 612.0}],
  "intro": {"path": "D:/assets/intro.mp4"},
  "outro": {"path": "D:/assets/outro.mp4"},
  "logo":  {"path": "D:/assets/logo.png", "position": "top-right", "scale": 0.10, "opacity": 0.9, "margin": 32},
  "bgm":   {"path": "D:/assets/bgm.mp3", "volume_db": -22, "duck": true, "duck_db": -10,
            "fade_in": 2.0, "fade_out": 3.0, "loop": true},
  "title_cards": [{"text": "1. 존댓말 기초", "at": 0.0, "duration": 2.5}],
  "audio_crossfade_ms": 10
}
```
- `keep`: 원본 시간 기준, 오름차순, 겹침 없음. 빈 배열 = 전체 유지. 나머지 키는 모두 선택(생략 = 사용 안 함).
- `title_cards[].at`은 **출력 시간** 기준(인트로 이후 본편 시작 = 0).
- `logo.position`: `top-left` | `top-right` | `bottom-left` | `bottom-right`.

---

## 10. MCP 도구 목록 (이름은 바꾸지 않음)
"즉시" = 30초 안에 결과 반환, "작업" = job_id 반환.

| 도구 | 단계 | 방식 | 요점 |
|---|---|---|---|
| `studio_status()` | S01 | 즉시 | 버전, 경로, FFmpeg/NVENC, 워커, 대기열, 폰트 수, 엔진 설정, 구현된 단계 |
| `list_fonts(query="", offset=0, limit=50)` | S01 | 즉시 | 패밀리·굵기·출처 |
| `list_templates(kind)` | S01 | 즉시 | `thumbnail` \| `subtitle` |
| `probe_media(path)` | S01 | 즉시 | 길이·해상도·fps·코덱 |
| `create_project(source_path, name, kind="lesson", spoken_language="ko", subtitle_languages=["ko","en"])` | S01 | 즉시 | |
| `get_project(project_id)` / `list_projects(offset=0, limit=20)` | S01 | 즉시 | 파일 존재·구간 수 포함 |
| `update_project(project_id, name?, kind?, spoken_language?, subtitle_languages?, glossary?)` | S01 | 즉시 | |
| `job_status(job_id)` / `list_jobs(status="", limit=20)` / `cancel_job(job_id)` | S01 | 즉시 | |
| `wait_job(job_id, timeout_sec=45)` | S01 | 즉시 | 끝나거나 timeout(최대 50초)까지 대기 후 상태 |
| `run_selftest()` | S01 | 작업 | 2초 테스트 영상 렌더·검증 |
| `make_thumbnail(template, title, subtitle="", badge="", background={}, variants=1, project_id="", out_name="", overrides={}, return_preview=true)` | S02 | 즉시 | `background`: `{"type":"image","path"}` \| `{"type":"video_frame","path" 또는 "project_id","time"}` \| `{"type":"color","color"}` |
| `suggest_frames(project_id="", video_path="", count=12, skip_start=3.0)` | S02 | 즉시 | 후보 시점 + 밀착 인화(contact sheet) |
| `import_subtitles(project_id, path, lang, mode="replace")` | S03 | 즉시 | SRT/VTT → subtitle.v1. `mode`: `replace` \| `merge_by_time` |
| `get_segments(project_id, offset=0, limit=40, langs=[])` | S03 | 즉시 | 페이지 단위 |
| `update_segments(project_id, updates)` | S03 | 즉시 | `[{"id","start"?,"end"?,"kind"?,"text"?:{lang:str}}]` 부분 병합 |
| `add_segments(project_id, segments)` / `delete_segments(project_id, ids)` | S03 | 즉시 | |
| `validate_subtitles(project_id, style)` | S03 | 즉시 | 겹침·길이·**실제 픽셀 폭** 초과 검사 |
| `build_subtitles(project_id, style)` | S03 | 즉시 | ASS + 언어별 SRT + 합본 SRT |
| `preview_frames(project_id, style, times=[], count=4, return_images=true)` | S03 | 즉시 | 자막 입힌 PNG |
| `render_video(project_id, style, quality="standard", encoder="auto", out_name="")` | S03 | 작업 | 자막 입혀 MP4 |
| `render_preview_clip(project_id, style, start, duration=15)` | S03 | 작업 | 짧은 확인용 |
| `transcribe(project_id, language="", model="", overwrite=false)` | S04 | 작업 | transcript + 자막 초안 |
| `resegment(project_id, max_chars=0, max_duration=0, force=false)` | S04 | 즉시 | 구간 재분할 |
| `romanize(project_id, overwrite=false)` | S04 | 즉시 | `text.roman` 채우기 |
| `get_edit_plan(project_id)` / `set_edit_plan(project_id, plan)` | S05 | 즉시 | edl.v1 |
| `suggest_cuts(project_id, min_silence=0.8, fillers=[])` | S05 | 작업 | 무음·군말 후보 |
| `render_edit(project_id, style="", burn_subtitles=true, quality="standard", encoder="auto", preview_seconds=0, out_name="")` | S05 | 작업 | 컷·인트로·로고·BGM + 자막 시간 재계산 |
| `plan_playlist(sets, mode, rounds=0, hours=0, minutes=0)` | S06 | 즉시 | 예상 길이·용량·호환성 |
| `build_playlist(sets, mode, rounds=0, hours=0, minutes=0, out_name="")` | S06 | 작업 | long 엔진, 무재인코딩 |
| `shorts_highlights(audio, duration=45)` | S06 | 작업 | shorts 엔진 TOP3 |
| `make_short(audio, background, duration=45, start="auto", highlight_rank=1, fit_mode="blur", video_offset=0, fade_sec=0.5, subtitle="", use_nvenc=null, out_name="")` | S06 | 작업 | |
| `make_shorts_batch(audio_dir="", audio_files=[], background_dir="", background_files=[], duration=45, assign="rotate", fit_mode="blur", use_nvenc=null)` | S06 | 작업 | |
| `check_capcut()` | S07 | 즉시 | 읽기 전용 점검 |
| `export_capcut_kit(project_id)` | S07 | 즉시 | SRT·썸네일·폰트 목록·안내문 |
| `make_capcut_draft(project_id, name="")` | S07 | 작업 | 플래그 켜졌을 때만 |

도구 모듈 등록: `studio/tools/<module>.py`마다 `register(mcp)` 함수. `studio/tools/__init__.py`의 목록에서 모두 import.
작업 처리기 등록: `studio/jobs/handlers_<area>.py`. `studio/jobs/__init__.py`에서 모두 import.
S01이 모든 모듈 파일을 빈 상태로 미리 만들어 두므로, 이후 단계는 **자기 모듈만** 채웁니다.

---

## 11. 테스트 마커
`pytest.ini`에 등록: `ffmpeg`(FFmpeg 필요), `windows`(Windows 전용), `slow`(GPU·모델·대용량).
없는 환경에서는 skip. 테스트 미디어는 FFmpeg `lavfi`(testsrc2 + sine)로 테스트 안에서 생성하고 저장소에 넣지 않습니다.
