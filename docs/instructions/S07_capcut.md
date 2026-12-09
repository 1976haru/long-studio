# 지시문 S07 — CapCut: 상태 점검 · 키트 내보내기 · 폰트 설치 배치 · 초안 쓰기(검증 후 켜는 플래그)

- 권장 담당: **Claude Code** (사용자 PC의 CapCut 상태를 실측해야 함)
- 선행 조건: S03 `완료`
- 브랜치: `main`

## 배경 (이 단계의 원칙)
CapCut에는 공개 API가 없다. 커뮤니티 도구들은 CapCut 초안 폴더의 JSON을 직접 쓰는데,
최신 버전은 외부 도구가 만든 초안을 "손상됨"으로 거부하거나 수정을 무시한다는 보고가 있고,
중국판(剪映) 6.0+는 초안을 암호화한다. 어떤 방식도 MP4 내보내기는 자동이 아니다.
그래서 **기본 경로는 "키트 전달"**(SRT·폰트·썸네일을 CapCut이 정식으로 가져오는 형식으로 넘김)이고,
초안 직접 쓰기는 **이 PC의 CapCut 버전에서 실제로 열리는 것이 확인된 경우에만** 켜는 선택 기능이다.
초안 쓰기가 이 PC에서 안 되는 것으로 판명나도 이 단계는 **실패가 아니다**(결과를 기록하고 끝).

## 수정 가능 파일
- 새로 작성: `studio/capcut/` 아래(`detect.py kit.py draft.py fonts_install.py`), `studio/tools/capcut_tools.py`,
  `studio/jobs/handlers_capcut.py`, `INSTALL_FONTS_FOR_CAPCUT.bat`, `CAPCUT_DRAFT_TEST.bat`, `CAPCUT_DRAFT_ENABLE.bat`,
  `CAPCUT_DRAFT_DISABLE.bat`, `tests/test_s07_*.py`, `docs/evidence/S07.md`
- 수정 허용: `requirements-capcut.txt`(초안 라이브러리, 버전 `==` 고정)
- 사용만: S03 `write_srt`, `load_doc`, `studio.fonts`, `studio.settings`(읽기 + 아래 배치파일의 플래그 쓰기만)
- 그 외 수정 금지.

## 파트 A — 점검 `check_capcut` (즉시형, **읽기 전용**)
1. 초안 폴더 후보: 설정 `capcut.drafts_root` → `%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft` →
   `%LOCALAPPDATA%` 아래 `CapCut*` 폴더에서 `com.lveditor.draft` 탐색(깊이 4) →
   중국판 `%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft`(발견 시 `edition: "jianying"`).
