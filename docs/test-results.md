# ✅ 테스트 · 보안 점검 결과

> 실행일: 2026-12-16 · 환경: Linux, Python 3.13, PostgreSQL 16 (로컬)
> 같은 테스트가 GitHub Actions에서도 push/PR마다 자동 실행됩니다 → [Actions 실행 기록](https://github.com/zmtkd034/coupon-service/actions)

## 1. 동시성 검증 — 재고 초과·중복 발급이 없는가

서로 다른 스레드 30개로 실제 PostgreSQL에 동시에 발급 요청을 보내고, **응답 코드와 DB에 남은 결과**를 함께 확인했습니다. 3회 반복했고 결과는 매번 같았습니다.

| 시나리오 | 요청 | 201 발급 | 409 중복 | 410 소진 | DB 발급 행 | 남은 재고 | 중복 사용자 | 소요 |
|---|---|---|---|---|---|---|---|---|
| **소진** | 재고 100 · 서로 다른 사용자 500명 | **100** | 0 | **400** | 100 | **0** | 0 | 약 0.43초 |
| **중복** | 같은 사용자 100번 | **1** | **99** | 0 | 1 | 99 | 0 | 약 0.07초 |

- 소진: 500명이 동시에 몰려도 **정확히 100건만 발급**되고 재고는 0에서 멈춤 (음수 없음)
- 중복: 같은 사람이 100번 눌러도 **1건만 발급**
- 응답 코드 개수와 DB 실제 행 수가 일치 → 응답만 맞는 게 아니라 **데이터 정합성도 보장**

**왜 되는가**: 발급 트랜잭션에서 `SELECT ... FOR UPDATE`로 이벤트 행을 잠가 재고 판단을 한 줄로 세우고, `UNIQUE(event_id, user_id)` 제약이 중복을 DB 수준에서 한 번 더 막습니다.

## 2. 자동 테스트 (pytest) — 14개 전부 통과

| 구분 | 테스트 | 결과 |
|---|---|---|
| 상태 확인 | `test_healthz` | ✅ |
| 캐시 | `test_event_cache_miss_then_hit` — 첫 조회 DB, 다음은 캐시 | ✅ |
| 장애 대비 | `test_event_falls_back_to_db_when_redis_down` — **캐시 장애 시 DB로 대체** | ✅ |
| 캐시 | `test_issue_201_invalidates_cache` — 발급 후 캐시 무효화 | ✅ |
| 캐시 | `test_cache_disabled_never_touches_redis` | ✅ |
| 오류 처리 | `test_event_not_found`, `test_issue_error_codes` (409·410) | ✅ |
| 입력 검증 | `test_issue_rejects_bad_user_id` — 빈 값, 공백, 65자, `<script>` 거부 | ✅ |
| 동시성 | `test_duplicate_user_100_concurrent` | ✅ |
| 동시성 | `test_sold_out_500_users` | ✅ |

```
14 passed in 1.00s
ruff check app tests → All checks passed!
```

## 3. 보안 점검 (DevSecOps)

| 도구 | 대상 | 결과 | 조치 |
|---|---|---|---|
| **bandit** (SAST) | Python 코드 | 중·고위험 이슈 **0건** | — |
| **pip-audit** (SCA) | 의존성 | 처음엔 **starlette 취약점 14건**, pytest 1건 발견 | FastAPI 0.115.6 → 0.168.1, pytest 8.3.4 → 9.2.0 업그레이드 후 **0건**, 테스트 재통과 확인 |
| **cfn-lint** | CloudFormation | 오류 0건 | — |
| **checkov** | CloudFormation 보안 설정 | 처음 **15건 실패** → 수정 후 **통과 41 · 실패 0 · 예외 7** | 아래 표 |

### checkov 지적 사항 처리

| 지적 | 조치 |
|---|---|
| 보안 그룹 규칙에 설명 없음 (5건) | 모든 규칙에 목적 설명 추가 |
| 프론트엔드 EC2에 공인 IP | **사설 서브넷으로 이동**, 공인 IP 제거 (나가는 통신은 NAT, 들어오는 건 ALB만) |
| ALB가 잘못된 HTTP 헤더를 그대로 전달 | `drop_invalid_header_fields` 활성화 |
| RDS IAM 인증 꺼짐 | IAM DB 인증 활성화 |
| (추가) EC2 메타데이터 보호 | Launch Template으로 **IMDSv2 강제** (SSRF로 자격증명 탈취 방지) |
| 인터넷 → ALB 80 허용 | **예외(의도된 설계)**: 공개 웹 서비스 |
| HTTPS·TLS 1.2 리스너 (2건) | **예외**: 실습에 도메인/인증서 없음 → 로드맵 |
| RDS Multi-AZ · 향상된 모니터링, ALB 접근 로그 | **예외**: 실습 비용 → 로드맵 |
| 캐시 AUTH 토큰 | **예외**: 전송·저장 암호화는 적용, AUTH는 앱 수정 필요 → 로드맵 |

예외는 템플릿 안에 `Metadata.checkov.skip`으로 **사유와 함께 기록**해 두었습니다. 숨긴 게 아니라 위험을 알고 받아들인 항목입니다.

## 다시 실행하는 방법

```bash
cd backend
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql://coupon:coupon@localhost:5432/coupon_test pytest -v

pip install bandit pip-audit checkov cfn-lint
bandit -r app -ll
pip-audit -r requirements.txt
cfn-lint ../infra/coupon-stack.yaml
checkov -f ../infra/coupon-stack.yaml --framework cloudformation
```
