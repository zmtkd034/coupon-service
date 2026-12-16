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

```
              인터넷
                │ HTTP :80
        ┌───────▼────────┐  SG: 0.0.0.0/0 → 80
        │      ALB       │  (퍼블릭 서브넷 A/C)
        └───┬────────┬───┘
     /      │        │  /api/*
   ┌────────▼──┐  ┌──▼──────────┐
   │ Frontend  │  │  Backend    │  사설 서브넷 · SG: ALB에서만 허용
   │ nginx :80 │  │ FastAPI:8000│  IAM Role: SSM Session Manager + 파라미터 조회
   └───────────┘  └──┬───────┬──┘
                     │5432   │6379   (Backend SG에서만 허용)
            ┌────────▼──┐ ┌──▼──────────────┐
            │ RDS        │ │ ElastiCache     │
            │ PostgreSQL │ │ Redis (TLS)     │
            │ 암호화     │ │ 저장·전송 암호화 │
            └────────────┘ └─────────────────┘
   사설 서브넷 → NAT Gateway → 인터넷 (패키지 설치)
```

- **CloudFormation 한 장**(`infra/coupon-stack.yaml`)으로 VPC · 퍼블릭/사설 서브넷 · IGW · NAT · ALB(리스너 규칙) · EC2 2대 · RDS · ElastiCache · IAM Role · 보안 그룹을 생성
- 보안 그룹은 **계층별 체인**: 인터넷 → ALB → (Frontend / Backend) → (DB / Redis), 각 계층은 **바로 앞 계층의 SG만 허용**
- EC2는 **키 페어 없이 SSM Session Manager**로 접속, AMI는 SSM 공개 파라미터로 최신 Amazon Linux 2023 조회

---

## 🛠 기술 스택
| 분야 | 사용 기술 |
|---|---|
| Backend | Python 3.11 · FastAPI · psycopg 3 (ConnectionPool) · redis-py |
| Frontend | HTML · CSS · JavaScript · nginx |
| Data | Amazon RDS for PostgreSQL · Amazon ElastiCache for Redis |
| Infra (IaC) | AWS CloudFormation · VPC · ALB · EC2 · NAT · IAM · SSM Parameter Store |
| Test · CI | pytest · GitHub Actions (Postgres 서비스 컨테이너) · ruff · k6 |

---

## 🔑 핵심 구현

### 1. 동시성 제어 — 재고 초과 발급·중복 발급 방지
- 발급 성공 여부는 **DB COMMIT으로만** 결정
- `SELECT ... FOR UPDATE`로 이벤트 행을 잠가 **재고 판단을 직렬화** → 동시 요청에도 재고가 음수가 되지 않음
- `UNIQUE(event_id, user_id)` 제약으로 **중복 발급을 DB 수준에서 한 번 더 차단**, `CHECK (remaining_qty >= 0)`
- 결과를 HTTP 상태로 구분: **201 발급 / 409 중복 / 410 소진 / 404 없는 이벤트**

### 2. 캐시와 장애 대비 (Graceful Degradation)
- 재고 조회는 Redis 캐시(TTL) → 없으면 DB 조회 후 캐시 저장
- 발급 COMMIT **이후** 캐시 무효화 → 캐시가 실제 재고보다 앞서지 않음
- **Redis가 죽어도 예외를 밖으로 내지 않고 DB 조회로 대체** (서비스는 계속 동작)
- `/api/stats`로 cache hit/miss/error, 발급 결과 카운터 확인

### 3. 보안 설계
- DB 비밀번호는 코드·환경파일에 두지 않고 **SSM Parameter Store(SecureString)** 에서 조회 (EC2 IAM Role로 접근)
- RDS **저장 암호화**, Redis **저장·전송(TLS) 암호화**, DB 접속 `sslmode=require`
- RDS **퍼블릭 접근 차단**, DB·Redis는 Backend SG에서만 접근
- 입력 검증: `userId`는 `[A-Za-z0-9_-]{1,64}`만 허용 (Pydantic validator)
- 키 페어·SSH 포트 없이 Session Manager로 운영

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

### 부하 테스트 (k6)
| 시나리오 | 조건 | 기대 결과 |
|---|---|---|
| 소진(T3) | 재고 100, 서로 다른 사용자 500건, VU 100 | 201 × 100 / 410 × 400 |
| 중복(T2) | 같은 사용자 100건, VU 100 | 201 × 1 / 409 × 99 |
| 캐시 | 재고 조회 반복 | cache hit 비율 확인 |

> 📸 **증적**: 실행 결과 캡처를 `docs/` 폴더에 추가 예정 (k6 결과 · CI 통과 · ALB 접속 화면 · AWS 콘솔)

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
- 개선 예정: RDS Multi-AZ · Redis 자동 장애 조치, Auto Scaling, HTTPS(ACM), WAF, Terraform 전환
