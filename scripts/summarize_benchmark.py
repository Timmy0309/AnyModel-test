#!/usr/bin/env python3
"""Build reviewed summary from real measurement files; no external dependencies."""
from datetime import datetime
import json
from pathlib import Path
import statistics


def main():
    root = Path(__file__).resolve().parents[1]
    result = json.loads((root / 'results/benchmark-mts-final-socks.json').read_text())
    resources = json.loads((root / 'results/benchmark-mts-final-resources.json').read_text())
    phases = result['phases']
    start = min(datetime.fromisoformat(row['start_utc']) for row in phases)
    finish = max(datetime.fromisoformat(row['finished_utc']) for row in phases)
    samples = [row for row in resources if start <= datetime.fromisoformat(row['timestamp_utc']) <= finish]
    rows = []
    for direction in ('download', 'upload'):
        for streams in sorted({phase['streams'] for phase in phases}):
            selected = [phase for phase in phases if phase['direction'] == direction and phase['streams'] == streams]
            rows.append({'direction': direction, 'streams': streams, 'repeats': len(selected),
                         'median_mbps': statistics.median(phase['mbps'] for phase in selected),
                         'min_mbps': min(phase['mbps'] for phase in selected),
                         'max_mbps': max(phase['mbps'] for phase in selected),
                         'min_seconds': min(phase['elapsed_seconds'] for phase in selected),
                         'max_seconds': max(phase['elapsed_seconds'] for phase in selected),
                         'requests': sum(phase['requests'] for phase in selected),
                         'errors': sum(phase['errors'] for phase in selected),
                         'max_phase_loaded_p95_ms': max(phase['loaded_http_request_latency']['p95_ms'] or 0 for phase in selected),
                         'latency_probe_errors': sum(phase['loaded_http_request_latency']['errors'] for phase in selected)})

    def peak(key):
        values = [row[key] for row in samples if row.get(key) is not None]
        return max(values) if values else None

    summary = {'source': 'benchmark-mts-final-socks.json', 'network': result['network'],
               'completed': result['complete'], 'total_payload_bytes': sum(phase['bytes'] for phase in phases),
               'transfer_requests': sum(phase['requests'] for phase in phases),
               'transfer_errors': sum(phase['errors'] for phase in phases),
               'phase_count': len(phases), 'idle_latency': result['idle_http_request_latency'],
               'phase_start_utc': start.isoformat(), 'phase_finish_utc': finish.isoformat(),
               'resource_samples_in_phase_window': len(samples),
               'peak_xray_cpu_percent_one_core': peak('cpu_percent_one_core'),
               'peak_xray_cgroup_memory_bytes': peak('memory_bytes'),
               'peak_host_cpu_busy_percent': peak('host_cpu_busy_percent'),
               'peak_host_cpu_steal_percent': peak('host_cpu_steal_percent'),
               'peak_host_used_memory_bytes': peak('host_memory_used_bytes'),
               'peak_established_tcp_443': peak('established_tcp_443'), 'rows': rows,
               'limitations': ['Short byte-budget-limited phases, not sustained capacity',
                               'Maximum phase p95 is not a pooled p95 across repeats',
                               'One UUID with concurrent streams does not represent independent users',
                               'Latency measurement includes in-flight probe completion in phase elapsed time',
                               'Endpoint shares the VPS; external transit is excluded']}
    (root / 'results/benchmark-summary.json').write_text(json.dumps(summary, indent=4) + '\n', encoding='utf-8')
    lines = ['# Мобильный МТС: сводка измерений', '',
             'Медиана скорости по трём повторам; диапазон min–max. Последний столбец — максимум p95 отдельных фаз, не общий p95.', '',
             '| Направление | Потоки | Мбит/с: медиана (min–max) | Ошибки / запросы | Фаза, с (min–max) | Макс. p95 фазы, мс |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for row in rows:
        lines.append(f"| {row['direction']} | {row['streams']} | {row['median_mbps']:.2f} ({row['min_mbps']:.2f}–{row['max_mbps']:.2f}) | {row['errors']}/{row['requests']} | {row['min_seconds']:.2f}–{row['max_seconds']:.2f} | {row['max_phase_loaded_p95_ms']:.1f} |")
    lines += ['', 'Короткие фазы ограничены 12 MiB полезных данных. Ошибки включены; скорость считает только завершённые payload. '
              'Предел сервера и универсальный порог вмешательства DPI не установлены.', '']
    (root / 'results/benchmark-summary.md').write_text('\n'.join(lines), encoding='utf-8')
    print(json.dumps({key: value for key, value in summary.items() if key not in ('rows', 'limitations')}, indent=4))


if __name__ == '__main__':
    main()
