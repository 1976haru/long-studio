# 지시문 S02 — 썸네일: 템플릿 · 한글/일본어 조판 · 자동 축소 · 강조색 · 프레임 후보

- 권장 담당: **Codex** (순수 Python + Pillow, 테스트로 판정이 명확함)
- 선행 조건: S01 `완료`
- 브랜치: `main` (S03과 병렬이면 `s02-thumbnail`)

## 목표
`make_thumbnail` 한 번으로 유튜브 규격(1280×720, 2MB 이하) 썸네일을 1~3안 만들고,
글자가 **절대 영역 밖으로 넘치지 않으며**, 지정한 폰트가 그대로 쓰인다.
AI 이미지 생성은 하지 않는다. 배경은 이미지 파일·영상 프레임·단색 중 하나다.

## 수정 가능 파일
- 새로 작성: `studio/thumbnail/` 아래 전부, `studio/tools/thumbnail_tools.py`, `tests/test_s02_*.py`, `docs/evidence/S02.md`, `docs/evidence/S02/*.jpg`
- 다듬기 허용: `templates/thumbnail/*.json` (스키마는 CONTRACTS §8 그대로)
- 그 외 수정 금지. 새 의존성 금지(Pillow·fontTools만 사용).
- 사용만: `studio.fonts.resolve`, `studio.paths`, `studio.projects`, `studio.ffmpeg`, `studio.errors`

## 권장 모듈 구성
```text
studio/thumbnail/templates.py   로드·검증·점 표기 overrides 적용·variants 전개
studio/thumbnail/markup.py      *강조*, \n, \* 이스케이프 → 스팬 목록
studio/thumbnail/layout.py      줄바꿈·자동 축소·균형 배치 (순수 함수, Pillow 폰트 객체만 받음)
studio/thumbnail/render.py      배경·스크림·그림자·외곽선·배지·저장
studio/thumbnail/frames.py      영상 프레임 추출·후보 점수·밀착 인화
```

## 파트 A — 템플릿
1. CONTRACTS §8 스키마 검증. 틀리면 `invalid_params` + 어느 필드인지(`blocks[0].size_min`).
2. `overrides`/`variants[].overrides`의 점 표기 적용. `blocks.title.color`처럼 role로 블록 지정.
3. 도구 인자 `overrides`는 템플릿 위에, `variants`는 그 위에 적용(우선순위: variant > 도구 인자 > 템플릿).

## 파트 B — 조판 (`layout.py`, 핵심)
글자 폭 측정은 `ImageFont.truetype(path, size, index=face.index, layout_engine=ImageFont.Layout.BASIC)`의
`getlength()`. 외곽선 두께만큼 좌우 여유를 뺀 폭을 쓴다. 줄 높이 = (ascent + descent) × `line_spacing`.

1. **끊는 단위**
   - 한국어·영어: 공백 기준 어절이 1순위. 한 어절이 한 줄보다 길면 그 어절만 글자 단위로 끊는다.
   - 일본어: 글자 단위. 금칙 처리 — 줄 머리 금지 `、。，．・：；？！ー」』）】〕〉》ゝゞぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ々`,
     줄 끝 금지 `「『（【〔〈《`.
   - 한국어도 `. , ! ? ) 」 』`로 줄을 시작하지 않는다. 줄 앞뒤 공백 제거.
   - `*강조*` 구간은 색만 다를 뿐 끊기 규칙은 같다(구간 중간에서 끊겨도 색 유지).
2. **자동 축소**: `size_max`에서 2px씩 줄이며 `max_lines`와 상자 높이 안에 드는 첫 크기를 쓴다.
3. **균형 배치**: 정한 크기에서 줄 수가 같게 유지되는 가장 좁은 폭을 이분 탐색해 그 폭으로 다시 줄바꿈한다
   (마지막 줄에 1~2글자만 남는 현상 방지).
4. `size_min`으로도 안 들어가면 `text_too_long`. hint에 "제목은 약 N자 이내" — N은 `size_min`·`max_lines`에서 실제로 들어가는 글자 수.
5. 폰트에 없는 글자(이모지 등)가 있으면 `glyph_missing` + 해당 글자 목록(fontTools cmap으로 사전 검사).
6. 결과: 줄 목록(각 줄의 스팬·폭), 최종 크기, 각 줄의 그릴 좌표(정렬 `left|center|right`, `valign top|middle|bottom`).

## 파트 C — 렌더 (`render.py`)
1. 배경
   - `image`: EXIF 회전 보정, `fit: cover|contain`, `focus [x,y]`(0~1) 기준 자르기.
   - `video_frame`: `path` 또는 `project_id`(원본 영상)의 `time`초 프레임을 FFmpeg로 추출
     (`-ss <t> -i <src> -frames:v 1`, cwd=작업 임시 폴더, 상대 출력 파일명, 10초 타임아웃).
   - `color`: `#RRGGBB` 또는 `linear:#111111,#333333`(세로 그라디언트).
   - `blur`(가우시안 반경), `darken`(0~1, 검은색 곱하기).
2. 스크림: `left`(왼쪽→오른쪽 60% 지점까지 불투명도→0), `bottom`(아래→위 50%), `full`(균일), `none`.
3. 글자: 그림자 레이어(가우시안 블러 후 offset 합성) → 외곽선(`stroke_width`, `stroke_fill`) → 본문·강조색.
   `badge`는 `fill` 둥근 사각형(반지름 = 높이의 25%) + `padding`.
