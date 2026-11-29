# 통합 MVP 검증 기록

2026-11-29에 구현 커밋 `20533ae0067109dc13bd85c2ed79e1871e65802d`의 API, 별도 worker, fixture CLI, 빌드된 프런트엔드를 연결해 확인했다. 아래 기록에서 실제 ELF 실행·분석 건수는 **0건**이다.

## 실행 환경과 결과

| 확인 항목 | 환경과 명령 | 결과 |
| --- | --- | --- |
| 코어·계약·worker·API | Windows 11 x64, CPython 3.12.10 및 3.14.10, `uv run --locked pytest -q` | 각 62건 통과 |
| 공통 계약 예시 | `uv run --locked python -m contracts.validate --examples` | 정적·동적 예시 2쌍의 스키마, 요청 바이트 해시와 근거 검증 통과 |
| 프런트엔드 | Node 26.13.1, npm 12.2.2, `npm ci --prefix frontend`, `npm run build --prefix frontend` | TypeScript 검사·Vite 프로덕션 빌드 통과 |
| 공개 API와 별도 worker | 테스트용 데이터 디렉터리에서 `examples/verify_fixture.py` 실행 | 14개 시나리오의 모의 판정·비교 수·실제 실적 분리 통과 |
| 화면에서 원시 근거까지 | 빌드된 화면, Chromium, Playwright | 1건 통과. 작업 등록, 양측 stdout, 원시 다운로드, 16진수 표시, 390px 레이아웃 확인 |
| 오프라인 보고서 | 아래 ZIP을 독립 검증 | 입력·근거·로그 등 17개 저장 파일의 크기와 SHA-256 일치, HTML 링크 23개 모두 ZIP 내부 파일과 연결 |

Python 의존성은 uv 0.13.8로 설치했다. 검증에 사용한 버전은 FastAPI 0.165.0, Pydantic 2.14.4, Uvicorn 0.55.0, jsonschema 4.26.0이다.

## 확인한 판정

다음 건수는 **fixture 기준**이다. 동적 검사를 요청한 모든 행의 실제 기능 판정은 `inconclusive`, 동적 미요청 행은 `not_evaluated`였다. 전체 실행 ID와 모듈별 시도 ID는 [검증 기록 JSON](verification/receipt.json)에 있다.

| 조건 | 계획 / 실행 / 비교 / 미완료 | 모의 판정 | 보고서 |
| --- | --- | --- | --- |
| 필수 항목 모두 일치 | 2 / 2 / 2 / 0 | consistent_on_tested_inputs | complete |
| 유효한 불일치와 누락 동시 발생 | 2 / 1 / 1 / 1 | mismatch | partial |
| 정적만 요청 | 0 / 0 / 0 / 0 | not_evaluated | complete |
| 동적 요청 후 케이스 0건 | 0 / 0 / 0 / 0 | inconclusive | partial |
| 일치 1건과 누락 1건 | 2 / 1 / 1 / 1 | inconclusive | partial |
| 정적만 실패, 동적 모두 일치 | 2 / 2 / 2 / 0 | consistent_on_tested_inputs | partial |
| 양쪽 timeout 또는 signal (각각 실행) | 2 / 2 / 0 / 2 | inconclusive | partial |
| 분석기 오류 또는 미지원 (각각 실행) | 2 / 0 / 0 / 2 | inconclusive | partial |
| 재구현 stdout 잘림 | 2 / 2 / 0 / 2 | inconclusive | partial |
| stderr만 다름, 비교 끔 / 켬 (각각 실행) | 2 / 2 / 2 / 0 | consistent_on_tested_inputs / mismatch | complete |
| 잘못된 요청 해시 | 2 / 0 / 0 / 2 | inconclusive | partial |

worker 테스트는 대기 중 취소, 실행 중 취소, 제한 시간, 동시 worker 기동 거부, 재시도 ID와 이전 근거 보존을 검사했다. 실제 분석기 역할의 테스트 프로세스와 자식을 실행한 뒤 worker를 강제 종료하는 시험에서는 두 프로세스의 연결 종료, 이전 시도의 `interrupted` 및 수용 거부, 요청과 진단 로그의 복구를 확인했다.

판정 테스트는 요청 바이트·대상 해시·run/attempt ID·정책·케이스 목록 변조, 경로 이탈을 확인했다. 개별 입력이나 근거가 누락되거나 크기·해시 필드가 손상됐을 때 다른 케이스의 유효한 불일치가 남았다. 새 시도가 일치해도 이전 불일치가 남는 경우도 검사했다. 실제 모드의 판정 규칙은 테스트용 관측 레코드로 검증했다.

## 재현과 원시 근거

[혼합 케이스 근거 ZIP](verification/mixed-evidence.zip)을 풀어 `report.html`을 열면 입력과 양쪽 출력·종료 기록, 분석기 로그로 이동한다. `report.json`의 `archive_path`가 같은 파일을 가리킨다.

- 실행 ID `bcab440d-aef2-445c-a303-3ee44cb6a9b8`
- 불일치 시도 `004b595e-31e3-429d-910b-b1251a1aef8f`, 케이스 `line`
- ZIP SHA-256 `83656052064af346921240ccadf9342bb5ac72fdaf90ab6168087a9c411eff40`

같은 시나리오를 다시 실행하려면 검증용 API와 worker를 시작한 뒤 저장소 루트에서 다음을 실행한다. 결과는 새 디렉터리에 저장되며 각 작업마다 새 ID가 발급된다.

```sh
uv run --locked python examples/verify_fixture.py --base-url http://127.0.0.1:8765 --output .local/my-verification
```

아래 화면은 별도 브라우저 검증에서 연 모의 불일치 케이스다. 양쪽 종료 코드는 0이고 재구현 stdout에 추가 바이트가 관측됐다.

![모의 케이스의 양쪽 종료 상태, stdout과 원시 파일 조회 화면](fixture-evidence.png)

## 실제 분석 인수 상태

| 항목 | 상태 | 진행 조건 |
| --- | --- | --- |
| 실제 정적 구조 비교 | **BLOCKED** | 정적 팀의 분석기 CLI, 버전, 검증용 ELF 쌍, 함수·CFG 대응 기대값 |
| 실제 동적 기능 비교와 격리 | **BLOCKED** | 동적 팀의 Linux x86_64 runner, 격리·자원 상한 검증 기록, 독립 기대 출력 |
| 수정 후 실제 재검증 | **BLOCKED** | 두 모듈 및 실제 실행 결과. 검증 담당자가 버전과 근거를 고정하고 이슈 양식에 수정 전후 기록 |

빈 설치에서 실제 모듈 등록 없이 `real`을 요청하면 실행이 차단된다. fixture 성공 건수는 위 인수 상태에 포함되지 않는다.
