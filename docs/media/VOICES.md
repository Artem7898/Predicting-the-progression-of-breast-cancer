# OncoLens · Озвучка / narration

Тексты озвучены локально. Внешние сервисы синтеза речи не использовались. Дикторские записи получены из текста с помощью нейросетей. Мы выровняли громкость и интервалы между предложениями.

- **Русский.** Piper `ru_RU-ruslan-medium`. Авторы корпуса [RUSLAN](https://ruslan-corpus.github.io/) — Lenar Gabdrakhmanov, Rustem Garaev и Evgenii Razinkov (2019). Для корпуса указана лицензия [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). В карточке модели упомянута донастройка на основе английского голоса Lessac. Сохраняйте атрибуцию. Перед коммерческим использованием проверьте права отдельно.
- **Английский.** Piper `en_US-ljspeech-high`. Голос обучен на [LJ Speech](https://keithito.com/LJ-Speech-Dataset/) Кита Ито (Keith Ito). В карточке модели указано, что корпус находится в общественном достоянии.

The narrations were synthesized locally from text, with adjusted levels and inter-sentence pauses. No narration text was sent to an external speech service.

- **Russian.** Piper `ru_RU-ruslan-medium`. [RUSLAN](https://ruslan-corpus.github.io/) by Lenar Gabdrakhmanov, Rustem Garaev and Evgenii Razinkov (2019). The training corpus is licensed under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). The model card reports fine-tuning from the Lessac English voice. Retain attribution and check rights before commercial reuse.
- **English.** Piper `en_US-ljspeech-high`. The model card credits the [LJ Speech dataset](https://keithito.com/LJ-Speech-Dataset/) by Keith Ito and identifies the corpus as public domain.

Лицензии выше относятся к обучающим корпусам. Эти сведения не определяют лицензию на приложение или видеоролик. Модели и исходные записи в видео не включены.

The terms above describe training datasets. They do not establish licensing terms for the application or the video. The video contains no model weights or original dataset recordings.

## Источники / sources

- [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 1.13.8, Apache 2.0. Local CPU inference.
- [Piper RU archive with MODEL_CARD](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-ru_RU-ruslan-medium.tar.bz2) · SHA-256 `0690b1cad01f86e8db9ba988af24898bdc1af774e23cb2e46b9c730269b6fd83`
- [Piper EN archive with MODEL_CARD](https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-en_US-ljspeech-high.tar.bz2) · SHA-256 `00c6408d2409050312193b0d40ae07fde28af7d3d45a56efcc55440db516b935`