2. 설치 버전: `%LOCALAPPDATA%\CapCut\Apps\<버전>\` 폴더 이름, 초안 JSON의 버전 필드(`app_version`, `new_version`, `platform.app_version` 등 있는 것).
3. 실행 중 여부: `tasklist /FI "IMAGENAME eq CapCut.exe" /FO CSV /NH` 파싱(추가 패키지 없이).
4. 최근 초안 10개: 이름, 수정 시각, 들어 있는 파일(`draft_content.json`, `draft_info.json`, `draft_meta_info.json`,
   `template-2.tmp`, `.locked` 등), 평문 여부(공백 뒤 첫 글자가 `{`이고 JSON 파싱 성공, 20MB 이하만 읽음), 버전 필드.
5. 판정: `kit: "ok"`(항상), `draft_write`:
   - `blocked` — 초안이 암호화(평문 아님) 또는 중국판 6.0 이상
   - `disabled` — 플래그 꺼짐(기본)
   - `unverified` — 플래그는 켜졌으나 현재 버전 ≠ `verified_app_version`(CapCut 업데이트 감지)
   - `enabled` — 플래그 켜짐 + 버전 일치 + 평문
   이유 목록과 다음 행동(한국어) 포함.

## 파트 B — 키트 `export_capcut_kit` (즉시형)
프로젝트 `out/capcut_kit_<시각>/`에:
1. 언어별 SRT + 합본 SRT(S03 `write_srt`, UTF-8 BOM 없음) — 원본 영상 시간 기준.
2. 프로젝트의 최신 썸네일 사본(있으면).
3. `fonts_needed.txt`: 스타일이 쓰는 패밀리·굵기·파일 경로, 그리고 그 폰트가 Windows에 설치돼 있는지(설치 안 됐으면
   "INSTALL_FONTS_FOR_CAPCUT.bat 실행" 안내). CapCut PC는 Windows에 설치된 TTF/OTF를 글꼴 목록에 보여준다.
4. `source_video.txt`: 원본 영상 절대경로(영상은 복사하지 않음 — 수 GB).
5. `HOW_TO_KO.txt`: 새 프로젝트 → 영상 가져오기 → 자막 파일(SRT) 가져오기 → 자막 스타일 일괄 적용 → 폰트 선택 → 내보내기.
   "메뉴 이름은 CapCut 버전에 따라 다를 수 있음" 명시. 언어별로 트랙을 나눠 가져오는 방법(언어별 SRT 사용)도.
응답: 폴더 경로·파일 목록. `add_output(type="kit")`.

## 파트 C — 폰트 설치 배치 (`fonts_install.py` + `INSTALL_FONTS_FOR_CAPCUT.bat`, **사용자가 직접 실행할 때만**)
1. `fonts/`의 폰트를 `%LOCALAPPDATA%\Microsoft\Windows\Fonts`에 복사하고
   `HKCU\Software\Microsoft\Windows NT\CurrentVersion\Fonts`에 `"<전체 이름> (TrueType|OpenType)" = <경로>` 등록(관리자 권한 불필요),
   그 뒤 `WM_FONTCHANGE` 브로드캐스트. 이미 설치된 건 건너뜀. 결과 요약 출력, "CapCut을 다시 시작하세요".
2. MCP 도구로 노출하지 않는다(시스템 상태 변경은 사용자 실행만).

## 파트 D — 초안 쓰기 (`draft.py`, 기능 플래그)
1. 라이브러리: `pycapcut`(pyJianYingDraft 계열 CapCut판) 등 후보를 **설치된 패키지의 README·소스로 확인**하고
   `requirements-capcut.txt`에 버전 고정. 이 단계에서 필요한 건 다음 네 가지뿐이다:
   새 초안 만들기 / 영상 1개 트랙 추가 / 텍스트 구간 여러 개 추가(언어별 트랙) / 저장.
   라이브러리가 이 PC의 CapCut 초안 형식을 못 만들면 `capcut_unsupported`로 기록하고 파트 D를 종료한다.
2. `CAPCUT_DRAFT_TEST.bat` → `python -m studio.capcut.draft --smoke`:
   CapCut 실행 중이면 거부. lavfi 10초 영상(`data/cache`에 생성) + 텍스트 "Long Studio test" + 자막 3개로
   **새 초안** `LS_SMOKE_<시각>`을 만든다. 출력: "CapCut을 열어 이 초안이 목록에 보이고, 열리고, 재생되고, 글자가 보이는지 확인한 뒤
   CAPCUT_DRAFT_ENABLE.bat 실행".
3. `CAPCUT_DRAFT_ENABLE.bat`: 콘솔에서 `Did the test draft open and play correctly? [y/N]` 질문 → `y`면
   `capcut.draft_write_enabled=true`, `verified_app_version=<현재 감지 버전>` 저장. `CAPCUT_DRAFT_DISABLE.bat`은 false로.
4. `make_capcut_draft`(작업형 `capcut_draft`) 전제 조건 — 하나라도 어긋나면 해당 에러:
   플래그 켜짐(`capcut_draft_disabled`) / 현재 버전 == 검증 버전(아니면 `capcut_draft_disabled` + "CapCut 업데이트됨, 테스트 다시") /
   CapCut 실행 중 아님(`capcut_running`) / 평문 초안(`capcut_unsupported`).
5. 동작: **새 초안 폴더만** 만든다(`LS_<프로젝트>_<시각>`). 기존 초안 폴더는 읽지도 쓰지도 않는다.
   원본 영상 트랙 + 언어별 텍스트 트랙(자막 문서 `dialogue` 구간, 원본 시간). 글꼴은 CapCut 기본값
   (사용자 폰트 지정은 v1.0 범위 밖 — CapCut에서 일괄 적용). 저장 후 생성 파일 존재·JSON 파싱 확인.

## 파트 E — 도구 (`capcut_tools.py`)
CONTRACTS §10의 `check_capcut`, `export_capcut_kit`, `make_capcut_draft`. `status()`는 `check_capcut` 요약(가볍게, 초안 JSON은 읽지 않음).

## 파트 F — 테스트 (`tests/test_s07_*.py`)
1. 가짜 초안 폴더(평문 초안·암호화처럼 보이는 바이너리 초안·`.locked`·버전 필드 다양)로 판정 4종 확인.
2. 키트: 파일 구성, SRT BOM 없음, 한글 경로.
3. 플래그·전제 조건 로직(가짜 감지 결과 주입).
4. **기존 초안 보호**: 초안 작성 함수 실행 전후로 기존 초안 폴더들의 파일 목록·수정 시각이 완전히 같음.
5. (windows, slow) 실제 CapCut 환경 smoke — 사용자 PC에서만.

## 통과 기준
1. `pytest -q` 전체 통과.
2. `docs/evidence/S07.md`(사용자 PC 실측):
   - `check_capcut` 결과 전문(버전·평문 여부·판정)
   - 키트의 SRT를 CapCut에 가져왔을 때 한글이 깨지지 않는지(사용자 확인)
   - `INSTALL_FONTS_FOR_CAPCUT.bat` 후 CapCut 글꼴 목록에 Pretendard가 보이는지(사용자 확인)
   - 초안 smoke 결과: `enabled` 또는 `unsupported/blocked`(둘 다 합격 — 결과와 이유만 정확히)

## 하지 말 것
- 기존 초안 수정·삭제·이동. 초안 폴더 정리 기능.
- CapCut 프로세스 종료·실행 자동화.
- 레지스트리·폰트 설치를 MCP 도구로 노출.

## 끝나면 사용자에게 출력할 것
1. `INSTALL_FONTS_FOR_CAPCUT.bat` 실행 후 CapCut 글꼴 목록 확인
2. (초안 기능 원하면) CapCut 끄고 `CAPCUT_DRAFT_TEST.bat` → CapCut에서 확인 → `CAPCUT_DRAFT_ENABLE.bat`
