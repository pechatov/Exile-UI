# Exiled Exchange 2 под XWayland

Это дополнительное окно проверки цены по Ctrl+D. Для Favours оно необязательно. Если Exchange уже настроен, обновление Exile UI его не затрагивает.

[Патч для XWayland](../desktop/patch-linux-input.py) рассчитан на [Exiled Exchange 2 1.0.104](https://github.com/Kvan7/Exiled-Exchange-2/releases/tag/v1.0.104). Он меняет копирование предмета, вставку в чат, поиск в тайнике и возврат фокуса. В этой версии Aegis Aurora уже есть в справочнике. Если для другого уникального предмета нет подходящего варианта, патч проверяет имя и базовый тип через Trade. Без доступа к Trade такие предметы могут остаться неопознанными.

Для первой установки или обновления с 0.16.3 закройте Exchange и скачайте [AppImage 1.0.104](https://github.com/Kvan7/Exiled-Exchange-2/releases/download/v1.0.104/Exiled-Exchange-2-1.0.104.AppImage) в `~/Downloads`. Выполните команды из каталога `linux`. Они сохранят предыдущую версию и переключат лаунчер после успешной установки.

```sh
(
  set -eu
  image="$HOME/Downloads/Exiled-Exchange-2-1.0.104.AppImage"
  printf '%s  %s\n' 3fa46bd23b579dadeea780346d0b55b89c05ea332aa3332350aa3450b27b7996 "$image" | sha256sum -c -
  chmod +x "$image"
  dest="$HOME/.local/share/exiled-exchange-2/extracted-1.0.104"
  mkdir -p "$(dirname "$dest")"
  test ! -e "$dest"
  tmp=$(mktemp -d)
  (cd "$tmp" && "$image" --appimage-extract >/dev/null)
  mv "$tmp/squashfs-root" "$dest"
  rmdir "$tmp"
  python3 desktop/patch-linux-input.py "$dest/resources/app.asar"
  install -Dm755 bin/exiled-exchange-2 "$HOME/.local/bin/exiled-exchange-2"
)
```

Если 1.0.104 уже установлена, закройте Exchange, выполните `python3 desktop/patch-linux-input.py` из каталога `linux` и снова запустите Exchange. Скрипт применит патч к сохранённому оригиналу `app.asar.orig`. Запущенный процесс продолжает использовать старый код до перезапуска.

В настройках Exchange задайте заголовок окна `Path of Exile 2`, язык English, открытие оверлея Ctrl+Alt+D, закреплённую проверку цены Ctrl+D и меню предмета Ctrl+E. В рабочем профиле выключены восстановление буфера обмена и скрытие при потере фокуса.

### Ctrl+D в Gamescope под Hyprland

Запускайте Exchange внутри Gamescope с `POE2_GAMESCOPE_OVERLAY=1`. Для этого режима нужен `python-xlib`. Патч встраивает [обработчик](../desktop/exchange_copy.py) в `app.asar`. Если правила Hyprland уже установлены, добавьте из [poe2.lua](../desktop/poe2.lua) только блок от `local exchange_price_key` до конца файла. В окне Gamescope с заголовком Path of Exile 2 он перехватывает Ctrl+D и обновляет время изменения пустого файла `$XDG_RUNTIME_DIR/ee2-poe2-price`. Exchange получает запрос, а удерживаемая D не попадает в игру.

Наведите курсор на предмет, нажмите **Ctrl+D** и отпустите обе клавиши. В прежнем режиме Exchange ждёт отпускания до 1,2 секунды. Если курсор сместился больше чем на 24 пикселя по любой оси или игра потеряла фокус, проверка отменяется.

При `POE2_INPUT=1` Exchange передаёт запрос через закрытый сокет сеанса. В HDR Ctrl+D обрабатывает привязка Hyprland, в SDR — горячая клавиша Exchange. Перед запуском закройте старый процесс Exchange, иначе он не получит адрес сокета и идентификатор сеанса. Процесс ввода проверяет ячейку распознанной сетки, а вне сетки допускает смещение до 16 пикселей по каждой оси. Если расширенное копирование не обновило буфер, разрешён один повтор через Ctrl+C при сохранении фокуса и цели. Если служба недоступна, Exchange не пытается отправить клавиши сам.

Для проверки откройте Favours и повторите Ctrl+D над одной наградой, сначала отпуская Ctrl раньше D, затем наоборот. Каждый раз должно открываться окно цены. После Esc панель наград остаётся открытой, персонаж стоит на месте.

Лаунчер запускает Exchange автоматически, если находит `~/.local/bin/exiled-exchange-2`. Для запуска без него добавьте `POE2_NO_EXILED_EXCHANGE=1` перед путём лаунчера в параметрах Steam. Чтобы снять патч, при закрытом Exchange скопируйте `resources/app.asar.orig` поверх `resources/app.asar`. При смене версии потребуется проверить замены в JavaScript и путь в [обёртке](../bin/exiled-exchange-2).
