---
name: mate-ai-conventions-check
description: Check Mate AI capability boundaries, security, and model resource ownership.
---

# Mate AI conventions check

1. 하나의 FastAPI application과 capability endpoint 원칙을 확인한다.
2. route가 model lifecycle이나 business workflow를 직접 소유하지 않는지 확인한다.
3. provider detail이 HTTP model과 application contract로 새지 않는지 확인한다.
4. Backend durable ownership과 AI transient execution 책임을 확인한다.
5. secret·document 비노출과 worker cleanup/readiness를 확인한다.
