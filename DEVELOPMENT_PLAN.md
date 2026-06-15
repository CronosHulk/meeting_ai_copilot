# Meeting Copilot: учебный план разработки

Дата плана: 2026-06-11

Цель проекта: сделать персонального live-assist помощника для митингов на иностранном языке.

Главная продуктовая идея: не "обмануть систему" и не заменить участие человека, а снизить когнитивную нагрузку. Приложение должно помогать не потеряться в разговоре: записывать митинг, показывать live-транскрипт, давать короткий русский смысл фразы при необходимости, объяснять незнакомые слова и позже помогать сформулировать ответ по выбранному контексту.

Техническая цель первого этапа: сделать консольного помощника, который параллельно разговору записывает экран и звук, сохраняет отдельный аудиофайл для транскрибации и готовит базу для live-транскрипции.

Первый этап: только CLI, без GUI, без красивого интерфейса, но с правильной архитектурой, чтобы потом не переписывать все с нуля.

## Текущий продуктовый курс

Всегда включено:

- архивная запись митинга;
- чистая аудиодорожка системного звука для STT;
- live-транскрипция, когда она будет готова.

Опциональный assist-слой:

- короткий перевод английской фразы на русский;
- объяснение выделенного слова или фразы;
- помощь с ответом по выбранной фразе и контексту последних минут.

Важный принцип: перевод не должен превращаться в поток лишнего текста. Это подстраховка, а не официальный синхронный перевод. Если фраза понятна, приложение может просто показать transcript. Если фраза непонятна, assist должен дать короткий смысл.

Пример желаемого поведения:

```text
EN: We need to deprecate the legacy endpoint.
RU: Нужно постепенно вывести из использования старый endpoint.
```

Для клика по слову:

```text
legacy endpoint
-> старый API endpoint, который оставлен для совместимости, но его планируют убрать
```

Для клика по фразе:

```text
selected phrase + recent transcript
-> модель предлагает короткий вариант ответа или уточняющий вопрос
```

## 0. Что мы строим простыми словами

Текущий учебный запуск:

```bash
python main.py
```

Целевая форма позже может стать более явной:

```bash
python main.py record
```

И делать три вещи одновременно:

1. Писать полную запись митинга:

```text
recordings/2026-06-11_15-30-00/meeting.mkv
```

Внутри этого файла должен быть экран и звук.

2. Писать отдельный аудиофайл для транскрибации:

```text
recordings/2026-06-11_15-30-00/transcription.wav
```

Этот файл нужен не для архива, а для распознавания речи.

3. Печатать транскрипт в консоль:

```text
[00:01:12] Speaker: давайте начнем с отчета
[00:01:18] Speaker: у нас есть три основные задачи
```

На первом этапе слово `Speaker` может быть заглушкой. Разделение по говорящим можно добавить позже.

## 1. Почему нужны два файла

Нам нужны два разных результата, потому что у них разные задачи.

`meeting.mkv` - архивная запись.

Она нужна человеку. В ней важны экран, звук, возможность пересмотреть митинг, доказать что-то, вернуться к контексту. Формат `.mkv` удобен для записи, потому что хорошо переживает длинные записи и несколько потоков.

`transcription.wav` - технический аудиофайл.

Он нужен машине. Модели распознавания речи проще и стабильнее кормить чистым аудио: mono/stereo, понятная частота дискретизации, без видео, без лишней компрессии. Для STT обычно удобно приводить аудио к `wav`, `16000 Hz`, `mono`, `s16le`.

Лучшая практика: не пытаться использовать один универсальный файл для всего. Архив и вход для модели - разные артефакты.

## 2. Главные технические решения

### 2.1 Запись экрана

Текущая локальная среда: `XDG_SESSION_TYPE=x11`.

Это хорошо для первого прототипа. На X11 можно писать экран через FFmpeg input device `x11grab`.

Пример сырой команды:

```bash
ffmpeg \
  -f x11grab \
  -video_size 1920x1080 \
  -framerate 30 \
  -i :0.0 \
  output.mkv
```

Что тут происходит:

- `-f x11grab` говорит FFmpeg, что источник видео - X11 экран.
- `-video_size 1920x1080` задает размер области захвата.
- `-framerate 30` задает FPS.
- `-i :0.0` указывает display.

