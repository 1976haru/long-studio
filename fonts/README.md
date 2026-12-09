# fonts

**TTF/OTF/TTC 파일을 이 폴더에 넣으면 끝입니다. 시스템에 설치할 필요가 없습니다.**
하위 폴더도 읽습니다. 이 폴더의 폰트는 같은 이름의 시스템 폰트보다 우선합니다.
폰트 파일은 git에 올라가지 않습니다(`.gitignore`).

## 권장 폰트 (모두 SIL Open Font License — 상업적 사용 가능)
| 폰트 | 용도 | 받는 곳 |
|---|---|---|
| Pretendard | 한국어 자막·썸네일 기본 | https://github.com/orioncactus/pretendard (Releases의 `Pretendard-*.otf`) |
| Noto Sans KR | 한국어 대체 | https://fonts.google.com/noto/specimen/Noto+Sans+KR |
| Noto Sans JP | 일본어 | https://fonts.google.com/noto/specimen/Noto+Sans+JP |
| Noto Serif KR | 감성 썸네일(`playlist_cafe`) | https://fonts.google.com/noto/specimen/Noto+Serif+KR |
| 나눔명조 | 명조 대체 | https://hangeul.naver.com/font |

넣은 뒤 Codex/Claude Code에서 `list_fonts`를 호출하면 패밀리 이름·굵기·한글 지원 여부가 보입니다.
템플릿의 `font`에는 그 패밀리 이름(또는 "나눔명조" 같은 다른 언어 이름)을 씁니다.
