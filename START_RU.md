# Waneiru Store — быстрый запуск на Railway

1. Создайте сервис Railway из GitHub-репозитория (Dockerfile находится в корне).
2. Подключите постоянный Volume с mount path `/data`.
3. В Networking создайте публичный HTTPS-домен для порта `8080`. Бот сам прочитает `RAILWAY_PUBLIC_DOMAIN`; `MINIAPP_URL` задавать не нужно.
4. В Variables добавьте:
   - `BOT_TOKEN` — токен бота от @BotFather.
   - `OWNER_ID` — ваш Telegram ID цифрами.
5. В @BotFather задайте URL Mini App равным HTTPS-домену Railway.
6. Проверьте `https://ВАШ-ДОМЕН/healthz` (ответ `ok`) и отправьте боту `/start`.

`PORT=8080` и `DB_PATH=/data/bot.db` уже установлены в Dockerfile. `SESSION_SECRET` необязателен. Не коммитьте секреты и файл базы данных. Используется SQLite, поэтому не удаляйте Volume. Запускайте один экземпляр polling-бота.

Исходник: `waneiru_bot.py`, Mini App: `index.html`.
