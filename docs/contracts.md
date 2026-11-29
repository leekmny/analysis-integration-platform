# 모듈 계약 0.1.0

작업 디렉터리 하나는 한 번의 시도에 대응합니다. 모듈은 `<module> --request request.json --output result.json`으로 실행하며 UTF-8 JSON을 사용합니다. JSON Schema Draft 2020-12 규격 파일은 `contracts/{request,result,termination}.schema.json`입니다. 알 수 없는 버전, 중복 속성, 경로 이탈과 링크는 거부합니다.

## 팀 연동

1. `contracts/examples/static`과 `contracts/examples/dynamic`의 요청, 결과, 입력과 근거를 확인합니다. 예시의 대상 파일은 계약 연습용 텍스트입니다.
2. 요청 파일의 **원본 바이트**에서 SHA-256을 구합니다. 재직렬화하면 줄바꿈이나 공백이 달라질 수 있습니다. 요청 속성을 모두 결과로 복사하고 `request_sha256`을 추가합니다.
3. 요청 파일 위치를 기준으로 대상과 입력을 읽습니다. `targets.original`과 `targets.reconstruction`이 파일 역할을 지정합니다. 모든 케이스는 필수이며 ID는 고유합니다. 빈 stdin은 크기가 0인 파일입니다. 케이스 목록이 비어 있으면 동적 판정은 보류합니다.
4. 새 파일은 이번 시도의 `evidence/` 디렉터리에 저장합니다. 경로 구분자는 `/`입니다. 파일 참조는 항상 `{path,size,sha256}`이며 크기는 바이트 수입니다. stdout/stderr 원본에 디코딩, 개행 정규화, 공백 제거를 적용하지 않습니다.
5. 분석기 stdout/stderr는 worker가 별도로 수집합니다. 대상의 표준 스트림은 결과의 observation이 가리키는 파일입니다. `tool`에는 분석기와 하위 도구 버전, `environment`에는 OS·아키텍처·runner 등 재현에 필요한 문자열을 넣습니다. `settings`는 요청에 고정된 분석기 설정입니다.
6. `status`는 분석기의 완료 상태입니다. 부분 완료, 실패, 미지원에는 `reason`이 필요합니다. 근거를 반환하려면 구조화된 결과를 끝까지 기록한 뒤 CLI를 종료 코드 0으로 끝냅니다. 비정상 CLI 종료, worker 시간 초과, 취소는 시도 상태로 기록되며 해당 호출의 출력은 판정에 쓰지 않습니다.
7. 모듈은 관측 출처를 결과 전용 필드 `provenance`에 직접 씁니다. 실제 분석기 출력은 `observed`, 모의 출력은 `synthetic`입니다. 요청의 `mode`가 real이면 observed, fixture이면 synthetic만 수용합니다. real 결과에서 프로젝트 모의 도구명(contract-fixture, contract-example)이나 모의 runner 식별값(synthetic, fixture)을 보고하면 전체를 거부합니다. 이 검사는 신뢰한 팀 모듈의 출처 신고를 대조합니다. 격리 환경과 실제 실행 여부는 검증 담당자가 독립적으로 확인해야 합니다.

### 정적 모듈

`static.summary`에는 검사한 구조와 대응 결과를 기술합니다. `static.evidence`는 함수·CFG 대응 등의 상세 결과를 담은 파일입니다. `observations`는 빈 배열입니다. 정적 자료는 동적 기능 판정과 독립적입니다.

### 동적 모듈

`observations`에는 실제로 처리한 케이스의 ID와 양쪽 관측값을 넣습니다. 각 관측값의 `exit`는 termination 스키마를 따르는 JSON 파일이고 `stdout`, `stderr`는 바이트 파일입니다. 개별 참조가 없으면 필드를 생략하거나 null을 씁니다. 누락된 케이스와 항목은 통합기가 요청 계획에 대조하여 표시합니다. 케이스를 처리하지 못한 구체적인 이유는 `reason`에 적습니다.

종료 종류는 `exit`, `timeout`, `signal`, `analyzer_error`, `unsupported`입니다. 정상 종료에서 code는 0~255, signal은 양의 시그널 번호입니다. timeout 등 나머지는 null입니다. stdout과 stderr의 잘림 여부를 각각 기록합니다. 두 대상이 정상 종료해야 종료 코드와 잘리지 않은 각 스트림을 비교합니다. stderr는 항상 보존하고 정책의 `compare_stderr`가 켜진 경우 비교합니다. 잘린 스트림은 비교 불가이며 독립적으로 관측한 정상 종료 코드 차이는 유효합니다.

### 수용 및 재시도

요청·대상·입력 해시, 식별자, 역할, 모드, 계획과 정책, 결과 스키마, 근거 경로를 먼저 검사합니다. 공통 정보가 다르거나 계획 밖·중복 관측 ID, 위험한 경로가 있으면 시도 전체를 거부합니다. 개별 근거의 경로·크기·해시 필드 누락, 타입 오류, 해시 형식 오류는 해당 참조의 스키마 위반으로 기록합니다. 그 참조를 제외한 나머지 자료로 검사를 계속하고 수용 상태를 partial로 남깁니다. 손상된 참조에도 이탈 경로나 링크가 있으면 전체를 거부합니다. 원본 result.json은 수정하지 않습니다. 예를 들어 stdout이 누락돼도 정상 종료 코드가 다르면 불일치로 남습니다.

재시도 시 마지막 동적 시도의 범위를 표시하고, 그 전의 수용된 불일치도 판정에 반영합니다. 모의 실행의 시뮬레이션 판정은 `fixture_verdict`에만 기록합니다. 동적 분석을 요청한 모의 실행에서 실제 기능 판정은 `inconclusive`입니다. 원인 함수는 추정하지 않습니다.

한 케이스의 입력 파일이 손상되면 그 케이스의 판정만 보류합니다. 대상 파일이 손상되면 공통 전제가 깨졌으므로 시도 전체를 거부합니다. 심볼릭 링크, junction, 근거 파일의 하드 링크는 허용하지 않습니다. 모듈이 관측값을 기록한 뒤 실패해도 독립적으로 확인된 불일치는 남습니다. 모듈 전체가 실패하거나 미지원이면 이미 수집한 값이 일치하더라도 일치 판정을 내리지 않습니다.

`coverage`는 최신 동적 시도의 계획, 양쪽 실행 근거가 있는 케이스, 필수 항목을 모두 비교한 케이스, 미완료 케이스 수입니다. `real_coverage`와 `fixture_coverage`는 모드별 수치입니다. 모의 실행에는 실제 비교 실적이 0건으로 기록됩니다. `rule`은 실제 판정 규칙, `fixture_rule`은 시뮬레이션 규칙입니다. 과거 불일치를 찾을 때는 `mismatches`의 attempt_id와 case_id를 함께 사용합니다.

## 계약 검증

```sh
uv run python -m contracts.validate --examples
uv run python -m contracts.validate --request contracts/examples/dynamic/request.json
uv run python -m contracts.validate --request contracts/examples/dynamic/request.json --result contracts/examples/dynamic/result.json
```

요청·근거 파일은 request.json 디렉터리에 상대적인 위치에 둡니다. 두 파일을 함께 주면 스키마와 해시, 경로, 항목별 근거까지 검사합니다. 일부 항목만 수용된 경우에도 CLI는 원인을 출력하고 1로 종료합니다.
