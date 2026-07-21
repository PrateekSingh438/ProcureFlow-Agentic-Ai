# Compose configuration

The canonical local stack is defined in the repository root at
`docker-compose.yml`. Keeping one Compose entry point avoids configuration
drift. Run it from the repository root:

```bash
docker compose up --build
```