Почему через FFmpeg:

- это зрелый инструмент;
- он умеет писать видео и аудио одновременно;
- его легко запускать из Python как subprocess;
- его можно заменить позже, не ломая всю архитектуру.

### 2.2 Захват системного звука

На Linux звук часто идет через PulseAudio или PipeWire с PulseAudio-compatible интерфейсом.

Идея такая:

- микрофон - это input source;
- звук колонок/наушников - это output sink;
- у output sink обычно есть monitor source;
- monitor source позволяет записывать то, что играет в системе.

Нам для транскрибации по умолчанию нужен именно monitor source, потому что там голоса участников звонка, а не твой микрофон.

Команды для исследования:

```bash
pactl list short sources
pactl list short sinks
```

Что ищем:

```text
alsa_output...monitor
```

Это источник системного звука.

Пример записи системного звука:

```bash
ffmpeg \
  -f pulse \
  -i alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  -ac 1 \
  -ar 16000 \
  transcription.wav
```

Что тут происходит:

- `-f pulse` говорит FFmpeg читать аудио через PulseAudio interface.
- `-i ...monitor` выбирает системный звук.
- `-ac 1` делает mono.
- `-ar 16000` приводит частоту к 16 kHz.

### 2.3 Микрофон должен быть отключаемым

Требование: можно отключить анализ голоса с микрофона.

Правильнее формулировать это не как "отключить анализ", а как "не включать микрофон в аудиопоток для транскрибации".

Почему так лучше:

- если микрофон не попал в `transcription.wav`, модель физически не сможет его распознать;
- не надо потом фильтровать голос программно;
- меньше приватных данных;
- меньше шума;
- проще отлаживать.

CLI-флаги:

```bash
python main.py record --no-mic
python main.py record --with-mic
```

Дефолт для учебного проекта:

```text
--no-mic
```

Почему дефолт без микрофона:

- безопаснее для приватности;
- соответствует исходному требованию;
- проще получить чистый поток голоса собеседников.

Позже можно добавить режимы:

```bash
python main.py record --transcribe-audio system
python main.py record --transcribe-audio mic
python main.py record --transcribe-audio mixed
```

## 3. Архитектура первого прототипа

На первом этапе не надо делать сложный фреймворк. Но надо разделить ответственность по файлам.

Предлагаемая структура:

```text
meeting_copilot/
  main.py
  meeting_copilot/
    __init__.py
    cli.py
    config.py
    devices.py
    recorder.py
    transcriber.py
    paths.py
  recordings/
  DEVELOPMENT_PLAN.md
  README.md
```

Что за что отвечает:

`main.py`

Точка входа. Минимальный файл, который вызывает CLI.

`cli.py`

Парсит аргументы:

- `record`;
- `--with-mic`;
- `--no-mic`;
- `--screen-size`;
- `--fps`;
- `--output-dir`;
- `--dry-run`.

`config.py`

Хранит настройки запуска в dataclass.

`devices.py`

Ищет аудиоустройства:

- системный monitor source;
- микрофон;
- display для X11;
- размер экрана.

`recorder.py`

Запускает и останавливает процессы FFmpeg.

`transcriber.py`

Читает аудио кусками и печатает текст.

На самом первом шаге `transcriber.py` может быть заглушкой, которая просто пишет:

```text
transcription pipeline is not implemented yet
```

Это нормально. Важно сначала стабильно записывать.

`paths.py`

Создает директории записей:

```text
recordings/YYYY-MM-DD_HH-MM-SS/
```

## 4. Порядок разработки

### Шаг 1. Привести репозиторий в нормальное учебное состояние

Что делаем:

1. Создаем пакет `meeting_copilot/`.
2. Оставляем `main.py` тонкой точкой входа.
3. Обновляем `.gitignore`.
4. Добавляем `requirements.txt` или `pyproject.toml`.
5. Создаем `recordings/.gitkeep`, но сами записи игнорируем.

Зачем:

- проект сразу становится похож на настоящий Python-пакет;
- проще тестировать отдельные модули;
- записи не попадут случайно в git.

Минимальный `.gitignore` должен включать:

```gitignore
__pycache__/
.venv/
recordings/*
!recordings/.gitkeep
*.pyc
.env
```

Проверка:

```bash
python main.py --help
```

Ожидаемый результат: в консоли видно справку CLI.

### Шаг 2. Сделать CLI без записи

Что делаем:

Добавляем команду:

```bash
python main.py record --dry-run
```

Она пока ничего не пишет, а только показывает, что собирается сделать:

```text
Output dir: recordings/2026-06-11_15-30-00
Screen: :0.0
FPS: 30
System audio: auto
Mic in transcription: false
Meeting file: meeting.mkv
Transcription audio: transcription.wav
```

Зачем:

- можно отладить UX до тяжелой логики;
- можно проверить настройки без создания файлов;
- CLI становится понятной контрактной поверхностью.

Лучшая практика: сначала сделать интерфейс команды, потом прикручивать побочные эффекты.

Проверка:

```bash
python main.py record --dry-run
python main.py record --dry-run --with-mic
python main.py record --dry-run --fps 15
```

### Шаг 3. Научиться находить системный звук

Что делаем:

В `devices.py` реализуем функцию:

```python
def list_audio_sources() -> list[AudioSource]:
    ...
```

Она запускает:

```bash
pactl list short sources
```

И парсит строки.

Нам нужны source names, где есть:

```text
.monitor
```

Пример результата:

```text
alsa_output.pci-0000_00_1f.3.analog-stereo.monitor
```

Зачем:

- нельзя хардкодить имя устройства;
- на разных машинах имена разные;
- даже на одной машине имя может поменяться после смены наушников.

Лучшая практика: сначала auto-detect, но дать пользователю override.

CLI override:

```bash
python main.py record --system-audio-source alsa_output.xxx.monitor
```

Проверка:

```bash
python main.py devices
```

Ожидаемый результат:

```text
System audio monitor sources:
  1. alsa_output.xxx.monitor

Microphone sources:
  1. alsa_input.xxx
```

### Шаг 4. Записать только аудио для транскрибации

Что делаем:

Сначала не трогаем экран. Пишем только:

```text
transcription.wav
```

Команда:

```bash
python main.py record-audio --duration 10
```

Внутри запускаем FFmpeg:

```bash
ffmpeg \
  -y \
  -f pulse \
  -i SYSTEM_MONITOR_SOURCE \
  -ac 1 \
  -ar 16000 \
  transcription.wav
```

Зачем:

- аудио - самый важный вход для транскрибации;
- если аудио грязное, модель будет ошибаться;
- проще отладить один поток, чем сразу видео + два аудиоканала + STT.

Проверка:

```bash
ffprobe transcription.wav
```

Ожидаем:

```text
Audio: pcm_s16le, 16000 Hz, mono
```

Ручная проверка:

```bash
ffplay transcription.wav
```

В файле должны быть слышны собеседники или системный звук. Твоего микрофона там быть не должно, если запущено без `--with-mic`.

### Шаг 5. Добавить режим с микрофоном

Что делаем:

Добавляем `--with-mic`.

Есть два варианта реализации.

Вариант A: смешивать system audio + mic через FFmpeg `amix`.

Пример идеи:

```bash
ffmpeg \
  -f pulse -i SYSTEM_MONITOR_SOURCE \
  -f pulse -i MIC_SOURCE \
  -filter_complex amix=inputs=2:duration=longest \
  -ac 1 \
  -ar 16000 \
  transcription.wav
```

Вариант B: писать два отдельных файла:

```text
transcription_system.wav
transcription_mic.wav
```

Для первого этапа лучше вариант A, потому что STT получает один файл.

Зачем:

- иногда нужен полный контекст, включая твой голос;
- режим должен быть явным, чтобы случайно не записать микрофон.

Лучшая практика: приватные источники включаются явно, а не по умолчанию.

Проверка:

1. Запустить без микрофона.
2. Сказать что-то в микрофон.
3. Проверить, что в `transcription.wav` этого нет.
4. Запустить с `--with-mic`.
5. Проверить, что микрофон появился.

### Шаг 6. Записать только экран без звука

Что делаем:

Добавляем тестовую команду:

```bash
python main.py record-screen --duration 10
```

