"""로컬 동시성 확인용: 발급 API에 요청을 한꺼번에 보내고 응답 코드를 센다.

사용법 (백엔드를 localhost:8000 에 띄운 뒤):
    python scripts/local_burst.py sold 500   # 서로 다른 사용자 500명 → 재고 100이면 201×100 / 410×400
    python scripts/local_burst.py dup 100    # 같은 사용자 100번   → 201×1 / 409×99

표준 라이브러리만 쓴다. 요청 전 psql 로 reset.sql 을 실행해 재고를 맞춰 둔다.
"""
import collections
import concurrent.futures
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://localhost:8000"


def issue(i: int, mode: str) -> int:
    user_id = "dup-user" if mode == "dup" else f"user-{i}"
    req = urllib.request.Request(
        f"{BASE}/api/events/1/issue",
        data=json.dumps({"userId": user_id}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "sold"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 500
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=100) as ex:
        counts = collections.Counter(ex.map(lambda i: issue(i, mode), range(n)))
    print(dict(sorted(counts.items())), f"{time.time() - start:.2f}s")


if __name__ == "__main__":
    main()
