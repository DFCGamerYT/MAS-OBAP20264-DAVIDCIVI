#!/usr/bin/env python3
"""
Análisis comparativo de overhead: baseline vs. OTel instrumentado.
Uso: python3 analyze_overhead.py
"""

import csv
import json
import sys
from pathlib import Path


def load_results(filepath):
    """Carga los resultados de k6 desde un archivo JSON."""
    with open(filepath, 'r') as f:
        data = json.load(f)
    return data


def load_docker_stats(filepath):
    """Lee el CSV de docker stats y retorna promedios por contenedor."""
    containers = {}
    with open(filepath, 'r') as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = row['container']
            if 'service-a' in name:
                name = 'service-a'
            elif 'service-b' in name:
                name = 'service-b'
            else:
                continue
            if name not in containers:
                containers[name] = {'cpu': [], 'mem_mb': []}
            # Parsear CPU%: "1.23%" -> 1.23
            cpu_str = row['cpu_percent'].strip().replace('%', '')
            try:
                containers[name]['cpu'].append(float(cpu_str))
            except ValueError:
                pass
            # Parsear MemUsage: "45.2MiB / 1.5GiB" -> 45.2
            mem_str = row['mem_usage'].strip().split('/')[0].strip()
            try:
                if 'MiB' in mem_str:
                    mem_val = float(mem_str.replace('MiB', '').strip())
                elif 'GiB' in mem_str:
                    mem_val = float(mem_str.replace('GiB', '').strip()) * 1024
                elif 'KiB' in mem_str:
                    mem_val = float(mem_str.replace('KiB', '').strip()) / 1024
                elif 'B' in mem_str:
                    mem_val = float(mem_str.replace('B', '').strip()) / (1024 * 1024)
                else:
                    mem_val = float(mem_str)
                containers[name]['mem_mb'].append(mem_val)
            except ValueError:
                pass

    result = {}
    for name in ('service-a', 'service-b'):
        if name in containers and containers[name]['cpu']:
            result[name] = {
                'cpu_avg': sum(containers[name]['cpu']) / len(containers[name]['cpu']),
                'mem_avg': sum(containers[name]['mem_mb']) / len(containers[name]['mem_mb']),
            }
        else:
            result[name] = {'cpu_avg': 0, 'mem_avg': 0}
    return result


def extract_metrics(data, docker_stats=None):
    """Extrae métricas clave del reporte de k6 + docker stats."""
    metrics = data.get('metrics', {})

    http_duration = metrics.get('http_req_duration', {})
    http_failed = metrics.get('http_req_failed', {})
    http_reqs = metrics.get('http_reqs', {})

    result = {
        'latency_avg': http_duration.get('avg', 0),
        'latency_p95': http_duration.get('p(95)', 0),
        'latency_p99': http_duration.get('p(99)', 0),
        'error_rate': http_failed.get('rate', 0) * 100,
        'total_requests': http_reqs.get('count', 0),
    }

    if docker_stats:
        result['cpu_service_a'] = docker_stats.get('service-a', {}).get('cpu_avg', 0)
        result['cpu_service_b'] = docker_stats.get('service-b', {}).get('cpu_avg', 0)
        result['mem_service_a'] = docker_stats.get('service-a', {}).get('mem_avg', 0)
        result['mem_service_b'] = docker_stats.get('service-b', {}).get('mem_avg', 0)

    return result


def calculate_diff(baseline, otel):
    """Calcula el porcentaje de diferencia entre baseline y OTel."""
    result = {}
    for key in baseline:
        b_val = baseline[key]
        o_val = otel[key]
        if b_val != 0:
            diff_pct = ((o_val - b_val) / b_val) * 100
        else:
            diff_pct = 0
        result[key] = {
            'baseline': round(b_val, 2),
            'otel': round(o_val, 2),
            'diff_pct': round(diff_pct, 2),
        }
    return result


def verdict(p99_diff, cpu_diff):
    """Determina si el overhead es aceptable."""
    parts = []
    if p99_diff < 10:
        parts.append('Latencia: ACEPTABLE')
    elif p99_diff < 30:
        parts.append('Latencia: MODERADO')
    else:
        parts.append('Latencia: EXCESIVO')

    if cpu_diff < 5:
        parts.append('CPU: ACEPTABLE')
    elif cpu_diff < 15:
        parts.append('CPU: MODERADO')
    else:
        parts.append('CPU: EXCESIVO')

    return ' | '.join(parts)


def main():
    baseline_file = 'results_baseline.json'
    otel_file = 'results_otel.json'
    stats_baseline_file = 'stats_baseline.csv'
    stats_otel_file = 'stats_otel.csv'

    if not Path(baseline_file).exists():
        print(f'Error: No se encontro {baseline_file}')
        sys.exit(1)

    if not Path(otel_file).exists():
        print(f'Error: No se encontro {otel_file}')
        sys.exit(1)

    # Cargar docker stats si existen
    docker_baseline = load_docker_stats(stats_baseline_file) if Path(stats_baseline_file).exists() else None
    docker_otel = load_docker_stats(stats_otel_file) if Path(stats_otel_file).exists() else None

    baseline = extract_metrics(load_results(baseline_file), docker_baseline)
    otel = extract_metrics(load_results(otel_file), docker_otel)
    diff = calculate_diff(baseline, otel)

    # Imprimir tabla comparativa
    print('\n' + '='*70)
    print('  ANALISIS COMPARATIVO DE OVERHEAD — BASELINE vs. OTel SDK')
    print('='*70)
    print(f'{"Metrica":<25} {"Baseline":<15} {"Con OTel":<15} {"Diff %":<15}')
    print('-'*70)

    labels = {
        'latency_avg': 'Latencia avg (ms)',
        'latency_p95': 'Latencia p95 (ms)',
        'latency_p99': 'Latencia p99 (ms)',
        'error_rate': 'Error rate (%)',
        'total_requests': 'Total requests',
    }

    for key, label in labels.items():
        d = diff[key]
        sign = '+' if d['diff_pct'] > 0 else ''
        print(f'{label:<25} {d["baseline"]:<15} {d["otel"]:<15} {sign}{d["diff_pct"]}%')

    # Agregar filas de CPU y memoria si existen
    if docker_baseline and docker_otel:
        print('-'*70)
        cpu_labels = {
            'cpu_service_a': 'CPU service-a (%)',
            'cpu_service_b': 'CPU service-b (%)',
            'mem_service_a': 'Memoria service-a (MB)',
            'mem_service_b': 'Memoria service-b (MB)',
        }
        for key, label in cpu_labels.items():
            d = diff[key]
            sign = '+' if d['diff_pct'] > 0 else ''
            print(f'{label:<25} {d["baseline"]:<15} {d["otel"]:<15} {sign}{d["diff_pct"]}%')

    print('-'*70)

    cpu_diff = diff.get('cpu_service_a', {}).get('diff_pct', 0)
    print(f'\nVeredicto: {verdict(diff["latency_p99"]["diff_pct"], cpu_diff)}')
    print('='*70 + '\n')


if __name__ == '__main__':
    main()