FFmpeg команда:

```bash
ffmpeg \
  -y \
  -f x11grab \
  -video_size 1920x1080 \
  -framerate 30 \
  -i :0.0 \
  screen.mkv
```

Зачем:

- экран отлаживается отдельно от аудио;
- проще понять, где проблема: display, размер, FPS, кодек или звук.

Проверка:

```bash
ffprobe screen.mkv
ffplay screen.mkv
```

Ожидаемый результат: видео открывается, экран записан.

### Шаг 7. Собрать полную запись митинга

Что делаем:

Команда:

```bash
python main.py record --duration 60
```

Пишем:

```text
meeting.mkv
transcription.wav
```

Важно: для первого стабильного прототипа можно запустить два FFmpeg процесса:

1. Один пишет `meeting.mkv`: экран + системный звук + опционально микрофон.
2. Второй пишет `transcription.wav`: чистый аудиопоток для STT.

Почему два процесса - нормально:

- проще код;
- проще отлаживать;
- можно независимо менять настройки архива и STT;
- отказ транскрипции не обязан ломать архивную запись.

Минус:

- чуть больше нагрузка на CPU и диск.

Для учебного проекта это приемлемый компромисс.

Проверка:

```bash
ls -lh recordings/YYYY-MM-DD_HH-MM-SS/
ffprobe recordings/YYYY-MM-DD_HH-MM-SS/meeting.mkv
ffprobe recordings/YYYY-MM-DD_HH-MM-SS/transcription.wav
```

### Шаг 8. Правильно останавливать запись

Что делаем:

Обрабатываем:

- `Ctrl+C`;
- `SIGTERM`;
- нормальное завершение по `--duration`.

В Python:

- храним `subprocess.Popen`;
- при остановке отправляем процессу `q` в stdin или `terminate()`;
- ждем завершения;
- если процесс завис, делаем `kill()`.

Зачем:

- видеофайл должен корректно закрыться;
- `.mkv` обычно терпимее, чем `.mp4`, но аккуратное завершение все равно важно;
- пользователь должен доверять инструменту.

Лучшая практика: любой внешний процесс должен иметь lifecycle: start, health check, graceful stop, forced stop.

Проверка:

1. Запустить запись.
2. Подождать 5 секунд.
3. Нажать `Ctrl+C`.
4. Открыть файл.

Файл должен проигрываться.

### Шаг 9. Добавить первую офлайн-транскрибацию после записи

Что делаем:

Пока не real-time. Сначала после завершения записи запускаем STT по готовому `transcription.wav`.

Варианты:

1. Локально через `faster-whisper`.
2. Через OpenAI Speech-to-Text API.

Для учебного проекта я бы начал с `faster-whisper`, если железо тянет.

Почему:

- работает локально;
- нет расходов на API;
- проще экспериментировать;
- хорошо учит, как устроен pipeline.

Команда:

```bash
python main.py transcribe recordings/.../transcription.wav
```

Вывод:

```text
[00:00:01 -> 00:00:04] всем привет
[00:00:05 -> 00:00:08] давайте начнем
```

Зачем:

- сначала надо доказать, что аудио подходит для STT;
- real-time поверх нерабочего batch-STT будет болью.

Проверка:

Записать 20 секунд системного звука и прогнать через transcribe.

### Шаг 10. Сделать near-real-time транскрибацию

Что делаем:

Переходим от "сначала записали, потом распознали" к обработке кусками.

Базовая схема:

1. FFmpeg читает system audio.
2. Python получает PCM chunks.
3. Буфер копит 3-10 секунд аудио.
4. STT распознает буфер.
5. Консоль печатает новые фразы.

Первый простой вариант:

- каждые 5 секунд сохранять временный `.wav`;
- отдавать его в faster-whisper;
- печатать результат.

Это не идеально, но очень понятно для учебы.

Более правильный вариант:

- держать аудио в памяти;
- использовать ring buffer;
- не писать временные файлы;
- отслеживать уже напечатанный текст.

Почему не делать сразу идеально:

- потоковая транскрибация сложна;
- нужно бороться с повторами;
- нужно выбирать latency/accuracy tradeoff;
- учебно лучше пройти через простой рабочий вариант.

