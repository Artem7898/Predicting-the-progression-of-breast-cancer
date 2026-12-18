# Security · Безопасность

## Reporting a concern

Use **Security → Report a vulnerability** on GitHub if the private reporting channel is enabled. If it is unavailable, ask the maintainer for a private contact without disclosing technical details. Never put patient records, subject IDs, credentials, access links, screenshots of real data or private logs in public issues or pull requests. Use synthetic examples. Include the affected commit, platform, expected behavior and observed impact.

## Repository safeguards

The [owner utility](scripts/protect_repository.py) is separate from the offline application. It uses Python 3.12 and the local GitHub CLI on a trusted administration machine. It targets only `Artem7898/Predicting-the-progression-of-breast-cancer` on GitHub.com. Review the script before use. The owner needs repository administration rights and an existing GitHub CLI login with access to those settings. Keep credentials outside the repository and chat.

```bash
python3 scripts/protect_repository.py
python3 scripts/protect_repository.py --apply
```

The first command only checks state. The second creates missing rules, configures protections and reads back the result. A successful `tests` run on the current main commit is required. Existing policies with the same name and different settings require manual review. Changes are incremental. If a request fails, previous changes remain. Resolve the reported setting and run the check again. A merge alone does not change GitHub settings.

- **main** requires a pull request, resolved discussions and an up-to-date branch with a passing GitHub Actions `tests` check. Force pushes and deletion are blocked with no exemptions. A single maintainer can merge after checks. Once another reviewer is available, consider requiring one independent approval.
- **v\*** tags can be created by repository administrators. A separate rule prevents changing or deleting existing tags, including by administrators. Choose a new version for corrections. The release workflow checks that the tagged commit is in main's history.
- **GitHub Actions** defaults to read access, cannot approve pull requests and requires approval for fork workflows from external contributors. The signed release workflow has explicit job-level write permissions. No release runs during setup.
- **Repository security** enables private reporting, Dependabot alerts, secret scanning and push protection. These features cannot detect all medical data. Review files before every push.

To export only the three rulesets offline, run `python3 scripts/protect_repository.py --export rules` with a new directory. Import each JSON under **Settings → Rules → Rulesets → New ruleset → Import a ruleset** and check **Active**. Review the remaining Actions and security settings separately.

For local protection, install pre-commit per the [guide](docs/guide.md). With no custom Git hook path or existing pre-push hook, install this additional guard from the project root on Linux or WSL2. It blocks pushes to main and changes to existing version tags in this clone. Preserve other hooks when integrating it.

```bash
hook=$(git rev-parse --git-path hooks/pre-push)
if ! git config --get core.hooksPath && [ ! -e "$hook" ] && [ ! -L "$hook" ]; then
  install -m 700 scripts/pre-push "$hook"
fi
```

## Сообщить о проблеме

Если в GitHub доступен приватный канал **Security → Report a vulnerability**, используйте его. Иначе запросите у владельца закрытый способ связи без публикации подробностей. Исключите данные пациентов, идентификаторы, пароли, ключи, приватные ссылки, снимки экрана с реальными данными и журналы из публичных обсуждений. Подготовьте синтетический пример, укажите коммит, платформу, ожидаемое поведение и последствия проблемы.

## Защита репозитория

[Скрипт владельца](scripts/protect_repository.py) работает отдельно от локального приложения. На доверенном компьютере потребуются Python 3.12 и GitHub CLI с доступом администратора к настройкам репозитория. Скрипт обращается только к `Artem7898/Predicting-the-progression-of-breast-cancer` на GitHub.com. Перед запуском изучите файл. Не передавайте ключи доступа в чате и не сохраняйте их в Git.

```bash
python3 scripts/protect_repository.py
python3 scripts/protect_repository.py --apply
```

Первая команда только проверяет состояние. Вторая создаёт недостающие правила, включает защиту и проверяет результат через GitHub. Она требует успешной проверки `tests` у текущего коммита main. Одноимённые правила с другими параметрами сохраняются для ручной проверки. Изменения применяются поэтапно. При ошибке уже выполненные действия сохраняются. Исправьте указанный параметр и повторите проверку. Объединение PR само по себе не меняет настройки GitHub.

- **main** требует PR, закрытия обсуждений и успешной проверки `tests` от GitHub Actions на актуальной ветке. Удаление и принудительная перезапись запрещены без исключений. Единственный владелец может объединить PR после проверок. Когда появится второй рецензент, можно потребовать одно независимое одобрение.
- **Теги v\*** создают администраторы репозитория. Отдельное правило запрещает всем изменять и удалять выпущенные теги. Для исправления выпустите новую версию. Перед выпуском проверяется принадлежность коммита истории main.
- **GitHub Actions** получает по умолчанию права чтения. Автоматическое одобрение PR запрещено. Запуск задач из форков сторонних участников требует подтверждения. Для подписанного релиза права записи заданы явно на уровне отдельных задач. Настройка защиты не запускает выпуск.
- **Защита репозитория** включает приватные сообщения о проблемах, оповещения Dependabot, поиск секретов и блокировку их отправки. Эти механизмы могут пропустить медицинские данные. Каждый раз проверяйте состав изменений перед отправкой.

Для автономного экспорта трёх правил в новую папку выполните `python3 scripts/protect_repository.py --export rules`. Импортируйте каждый JSON через **Settings → Rules → Rulesets → New ruleset → Import a ruleset** и проверьте статус **Active**. Параметры Actions и безопасности при ручном импорте настраиваются отдельно.

Для локальной защиты установите pre-commit по [инструкции](docs/guide.ru.md). В Linux или WSL2 выполните блок с `hook=` выше из корня проекта. Он сохраняет существующие хуки и при стандартном пути без установленного pre-push добавляет проверку. Она блокирует отправку в main и изменение существующих тегов версий только в этой копии.
