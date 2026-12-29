<p align="center">
  <img src="assets/banner.png" width="640" alt="OpenCode VPN">
</p>

<p align="center">
  <a href="https://github.com/GGnom222/OpenCodeVPN/releases/latest"><img src="https://img.shields.io/github/v/release/GGnom222/OpenCodeVPN?style=for-the-badge&label=release" alt="Последний релиз"></a>
  <img src="https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-5B8CFF?style=for-the-badge" alt="Windows 10/11 x64">
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/node.js-22-339933?style=for-the-badge&logo=node.js&logoColor=white" alt="Node.js 22">
  <img src="https://img.shields.io/github/license/GGnom222/OpenCodeVPN?style=for-the-badge" alt="Лицензия MIT">
</p>

# OpenCode VPN

Утилита для Windows, которая сама меняет VPN-узел, когда OpenCode упирается в лимит бесплатной модели. При ответе `429 FreeUsageLimitError` она переводит локальный Xray на следующий рабочий узел подписки и повторяет запрос уже с другого IP.

> [!IMPORTANT]
> Дневной лимит конкретной модели (`daily free limit`) так не обойти: он считается на стороне OpenCode, смена IP на него не влияет.

## Содержание

- [Как выглядит](#как-выглядит)
- [Установка](#установка)
- [Первый запуск](#первый-запуск)
- [Что умеет](#что-умеет)
- [Как это работает](#как-это-работает)
- [Где лежат данные](#где-лежат-данные)
- [Сборка](#сборка)
- [Ограничения и решение проблем](#ограничения-и-решение-проблем)
- [Лицензия](#лицензия)

## Как выглядит

| Обзор | Узлы |
| :---: | :---: |
| [<img src="docs/screenshots/overview.png" alt="Вкладка «Обзор»">](docs/screenshots/overview.png) | [<img src="docs/screenshots/nodes.png" alt="Вкладка «Узлы»">](docs/screenshots/nodes.png) |
| **Подписки** | **Диагностика** |
| [<img src="docs/screenshots/subscriptions.png" alt="Вкладка «Подписки»">](docs/screenshots/subscriptions.png) | [<img src="docs/screenshots/diagnostics.png" alt="Вкладка «Диагностика»">](docs/screenshots/diagnostics.png) |

Клик по скриншоту открывает его в полном размере.

## Установка

1. Скачать последний установщик `OpenCodeVPN-Setup-*.exe` из [Releases](https://github.com/GGnom222/OpenCodeVPN/releases/latest).
2. Запустить его. Нужна Windows 10/11 x64 и установленный OpenCode.

Установщик весит около 90 МБ: внутрь уже входят Node.js 22, OpenCode Router и Xray с geo-базами, отдельно ничего доставлять не нужно.

> [!NOTE]
> Установщик не подписан сертификатом, поэтому SmartScreen может показать «Неизвестный издатель». Это ожидаемо: файл можно сверить по SHA-256 из описания релиза — `Get-FileHash .\OpenCodeVPN-Setup-*.exe -Algorithm SHA256` в PowerShell.

По умолчанию всё ставится в `%LOCALAPPDATA%\Programs\OpenCodeVPN`, рядом появляется папка `runtime` с начинкой. Ярлыки создаются на рабочем столе и в меню «Пуск».

Если на машине уже был роутер в `%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`, приложение продолжит использовать его, а не встроенный runtime. Это чтобы не ломать существующие установки.

## Первый запуск

1. Открыть вкладку **«Подписки»** и добавить ссылку. Подходят VLESS, VMess, Trojan и Shadowsocks в форматах plain, base64, Clash YAML и Xray JSON.
2. На вкладке **«Узлы»** пропинговать список и выбрать узел вручную или нажать **«Подключить лучший узел»**.

Авто-ротация включена по умолчанию, при желании её можно выключить на «Обзоре». Плагин для OpenCode (`vpn-rotate.ts`) при первом запуске сам копируется в `%USERPROFILE%\.config\opencode\plugins\`.

## Что умеет

- **Ротация при 429** — плагин ловит ошибку в OpenCode, GUI на всякий случай следит за логом и ротирует сам, если плагин не сработал. Кнопка «Сменить IP» делает то же вручную.
- **Узлы** — поиск, TCP-пинг, ручное подключение, выбор лучшего узла по задержке, переключение при падении текущего, запуск OpenCode CLI через выбранный узел.
- **Подписки** — несколько штук, обновление по расписанию, остаток трафика и срок действия из `Subscription-Userinfo`, уведомления об окончании, повторные попытки при ошибках загрузки.
- **Присмотр за подключением** — раз в 30 секунд проверяет порты и IP, перезапускает упавший роутер, восстанавливает VPN после сна или смены сети и помнит, что он должен быть включён.
- **Диагностика** — проверяет роутер, Xray, плагин, интернет и текущий IP, показывает причину проблемы. Там же экспорт и импорт настроек, сбор логов в zip без токенов и проверка обновлений.
- **Приватность** — ссылки подписок в `settings.json` зашифрованы через Windows DPAPI, в логах URL маскируются.

Роутер слушает порт 3000, Xray поднимает SOCKS на 10808 и HTTP на 10809.

## Как это работает

```mermaid
flowchart LR
    OC["OpenCode"] -->|"429 FreeUsageLimitError"| PL["vpn-rotate.ts<br/>плагин OpenCode"]
    PL --> PS["vpn-rotate.ps1"]
    PS --> RT["OpenCode Router<br/>:3000"]
    RT --> XR["Xray<br/>SOCKS :10808 / HTTP :10809"]
    XR --> N["Следующий рабочий узел"]
    GUI["OpenCode VPN GUI"] -.->|"резерв: следит за логом OpenCode"| PS
    GUI -.->|"watchdog и кнопка «Сменить IP»"| RT
```

Плагин запускает `vpn-rotate.ps1` при ошибке 429. Скрипт через API роутера выбирает следующий узел, включает его, проверяет порты прокси и новый IP и пропускает узлы, которые не отвечают или дают тот же IP. GUI показывает состояние, следит за подключением и умеет ротировать узел сам, если плагин не сработал.

## Где лежат данные

Всё состояние хранится в `%LOCALAPPDATA%\OpenCodeVPN`:

| Файл | Что внутри |
| --- | --- |
| `settings.json` | настройки; ссылки подписок зашифрованы DPAPI |
| `subscription-active.json` | активная подписка для скрипта ротации, открытый JSON |
| `rotate-state.json`, `bad-nodes.json` | состояние ротаций и временно исключённые узлы |
| `opencode-vpn.log` | журнал GUI |
| `rotate.log` | журнал ротаций и плагина |

В репозиторий эти файлы не попадают — они перечислены в `.gitignore`.

## Сборка

Нужны Python 3.11+, Node.js 22 и OpenCode Router с Xray в `%LOCALAPPDATA%\Temp\opencode`. Другие пути можно передать `build_runtime.py` через `--node-dir` и `--router-dir`.

```powershell
python -m pip install -r requirements.txt
python build_runtime.py
python -m PyInstaller --noconfirm --clean "OpenCode VPN.spec"
python -m PyInstaller --noconfirm --clean "OpenCodeVPN Setup.spec"
```

`build_runtime.py` собирает `build\OpenCodeVPN-runtime.zip`: Node.js, Xray и только те пакеты из `node_modules`, которые реально нужны серверу роутера (express, cors, better-sqlite3, tsx и их зависимости). После сборки `OpenCode VPN.exe` и установщик лежат в `dist\`.

Запустить из исходников без сборки: `python opencode_vpn_gui.py`. Быстрая самопроверка конфигурации: `python opencode_vpn_gui.py --self-test`.

## Ограничения и решение проблем

- GUI управляет только локальным Xray, который поднимает роутер. Системный VPN, `zapret2-gui` и настройки OpenCode он не трогает.
- После удаления подписки её узлы остаются в базе роутера, просто перестают показываться в приложении.
- Дневной лимит модели (`daily free limit`) сменой IP не обходится — см. примечание в начале.
- Если роутер не запускается, смотреть `data\gui-router.log` в его папке: встроенной `...\OpenCodeVPN\runtime\OpenCode-Router` или старой `%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`.
- Если что-то не работает, открыть вкладку **«Диагностика»**: она проверяет роутер, Xray, плагин, интернет и текущий IP и показывает причину.

## Лицензия

Проект распространяется по лицензии [MIT](LICENSE).