Лучшая практика: сначала сделать надежный pipeline, потом уменьшать latency.

### Шаг 11. Борьба с повторяющимся текстом

Проблема:

Если каждые 5 секунд отправлять перекрывающиеся куски аудио, модель может повторять уже напечатанные фразы.

Пример:

```text
давайте начнем
давайте начнем с отчета
```

Решения:

1. Хранить последний напечатанный текст и не печатать точные дубли.
2. Использовать overlap, но выводить только новый хвост.
3. Позже изучить streaming policy из Whisper-Streaming.

Для первого этапа:

```text
простая дедупликация строк
```

Зачем:

- консоль должна быть читаемой;
- плохой UX убивает полезность даже при нормальной модели.

### Шаг 12. Логи и диагностика

Что делаем:

Добавляем понятные логи:

```text
[recorder] starting meeting recording
[recorder] system audio source: ...
[recorder] mic source: disabled
[transcriber] model: small
[transcriber] chunk: 5s
```

Не надо печатать бесконечный FFmpeg output в обычном режиме.

Режимы:

```bash
python main.py record
python main.py record --verbose
python main.py record --debug
```

Зачем:

- обычный пользователь видит только важное;
- разработчик может включить подробности;
- проблемы с устройствами легче диагностировать.

Лучшая практика: external tools are noisy; оборачивай их вывод в нормальные сообщения приложения.

### Шаг 13. Тесты

Что тестируем unit-тестами:

- парсинг `pactl list short sources`;
- выбор monitor source;
- построение FFmpeg команд;
- создание output paths;
- CLI flags.

Что не тестируем unit-тестами:

- реальный захват экрана;
- реальный звук;
- качество STT.

Для этого нужны manual/integration checks.

Пример теста:

```python
def test_detects_monitor_sources():
    raw = "1\talsa_output.foo.monitor\tPipeWire\tfloat32le 2ch 48000Hz\tRUNNING"
    sources = parse_pactl_sources(raw)
    assert sources[0].is_monitor
```

Зачем:

- большая часть багов будет не в FFmpeg, а в нашей логике выбора команд и устройств;
- тесты помогут не ломать CLI при росте проекта.

### Шаг 14. README для пользователя

README должен отвечать на вопросы:

1. Что это?
2. Что нужно установить?
3. Как запустить?
4. Где лежат записи?
5. Как отключить микрофон?
6. Как выбрать устройство вручную?
7. Что пока не реализовано?

Пример:

```bash
python main.py devices
python main.py record --no-mic
python main.py record --with-mic
python main.py transcribe recordings/.../transcription.wav
```

Зачем:

- README - это интерфейс проекта для будущего тебя;
- учебный проект без README быстро превращается в набор забытых команд.

## 5. Лучшие практики для этого проекта

### 5.1 Сначала захват, потом интеллект

Не начинаем с AI.

Порядок:

1. Надежно записать audio.
2. Надежно записать screen.
3. Надежно сохранить два файла.
4. Только потом транскрибация.
5. Только потом summary/action items/AI-анализ.

Почему:

Если входные данные плохие, никакая модель не спасет.

### 5.2 Дефолт без микрофона

Микрофон - приватный источник. Его надо включать явно.

Правило:

```text
No mic unless user asks for mic.
```

### 5.3 Все команды должны иметь dry-run

`--dry-run` печатает план действий и команды, но ничего не пишет.

Зачем:

- проще учиться;
- проще отлаживать;
- меньше страха запускать программу.

### 5.4 Не хардкодить устройства

Плохо:

```python
source = "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"
```

Лучше:

```python
source = detect_default_monitor_source()
```

Еще лучше:

```bash
python main.py record --system-audio-source SOURCE_NAME
```

### 5.5 Разделять application state и external processes

Наш Python-код не записывает видео сам. Он управляет инструментами:

- FFmpeg;
- возможно `pw-record`;
- STT backend.

Зачем:

- меньше кода;
- меньше багов;
- используем зрелые инструменты там, где они сильны.

### 5.6 Сохранять метаданные с каждой записью

В директории записи полезно создать:

```text
metadata.json
```

Пример:

