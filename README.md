# OpenCode VPN

Утилита для Windows, чтобы не переключать VPN-узлы руками, когда OpenCode упирается в лимит бесплатной модели. При ответе `429 FreeUsageLimitError` она переводит локальный Xray на следующий рабочий узел подписки и повторяет запрос уже с другого IP.

Дневной лимит конкретной модели (`daily free limit`) так не обойти: он считается на стороне OpenCode, смена IP на него не влияет.

## Установка

Скачать `OpenCodeVPN-Setup-2.2.4.exe` из [Releases](https://github.com/GGnom222/OpenCodeVPN/releases/latest) и запустить. Нужна Windows 10/11 x64 и установленный OpenCode.

Установщик весит около 90 МБ, потому что несёт с собой Node.js 22, OpenCode Router и Xray с geo-базами. Доставлять их отдельно не нужно.

По умолчанию всё ставится в `%LOCALAPPDATA%\Programs\OpenCodeVPN`, рядом появляется папка `runtime` с начинкой. Ярлыки создаются на рабочем столе и в меню «Пуск».

После первого запуска:

1. Открыть вкладку «Подписки» и добавить ссылку. Подходят VLESS, VMess, Trojan и Shadowsocks в форматах plain, base64, Clash YAML и Xray JSON.
2. На вкладке «Узлы» пропинговать список и выбрать узел вручную или нажать «Подключить лучший узел».

Авто-ротация включена по умолчанию, при желании её можно выключить на «Обзоре». Плагин для OpenCode (`vpn-rotate.ts`) при первом запуске сам копируется в `%USERPROFILE%\.config\opencode\plugins\`.

Если на машине уже был роутер в `%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`, приложение продолжит использовать его, а не встроенный runtime. Это чтобы не ломать существующие установки.

## Что умеет

- Ротация при 429: плагин ловит ошибку в OpenCode, GUI на всякий случай следит за логом и ротирует сам, если плагин не сработал. Кнопка «Сменить IP» делает то же вручную.
- Узлы: поиск, TCP-пинг, ручное подключение, выбор лучшего узла по задержке, переключение при падении текущего, запуск OpenCode CLI через выбранный узел.
- Подписки: несколько штук, обновление по расписанию, остаток трафика и срок действия из `Subscription-Userinfo`, уведомления об окончании, повторные попытки при ошибках загрузки.
- Присмотр за подключением: раз в 30 секунд проверяет порты и IP, перезапускает упавший роутер, восстанавливает VPN после сна или смены сети и помнит, что он должен быть включён.
- Диагностика: проверяет роутер, Xray, плагин, интернет и текущий IP, показывает причину проблемы. Там же экспорт и импорт настроек, сбор логов в zip без токенов и проверка обновлений.
- Ссылки подписок в `settings.json` зашифрованы через Windows DPAPI, в логах URL маскируются.

Роутер слушает порт 3000, Xray поднимает SOCKS на 10808 и HTTP на 10809.

## Где лежат данные

Всё состояние хранится в `%LOCALAPPDATA%\OpenCodeVPN`:

- `settings.json` — настройки, ссылки подписок зашифрованы DPAPI
- `subscription-active.json` — активная подписка для скрипта ротации, открытый JSON
- `rotate-state.json` и `bad-nodes.json` — состояние ротаций и временно исключённые узлы
- `opencode-vpn.log` — журнал GUI

В репозиторий эти файлы не попадают, они перечислены в `.gitignore`.

## Сборка

Нужны Python 3.11+, Node.js 22 и OpenCode Router с Xray в `%LOCALAPPDATA%\Temp\opencode`. Другие пути можно передать `build_runtime.py` через `--node-dir` и `--router-dir`.

```powershell
python -m pip install pyinstaller pillow pystray pyyaml
python build_runtime.py
python -m PyInstaller --noconfirm --clean "OpenCode VPN.spec"
python -m PyInstaller --noconfirm --clean "OpenCodeVPN Setup.spec"
```

`build_runtime.py` собирает `build\OpenCodeVPN-runtime.zip`: Node.js, Xray и только те пакеты из `node_modules`, которые реально нужны серверу роутера (express, cors, better-sqlite3, tsx и их зависимости). После сборки `OpenCode VPN.exe` и установщик лежат в `dist\`. Запустить из исходников без сборки: `python opencode_vpn_gui.py`.

## Ограничения

GUI управляет только локальным Xray, который поднимает роутер. Системный VPN, `zapret2-gui` и настройки OpenCode он не трогает. После удаления подписки её узлы остаются в базе роутера, просто перестают показываться в приложении.

Если роутер не запускается, смотреть стоит в `data\gui-router.log` внутри его папки: встроенного `...\OpenCodeVPN\runtime\OpenCode-Router` или старого `%LOCALAPPDATA%\Temp\opencode\OpenCode-Router`.
