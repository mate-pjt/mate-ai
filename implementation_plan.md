---
status: approved
readiness: ready
active_track: MAT-241-ai-main-cicd
linear_issue: MAT-241
repository: mate-ai
parent_issue: MAT-240
---

# MAT-241 — main 검증 이미지와 단일 OCR 배포 연결

## 범위 원천과 승인

범위 원천은 [Linear MAT-241](https://linear.app/mate-pjt/issue/MAT-241)의 goal/done_when/non_goals/allowed_files/risk_checks/validation_commands/dependency다. 전체 전달은 MAT-240, VM 배포·권한은 MAT-243이 소유한다.

사용자는 2026-09-27에 현재 대화에서 직접 진행, GitHub Flow main, test/prod 공유 모델 서버 한 개, 교체 중 짧은 OCR 중단을 승인했다. 이어서 네 child 계약과 아래 main-image-pipeline 전략·첫 coding step에 대해 “진행해”로 승인했다. 이는 실제 GPU smoke나 첫 외부 게시·배포 승인을 대신하지 않는다.

- base: main cec86713aeb87433ff921c8ab76fe2bb7cc2ac21
- branch: codex/MAT-241-ai-main-cicd
- 다른 저장소: 별도 child의 소유이며 현재 slice에서 편집하지 않는다.
- 이전 MAT-230 계획은 base commit 이력에 보존한다.

## 입력에서 배포까지

1. PR 또는 원본 저장소 main push를 받는다. 기존 pytest/Ruff/Compose 검증을 유지하고 CI 경로 누락을 막는다.
2. main에서 성공한 verify와 같은 SHA/run의 정확한 source만 image build로 넘긴다. publish 단계에서 다른 branch HEAD를 조회하지 않는다.
3. 현재 GPU runtime Dockerfile로 linux/amd64 image를 빌드한다. 모델 준비는 CPU build stage이며 hosted runner에서 GPU 추론을 시도하지 않는다.
4. 추적용 commit tag와 별개로 게시 action의 immutable digest를 출력한다. mutable tag는 배포 입력으로 사용하지 않는다.
5. repo-level MATE_AI_DEPLOY_ENABLED 조건이 켜진 경우에만 mate-ai-deploy runner에서 /usr/local/sbin/mate-deploy-ai에 digest-ref 하나를 전달한다.
6. 실제 단일 GPU 교체/readiness/복구/모델 cache 수명/secret 주입은 MAT-243이 담당한다. 배포 runner에는 checkout·Docker socket·임의 root 명령을 전달하지 않는다.

공통 wire: ghcr.io/mate-pjt/mate-ai@sha256:<lowercase 64hex>, 고정 명령 /usr/local/sbin/mate-deploy-ai, 고정 runner label mate-ai-deploy. 기본 off이므로 VM 준비 전에도 안전한 코드 merge가 가능하다. 명령 구현과 first activation 검증 전에는 변수를 켜지 않는다.

## 승인된 구현 전략과 coding step

하나의 사용자 결과인 main-image-pipeline step으로 CI의 검증→게시→고정 명령 연결을 구현한다. 현재 GPU runtime 동작/모델/OCR API는 유지한다. 사용자 승인에 따라 구현과 로컬 검증만 수행한다.

### main-image-pipeline

- 입력/출력: PR/main event와 commit SHA → 검증 결과 / main 게시 digest / 활성화된 경우 전용 배포 명령 결과.
- 파일: .github/workflows/ci.yml, 필요한 ops/ci 및 ops/tests, ops/requirements-ci.txt, README.md, implementation_plan.md. 기존 tests/test_deployment.py는 기존 runtime 검사와 연결이 필요할 때만 수정한다. Dockerfile/.dockerignore는 실제 CI 안전성에 필요한 근거가 없으면 변경하지 않는다.
- 구현: 현재 verify 보존, 원본 repo/main publish 조건, pinned actions와 최소 권한, same-source 전달, strict digest 검증, cancel-in-progress false, 기본 off CD. 배포 runner에서는 repo 코드를 실행하지 않는다.
- 대안: PR마다 모델 image build 또는 VM에서 source checkout/build는 비용·신뢰 경계 때문에 선택하지 않는다. 다른 run의 latest tag 배포도 사용하지 않는다.
- 검증: 비민감 fixture의 조건/권한/source/digest/종료 코드 계약, 일반 pytest/Ruff, 기본 및 GPU Compose quiet 구성, actionlint, diff check. 모델 다운로드·GPU 실행·실제 registry 게시·VM 변경은 이 로컬 coding step에 포함하지 않는다.
- 실패: 검증 실패면 게시하지 않고 게시 실패면 배포하지 않는다. 잘못된 digest는 sudo 호출 전에 거절한다. 배포 exit code를 성공으로 치환하지 않는다.

## 설계 근거와 남은 운영 확인

- 기존 CI는 scripts/GPU Compose/dockerignore 변경을 누락하고 verify만 수행한다.
- 현재 GPU runtime 이미지의 역사적 크기는 약4.5GB이며 첫 모델 build는 오래 걸렸다. hosted runner의 디스크/시간 여유는 첫 실제 build에서 확인해야 한다. cache로 최초 빌드 성공을 보장한다고 하지 않는다.
- 현 Dockerfile의 source 변경은 dependency/model stage cache도 무효화할 수 있다. 처음부터 모델 패키징 최적화로 범위를 확대하지 않는다.
- 현재 GPU 예시의 전체 /models volume은 새 image model을 가릴 수 있다. image-bound read-only model + 제한 tmpfs 또는 digest별 model volume은 MAT-243에서 실제 GPU 검증 후 결정한다.
- test/prod token 및 S3 hostname allowlist는 실제 runtime 설정 확인이 필요하다. 값을 source/log/대화에 출력하지 않는다.
- 일반 CI PASS, image build/publish PASS, GPU smoke PASS, VM readiness PASS는 서로 다른 증거다.

## 독립 전달 및 검증

기본 off인 CD로 단독 merge/revert 가능. 기능 source/OCR 응답 계약은 불변이므로 Backend wire 변경 없음. 기존 tests/deployment 검사와 실제 workflow 계약이 code source of truth이며 공식 문서는 action 권한/runner 제한 확인에만 사용한다.

일반 QC와 실제 GPU smoke의 경계는 AGENTS 및 Linear를 따른다. 최종 test/review/inspect는 이 대화에서 직접 수행하되 보조 조사 결과를 독립 review 완료로 대체하지 않는다. commit/push/PR과 first activation은 별도 승인한다.

## main-image-pipeline 구현 결과 / self-audit (2026-09-27)

구현 스킬의 승인 gate에 따라 첫 step만 구현했다. Dockerfile·OCR 코드·기존 테스트·Compose는 변경하지 않았다.
`implementation-self-audit`와 보조 read-only 점검으로 계약을 대조했다. 아래 PASS는 코드·로컬 합성 검사에 대한 것이며 외부 실행 완료를 뜻하지 않는다.

| 계약 | 판정 | 근거 |
| --- | --- | --- |
| PR 일반 검증, 경로 누락 방지, 모델·VM·게시 제외 | PASS | `ci.yml` on/verify; 전체 경로 trigger, non-Paddle pytest, 두 Compose quiet. workflow event/fast-check 계약 검사 |
| 원본 main의 같은 SHA/run 검증 입력으로 게시 | PASS | verify artifact ID/검증 attempt 전달, `runtime_context.py` Git blob·workspace 일치 및 exact manifest/content 검사. 변조·누락·추가·symlink·다른 SHA/run/attempt 거절 테스트 |
| Linux amd64 runtime와 이미지 identity/digest 연결 | PASS | publish context/file/target/platform/source/revision 및 action digest→job output 연결 검사. tag/대문자/공백/newline/다른 저장소/명령 삽입 거절 |
| 기본 off·고정 runner·고정 sudo 명령 | PASS | `MATE_AI_DEPLOY_ENABLED`, main/repo 조건, 권한 없음, 배포 step 한 개. fake sudo 호출 1회와 정확한 인자 검증 |
| 취소·동시 실행·실패 경계 | PASS | main workflow 및 공유 배포 concurrency `cancel-in-progress: false`, job dependency, 배포 exit 37 보존. 수동 취소/host 장애의 VM 복구는 MAT-243 |
| action 공급망·비밀 build 입력 제한 | PASS | immutable action SHA/BuildKit digest/actionlint archive hash/PyYAML wheel hash. `.dockerignore` exact file allowlist와 CI 파일 목록 일치 검사. 로그는 generic failure만 출력 |
| allowed_files와 non_goals | PASS | 변경은 workflow, `.dockerignore`, `ops/ci/**`, `ops/tests/**`, `ops/requirements-ci.txt`, README, 이 plan뿐. 타 저장소·OCR 기능·Qwen·VM·실제 비밀값 변경 없음 |
| endpoint/application/provider/worker 책임·자원 해제 | N/A | 기능 코드 변경 없음. 기존 lifecycle 테스트를 그대로 실행. CI 도우미는 context 생성/검증만 담당 |
| 로컬 focused 및 일반 QC | PASS | CI 계약 32개, 일반 pytest 197개 PASS. Ruff/actionlint/기본 및 GPU Compose quiet/diff check PASS |
| 실제 registry 게시·GPU smoke·VM readiness | N/A | 이번 승인 범위에서 미실행. 별도 승인 및 MAT-243 구현/첫 활성화 필요 |

### 실행 증거와 제한

- `.venv/bin/python -m unittest discover -s ops/tests -p 'test_*.py' -q`: 32 tests OK.
- `.venv/bin/python -m pytest -m 'not paddle_smoke' --durations=5`: 197 passed, 1 deselected, 6 기존 dependency deprecation warnings, 22.18s. GPU smoke는 의도적으로 제외했다.
- sandbox 안의 최초 일반 suite는 변경하지 않은 1초 worker startup/복구 테스트 5개가 실패했다. focused 재현에서도 3개가 실패했다. 코드/timeout 수정 없이 동일 focused 5개와 전체 suite를 sandbox 밖에서 실행해 모두 통과했다. 이 환경별 차이를 숨기거나 OCR 코드를 범위 밖으로 수정하지 않았다.
- `.venv/bin/ruff check .`, actionlint 1.7.12 `-shellcheck= -config-file ops/ci/actionlint.yaml .github/workflows/ci.yml`, 두 Compose의 `--env-file /dev/null ... config --quiet`, `git diff --check`: PASS.
- 기존 AI venv에 해시 고정된 PyYAML 6.0.3 검사 의존성만 설치했다. 모델·이미지 다운로드/게시·VM 실행·commit/push/PR은 하지 않았다.
- inspect 인계 후보: main 이미지 게시와 기본 off 배포, 파일별 build allowlist 유지 규칙, 실제 GPU/VM 검증과 로컬 검사의 구분. 장기 문서 갱신 여부는 inspect에서 결정한다.
