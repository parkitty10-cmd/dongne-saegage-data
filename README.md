# 우리 동네 뭐 생겼지 — 자료 자동 갱신

행정안전부 공공데이터(일반음식점·휴게음식점 인허가)를 매일 한국시간 05:17에 받아 정적 JSON으로 게시합니다. Python 3.12, Node.js 24와 기본 라이브러리만 사용합니다.

1. 이 폴더를 공개 저장소의 기본 브랜치에 올립니다.
2. Settings → Pages → Source를 **GitHub Actions**로 설정합니다.
3. Settings → Secrets and variables → Actions에 **DATA_GO_KR_KEY** secret을 등록합니다. 인코딩 키와 디코딩 키를 모두 지원합니다.
4. Actions → Update restaurant data → Run workflow로 기본 브랜치에서 첫 수동 실행을 합니다. push로 실행되지 않습니다.
5. 앱을 빌드할 때 `VITE_DATA_URL=https://ACCOUNT.github.io/REPOSITORY/data/`를 지정합니다. 앱 변경·배포는 별도입니다.

GitHub Pages는 HTTPS와 `Access-Control-Allow-Origin: *`로 자료를 제공합니다. 첫 게시 후 실제 응답 헤더도 확인하세요.

2026-12-22 공지로 바뀐 새 API(`_v2`)는 지역 코드가 필수라, 시도별 전체 코드 16개(`fetch.py`의 `REGIONS`)로 나누어 받습니다. 행정구역이 바뀌면 이 목록을 확인하세요.

다운로드는 같은 한국 날짜의 완료된 페이지를 이어받으며 최초 시도 뒤 최대 3번 재시도합니다(60·120·180초 대기). 일별 요청 예산도 재시도 사이에 유지합니다. 날짜가 바뀌면 새 날짜 폴더로 받습니다. API 원본이 수집 중 변하면 전체 건수 검사에서 실패할 수 있습니다.

`python download_all.py` → `python build_all.py` → `node scripts/copy-data.mjs` → `node scripts/check-data.mjs` 순서입니다. 키는 받기 단계의 환경변수에서만 읽습니다. 다운로드 결과는 `raw/YYYYMMDD`, 중간 JS는 `build/data`, 게시 결과는 `site/data/index.json`, `site/data/area_*.json`입니다. 이 세 폴더는 커밋하지 않습니다.

검사는 기존 형식·참조·sample 금지·버전·내용 해시 검사에 가게 20,000곳 이상, 동네 2,000곳 이상, 한국 날짜 기준 updated 7일 이내를 더합니다. 기준은 `scripts/check-data.mjs` 상수입니다. 검사 실패 시 게시 잡이 실행되지 않아 기존 Pages 자료가 유지됩니다.

배포 성공 후에만 별도 잡이 `status.json`(updated, shopCount, areaCount, executedAt)을 커밋하고 `gh workflow enable update.yml`을 실행합니다. 실행 시각은 UTC ISO 형식입니다. 이 잡만 contents/actions 쓰기 권한을 갖습니다. 브랜치 보호·저장소 정책에서 이 상태 커밋을 허용해야 합니다. 공개 저장소는 60일 무활동 시 schedule이 꺼지며, 꺼진 상태에서는 수동 재활성화가 필요합니다. 지속적인 실패도 확인하세요.

오프라인 검증:

```sh
python -m unittest discover -s tests -v
node --test tests/*.test.mjs
python build_all.py --raw raw/20261222
node scripts/copy-data.mjs
node scripts/check-data.mjs
```

마지막 명령은 실행일 기준 최신성도 검사합니다. 과거 원본으로는 날짜 경과에 따라 실패합니다. 키 파일·개인정보를 저장소에 넣지 마세요.
