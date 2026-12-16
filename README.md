# 🎟️ coupon-service — 선착순 쿠폰 발급 서비스

> 동시에 수백 명이 몰려도 **재고를 넘겨 발급하지 않고, 한 사람이 두 번 받지 못하는** 선착순 쿠폰 발급 API를
> AWS 3티어 구조(CloudFormation)로 배포하고, CI·부하 테스트로 검증한 프로젝트입니다.

![CI](https://github.com/zmtkd034/coupon-service/actions/workflows/ci.yml/badge.svg)

| 항목 | 내용 |
|---|---|
| 기간 | 2026.10 (부트캠프 실습 프로젝트) |
| 역할 | 개인 프로젝트 — 백엔드 · 인프라(IaC) · 테스트 · CI |
| 핵심 | 동시성 제어(행 잠금 + UNIQUE) · 캐시 장애 대비 · 비밀값 SSM 관리 · IaC 배포 · 부하 검증 |

---

## 🏗 아키텍처

```mermaid
flowchart TB
    U([사용자]) -->|HTTP :80| ALB

    subgraph VPC["VPC 10.0.0.0/16"]
        subgraph PUB["퍼블릭 서브넷 A / C"]
            ALB[Application Load Balancer<br/>SG: 0.0.0.0/0 → 80]
            NAT[NAT Gateway]
        end
        subgraph PRI["사설 서브넷 A / C"]
            FE[Frontend EC2<br/>nginx :80]
            BE[Backend EC2<br/>FastAPI :8000]
            DB[(RDS PostgreSQL<br/>저장 암호화 · IAM 인증)]
            CA[(ElastiCache Valkey<br/>저장 · 전송 TLS 암호화)]
        end
    end

    ALB -->|"/"| FE
    ALB -->|"/api/*"| BE
    BE -->|5432| DB
    BE -->|6379| CA
    FE -. 패키지 설치 .-> NAT
    BE -. 패키지 설치 .-> NAT
    BE -. DB 비밀번호 조회 .-> SSM[[SSM Parameter Store<br/>SecureString]]
```

- **CloudFormation 한 장**(`infra/coupon-stack.yaml`)으로 VPC · 퍼블릭/사설 서브넷 · IGW · NAT · ALB(경로 규칙) · EC2 2대 · RDS · ElastiCache · IAM Role · 보안 그룹을 생성
- 보안 그룹은 **계층별 체인**: 인터넷 → ALB → (Frontend / Backend) → (DB / Cache), 각 계층은 **바로 앞 계층의 SG만 허용**
- 서버는 모두 **사설 서브넷 · 공인 IP 없음**, 키 페어 없이 **SSM Session Manager**로 접속, **IMDSv2 강제**

---

## 🛠 기술 스택
| 분야 | 사용 기술 |
|---|---|
| Backend | Python 3.11 · FastAPI · psycopg 3 (ConnectionPool) · redis-py |
| Frontend | HTML · CSS · JavaScript · nginx |
| Data | Amazon RDS for PostgreSQL · Amazon ElastiCache (Valkey, Redis 호환) |
| Infra (IaC) | AWS CloudFormation · VPC · ALB · EC2 · NAT · IAM · SSM Parameter Store |
| Test · CI | pytest · GitHub Actions (Postgres 서비스 컨테이너) · ruff · k6 |
| Security (DevSecOps) | bandit (SAST) · pip-audit (SCA) · checkov · cfn-lint (IaC 점검) |

---

## 🔑 핵심 구현

### 1. 동시성 제어 — 재고 초과 발급·중복 발급 방지
- 발급 성공 여부는 **DB COMMIT으로만** 결정
- `SELECT ... FOR UPDATE`로 이벤트 행을 잠가 **재고 판단을 직렬화** → 동시 요청에도 재고가 음수가 되지 않음
- `UNIQUE(event_id, user_id)` 제약으로 **중복 발급을 DB 수준에서 한 번 더 차단**, `CHECK (remaining_qty >= 0)`
- 결과를 HTTP 상태로 구분: **201 발급 / 409 중복 / 410 소진 / 404 없는 이벤트**

### 2. 캐시와 장애 대비 (Graceful Degradation)
- 재고 조회는 Redis 캐시(Valkey, TTL) → 없으면 DB 조회 후 캐시 저장
- 발급 COMMIT **이후** 캐시 무효화 → 캐시가 실제 재고보다 앞서지 않음
- **Redis가 죽어도 예외를 밖으로 내지 않고 DB 조회로 대체** (서비스는 계속 동작)
- `/api/stats`로 cache hit/miss/error, 발급 결과 카운터 확인

### 3. 보안 설계
- DB 비밀번호는 코드·환경파일에 두지 않고 **SSM Parameter Store(SecureString)** 에서 조회 (EC2 IAM Role로 접근)
- RDS **저장 암호화 · IAM DB 인증**, 캐시 **저장·전송(TLS) 암호화**, DB 접속 `sslmode=require`
- RDS **퍼블릭 접근 차단**, DB·Redis는 Backend SG에서만 접근
- 입력 검증: `userId`는 `[A-Za-z0-9_-]{1,64}`만 허용 (Pydantic validator)
- 서버는 **사설 서브넷 · 공인 IP 없음**, 키 페어·SSH 포트 없이 Session Manager로 운영
- **IMDSv2 강제**(Launch Template) — 메타데이터 서비스를 통한 자격증명 탈취(SSRF) 차단
- ALB가 **잘못된 HTTP 헤더를 버리도록** 설정

---

## ✅ 검증

### 자동 테스트 (pytest · GitHub Actions)
| 테스트 | 확인 내용 |
|---|---|
| `test_event_cache_miss_then_hit` | 첫 조회는 DB, 다음은 캐시 |
| `test_event_falls_back_to_db_when_redis_down` | **Redis 장애 시 DB로 대체** |
| `test_issue_201_invalidates_cache` | 발급 후 캐시 무효화 |
| `test_issue_error_codes` / `test_issue_rejects_bad_user_id` | 409·410·404, 입력 검증 |
| `test_duplicate_user_100_concurrent` | **같은 사용자 100건 동시 요청 → 1건만 발급** |
| `test_sold_out_500_users` | **재고 100에 500명 동시 요청 → 정확히 100건만 발급** |

- CI: push·PR마다 **ruff 린트 → 문법 검사 → Postgres 컨테이너로 동시성 테스트**, 프론트는 JS 문법 + **nginx 설정 검사(nginx -t)**

### 실측 결과 (2026-12-16, 3회 반복 동일)
| 시나리오 | 201 발급 | 409 중복 | 410 소진 | DB 발급 행 | 남은 재고 |
|---|---|---|---|---|---|
| 재고 100 · 서로 다른 사용자 500명 동시 | **100** | 0 | **400** | 100 | **0** |
| 같은 사용자 100번 동시 | **1** | **99** | 0 | 1 | 99 |

➡️ 자세한 내용: [**docs/test-results.md**](docs/test-results.md)

### 🔐 보안 자동 점검 (CI `security` 잡)
| 도구 | 점검 대상 | 결과 |
|---|---|---|
| bandit | Python 코드 취약점 (SAST) | 중·고위험 0건 |
| pip-audit | 의존성 CVE (SCA) | starlette 취약점 14건 발견 → **FastAPI 업그레이드로 0건** |
| cfn-lint | CloudFormation 문법·모범 사례 | 오류 0건 |
| checkov | CloudFormation 보안 설정 | 15건 실패 → **수정 후 통과 41 · 실패 0 · 사유 기록한 예외 7** |

### 부하 테스트 (k6)
| 시나리오 | 조건 | 기대 결과 |
|---|---|---|
| 소진(T3) | 재고 100, 서로 다른 사용자 500건, VU 100 | 201 × 100 / 410 × 400 |
| 중복(T2) | 같은 사용자 100건, VU 100 | 201 × 1 / 409 × 99 |
| 캐시 | 재고 조회 반복 | cache hit 비율 확인 |


---

## 🚀 배포 · 실행

```bash
# 1) DB 비밀번호를 SSM SecureString으로 먼저 등록 (값은 직접 입력)
# 2) CloudFormation 스택 생성
aws cloudformation deploy --template-file infra/coupon-stack.yaml \
  --stack-name coupon --capabilities CAPABILITY_IAM
# 3) 출력값 AppUrl 로 접속, k6 부하 테스트
k6 run -e BASE=http://<AppUrl> scripts/k6_issue.js
# 4) 실습 후 삭제 (NAT·RDS·ElastiCache 과금)
aws cloudformation delete-stack --stack-name coupon
```

---

## 💡 배운 점 · 개선 방향
- 선착순처럼 **경쟁이 심한 쓰기는 애플리케이션 락이 아니라 DB 트랜잭션·제약**으로 정합성을 지켜야 한다는 것
- 캐시는 성능 도구일 뿐 **진실의 원천(DB)을 대신하지 않도록** 무효화 시점과 장애 대체를 설계
- 보안 점검 도구가 찾은 문제를 **고칠 것은 고치고, 받아들일 위험은 사유를 남기는 것**이 실무형 대응이라는 것
- 개선 예정: HTTPS(ACM) · WAF, RDS Multi-AZ · 캐시 자동 장애 조치, 캐시 AUTH 토큰, Auto Scaling, Terraform 전환
