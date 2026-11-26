# Результаты

Итоговая серия: мобильный МТС, Москва, нативный Windows Xray, REALITY/Vision, target `www.microsoft.com`.

| Файл | Назначение |
| --- | --- |
| `benchmark-mts-final-socks.json` | 30 ограниченных по трафику фаз, 1–32 потока, задержки и ошибки |
| `benchmark-mts-final-direct.json` | Прямой контроль до того же endpoint; объёмные запросы неуспешны |
| `benchmark-mts-final-resources.json` | CPU/RAM cgroup и ОС, число TCP/443-соединений, UTC |
| `benchmark-summary.json`, `benchmark-summary.md` | Производная сводка и таблица |
| `acceptance.json` | Проверка отдельных UUID, отзыва и фактической перезагрузки |
| `final-validation.json` | Итоговые локальные автоматические проверки |
| `benchmark-mts-microsoft-vision.json` | Короткий успешный контроль перед итоговой серией |

Для пересчёта: `python3 scripts/summarize_benchmark.py`. Скрипт использует только стандартную библиотеку Python.

Остальные JSON — исторические локальные/серверные проверки и ранняя диагностика. Они не подменяют итоговую серию. `raw/` исключён из Git; непроверенные дампы и временные данные не публикуются. Клиентские адреса, рабочие UUID и ключи отсутствуют.
