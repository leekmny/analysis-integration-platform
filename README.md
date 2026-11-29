# Analysis Integration Platform

원본과 재구현 프로그램에 대해 **어떤 입력을 비교했고 어떤 근거로 판정했는지** 추적하는 로컬 통합 시스템입니다. 정적 구조 비교, 동적 기능 판정, 실행 상태, 보고서 완성도를 각각 확인할 수 있습니다.

## 빠른 실행

Git, uv, Python 3.12 이상과 Node.js 22.12 이상이 필요합니다. 저장소 루트에서 아래 명령을 실행합니다. Python과 npm의 의존성은 각각 `uv.lock`과 `frontend/package-lock.json`에 고정했습니다.

```sh
uv sync --locked --python 3.12
npm ci --prefix frontend
npm run build --prefix frontend
uv run --locked uvicorn backend.api:app --host 127.0.0.1 --port 8765
```

**두 번째 터미널**에서도 같은 저장소 루트를 열고 worker를 실행합니다.

```sh
uv run --locked python -m backend.worker
```

[로컬 화면](http://127.0.0.1:8765)에서 새 비교 작업을 열고 모의 데이터를 선택합니다. 파일을 비우면 생성된 ELF 샘플 두 개를 등록합니다. “불일치와 미완료”를 확인하려면 케이스 두 개를 지정합니다. 상세 화면에서 불일치 케이스를 열면 양쪽 출력과 종료 상태를 볼 수 있습니다. 같은 서버가 빌드된 화면과 API를 함께 제공합니다. API 문서는 [로컬 OpenAPI 화면](http://127.0.0.1:8765/docs)에서 확인할 수 있습니다.

CLI로 같은 예시를 등록할 때는 아래 명령을 사용합니다. Windows PowerShell에서는 `curl` 대신 `curl.exe`를 사용합니다.

```sh
curl -sS -H "Content-Type: application/json" --data-binary "@examples/mixed-run.json" http://127.0.0.1:8765/api/runs
```

프런트엔드를 수정할 때는 API와 worker를 둔 채 `npm run dev --prefix frontend`로 개발 서버를 엽니다. 기본 주소는 `127.0.0.1:5173`이며, 다른 포트의 API에 연결하려면 개발 서버를 시작할 셸에서 `AIP_API_URL`을 지정합니다.

## 저장과 판정

- 대상은 Linux x86_64 ELF 콘솔 실행 파일입니다. 등록 시 ELF 헤더, 프로그램 헤더와 실행 진입 구간을 확인합니다. 프로그램이 결정적인지, Linux에서 실제로 실행되는지는 담당자의 검증 대상입니다.
- 두 대상, 입력 바이트, 정책과 요청 모듈을 작업별로 고정합니다. 기본 저장 위치는 `.aip-data`입니다. API와 worker에 같은 `AIP_DATA` 경로를 설정하면 다른 로컬 디렉터리를 쓸 수 있습니다.
- 케이스를 0개 요청한 작업도 기록합니다. 동적 판정은 보류됩니다. 빈 stdin은 정상적인 0바이트 입력으로 비교합니다. 중복 ID, 잘못된 Base64, 미지원 ELF는 등록 오류로 응답합니다.
- worker는 요청별 시도를 SQLite에서 가져옵니다. 재시도 시 새 ID를 발급하고 이전 근거를 보존합니다. 실행 중인 worker가 중단되면 다음 worker가 미종료 시도를 `interrupted`로 복구합니다. `--once`는 대기 중인 시도 최대 한 건, `--timeout 120`은 모듈별 제한 시간(초)입니다.
- 기본 필수 항목은 stdout 원본 바이트와 정상 종료 코드입니다. stderr는 보존하며 정책에서 선택하면 비교합니다. timeout, signal, 분석기 오류, 출력 잘림은 해당 비교의 미완료 사유로 남습니다.
- 실제 동적 근거에서 항목 하나라도 다르면 `mismatch`입니다. 동적 검사를 요청했고 한 개 이상의 모든 필수 케이스가 일치하면 `consistent_on_tested_inputs`입니다. 필수 근거가 부족하면 `inconclusive`, 동적 미요청이면 `not_evaluated`입니다. 재시도 후에도 보존한 불일치를 판정에 반영합니다.
- 상세 화면과 JSON·HTML 보고서는 같은 저장 결과를 읽습니다. 근거를 열거나 ZIP으로 내보낼 때 크기와 SHA-256을 다시 확인합니다. ZIP에는 오프라인 HTML, 보고서 JSON, 입력, 검증된 관측 근거, 요청·결과 JSON과 분석기 로그가 들어갑니다. 대상 ELF는 해시로 식별하며 묶음에 복제하지 않습니다.

## 모의 데이터와 실제 모듈

`modules/fixture.py`는 입력별 합성 관측을 만듭니다. 모의 작업은 `mode=fixture`, 모의 판정은 `fixture_verdict`로 표시합니다. 이 작업의 `real_coverage`는 0건입니다. 실제 모듈이 없는 설치에서 `real` 요청은 차단 사유를 반환합니다.

모듈은 `<module> --request request.json --output result.json` 형태로 호출됩니다. 두 팀의 요청·결과와 근거 예시는 [공통 계약](docs/contracts.md)에 있습니다. 실제 분석기는 [모듈 등록 및 runner 인수 절차](docs/runner-registration.md)에 따라 운영자 구성을 마련한 뒤 연결합니다. 웹 API는 대상 바이너리를 실행하지 않습니다.

## Windows와 WSL2

Windows에서는 모의 통합을 그대로 실행할 수 있습니다. 실제 분석은 Linux x86_64에서 진행합니다. Windows에서 WSL을 처음 설치할 때 관리자 PowerShell에서 `wsl --install -d Ubuntu`를 실행하고 필요하면 재부팅합니다. `wsl -l -v`로 배포판의 버전이 2인지 확인합니다. Linux 터미널에서 `uname -m`이 `x86_64`인지 확인한 뒤 저장소를 Linux 파일시스템에 체크아웃합니다. Linux용 Python·uv·Node를 설치하고 그 환경에서 잠금 파일로 다시 설치합니다. API와 worker도 같은 Linux 데이터 경로를 사용해야 합니다. 격리 runner는 기동 전에 별도로 검증합니다. [Microsoft WSL 설치 문서](https://learn.microsoft.com/en-us/windows/wsl/install)

## 검증과 팀 인수

```sh
uv run --locked python -m contracts.validate --examples
uv run --locked pytest -q
npm ci --prefix frontend
npm run build --prefix frontend
```

브라우저 검증은 빌드된 화면과 worker가 실행된 상태에서 수행합니다. Linux/macOS에서는 frontend 디렉터리에서 `npx playwright install chromium` 후 `UI_BASE_URL=http://127.0.0.1:8765 npm run test:e2e`를 실행합니다. PowerShell에서는 `$env:UI_BASE_URL='http://127.0.0.1:8765'`를 먼저 설정하고 `npm run test:e2e`를 실행합니다. 이 테스트는 연결한 서버에 모의 작업을 등록하므로 검증용 데이터 경로를 사용할 수 있습니다.

| 자료 | 용도 |
| --- | --- |
| [설계](docs/architecture.md) · [구현 계획](docs/implementation-plan.md) | API와 worker, 파일·DB 경계, 검증 순서 |
| [팀 담당표](docs/ownership.md) · [계약](docs/contracts.md) | 정적·동적·검증 담당의 인수 기준 |
| [검증 기록](docs/verification.md) · [검증 이슈 양식](.github/ISSUE_TEMPLATE/verification.yml) | 확인한 동작, 미검증 범위, 수정 후 재검증 |

최초 버전은 로컬 단일 사용자와 단일 worker를 지원합니다. 실제 함수·CFG 추출기와 격리 동적 runner는 팀 제공 대상입니다. 테스트한 입력 밖의 동작이나 원인 함수를 추정하지 않습니다.
