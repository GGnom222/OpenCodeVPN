<div align="center">

# OpenCode VPN

**Автоматическая ротация VPN-узлов для OpenCode — без ручного переключения при 429**

[![Version](https://img.shields.io/badge/version-2.2.4-2ea043?style=flat-square)](https://github.com/GGnom222/OpenCodeVPN/releases)
[![Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)](https://github.com/GGnom222/OpenCodeVPN/releases)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![OpenCode](https://img.shields.io/badge/OpenCode-plugin-6E56CF?style=flat-square)](https://opencode.ai/)

[**Скачать установщик**](https://github.com/GGnom222/OpenCodeVPN/releases/latest) · [Возможности](#возможности) · [Установка](#установка) · [Сборка](#сборка-из-исходников)

</div>

---

## Что это

**OpenCode VPN** — панель управления локальным Xray-роутером для OpenCode.
Когда бесплатная модель отвечает `429 FreeUsageLimitError`, приложение само
переключает Xray на следующий рабочий узел активной подписки и повторяет
запрос уже с новым IP.

> Дневной лимит конкретной модели (`daily free limit`) ротацией не обходится —
> это серверное ограничение OpenCode.

## Возможности

- **Авто-ротация при 429** — два независимых контура: плагин OpenCode и
  резервный watcher самого приложения.
- **Узлы** — список с поиском и TCP-пингом, ручное подключение,
  «Подключить лучший узел» с автоматическим failover, запуск OpenCode CLI
  через выбранный узел.
- **Подписки** — VLESS / VMess / Trojan / Shadowsocks в форматах plain,
  base64, Clash YAML и Xray JSON. Автообновление по расписанию, срок действия
  и трафик из `Subscription-Userinfo`, уведомления об окончании срока и
  лимите трафика, backoff при ошибках загрузки.
- **Надёжность** — watchdog портов и IP каждые 30 секунд, быстрое
  переподключение после сна или смены сети, перезапуск упавшего роутера,
  временное исключение нерабочих узлов, сохранение состояния
  «VPN должен быть включён» между перезапусками.
- **Безопасность** — ссылки подписок в `settings.json` шифруются Windows
  DPAPI, URL маскируются в памяти и логах, диагностический архив собирается
  без токенов.
- **Диагностика** — проверка роутера, Xray, плагина, интернета, подписки и
  текущего IP; у каждой проблемы есть причина и кнопка исправления.
  Экспорт/импорт настроек и проверка обновлений по URL манифеста.

## Как это работает

```text
OpenCode ──► локальный роутер :3000 ──► Xray (SOCKS 10808 / HTTP 10809) ──► интернет
                    │
                    ├─ плагин vpn-rotate.ts: перехватывает 429 и ротирует узел
                    └─ OpenCode VPN GUI: следит за логом и ротирует как резерв
```

1. **Плагин OpenCode** (`vpn-rotate.ts`) перехватывает `429` в десктопном
   приложении и Rune, выбирает следующий рабочий узел и повторяет запрос.
2. **OpenCode VPN GUI** следит за логом OpenCode и запускает ту же ротацию,
   если плагин не сработал.

Кнопка **«Сменить IP»** запускает ротацию вручную тем же скриптом
`vpn-rotate.ps1`.

## Установка

**Требования:** Windows 10/11 (x64). Node.js, OpenCode Router и Xray-core уже
входят в установщик. Для работы плагина и запросов через VPN нужен
установленный OpenCode.

1. Скачайте установщик `OpenCodeVPN-Setup-2.2.4.exe` со страницы
   [Releases](https://github.com/GGnom222/OpenCodeVPN/releases/latest).
2. Запустите его — приложение установится в
   `%LOCALAPPDATA%\Programs\OpenCodeVPN` вместе с готовым runtime
   (Node.js, OpenCode Router, Xray) в подпапке `runtime`, ярлыки появятся на
   рабочем столе и в меню «Пуск».
3. Запустите **OpenCode VPN** и добавьте ссылку подписки в разделе
   **«Подписки»**. Плагин OpenCode при необходимости устанавливается
   автоматически при первом запуске.

Если на компьютере уже есть старая установка роутера в
`%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`, приложение продолжит
использовать её; на чистой системе запускается встроенный runtime из папки
установки.

Для первого запуска без GUI можно заранее задать переменную окружения
`OPENCODE_VPN_SUBSCRIPTION_URL`.

## Разделы приложения

| Раздел | Что умеет |
| --- | --- |
| **Обзор** | Состояние подключения, IP через VPN, авто-ротация, история ротаций, быстрые настройки и живой журнал. |
| **Узлы** | Список узлов активной подписки, поиск, TCP-пинг, ручное подключение, выбор лучшего узла, запуск OpenCode CLI через VPN. |
| **Подписки** | Добавление, обновление, переключение и удаление подписок; срок действия, трафик и ошибки загрузки. |
| **Диагностика** | Проверка всех компонентов, исправление проблем, экспорт/импорт настроек, диагностический ZIP без токенов, проверка обновлений. |
| **Журнал** | События приложения, ротаций и фоновых процессов; фильтр, очистка и открытие файла лога. |

## Файлы и состояние

Приложение хранит состояние локально в `%LOCALAPPDATA%\OpenCodeVPN`;
в репозиторий эти файлы не попадают.

| Путь | Назначение |
| --- | --- |
| `%LOCALAPPDATA%\OpenCodeVPN\settings.json` | Настройки; ссылки подписок зашифрованы DPAPI. |
| `%LOCALAPPDATA%\OpenCodeVPN\subscription-active.json` | Активная подписка для скрипта ротации (открытый JSON). |
| `%LOCALAPPDATA%\OpenCodeVPN\rotate-state.json` | Состояние ротаций. |
| `%LOCALAPPDATA%\OpenCodeVPN\bad-nodes.json` | Временно нерабочие узлы. |
| `%LOCALAPPDATA%\OpenCodeVPN\opencode-vpn.log` | Журнал GUI (ротация по 2 МБ, 5 копий). |
| `%USERPROFILE%\.config\opencode\plugins\vpn-rotate.ts` | Плагин OpenCode. |

## Сборка из исходников

Нужны Python 3.11+, Node.js 22 и OpenCode Router с Xray, а также зависимости:

```powershell
python -m pip install pyinstaller pillow pystray pyyaml
python build_runtime.py
python -m PyInstaller --noconfirm --clean "OpenCode VPN.spec"
python -m PyInstaller --noconfirm --clean "OpenCodeVPN Setup.spec"
.\install_shortcut.ps1
```

`build_runtime.py` собирает `build\OpenCodeVPN-runtime.zip` с Node.js 22,
минимальным набором `node_modules` и Xray из стандартной папки
`%LOCALAPPDATA%\Temp\opencode` (пути можно задать через `--node-dir` и
`--router-dir`). Готовый `OpenCode VPN.exe` появится в `dist\`, установщик —
`dist\OpenCodeVPN-Setup-2.2.4.exe` (собирается после приложения). Для запуска
из исходников без сборки: `python opencode_vpn_gui.py`.

## Публикация и секреты

В репозиторий не входят локальные файлы состояния из
`%LOCALAPPDATA%\OpenCodeVPN` (`settings.json`, `subscription-active.json`,
`rotate-state.json`, `bad-nodes.json`, логи), а также `build/`, `dist/`,
`__pycache__/` и локальные бэкапы — они перечислены в `.gitignore`.
Ссылка на подписку вводится в GUI и хранится в `settings.json` в
зашифрованном виде; в исходниках ссылок и токенов нет.

## Важно

GUI управляет только локальным Xray роутера. Системный VPN, `zapret2-gui` и
исходные настройки OpenCode не изменяются. При удалении подписки её узлы
остаются в базе роутера, но пропадают из приложения.

Если роутер не запускается автоматически, проверьте папку
`%LOCALAPPDATA%\Programs\OpenCodeVPN\runtime` (или старую
`%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`).
Подробности запуска пишутся в `data\gui-router.log` внутри папки роутера.
