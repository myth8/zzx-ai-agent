# Production deploy templates

Assumed install root:

```text
/opt/zzx-ai-agent/backend
/opt/zzx-ai-agent/mcp
/var/www/zzx-ai-agent
```

Files:

```text
nginx.conf              Nginx static + /api reverse proxy
zzx-backend.service     Gunicorn API service
zzx-mcp.service         FastMCP weather service
```

The backend runs one Gunicorn worker because Agent state is process-local.
Do not increase workers without moving session/index state to shared storage.
