import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';

// Métricas custom por fase
const errorRate = new Rate('http_error_rate');
const degradedRate = new Rate('degraded_responses');
const responseTime = new Trend('response_time_ms', true);

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8000';
const PHASE = __ENV.PHASE || 'default';
const VUS = Number(__ENV.VUS || 40);
const DURATION = __ENV.DURATION || '60s';

const ORDER_IDS = [
  'a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11',
  'b0eebc99-9c0b-4ef8-bb6d-6bb9bd380a22',
  'c0eebc99-9c0b-4ef8-bb6d-6bb9bd380a33',
];

export const options = {
  vus: VUS,
  duration: DURATION,
  thresholds: {
    http_req_duration: ['p(95)<5000', 'p(99)<10000'],
    http_error_rate: ['rate<0.05'],
  },
};

export default function () {
  const orderId = ORDER_IDS[Math.floor(Math.random() * ORDER_IDS.length)];
  const res = http.get(`${BASE_URL}/order/${orderId}`);

  let degraded = false;
  try {
    const body = res.json();
    degraded = body.inventory !== undefined && body.inventory.error !== undefined;
  } catch {
    degraded = false;
  }

  check(res, {
    'status is 200': (r) => r.status === 200,
    'order data present': (r) => { try { return r.json().order !== undefined; } catch { return false; } },
    'inventory responded (not degraded)': () => !degraded,
  });

  errorRate.add(res.status !== 200);
  degradedRate.add(degraded);
  responseTime.add(res.timings.duration);

  sleep(0.05);
}

export function handleSummary(data) {
  const prefix = __ENV.PREFIX || '';
  return {
    [`/scripts/results_${prefix}${PHASE}.json`]: JSON.stringify(data, null, 2),
  };
}