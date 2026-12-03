import crypto from "k6/crypto";
import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "30s", target: 20 },
    { duration: "2m", target: 40 },
    { duration: "30s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<150"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://localhost";
const SECRET = __ENV.PAYFLOW_SIGNING_SECRET || "payflow_demo_secret";

export function setup() {
  const res = http.post(`${BASE_URL}/api/demo/session`);
  check(res, { "demo session bootstrapped": (r) => r.status === 200 });
  return JSON.parse(res.body);
}

export default function (data) {
  const ts = Math.floor(Date.now() / 1000);
  const id = `evt_k6_${__VU}_${__ITER}_${ts}`;
  // Inject S1 rename drift briefly around iteration 50
  const isDrift = __ITER >= 50 && __ITER < 65;

  const payload = isDrift
    ? {
        id,
        type: "payment.succeeded",
        created: ts,
        data: {
          charge: { id: `ch_${id}` },
          amount_total: 2500,
          currency: "USD",
          customer: { id: `cus_${__VU}` },
          status: "succeeded",
        },
      }
    : {
        id,
        type: "payment.succeeded",
        created: ts,
        data: {
          charge_id: `ch_${id}`,
          amount: 2500,
          currency: "USD",
          customer_id: `cus_${__VU}`,
          status: "succeeded",
        },
      };

  const body = JSON.stringify(payload);
  const sig = crypto.hmac("sha256", SECRET, `${ts}.${body}`, "hex");
  const resp = http.post(`${BASE_URL}${data.ingest_path}`, body, {
    headers: {
      "Content-Type": "application/json",
      "PayFlow-Signature": `t=${ts},v1=${sig}`,
    },
  });

  check(resp, {
    "ingress returned 200": (r) => r.status === 200,
    "has event id header": (r) => Boolean(r.headers["X-Driftgate-Event-Id"] || r.headers["X-DriftGate-Event-Id"]),
  });
  sleep(0.05);
}