```json
{
  "started_at": "2026-06-11T15:30:00+03:00",
  "screen": ":0.0",
  "fps": 30,
  "system_audio_source": "alsa_output.xxx.monitor",
  "mic_enabled_for_transcription": false,
  "meeting_file": "meeting.mkv",
  "transcription_audio_file": "transcription.wav"
}
```

Зачем:

- потом понятно, как была сделана запись;
- проще повторить баг;
- проще строить UI.

### 5.7 Не смешивать учебные эксперименты и стабильный код

Можно завести:

```text
experiments/
```

Но основная команда `python main.py record` должна оставаться стабильной.

## 6. Возможные проблемы заранее

### Проблема: `pactl` ничего не показывает

Причины:

- PulseAudio compatibility layer не запущен;
- PipeWire работает без `pipewire-pulse`;
- команда выполняется не в пользовательской сессии.

Что делать:

```bash
pactl info
systemctl --user status pipewire pipewire-pulse wireplumber
```

### Проблема: экран черный

Причины:

- приложение запущено не в той сессии;
- display не `:0.0`;
- Wayland вместо X11;
- нет доступа к X server.

Что делать:

```bash
echo $XDG_SESSION_TYPE
echo $DISPLAY
xrandr
```

На Wayland надо будет рассматривать другой backend. Для текущей машины актуален X11.

### Проблема: в transcription.wav попал микрофон

Причины:

- выбран не monitor source;
- выбран `default`;
- Pulse/PipeWire направил запись не туда;
- приложение видеозвонка выводит звук через другое устройство.

Что делать:

```bash
pactl list short sources
pavucontrol
```

В `pavucontrol` можно смотреть, какой источник реально использует записывающий процесс.

### Проблема: транскрибация лагает

Причины:

- слишком большая модель;
- CPU не успевает;
- chunk слишком короткий;
- аудио перекодируется неэффективно.

Что делать:

- начать с модели `base` или `small`;
- использовать 5-10 секундные chunks;
- проверить CPU/GPU;
- потом оптимизировать.

## 7. Минимальный MVP

Текущий CLI во время учебной разработки пока запускается проще:

```bash
python main.py
python main.py --screen eDP-1
python main.py --dry-run
```

Целевая форма CLI позже может стать более явной:

```bash
python main.py record
python main.py devices
python main.py transcribe recordings/.../transcription.wav
```

Пока не надо срочно переезжать на subcommands. Сначала важнее закрепить рабочий recording/live-STT pipeline.

MVP считается готовым, когда работает такой сценарий:

1. Запускаем:

```bash
python main.py devices
```

Видим system monitor source.

2. Запускаем:

```bash
python main.py record --duration 30 --no-mic
```

3. Получаем директорию:

```text
recordings/YYYY-MM-DD_HH-MM-SS/
```

4. Внутри есть:

```text
meeting.mkv
transcription.wav
metadata.json
```

5. `meeting.mkv` открывается и содержит экран + звук митинга.

6. `transcription.wav` содержит системный звук без микрофона.

7. Запускаем:

```bash
python main.py transcribe recordings/YYYY-MM-DD_HH-MM-SS/transcription.wav
```

8. В консоли появляется текст.

## 8. Дальнейшие этапы после MVP

### Этап 2. Живая транскрибация

Команда:

```bash
python main.py record --live-transcribe
```

Параллельно записи в консоли появляется текст.

Важно: `transcription.wav` и live-транскрибация - это не одно и то же.

`transcription.wav` нужен как чистая аудиодорожка для истории, отладки и повторной обработки после митинга.

Live-транскрибация должна идти не через чтение растущего WAV-файла, а через отдельный поток PCM:

```text
system audio monitor
-> ffmpeg
-> raw PCM stdout
-> Python buffer
-> chunks
-> STT
-> text
-> translation
-> console / GUI
```

Почему не читать растущий `transcription.wav`:

- WAV header обновляется во время записи;
- неудобно понимать, сколько новых байт уже готово;
- сложнее контролировать latency;
- модель всё равно получает PCM-представление, так что лучше взять PCM сразу.

Команда FFmpeg для live-аудио по смыслу:

```bash
ffmpeg \
  -f pulse -i SYSTEM_AUDIO_SOURCE \
  -ac 1 \
  -ar 16000 \
  -f s16le \
  pipe:1
```

