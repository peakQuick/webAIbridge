# WebAI Bridge

Мост между веб-чатом с ИИ (ChatGPT, Claude, Gemini и т.п.) и локальной папкой проекта.
WAB собирает промпт с файлами проекта и копирует его в буфер. Ты вставляешь его в чат,
копируешь ответ, и WAB показывает дифф и применяет правки к файлам с бэкапом и undo.

```
wab build "задача" → вставить в чат → скопировать ответ → wab apply
```

## Требования

- Python 3.11+
- git (необязательно: без него не работает автоподбор изменённых файлов)
- Доступ к буферу обмена: на Linux нужен `wl-clipboard` (Wayland) или `xclip`/`xsel` (X11)

## Установка

### Для использования: pipx

Команды `wab` и `wab-tui` доступны из любой папки, venv активировать не нужно.

```bash
sudo pacman -S python-pipx        # или: pip install --user pipx
pipx install -e "/путь/к/WebAIBridge[tui]"
```

С флагом `-e` правки в исходниках подхватываются сразу. Если менялся `pyproject.toml`
(зависимости, команды), выполни `pipx reinstall webai-bridge`. Удаление:
`pipx uninstall webai-bridge`.

### Для разработки: venv

```bash
python -m venv venv
source venv/bin/activate
pip install -e ".[tui,dev]"
```

Проверки:

```bash
ruff check
pytest -q
```

## Быстрый старт

```bash
cd мой-проект
wab init                      # создаёт .webai/config.toml
wab-tui                       # интерактивный режим
```

Или из командной строки:

```bash
wab build "Почини деление на ноль в calc" src/calc.py
# вставь промпт в чат, скопируй ответ целиком
wab apply                     # показывает дифф и спрашивает подтверждение
wab undo                      # если что-то не так
```

## Документация

- [docs/usage.md](docs/usage.md): рабочий цикл, сессии, repair и undo
- [docs/cli.md](docs/cli.md): все команды `wab`
- [docs/tui.md](docs/tui.md): экраны и клавиши `wab-tui`
- [docs/config.md](docs/config.md): `.webai/config.toml` и что лежит в `.webai/`
- [docs/protocol.md](docs/protocol.md): формат ответа ИИ
- [docs/git.md](docs/git.md): автовыбор файлов через git и как работать с git вместе с WAB
