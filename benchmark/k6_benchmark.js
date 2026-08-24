import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';

// Métricas custom
const errorRate = new Rate('errors');
const p99Latency = new Trend('p99_latency_ms', true);

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';

export const options = {
  scenarios: {
    // Escenario 1: Warmup — ramp-up gradual
    warmup: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '30s', target: 10 },
        { duration: '30s', target: 0 },
      ],
      exec: 'default',
    },
    // Escenario 2: Carga sostenida — 50 VUs por 3 minutos
    sustained: {
      executor: 'constant-vus',
      vus: 50,
      duration: '3m',
      exec: 'default',
      startTime: '1m',
    },
    // Escenario 3: Spike — 50 → 200 VUs por 1 minuto
    spike: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '15s', target: 200 },
        { duration: '30s', target: 200 },
        { duration: '15s', target: 0 },
      ],
      exec: 'default',
      startTime: '4m',
    },
  },
  thresholds: {
    http_req_duration: ['p(95)<500', 'p(99)<1000', 'p(99)>=0'],
    errors: ['rate<0.005'],
  },
};

export default function () {
  const orderIds = [
    'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11',
    'b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22',
    'c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33',
  ];
  const orderId = orderIds[Math.floor(Math.random() * orderIds.length)];

  const res = http.get(`${BASE_URL}/order/${orderId}`);

  // Checks
  check(res, {
    'status is 200': (r) => r.status === 200,
    'body is not empty': (r) => r.body.length > 0,
    'has trace_id': (r) => {
      try {
        const body = JSON.parse(r.body);
        return body.trace_id !== undefined;
      } catch {
        return false;
      }
    },
    'latency < 500ms': (r) => r.timings.duration < 500,
  });

  // Métricas custom
  errorRate.add(res.status !== 200);
  p99Latency.add(res.timings.duration);

  sleep(0.1);
}

// Resumen al final
export function handleSummary(data) {
  return {
    '/scripts/results.json': JSON.stringify(data, null, 2),
  };
}