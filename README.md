# 🎟️ coupon-service — 선착순 쿠폰 발급 서비스

> 동시에 수백 명이 몰려도 **재고를 넘겨 발급하지 않고, 한 사람이 두 번 받지 못하는** 선착순 쿠폰 발급 API를
> AWS 3티어 구조로 배포하고, **실제 AWS 환경에서 부하·장애 테스트로 검증**한 팀 프로젝트입니다.

![CI](https://github.com/zmtkd034/coupon-service/actions/workflows/ci.yml/badge.svg)

| 항목 | 내용 |
|---|---|
| 기간 | 2026.10 (부트캠프 팀 프로젝트 · 10/21 발표) |
| 형태 | 팀 프로젝트 (3명) · 팀 저장소가 따로 남아 있지 않아 프로젝트 코드를 개인 계정에 정리 |
| **내 담당** | **RDS 이중화(Multi-AZ)** · **테스트 설계·수행** (조회 부하 · 선착순 · 중복 발급 · 백엔드 장애 · DB 장애) |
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
            BE1[Backend EC2 #1 · 2a<br/>FastAPI :8000]
            BE2[Backend EC2 #2 · 2b<br/>FastAPI :8000]
            DB[(RDS PostgreSQL Multi-AZ<br/>Primary 2a · Standby 2b)]
            CA[(ElastiCache Valkey<br/>저장 · 전송 TLS 암호화)]
        end
    end

    ALB -->|"/"| FE
    ALB -->|"/api/*"| BE1
    ALB -->|"/api/*"| BE2
    BE1 -->|발급 5432| DB
    BE2 -->|발급 5432| DB
    BE1 -->|조회 6379| CA
    BE2 -->|조회 6379| CA
    BE1 -. DB 비밀번호 조회 .-> SSM[[SSM Parameter Store<br/>SecureString]]
    BE2 -.-> SSM
    FE -. 패키지 설치 .-> NAT
```

- 그림은 **테스트 당시 구성**(백엔드 2대 · RDS Multi-AZ) 기준입니다
- **CloudFormation 한 장**(`infra/coupon-stack.yaml`)으로 VPC · 퍼블릭/사설 서브넷 · IGW · NAT · ALB(경로 규칙) · EC2 2대 · RDS · ElastiCache · IAM Role · 보안 그룹을 생성
- 보안 그룹은 **계층별 체인**: 인터넷 → ALB → (Frontend / Backend) → (DB / Cache), 각 계층은 **바로 앞 계층의 SG만 허용**
- 서버는 모두 **사설 서브넷 · 공인 IP 없음**, 키 페어 없이 **SSM Session Manager**로 접속, **IMDSv2 강제**

---

## 🙋 내가 한 일

| 담당 | 한 일 | 결과 |
|---|---|---|
| **DB 이중화** | RDS를 2a(Primary)·2b(Standby) **Multi-AZ**로 구성, 동기 복제 · 자동 장애 조치 | DB 주소가 그대로라 **백엔드 설정 변경 없이** 전환, 적용 중 서비스 중단 없음 |
| **부하 테스트** | k6로 동시 접속 200명까지 조회 부하 | **3만 9천 건 · 에러 0건**, 캐시가 **99.8%** 처리, 99%가 0.1초 이내 응답 |
| **선착순·중복 테스트** | 쿠폰 10장에 2,000명 동시 요청, 같은 사용자 50번 요청 | **정확히 10건 발급**, 중복은 **1장만** 발급 (서버 2대에서도) |
| **장애 테스트** | 백엔드 1대 중지, RDS 4회 재부팅(장애 조치) | 백엔드 **약 28초** 만에 ALB가 제외 후 무중단, DB **매번 13초 이내** 자동 복구 |
| **원인 분석** | 장애 중 지연·오류의 원인 파악 | ALB 상태 검사 주기 → 조정 시 약 10초 가능, 복구 직후 500 오류 1~2건은 연결 풀의 끊긴 연결 |

### 🔐 보안 관점으로 보면
| 보안 요소 | 내 작업과의 연결 |
|---|---|
| **가용성 (Availability)** | Multi-AZ 이중화와 장애 테스트로 **장애·과부하에도 서비스가 유지되는지** 실측 (백엔드 28초 전환, DB 13초 내 복구, 3만 9천 건 에러 0) |
| **무결성 (Integrity)** | 동시 2,000명에도 재고만큼만 발급되고 데이터가 어긋나지 않는지 검증 |
| **악용 방지** | 매크로·중복 요청으로 쿠폰을 부정 발급받는 **비즈니스 로직 악용**이 막히는지 검증 (같은 사용자 50번 → 1장) |

> 아래 "프로젝트 이후 개인 개선"은 프로젝트가 끝난 뒤 혼자 추가한 작업입니다 (커밋 날짜 2026-12).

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

### ☁️ 실제 AWS 환경 테스트 — 내 담당 (2026-10)
구성: ALB → 백엔드 2대(2a·2b) → 조회는 Redis, 발급은 RDS Primary · RDS Multi-AZ

| # | 테스트 | 조건 | 결과 |
|---|---|---|---|
| 1 | 조회 부하 | 동시 접속 최대 200명, 39,000건 | **에러 0건**, 캐시 적중 99.8% (DB 도달 63건), p99 < 0.1초 |
| 2 | 선착순 | 쿠폰 10장 · 2,000명 동시 | **정확히 10건 발급**, 에러 0건 |
| 3 | 중복 발급 | 같은 사용자 50번 | **1장만 발급** |
| 4 | 백엔드 장애 | 2호기 중지 | 약 28초 후 ALB가 대상에서 제외 → 이후 1호기 단독으로 실패 없이 처리 |
| 5 | DB 장애 | RDS 재부팅(장애 조치) 4회 | **매번 13초 이내 자동 복구**, Primary가 2b → 2a로 넘어간 것 확인, 그동안 조회는 캐시가 응답 |

- 처리량: 조회 초당 약 **4,237건** vs 발급 초당 약 **254건** — 발급은 같은 행을 차례로 잠그기 때문 (**정확성과 맞바꾼 속도**, 2,000건을 8초 안에 에러 없이 처리)
- 동시 200명 구간의 처리량 감소는 부하를 보낸 테스트 서버(CPU 2개)의 한계, 서비스 에러는 0건
- 참고: 이 저장소의 CloudFormation은 실습 비용 때문에 기본값이 단일 AZ이며, 테스트 당시 Multi-AZ는 콘솔에서 적용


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

### 로컬 재검증 (2026-12-16, 3회 반복 동일)
| 시나리오 | 201 발급 | 409 중복 | 410 소진 | DB 발급 행 | 남은 재고 |
|---|---|---|---|---|---|
| 재고 100 · 서로 다른 사용자 500명 동시 | **100** | 0 | **400** | 100 | **0** |
| 같은 사용자 100번 동시 | **1** | **99** | 0 | 1 | 99 |

➡️ 자세한 내용: [**docs/test-results.md**](docs/test-results.md)

### 🔐 보안 자동 점검 (CI `security` 잡) — 프로젝트 이후 개인 개선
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

## 🚀 실행 · 검증 방법

> 단계마다 **명령 → 확인할 것 → 실제 결과**를 적었습니다.
> - **로컬 결과**: 2026-12-17에 이 저장소 코드로 직접 다시 실행한 값
> - **AWS 결과**: 2026-10 팀 프로젝트 때 실제 AWS 환경에서 측정한 값 (지금은 비용 때문에 스택을 지운 상태)

### 1. 로컬에서 돌려보기 — AWS 비용 없이 핵심 동작 확인

준비물: Python 3.11 이상, PostgreSQL, Redis(없어도 됨 — 캐시 없이 DB로 동작)

```bash
# DB 만들고 스키마·초기 재고(100) 넣기
createdb coupon && createdb coupon_test
psql -d coupon -f scripts/schema.sql
psql -d coupon -v qty=100 -f scripts/reset.sql

# 자동 테스트 (동시성 테스트는 coupon_test DB를 사용)
cd backend && pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql://<user>:<pw>@localhost:5432/coupon_test pytest -q

# API 서버 실행 (로컬에서만 DB_PASSWORD 환경 변수 허용, AWS에서는 SSM에서 읽음)
DB_HOST=localhost DB_USER=<user> DB_PASSWORD=<pw> CACHE_ENABLED=true \
  uvicorn app.main:app --port 8000 --workers 2

# 다른 터미널에서 동시 요청 보내기 (요청 전마다 reset.sql로 재고 100으로 되돌림)
python scripts/local_burst.py sold 500   # 서로 다른 사용자 500명
python scripts/local_burst.py dup 100    # 같은 사용자 100번
```

| 확인할 것 | 확인 방법 | 실제 결과 (2026-12-17) |
|---|---|---|
| 자동 테스트 | `pytest -q` | **14 passed** (동시성 테스트 2개 포함) |
| 서버가 떴나 | `curl localhost:8000/healthz` | `{"status":"ok"}` |
| 재고 이상 발급 안 되나 | `local_burst.py sold 500` 후 DB 조회 | **201 × 100 / 410 × 400**, 남은 재고 **0**, DB 발급 100건 = 사용자 100명 |
| 중복 발급 안 되나 | `local_burst.py dup 100` 후 DB 조회 | **201 × 1 / 409 × 99**, DB 발급 **1건** |
| 캐시가 DB를 막아주나 | 조회 200번 후 `curl localhost:8000/api/stats` | `cache_hit 199, cache_miss 1, db_read 1` → DB는 **1번만** 읽음 |
| 캐시가 죽어도 되나 | Redis를 끄고 `curl localhost:8000/api/events/1` | 에러 없이 `"source":"db"`로 응답, `cache_error`만 증가 |

> `/api/stats`는 워커(프로세스)마다 따로 셉니다. 캐시 수치는 `--workers 1`로 띄워서 쟀습니다.

### 2. AWS에 배포하기

준비물: AWS CLI(로그인, 리전 `ap-northeast-2`), k6

```bash
# ① DB 비밀번호를 SSM에 암호화해서 저장 — 템플릿과 서버가 둘 다 여기서 읽음 (코드·템플릿에 평문 없음)
aws ssm put-parameter --name /coupon/db/password --type SecureString --value '<원하는 비밀번호>'

# ② 스택 생성 (VPC·ALB·EC2·RDS·ElastiCache·NAT)
aws cloudformation deploy --template-file infra/coupon-stack.yaml \
  --stack-name coupon --capabilities CAPABILITY_IAM \
  --parameter-overrides InstanceType=t3.small InitialQty=100

# ③ 접속 주소와 서버 ID 확인
aws cloudformation describe-stacks --stack-name coupon \
  --query "Stacks[0].Outputs" --output table
```

| 확인할 것 | 확인 방법 |
|---|---|
| 스택이 다 만들어졌나 | 상태 `CREATE_COMPLETE` |
| 서비스가 뜨나 | 출력값 `AppUrl`을 브라우저로 열기, `curl http://<AppUrl>/api/events/1` → 남은 재고 = `InitialQty` |
| 서버가 정상인가 | EC2 → 대상 그룹에서 백엔드 **healthy** |
| 서버 초기화가 끝났나 | Session Manager로 백엔드 접속(SSH 포트 안 열림) → `/var/log/coupon-init.log` |
| 비밀번호가 안 새나 | RDS·백엔드 모두 SSM에서 읽음, 서버 IAM 권한은 비밀번호 파라미터 하나만 읽을 수 있음 |

### 3. 부하·장애 테스트 (AWS)

```bash
# 테스트마다 재고 초기화 — 백엔드 서버에 Session Manager로 접속해서
PGPASSWORD=$(aws ssm get-parameter --name /coupon/db/password --with-decryption \
  --query Parameter.Value --output text) \
  psql -h <DbEndpoint> -U coupon -d coupon -v qty=100 -f /opt/src/scripts/reset.sql

# 내 PC에서
k6 run -e BASE=http://<AppUrl> scripts/k6_issue.js                  # 선착순
k6 run -e BASE=http://<AppUrl> -e SCENARIO=dup scripts/k6_issue.js  # 중복 발급
k6 run -e BASE=http://<AppUrl> scripts/k6_cache.js                  # 조회 + 캐시
curl http://<AppUrl>/api/stats                                      # 캐시 적중·DB 조회 수

# 장애 테스트
aws ec2 stop-instances --instance-ids <백엔드 2호기 ID>              # 백엔드 장애
aws rds reboot-db-instance --db-instance-identifier <DB ID> --force-failover   # DB 장애 (Multi-AZ일 때)
```

| 시나리오 | 기대 결과 | 실제 결과 (2026-10, 팀 프로젝트 AWS 환경) |
|---|---|---|
| 선착순 | 재고만큼만 발급 | 쿠폰 10장에 2,000명 동시 → **정확히 10건**, 에러 0건 |
| 중복 발급 | 1건만 발급 | 같은 사용자 50번 → **1장** |
| 조회 부하 | DB 부담 최소 | 39,000건 중 DB 도달 **63건** (캐시 적중 99.8%), p99 < 0.1초, 에러 0건 |
| 백엔드 장애 | 남은 서버가 처리 | 2호기 중지 → 약 **28초** 후 ALB가 제외, 이후 실패 없음 |
| DB 장애 | 자동 복구 | 재부팅(장애 조치) 4회 모두 **13초 이내** 복구, Primary 2b → 2a 이동 확인 |

> 이 저장소 템플릿은 비용 때문에 **백엔드 1대 · RDS 단일 AZ**가 기본값입니다. 테스트 당시 구성은 백엔드 2대(2a·2b) + RDS Multi-AZ였습니다.

### 4. 정리 — 과금 방지

```bash
aws cloudformation delete-stack --stack-name coupon
aws cloudformation wait stack-delete-complete --stack-name coupon
aws ssm delete-parameter --name /coupon/db/password
```

| 확인할 것 | 확인 방법 |
|---|---|
| 스택이 지워졌나 | `aws cloudformation describe-stacks --stack-name coupon` → "does not exist" |
| 돈 나가는 게 안 남았나 | 콘솔에서 NAT Gateway·RDS·ElastiCache·탄력적 IP가 비어 있는지 |

---

## 💡 배운 점 · 개선 방향
- 장애 전환 시간은 결국 **감지 시간**(ALB 상태 검사 간격 × 실패 횟수)이 좌우하고, 너무 짧게 잡으면 잠깐 느린 서버까지 고장으로 오판한다는 것
- DB 장애 조치 직후에는 연결 풀에 남은 **끊긴 연결** 때문에 오류가 잠깐 날 수 있다는 것
- 선착순처럼 **경쟁이 심한 쓰기는 애플리케이션 락이 아니라 DB 트랜잭션·제약**으로 정합성을 지켜야 한다는 것
- 캐시는 성능 도구일 뿐 **진실의 원천(DB)을 대신하지 않도록** 무효화 시점과 장애 대체를 설계
- 보안 점검 도구가 찾은 문제를 **고칠 것은 고치고, 받아들일 위험은 사유를 남기는 것**이 실무형 대응이라는 것
- 개선 예정: HTTPS(ACM) · WAF, RDS Multi-AZ · 캐시 자동 장애 조치, 캐시 AUTH 토큰, Auto Scaling, Terraform 전환
