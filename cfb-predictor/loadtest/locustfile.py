"""Load test for the Kubernetes scaling demo (docs/gke_deployment.md).

Simulated visitors open the app and ask for stakes on a week of bets. "Suggest stakes" (/allocate)
runs a 5,000-week Monte Carlo in the orchestrator, so it uses real CPU, but it needs no access code
and calls no other service or LLM, so a load test costs nothing beyond the cluster itself.

Run it (from cfb-predictor/, with the app's URL from deploy_gke.sh):
  docker run --rm -p 8089:8089 -v "$(pwd -W 2>/dev/null || pwd)/loadtest:/mnt/locust" \
    locustio/locust:2.47.0 -f /mnt/locust/locustfile.py -H http://<app-ip>
then open http://localhost:8089, start 100 users with a ramp of 5 a second, and watch
`kubectl get hpa -n bettor --watch` add orchestrator pods.
"""
import random

from locust import HttpUser, between, task


def make_week(n: int = 12) -> list[dict]:
    """A synthetic week in the shape /week returns for "opportunities"; varied so every request
    does its own simulation."""
    week = []
    for i in range(n):
        price = random.choice([-110, -110, -115, -105, 120, 145, -150, 180])
        decimal = 1 + (price / 100 if price > 0 else 100 / -price)
        win_prob = round(min(0.75, 1 / decimal + random.uniform(0.02, 0.08)), 3)
        week.append({
            "game_id": 1000 + i,
            "pick": f"Team {i}",
            "market": random.choice(["spread", "moneyline"]),
            "price": price,
            "win_prob": win_prob,
            "expected_value_per_$1": round(win_prob * (decimal - 1) - (1 - win_prob), 4),
            "caution": False,
        })
    return week


class Visitor(HttpUser):
    wait_time = between(0.5, 2)

    @task(6)
    def suggest_stakes(self):
        self.client.post("/api/allocate", name="/api/allocate",
                         json={"bankroll": random.choice([500, 1000, 2500]),
                               "opportunities": make_week()})

    @task(2)
    def status(self):
        self.client.get("/api/status", name="/api/status")

    @task(1)
    def open_app(self):
        self.client.get("/", name="/")
