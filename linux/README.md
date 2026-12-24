# Exile UI для Path of Exile 2 под Hyprland

Здесь лежат установщик и интеграция с Linux. Правки Wine, Item Info, Stash Ninja, Rune Ninja и кампании входят в исходники AHK. За сканирование Favours, сетку инвентаря и магазина отвечает [интеграция](integration). Цены, журнал и оценка аффиксов вынесены в [poe2-market](https://github.com/pechatov/poe2-market).

Рабочий профиль рассчитан на **3440×1440, SDR, английский интерфейс PoE 2** и Steam с Proton. Favours проверяет размер окна перед сканированием. Для другого разрешения придётся заново подобрать координаты сетки, образцы цветов, области Duplicate Frames и шаблон Rune Ninja.

## Установка и обновление

Используйте Git. В ZIP с GitHub нет части карт Act Decoder. Установщик собирает текущий коммит форка и загружает [закреплённый коммит](market-revision) пакета poe2-market. Изменения в рабочем каталоге в сборку не попадут. Системный Python и его пакеты установщик не меняет.

```sh
git clone https://github.com/pechatov/Exile-UI.git
cd Exile-UI/linux
./install.py --check
# Закройте PoE 2 и Exile UI перед заменой файлов
./install.py
```

До слияния PR выберите ветку `feat/poe2-hyprland` при клонировании через `--branch feat/poe2-hyprland`. Дальнейшие команды выполняются из каталога `linux` без sudo. Если Steam и Hyprland уже настроены, при обновлении на основной ветке выполните `git pull --ff-only`, затем обе команды установщика. Встроенный апдейтер Exile UI может затереть доработки. В поставляемом профиле автопроверка выключена.

Для локальной копии пакета есть `./install.py --check --market-repo "$HOME/projects/poe2-market"`. Требуется тот же SHA, что и при установке через GitHub. На чистой машине для AutoHotkey и Tesseract нужен доступ к сети. После установки рыночные снимки и история остаются на ПК.

## Первая установка

1. Запустите PoE 2 из Steam один раз и закройте. Нужен обычный Linux-клиент Steam с Proton, XWayland и доступом к домашнему каталогу. Установите Git, curl, Python 3.12+, Pillow, requests, Tesseract, DejaVu Sans, xdotool, xprop и pgrep.
2. Запустите `./install.py`. Он скачает AutoHotkey v1.1.37.02 и английские данные Tesseract, если их ещё нет. После установки скопируйте последнюю строку с абсолютным путём и `%command%` в свойства игры в Steam → «Параметры запуска». Уберите прежнюю обёртку gamescope.
3. Для rofi установите ярлык. Убедитесь, что `~/.local/bin` есть в PATH графического сеанса.

```sh
install -Dm644 'desktop/Path of Exile 2.desktop' "$HOME/.local/share/applications/Path of Exile 2.desktop"
```

4. Для Hyprland с Lua подключите [desktop/poe2.lua](desktop/poe2.lua) один раз. Скопируйте файл командой ниже и добавьте `require("user.poe2")` после основных правил и биндов в `~/.config/hypr/hyprland.lua`. Пропустите этот шаг, если такие же правила и F2 уже есть. В HyDE при залипании Alt после смены окна есть отдельный [фрагмент для отпускания Alt](desktop/hyde-alt.lua). Он требует `hyde.sh.altab`. После изменений выполните `hyprctl reload` и `hyprctl configerrors`.

```sh
install -Dm644 desktop/poe2.lua "$HOME/.config/hypr/user/poe2.lua"
```

5. Настройте [локальную базу и Trade](https://github.com/pechatov/poe2-market/blob/v0.1.0/docs/prices.md). Для привычного Ctrl+D можно дополнительно поставить [Exiled Exchange 2](docs/exchange.md).

Ярлык rofi вызывает Steam по ID 2694490. Из Steam [лаунчер](bin/poe2-exile-ui) запускает PoE 2 и Exile UI внутри общего рабочего стола Wine на workspace 5. Лаунчер задаёт безрамочный режим, 3440×1440 и выключает HDR в конфиге PoE 2. Первую копию исходного конфига он сохраняет в `~/.local/state/exile-ui/backups/poe2-before-launch.ini`. Правило для окна Exchange использует логический размер 2752×1152 при масштабе 1.25 и начало экрана (0, 0).

## Проверка в игре

[Оценка вещей в рюкзаке и магазине](https://github.com/pechatov/poe2-market/blob/v0.1.0/docs/inventory.md) · [Таблица аффиксов](https://github.com/pechatov/poe2-market/blob/v0.1.0/src/poe2_market/inventory-rules.csv) · [Отчёт по 27 возвышениям](https://github.com/pechatov/poe2-market/blob/v0.1.0/docs/gear/report.md)

| Что проверить | Ожидаемый результат |
|---|---|
| F2, затем Esc | Открываются и закрываются настройки. После Alt+Tab работает ввод в поиске Currency Exchange. |
| F1 над предметом | Item Info и контекстное меню читаемы. Craft of Exile получает текст предмета без заметки из тайника. |
| F1 в окне Runeshape Combinations | Rune Ninja показывает цены из локальной базы TrueNAS (`runeshape-prices.json`, без обращений к poe.ninja). При смещении заголовка повторите калибровку runeshaping в Screen Checks. |
| Удержать F1 над пустым слотом тайника | Stash Ninja распознаёт вкладку. Профиль 3 выводит цены в Divine. Проверьте Breach, Ritual, Delirium, Expedition, Abyss, Essences и все пять страниц Runes. Для вкладок в папке важна вторая строка заголовков. |
| В Merchant → Shop нажать F6, затем Mouse4 или Mouse5 над предметом слева и над вещью в рюкзаке | Под каждой сеткой видно M4/5 EVALUATE. Переключите цветную вкладку. Рамка магазина исчезает, рамка рюкзака остаётся. Следующая оценка работает без повторного F6. |
| Открыть Favours, затем обновить предложения | Цены отображаются на сетке, справа видны средние цены и время скана. F4 повторяет скан. Ctrl+C над неизвестным предметом сохраняет образец. Сообщение Saved and verified подтверждает повторное распознавание. |
| Duplicate Frames и Map Tracker | Отображаются области ES и CD. Индикатор карт находится вверху у точки (2140, 10). |
| Кампания | В F2 выберите текущего персонажа, включите Act Decoder и Leveling Guide и смените зону. Слева должны появиться маршрут и карты доступных зон. В профиле для эндгейма оба модуля выключены. |

## Настройки и откат

Каталоги указаны для стандартных значений XDG. Логи запуска лежат в `~/.local/state/exile-ui/session.log` и `~/.local/share/exile-ui/app/data/log.txt`. В `source-commit.txt` рядом с каталогом `app` записан SHA установленного Exile UI.

Установщик переносит существующие `ini`, `ini 2`, пользовательские хоткеи, экспорты, шпаргалки, дополнения, калибровки и локальные данные Stash Ninja. [Профили из config](config) заполняют **только отсутствующие файлы**. Чтобы вернуть один профиль, закройте игру, перенесите соответствующий INI из `app/ini 2` в безопасное место и повторите установку. Не удаляйте весь каталог с прогрессом. Новые файлы INI записываются в UTF-16. Самостоятельные правки в `app/modules` и `integration` нужно заранее перенести в код репозитория.

Перед заменой установщик выводит путь резервной копии. Для отката после обновления закройте игру, подставьте выведенный путь и выполните блок в Bash. Он сохранит и неудачную установку. Вернутся настройки на момент резервирования. История Favours, изученные изображения и цены хранятся отдельно и не откатываются.

```bash
backup=/путь/из/строки/Backup
(
  set -eu
  data="${XDG_DATA_HOME:-$HOME/.local/share}/exile-ui"
  test -f "$backup/app/Exile UI.ahk"
  test -f "$backup/integration/launch.ahk"
  saved=$(mktemp -d "$data/../exile-ui-replaced.XXXXXXXX")
  for part in app integration autohotkey tessdata source-commit.txt; do
    if test -e "$backup/$part"; then
      mv "$data/$part" "$saved/"
      cp -a "$backup/$part" "$data/"
    fi
  done
  if test -f "$backup/poe2-exile-ui"; then
    mv "$HOME/.local/bin/poe2-exile-ui" "$saved/"
    cp -a "$backup/poe2-exile-ui" "$HOME/.local/bin/"
  fi
)
```

Резервные копии содержат локальные настройки и остаются на диске. Удаляйте старые копии вручную после проверки результата. Для полного переноса на другой ПК отдельно сохраните `~/.local/state/exile-ui/favours-icons` и базы `favours-*.sqlite3` и `inventory*.sqlite3` при закрытой игре и остановленной синхронизации. Не добавляйте эти данные в Git.


## Разработка

Ветка `main` принадлежит форку. Для обновления исходников создавайте отдельную ветку от неё. Запустите из каталога `linux` после сохранения своих изменений.

```sh
git switch main
git pull --ff-only origin main
git switch -c sync/exile-ui
git fetch --no-tags https://github.com/Lailloken/Exile-UI.git main
git merge --no-edit FETCH_HEAD
./check.sh
```

Разрешите конфликты в AHK и проверьте модули по таблице выше. Создайте PR в `pechatov/Exile-UI:main`. По понедельникам и при ручном запуске [CI](../.github/workflows/linux.yml) пробует такое слияние на временной машине. Проверка не отправляет коммиты на GitHub.

Чтобы обновить оценку, сначала выпустите проверенную версию в poe2-market. Запишите полный SHA коммита в `market-revision` и сохраните это изменение в Git. Запустите `./check.sh` для тестов и пробной установки в изолированном окружении. Команда `./check.sh "$HOME/projects/poe2-market"` использует локальный клон. Для проверки уже собранной истории без запросов к Trade выполните после установки следующее.

```sh
PYTHONPATH="${XDG_DATA_HOME:-$HOME/.local/share}/exile-ui/integration" python3 -B tests/replay_history.py
```

Условия использования Exile UI приведены в [лицензии](../LICENSE.md).
