# Vercel frontend

This folder is a static, separate dashboard frontend. In Vercel, import this repository and set **Root Directory** to `frontend`. No Python backend is deployed by this Vercel project.

The frontend calls the existing Koyeb FastAPI dashboard at the API URL configured in `app.js`. It uses the existing dashboard HTTP Basic credentials, entered at sign-in and held in memory for the current browser tab only. Do not add dashboard credentials to Vercel environment variables or commit them to GitHub.

## Koyeb configuration

Keep the existing Koyeb dashboard service and MongoDB connection. Set `DASHBOARD_ALLOWED_ORIGINS` to the Vercel production domain if using a custom domain, for example:

```
DASHBOARD_ALLOWED_ORIGINS=https://your-project.vercel.app
```

The API already permits standard `*.vercel.app` HTTPS origins. Restart/redeploy the Koyeb dashboard service after changing its environment variables. The protected `/api/health`, `/api/dashboard`, and `/api/chart` routes still require HTTP Basic authentication.

## Data freshness

The chart refreshes its API request every 15 seconds, but the backend chart is built from persisted candles. New candles appear only after the scheduled public-data scanner stores them. This is polling, not a WebSocket/live tick feed. The UI does not invent a live price or wallet balance.

## Vercel setup

1. Import `Sivaramanyt/crt-tbs-delta-paper-bot` from GitHub.
2. Set Root Directory to `frontend`.
3. Deploy as a static site (no build command required).
4. Do not set Python build commands or deploy the repository root.
