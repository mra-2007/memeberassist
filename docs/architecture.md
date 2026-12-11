# MemberAssist Deployment Architecture

## Docker services

```mermaid
flowchart TD
    U[Member / Agent / Provider / Admin] -->|HTTPS| C[Caddy]
    C -->|Website| F[React frontend - Nginx]
    C -->|API and SSE| B[FastAPI backend]
    B --> G[SecureGateway]
    G --> T[Authorized tools]
    T --> D[(PostgreSQL)]
    T --> R[Document retrieval index]
    G --> M[Local AI models]
    G --> L[Cloud LLM providers]
    G --> A[Hash-chained audit log]
    A --> D
```

## Service responsibilities

| Service | Responsibility |
|---|---|
| Caddy | HTTPS and reverse proxy |
| Frontend | React and TypeScript website |
| Backend | API, authentication, security and AI |
| PostgreSQL | Members, claims, conversations and audit records |

Only Caddy exposes host ports.
Other services communicate through the Docker network.

## Packaged local AI models

- BAAI/bge-small-en-v1.5
- BAAI/bge-reranker-base
- protectai/deberta-v3-base-prompt-injection-v2
- j-hartmann/emotion-english-distilroberta-base

Presidio and spaCy provide local identity recognition.

## Verified results

- All four Docker containers healthy.
- Trusted HTTPS health endpoint working.
- All four packaged models loaded without networking.
- PostgreSQL migrations and data seeding succeeded.
- Browser authentication succeeded.
- Cloud AI verification pending credentials.

This is a local synthetic-data demonstration,
not a certified production healthcare system.
