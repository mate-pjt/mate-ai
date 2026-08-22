# AI-assisted development process

- 전체 전략과 coding step별 상세 전략은 각각 사용자 승인을 받는다.
- step 완료 시 focused validation을 실행하고 승인을 만료한다.
- 다른 repository는 read-only로 계약만 확인하고 해당 slice 없이 수정·실행하지 않는다.
- implementation, test, review는 서로의 설명을 정답으로 사용하지 않고 actual diff와 evidence를 확인한다.
- inspect는 핵심 로직과 실제 데이터 흐름을 설명하는 짧은 개발자 인수 요약을 만든다.
