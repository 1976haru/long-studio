# 지시문 S04 — 음성인식 · 자막 구간 나누기 · 로마자

- 권장 담당: **Codex** (구간 규칙·로마자는 순수 함수 + 테스트로 판정. 실제 모델 실행만 사용자 PC 실측)
- 선행 조건: S03 `완료` (자막 문서 `studio.subtitles.model` 사용)
- 브랜치: `main`

## 목표
`transcribe` 한 번으로 강의 영상의 단어별 시간 정보(`transcript.json`)와 **바로 번역을 채울 수 있는 자막 초안**
(`subtitle.json`)을 만든다. 사람이 고친 자막은 절대 자동으로 덮어쓰지 않는다.

## 수정 가능 파일
- 새로 작성: `studio/stt/` 아래(`engine.py segmenter.py romanize.py`), `studio/tools/stt_tools.py`,
  `studio/jobs/handlers_stt.py`, `tests/test_s04_*.py`, `tests/fixtures/s04/*`, `docs/evidence/S04.md`
- 수정 허용: `requirements-stt.txt`(faster-whisper), `requirements.txt`(로마자 라이브러리 **한 줄만** 추가 가능), `INSTALL_STT.bat`
- 사용만: `studio.subtitles.model`(load_doc/save_doc/validate_segments), `studio.projects`, `studio.jobs.registry`
- 그 외 수정 금지.

## 파트 A — 엔진 래퍼 (`engine.py`)
1. `faster-whisper`는 **함수 안에서 지연 import**. 도구는 enqueue 전에 `importlib.util.find_spec("faster_whisper")`로 확인해
   없으면 `stt_unavailable`(hint: `INSTALL_STT.bat 실행`). MCP 서버 시작 속도에 영향 없어야 함.
2. 장치: `stt.device=auto` → CUDA 장치가 있으면 `cuda`/`float16`, 없으면 `cpu`/`int8` + `stt.cpu_fallback_model`.
   모델 다운로드 위치는 `data/cache/models`(최초 1회 수 GB — 진행 메시지 "모델 내려받는 중(최초 1회)").
3. CUDA 라이브러리 오류(Windows에서 cuBLAS/cuDNN 누락 등)로 모델 로드가 실패하면 **CPU로 자동 전환**하고
   warning + hint("faster-whisper README의 Windows GPU 설치 안내 참고")를 남긴다. 작업 자체는 계속.
4. 옵션: `word_timestamps=True`, `vad_filter=True`, `beam_size=5`, `language`(프로젝트 `spoken_language`, `auto`면 None),
   `initial_prompt` = 프로젝트 `glossary`를 쉼표로 이은 문자열(200자 이내). 설치된 버전에 `hotwords` 인자가 있으면 같은 용어로 사용.
5. **테스트·통합용 가짜 엔진**: 환경변수 `LONG_STUDIO_STT_FAKE`가 transcript.v1 JSON 파일 경로를 가리키면
   모델 대신 그 내용을 구간 단위로 내보낸다(진행률·취소 동작은 실제와 동일). S08 통합 테스트가 이걸 쓴다.

## 파트 B — 작업 `transcribe` (`handlers_stt.py`)
1. 오디오 추출: `-vn -ac 1 -ar 16000 -c:a pcm_s16le audio.wav` (cwd=workdir, 진행률 0~0.1).
2. 인식: 구간이 나올 때마다 `segment.end / 길이`로 진행률 0.1~0.95, 구간 사이마다 `ctx.check_cancel()`.
3. `transcript.json`(CONTRACTS §5) 저장. 단어 텍스트의 앞뒤 공백 정리.
4. 자막 초안 생성(파트 C) →
   - `subtitle.json`이 없거나 `edited=false`면 덮어씀(`mark_edited=False`).
   - `edited=true`이고 `overwrite=false`면 `subtitle.draft.json`에 저장하고 warning `subtitle_edited`(실패 아님).
5. result: 구간 수, 감지 언어, 모델, 장치, `speed_x`, 초안 저장 위치.

## 파트 C — 구간 나누기 (`segmenter.py`, 순수 함수)
입력: 단어 목록(시작·끝·텍스트), 언어. 출력: `dialogue` 구간 목록(`text[언어]`), id `s0001`부터.
규칙(기본값은 함수 인자로 바꿀 수 있게):
1. 문장 끝 부호(`. ? ! 。 ？ ！`) 뒤에서 끊는다.
2. 단어 사이 무음이 `pause_split`(0.6초) 이상이면 끊는다.
3. 한 구간 최대 `max_duration` 6.0초, 최대 글자 `max_chars`(ko·ja 28, en 70, 공백 포함). 넘으면 그 안에서
   가장 긴 무음 지점 → 쉼표 → 어절 경계 순으로 끊는다. 단어 중간은 절대 끊지 않는다.
