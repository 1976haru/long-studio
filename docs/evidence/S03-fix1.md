# S03-fix1 실측

- Windows 프로젝트 가상환경에서 `python -m pytest -q tests/test_s03_ass.py` → 12 passed. `test_box_colour_field`는 너비가 다른 두 줄을 렌더해 BorderStyle 3의 붉은 배경과 BorderStyle 4의 연속된 사각형 좌우 가장자리를 확인했다.
- `boxcaps.event_box_supported(settings, force=True)` → `True`. FFmpeg가 만든 RGB 프레임에서 짧은 두 번째 줄의 바깥쪽까지 BackColour가 채워지는지 확인했다. 바이너리 경로·크기·수정 시각이 같으면 프로세스와 디스크 캐시를 재사용한다.
- 1080p 강의 스타일 공통 크기: 한국어 80, 영어 52, 로마자 42, 핵심 표현 60, 보조 문구 38. 세로 스타일은 기존 설정으로 렌더했다.
- `docs/evidence/S03/`의 JPEG 3장을 Pretendard로 다시 렌더했다. 1920×1080 강의 2종과 1080×1920 세로형 원본 프레임을 960px 이내로 줄였다. PowerShell 입력을 UTF-8로 설정한 후 원문 한글이 ASS에 남는 것을 검사하고 JPEG 3장에서도 한글과 카드 모양을 확인했다. 폰트 검사 통과.

| 미리보기 | 바이트 |
|---|---:|
| `lesson_ko_en.jpg` | 25,406 |
| `lesson_ko_roman_en.jpg` | 28,149 |
| `short_vertical_ko_en.jpg` | 28,767 |
