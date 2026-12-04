AFI v0.6.2 — Railway deployment

Подробная инструкция: DEPLOY_RAILWAY_RU.md

Ключевые параметры Railway:
Mount Path Volume: /data
AFI_DATA_DIR=/data
AFI_ADMIN_USERNAME=Oleg
AFI_ADMIN_PASSWORD=<свой длинный пароль>
AFI_PUBLIC_ORIGIN=https://${{RAILWAY_PUBLIC_DOMAIN}}

Деплой: GitHub repo → Railway → Deploy from GitHub Repo.
Домен: Settings → Networking → Generate Domain.
