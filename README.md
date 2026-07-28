# Оркестр Studio — сборка `.exe` через GitHub Actions

Десктоп-приложение (нативное окно WebView2), которое из интервью эксперта
собирает фактически выверенные сценарии Reels. Этот репозиторий **сам собирает
`.exe` и установщик** на чистой Windows-машине GitHub (локально мешает
антивирус, режущий дочерние процессы PyInstaller).

## Что внутри
```
src/factory, src/reels     — движок фабрики (без .env, без БД, без ключей)
studio/studio.py + .html   — само приложение (UI + бэкенд)
studio/Orkestr.ico         — иконка
requirements.txt           — зависимости рантайма
Orkestr-Setup.iss          — скрипт установщика (Inno Setup)
.github/workflows/build.yml — CI: PyInstaller → .exe → Inno → артефакты
```

## Как собрать (3 шага)

1. **Создать репозиторий и залить эту папку.** Через GitHub CLI:
   ```bash
   cd C:\Users\danil\Orkestr-build
   git init && git add . && git commit -m "Orkestr Studio"
   gh repo create orkestr-studio --private --source=. --push
   ```
   Либо создать пустой приватный репо на github.com и запушить обычным `git push`.

2. **Дождаться сборки.** Пуш сам запустит workflow. Вкладка **Actions** →
   «Build Orkestr» → зелёная галочка (~5–7 минут). Можно запустить и вручную:
   Actions → Build Orkestr → **Run workflow**.

3. **Скачать результат.** Внизу страницы прогона — блок **Artifacts** →
   `Orkestr-Windows`. Внутри:
   - `Orkestr-Setup.exe` — установщик (двойной клик, ярлыки, деинсталлятор);
   - `Orkestr-portable.zip` — портативная версия (распаковал → `Orkestr.exe`).

## Первый запуск
Открыть приложение → **Настройки** → вставить ключ Gemini
([aistudio.google.com/apikey](https://aistudio.google.com/apikey), бесплатный) →
Сохранить. Ключ хранится только локально, в `%LOCALAPPDATA%\Orkestr\config.json`,
**в дистрибутив он не входит.**

Дальше: **Новый ролик** → название + ниша + интервью (или «сгенерировать
тестовое») → **Запустить фабрику**.

## Безопасность
`.env`, `config.json`, БД и ключи в репозиторий **не попадают** (см. `.gitignore`).
Каждый пользователь вводит свой ключ Gemini сам, при первом запуске.

## Локальная разработка (по желанию)
```bash
pip install -r requirements.txt
set PYTHONPATH=src        # чтобы нашёлся пакет factory/reels
python studio/studio.py
```
