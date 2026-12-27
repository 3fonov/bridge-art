# Публикация

- Домены приложения — `bridge-art.ru` и `bridge-art.trifonov.studio`.
- Репозиторий: https://github.com/3fonov/bridge-art
- Сервер: SSH `services-2`, `151.248.116.96`.
- Dokku: приложение `bridge-art`, ветка `main`, Dockerfile, порт контейнера 8000.

## Автопубликация

`.github/workflows/deploy.yml` запускается после каждого push в `main`:
устанавливает Python 3.12 и зависимости, выполняет весь набор unittest,
затем отправляет проверенный коммит в
`ssh://dokku@151.248.116.96/bridge-art` через git. Dokku собирает Dockerfile
и проверяет `/api/config` перед переключением трафика. Последний шаг Actions
проверяет опубликованный API по HTTPS. Для pull request запускаются только тесты.
Ручной повтор доступен через workflow_dispatch на `main`.

В GitHub Actions заданы секреты `DOKKU_SSH_PRIVATE_KEY` (отдельный ключ
публикации) и `DOKKU_KNOWN_HOSTS` (проверенный ключ SSH-сервера).
Приватный ключ не входит в репозиторий; SSH проверяет ключ сервера строго.
На сервере ключ ограничен принудительной командой `/usr/local/bin/bridge-art-deploy`:
разрешён только `git-receive-pack` для `bridge-art`, административные команды
и доступ к другим приложениям запрещены. При замене ключа нужно сохранить
это ограничение в `/home/dokku/.ssh/authorized_keys`.
Интеграция использует [git-развёртывание Dokku](https://dokku.com/docs/deployment/methods/git/).

## Конфигурация сервера

```sh
ssh services-2 dokku apps:create bridge-art
ssh services-2 dokku domains:set bridge-art bridge-art.trifonov.studio bridge-art.ru
ssh services-2 dokku builder:set bridge-art selected dockerfile
ssh services-2 dokku git:set bridge-art deploy-branch main
ssh services-2 dokku config:set --no-restart bridge-art BRIDGE_ART_ALLOWED_HOSTS=bridge-art.trifonov.studio,bridge-art.ru
ssh services-2 dokku nginx:set bridge-art client-max-body-size 11m
ssh services-2 dokku resource:limit --memory 1536m --cpu 1 bridge-art
```

Сервер раздаёт файлы приложения, Pyodide и доверенные основы принтеров.
Фотографии и рассчитанные нити остаются в браузере. Очереди заданий,
приёма фото и временных результатов на сервере нет; перезапуск не прерывает
уже загруженный расчёт в браузере. Лимиты фото — 10 МиБ и 20 млн пикселей —
проверяются перед обработкой на устройстве пользователя. Контейнер работает
от непривилегированного пользователя. Для проверки `/api/config` содержит
`computation: "browser"` и состояние всех трёх основ.

Оба домена должны указывать на `151.248.116.96`. После первого запуска и
обновления публичного DNS выпустите общий сертификат командой
`ssh services-2 dokku letsencrypt:enable bridge-art`. При изменении списка
доменов повторите эту команду.
Отдельное ежедневное задание cron обновляет сертификат только `bridge-art`.
Файл задания: `/etc/cron.d/bridge-art-letsencrypt`, журнал:
`/var/log/bridge-art-letsencrypt.log`.

## Проверка и диагностика

```sh
curl --fail https://bridge-art.ru/api/config
curl --fail https://bridge-art.trifonov.studio/api/config
ssh services-2 dokku ps:report bridge-art
ssh services-2 dokku logs bridge-art --num 100
ssh services-2 dokku letsencrypt:report bridge-art
```

Для ручной публикации проверенного локального `main` администратором:

```sh
git remote add dokku ssh://dokku@151.248.116.96/bridge-art
git push dokku main
```