4. 최소 길이 0.8초: 짧으면 다음 구간 시작 전까지 끝을 늘리고, 그래도 짧으면 이웃과 합친다(합쳐서 max를 넘으면 그대로 둠).
5. 구간 사이 틈이 0.3초 미만이면 앞 구간 끝을 `다음 시작 − 0.04`로 늘린다(깜빡임 방지).
6. 결과는 `validate_segments` 통과가 보장되어야 한다.
`resegment` 도구: transcript에서 다시 나눈다. `edited=true`인데 `force=false`면 `subtitle_edited` 실패.
`max_chars`/`max_duration`이 0이면 기본값.

## 파트 D — 로마자 (`romanize.py`)
1. 국어의 로마자 표기법(발음 기준: 같이→gachi, 국물→gungmul)을 따른다. 후보 라이브러리 2개 이상
   (예: `korean-romanizer`, `hangul-romanize`)를 아래 20개 단어로 채점해 **정확도가 높은 쪽**을 채택하고 결과를 evidence에 기록.
   ```text
   같이 gachi | 국물 gungmul | 신라 silla | 좋다 jota | 학교 hakgyo | 해돋이 haedoji | 낳지 nachi
   백마 baengma | 종로 jongno | 왕십리 wangsimni | 알약 allyak | 안녕하세요 annyeonghaseyo
   감사합니다 gamsahamnida | 읽다 ikda | 먹어요 meogeoyo | 한국어 hangugeo | 좋아요 joayo
   괜찮아요 gwaenchanayo | 맛있어요 masisseoyo | 천천히 cheoncheonhi
   ```
   목표 16/20 이상. 못 미치면 틀린 유형에 대한 보정 규칙을 직접 추가해 16 이상으로.
2. `romanize(project_id, overwrite=false)`: `text.ko`가 있고 `roman`이 비어 있는(또는 overwrite) 구간을 채움. 문장부호·영문·숫자는 그대로.
   프로젝트 `subtitle_languages`에 `roman`이 없으면 hint로 `update_project` 방법을 알려준다(자동 변경 금지).

## 파트 E — 도구 등록 (`stt_tools.py`)
CONTRACTS §10의 `transcribe`(작업형), `resegment`, `romanize`(즉시형).
`status()`: faster-whisper 설치 여부·버전, CUDA 사용 가능 여부(설치돼 있을 때만, 지연 import), 설정 모델명.

## 파트 F — 테스트 (`tests/test_s04_*.py`)
faster-whisper 없이 돌아가야 한다(가짜 엔진 사용).
1. 구간 규칙 12개 이상: 문장부호, 무음, 최대 길이·글자, 단어 비분할, 최소 길이 연장/병합, 틈 메우기, 영어/일본어 각 1개 이상.
2. 로마자 20단어 정확도 ≥ 16, 문장부호·영문 보존.
3. 가짜 엔진 작업: transcript·subtitle 생성 / `edited=true` 문서는 draft로 저장 / 취소 동작.
4. faster-whisper 미설치 환경에서 `transcribe` → `stt_unavailable`, MCP 서버 시작 시간 변화 없음.
5. (slow) 실제 모델: `tests/media/sample_ko.wav`(사용자가 넣는 파일, 저장소 미포함)가 있을 때만.

## 통과 기준
1. `pytest -q` 전체 통과(실제 모델 테스트는 skip 허용).
2. `docs/evidence/S04.md`: 로마자 채점표, 채택 라이브러리와 보정 규칙.
3. **사용자 PC 실측**(사용자가 `INSTALL_STT.bat` 후 실행, 결과를 기록): 실제 강의 영상 1편으로 장치·모델·처리 시간·`speed_x`,
   무작위 10구간을 미리보기로 확인해 시작 시간 오차 0.3초 이내인 구간 수(목표 9/10).
   에이전트가 직접 못 하면 "사용자 확인 대기"로 표시하고 확인 방법을 적는다.

## 하지 말 것
- 자동 번역 구현(번역은 LLM 몫).
- `edited=true` 자막 덮어쓰기.
- 모델을 저장소나 `data/` 밖에 내려받기, 모델 파일 커밋.

## 끝나면 사용자에게 출력할 것
1. `INSTALL_STT.bat` 실행(최초 모델 다운로드 수 GB)
2. Codex에서: "강의.mp4 프로젝트 음성인식 돌리고, 끝나면 40개씩 영어 번역 채운 다음 로마자도 넣어줘"
