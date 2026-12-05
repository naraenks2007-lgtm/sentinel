import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  vus: 15,
  duration: '30s',
  thresholds: {
    http_req_duration: ['p(95)<800'],
  },
};

const TARGET = __ENV.DEMO_API_URL || 'http://demo-api:8001';

export default function () {
  const res = http.get(`${TARGET}/orders`);
  check(res, {
    'status is 200': (r) => r.status === 200,
  });
  sleep(0.2);
}
