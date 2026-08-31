import http from 'k6/http';
import { check, sleep } from 'k6';
import { Rate, Trend } from 'k6/metrics';

// Escenario para el endpoint de analítica de data-service (experimento E4-2).
const errorRate = new Rate('http_error_rate');
const responseTime = new Trend('response_time_ms', true);

const BASE_URL = __ENV.BASE_URL || 'http://localhost:8002';
const PHASE = __ENV.PHASE || 'default';
const PREFIX = __ENV.PREFIX || '';
const VUS = Number(__ENV.VUS || 40);
const DURATION = __ENV.DURATION || '60s';

const PRODUCTS = ['LAPTOP-X1', 'MOUSE-PRO', 'KEYBOARD-MECH'];

export const options = {
  vus: VUS,
  duration: DURATION,
  thresholds: {
    http_req_duration: ['p(95)<5000', 'p(99)<10000'],
    http_error_rate: ['rate<0.05'],
  },
};

export default function () {
  const product = PRODUCTS[Math.floor(Math.random() * PRODUCTS.length)];
  const res = http.get(`${BASE_URL}/analytics/${product}`);

  check(res, {
    'status is 200': (r) => r.status === 200,
    'analytics data present': (r) => { try { return r.json().orders !== undefined; } catch { return false; } },
  });

  errorRate.add(res.status !== 200);
  responseTime.add(res.timings.duration);

  sleep(0.05);
}

export function handleSummary(data) {
  return {
    [`/scripts/results_${PREFIX}${PHASE}.json`]: JSON.stringify(data, null, 2),
  };
}