4. `auto_color: true`면 텍스트 상자 영역의 평균 휘도(스크림 적용 후)가 0.55 초과일 때
   글자색을 `dark_color`(없으면 `#111111`)로, 외곽선을 흰색·절반 두께로 바꾼다.
5. `safe_area.avoid_bottom_right`(가로·세로 비율) 영역과 글자 픽셀이 겹치면 warning(유튜브 재생시간 표시 위치).
6. 저장: RGB PNG. 2MB 초과면 JPEG 품질 92 → 88 → 85 → 80 순으로 낮춰 2MB 이하. 파일명
   `<out_name 또는 safe_name(title)>_<A|B|C>.<png|jpg>`, 위치 `paths.resolve_output_dir(project_id)`, 덮어쓰기 금지.
7. 여러 안: 기본안(A) + 템플릿 `variants` 순서대로 최대 `variants`개. 요청이 템플릿 보유 수보다 많으면 있는 만큼 + warning.
8. 미리보기 `<이름>_preview.jpg`: 각 안을 가로 640px로 나란히 + 그 아래 각 안을 가로 168px(유튜브 피드 작은 크기)로.
   `return_preview=true`면 이 미리보기를 MCP 이미지 콘텐츠(JPEG, 가로 최대 1280px, 300KB 이하)로 함께 반환한다.
   (FastMCP의 이미지 반환 방식은 설치된 SDK 버전 문서 확인. 이미지 콘텐츠를 못 쓰는 클라이언트를 위해 경로도 항상 반환)
9. 프로젝트가 있으면 `projects.add_output(type="thumbnail")`.

## 파트 D — 프레임 후보 `suggest_frames` (`frames.py`)
1. `skip_start`부터 영상 끝 1초 전까지 `count`개 시점을 균등 추출(`-ss` 입력 앞 탐색, 가로 480px 축소, 시점당 5초 타임아웃).
2. 점수: 선명도(가장자리 검출 필터 후 분산) + 노출(평균 휘도가 0.45에서 멀수록 감점) + 거의 검정/흰 화면 제외.
3. 결과: 시점·점수 목록(시간순) + 4열 밀착 인화(각 칸 아래 `mm:ss`와 순위) JPEG, `return_preview`처럼 이미지 콘텐츠 반환.
4. **25초 제한**: 처음 2개 프레임 추출 시간으로 전체를 추정해 넘치면 `count`를 줄이고 warning.
5. 도구 설명에 "고른 시점을 make_thumbnail의 background.time으로 넘기면 된다"고 적는다.

## 파트 E — 도구 등록 (`thumbnail_tools.py`)
CONTRACTS §10의 `make_thumbnail`, `suggest_frames`. 둘 다 즉시형, `@tool_safe`.
`status()`는 템플릿 수와 마지막 생성 결과 경로를 반환.

## 파트 F — 테스트 (`tests/test_s02_*.py`)
한글 폰트가 필요한 테스트는 색인에서 한글 지원 폰트를 아무거나 찾아 쓰고(`malgun.ttf`, Noto CJK 등), 없으면 skip.
1. 조판: "이 멜로디 기억나?", "그날, 로마에서", 공백 없는 "한국어존댓말완전정복특강" → 모든 글자 상자가 영역 안.
2. 40자 제목은 자동 축소로 들어감 / 200자 제목은 `text_too_long` + hint의 N이 실제로 들어가는 수와 일치(N자 문자열은 통과, N+3자는 실패).
3. 균형: 두 줄 결과에서 마지막 줄 폭 ≥ 첫 줄 폭의 35%(단일 긴 어절 예외).
4. 일본어 금칙: 줄 머리에 `。` `」`가 오지 않음.
5. 강조 스팬: `*존댓말*` 구간이 layout 결과에서 accent 색으로 표시됨.
6. `glyph_missing`: 이모지 포함 제목.
7. 2MB: 1280×720 무작위 잡음 배경 → 결과 파일 ≤ 2MB(JPEG 전환 확인).
8. safe_area 경고: 오른쪽 아래까지 가는 상자 템플릿 → warning 발생.
9. (ffmpeg) `video_frame` 배경, `suggest_frames`가 60초 테스트 영상에서 12개·25초 이내.
10. 한글·공백·괄호 경로, 같은 이름 반복 생성 시 `_1` 붙음.
11. 성능: 1장 1.5초 이내, 3안+미리보기 6초 이내(프레임 추출 제외).

## 통과 기준
1. 위 테스트 전부 통과, `pytest -q` 전체 통과.
2. `docs/evidence/S02/`에 템플릿 3종 × 제목 2개(짧은 것·긴 것) 미리보기 JPEG 6장(각 가로 640px, 150KB 이하)과
   사용한 폰트·제목을 `S02.md`에 기록. 글자 넘침·잘림이 없어야 한다.
3. MCP 클라이언트(S01 통합 테스트 방식)로 `make_thumbnail` 호출 → 파일 생성·응답 20KB 이하.

## 하지 말 것
- AI 이미지 생성·외부 API 호출.
- 넘치는 글자를 말줄임(…)으로 몰래 자르기. 넘치면 반드시 `text_too_long`.
- `core_tools.py`, CONTRACTS, 다른 단계 파일 수정.

## 끝나면 사용자에게 출력할 것
1. `docs/evidence/S02/` 미리보기 6장을 보고 템플릿 디자인 수정 의견 주기
2. 연결된 Codex에서: "inbox의 강의.mp4로 썸네일 후보 프레임 보여주고, '존댓말 5분 정리'로 3안 만들어줘"