Что тут важно:

- `-ac 1` - mono;
- `-ar 16000` - 16 kHz;
- `-f s16le` - raw signed 16-bit PCM;
- `pipe:1` - писать аудио в stdout, чтобы Python читал поток байтов.

Первый завтрашний шаг:

1. Добавить в `recorder.py` функцию:

```text
build_live_audio_stream_command(system_audio_source) -> list[str]
```

2. Запустить ее через `subprocess.Popen(stdout=subprocess.PIPE)`.

3. Пока не подключать модель. Просто читать байты и печатать диагностику:

```text
got 160000 bytes
got 160000 bytes
got 160000 bytes
```

Сколько байт в 5 секундах:

```text
16000 samples/sec * 2 bytes/sample * 5 sec = 160000 bytes
```

То есть 5-секундный chunk для mono `s16le 16kHz` - это `160000` байт.

Второй завтрашний шаг:

Сделать класс/функцию chunker:

```text
read_pcm_chunks(process.stdout, chunk_seconds=5)
```

Он должен отдавать куски фиксированного размера:

```text
chunk 1: 0-5 sec
chunk 2: 5-10 sec
chunk 3: 10-15 sec
```

Первый вариант без overlap. Это проще для понимания.

Третий шаг:

Добавить overlap:

```text
chunk 1: 0-5 sec
chunk 2: 3-8 sec
chunk 3: 6-11 sec
```

Зачем overlap:

- не резать слово посередине;
- дать STT немного контекста;
- повысить качество распознавания на границах chunk.

Минус overlap:

- модель может повторять уже распознанный текст.

Четвертый шаг:

Добавить простую дедупликацию:

```text
last_printed_text
new_text
если new_text уже был напечатан - пропустить
иначе - вывести
```

Это не идеальная стратегия, но хорошая для первого live-прототипа.

Пятый шаг:

Подключить STT backend:

```text
faster-whisper
```

Сначала модель `base` или `small`.

Потом экспериментировать:

```text
chunk_seconds: 3 / 5 / 8
overlap_seconds: 1 / 2 / 3
model: base / small / medium
```

Шестой шаг:

Подключить перевод английского текста на русский.

Схема:

```text
English transcript segment
-> translator
-> Russian text
-> console / GUI
```

Важный принцип:

```text
сначала стабильный transcript, потом translation
```

Если STT повторяет или запаздывает, перевод только усилит хаос.

### Этап 2.5. Assist-перевод и объяснение фраз

Задача этапа: не переводить весь митинг сплошным полотном, а дать страховочный слой понимания.

Режимы:

```text
off    - не переводить;
brief  - коротко дать смысл фразы на русском;
word   - объяснить выделенное слово или термин в контексте;
answer - помочь сформулировать ответ на выбранную фразу.
```

Первый режим для MVP:

```text
brief
```

Принцип вывода:

```text
EN: original phrase
RU: короткий естественный смысл
```

Требования к `brief`:

- не делать литературный перевод;
- не растягивать текст;
- сохранять common IT terms на английском, если так естественнее;
- если фраза неоднозначна, дать вероятный смысл, а не уверенно выдумывать;
- не мешать live-транскрипту.

Промпт по смыслу:

```text
Translate to Russian briefly. Keep common IT terms in English.
If the phrase is unclear, give the likely meaning.
Return only the helpful Russian meaning.
```

Технически нужен интерфейс:

```text
Translator
  translate_brief(text, source_lang="en", target_lang="ru") -> str
  explain_term(term, context, target_lang="ru") -> str
```

Файл:

```text
meeting_copilot/translator.py
```

Конфиг:

```json
{
  "translator": {
    "backend": "local_gemma",
    "source_lang": "en",
    "target_lang": "ru",
    "mode": "brief"
  }
}
```

Backend-и:

```text
local_gemma - локальная модель, низкая задержка, приватность;
openai      - API fallback, лучше качество, но сеть/стоимость/latency;
deepl       - dedicated translation API, если понадобится качество перевода;
off         - перевод выключен.
```

Для текущей цели `local_gemma` выглядит разумно, потому что перевод нужен как подстраховка, а не как сертифицированный синхронный перевод.

Ограничение для 12 GB VRAM:

```text
STT важнее держать быстрым.
Если STT и local Gemma одновременно спорят за GPU, приоритет у STT.
Gemma можно запускать в 4-bit / через Ollama или llama.cpp.
Сначала тестировать маленькую модель и короткий context window.
```

Практический порядок:

1. Сначала сделать live STT без перевода.
2. Потом добавить `Translator` с заглушкой:

```text
translate_brief("hello") -> "[translation placeholder]"
```

3. Потом подключить local Gemma.
4. Потом добавить API backend как настройку.
5. Только после этого думать о GUI-кликах по фразам.

### Этап 2.6. Клик по фразе и помощь с ответом

Это уже не просто перевод, а первый агентный workflow.

Вход:

```text
selected phrase
recent transcript window
meeting language
user target language
optional user notes/glossary
```

Выход:

```text
короткий вариант ответа;
уточняющий вопрос;
объяснение смысла;
варианты формулировки на английском.
```

Первый вариант без LangGraph:

```text
build_context()
call_model()
render_answer()
```

Почему без LangGraph на старте:

- меньше зависимостей;
- проще отладить latency;
- легче понять, какие контексты реально нужны;
- один прямой model call часто закрывает первые 80% сценария.

Когда рассматривать LangGraph:

```text
если появятся разные ветки:
  classify request
  gather context
  retrieve glossary
  call translator
  call answer model
  validate answer
  save note/action item
```

То есть LangGraph не нужен для MVP live-суфлера, но может стать полезен после стабильной транскрибации, brief-перевода и первых кликов по фразам.

### Этап 3. Сохранение transcript.md

Создаем:

```text
transcript.md
```

Формат:

```markdown
# Transcript

00:00:01 всем привет
00:00:05 давайте начнем
```

### Этап 4. Summary и action items

После получения transcript:

```text
summary.md
action_items.md
```

Тут уже можно подключать LLM.

### Этап 5. GUI или overlay

Только после стабильного CLI.

Почему:

- GUI быстро усложняет проект;
- сначала надо доказать core pipeline;
- CLI легче тестировать и чинить.

## 9. Источники и почему им верим

- FFmpeg Devices Documentation: https://ffmpeg.org/ffmpeg-devices.html
  Официальная документация по input/output devices, включая подходы к захвату устройств.

- FFmpeg Documentation: https://ffmpeg.org/ffmpeg.html
  Официальное описание FFmpeg как инструмента, который читает live grabbing/recording devices и пишет разные форматы.

- FFmpeg Capture Desktop Wiki: https://trac.ffmpeg.org/wiki/Capture/Desktop
  Практические рецепты захвата рабочего стола.

- FFmpeg Capture PulseAudio Wiki: https://trac.ffmpeg.org/wiki/Capture/PulseAudio
  Практические рецепты записи аудио через PulseAudio.

- PipeWire official site: https://pipewire.org/
  Официальное описание PipeWire как низколатентного графового движка для audio/video на Linux.

- PipeWire properties documentation: https://docs.pipewire.org/page_man_pipewire-props_7.html
  Полезно для понимания объектов PipeWire: node, device, monitor, port, client.

- faster-whisper: https://github.com/SYSTRAN/faster-whisper
  Популярный optimized Whisper backend на CTranslate2. Подходит для локального STT.

- Whisper-Streaming: https://github.com/ufal/whisper_streaming
  Хороший ориентир для real-time/near-real-time политики распознавания с latency/accuracy tradeoff.

- OpenAI Speech-to-Text docs: https://developers.openai.com/api/docs/guides/speech-to-text
  Официальная документация OpenAI по speech-to-text моделям и endpoint'ам.

- OpenAI Realtime Transcription docs: https://developers.openai.com/api/docs/guides/realtime-transcription
  Официальная документация по потоковой транскрибации и компромиссу latency/accuracy.

## 10. Первый практический следующий шаг

Следующий коммит лучше сделать маленьким:

1. Создать структуру пакета.
2. Сделать CLI.
3. Добавить `devices` и `record --dry-run`.
4. Пока ничего реально не записывать.

Это даст основу, на которую уже спокойно навешивать FFmpeg.
