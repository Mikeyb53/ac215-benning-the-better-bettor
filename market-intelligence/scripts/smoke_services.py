"""Check split containers through their HTTP gateway using test-only fixtures."""

import argparse
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18080")
    args = parser.parse_args()
    checks = [
        ("GET", "/api/v1/config", None, None, 200, "core"),
        ("GET", "/api/v1/subscribers/me", None, None, 401, "core"),
        ("GET", "/api/v1/subscribers/me", "subscriber", None, 200, "core"),
        ("GET", "/api/v1/subscribers/gameday/games?limit=1", None, None, 401, "gametime"),
        ("GET", "/api/v1/subscribers/gameday/games?limit=1", "subscriber", None, 200, "gametime"),
        ("GET", "/api/v1/subscribers/gameday/games", "unapproved", None, 403, "gametime"),
        ("GET", "/api/v1/gameday/games", "subscriber", None, 403, "gametime"),
        ("GET", "/api/v1/gameday/games", "staff", None, 200, "gametime"),
        ("POST", "/api/v1/subscribers/gameplan/preview", "subscriber", {}, 200, "gameplan"),
        ("POST", "/api/v1/subscribers/gameplan/preview", None, {}, 401, "gameplan"),
        ("POST", "/api/v1/gameplan/preview", "staff", {}, 200, "gameplan"),
        ("POST", "/api/v1/subscribers/gameplan/plans", "subscriber", {}, 422, "gameplan"),
        ("GET", "/api/v1/subscribers/gameplan/plans?team=Home&limit=1", "subscriber", None, 200, "gamehut"),
        ("GET", "/api/v1/gameplan/plans", "staff", None, 200, "gamehut"),
        ("GET", "/api/v1/subscribers/gameplan/plans/not-uuid/results", "subscriber", None, 422, "gamehut"),
        ("GET", "/api/v1/subscribers/gameplan/plans", None, None, 401, "gamehut"),
        ("GET", "/api/v1/signals", "staff", None, 200, "core"),
        ("POST", "/tasks/game-replay/tick", None, {}, 401, "core"),
        ("POST", "/tasks/process", None, {"document_id": "fixture"}, 401, "core"),
        ("GET", "/api/v1/playerintel/injuries", None, None, 200, "playerintel"),
        ("GET", "/api/v1/playerintel/injuries?limit=101", None, None, 422, "playerintel"),
        ("POST", "/api/v1/playerintel/injuries", None, {}, 405, "playerintel"),
        ("POST", "/api/v1/subscribers/askmike", None,
         {"game_id": "fixture-game", "question": "Player news?"}, 401, "playerintel"),
        ("POST", "/api/v1/subscribers/askmike", "unapproved",
         {"game_id": "fixture-game", "question": "Player news?"}, 403, "playerintel"),
        ("POST", "/api/v1/subscribers/askmike", "subscriber",
         {"game_id": "fixture-game", "question": "Player news?"}, 200, "playerintel"),
    ]
    for method, path, token, body, expected, service in checks:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(
            args.url.rstrip("/") + path, method=method, headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
        )
        try:
            response = urlopen(request, timeout=15)
        except HTTPError as error:
            response = error
        with response:
            payload = json.load(response)
            assert response.status == expected, (method, path, response.status, payload)
            assert response.headers["X-MI-Service"] == service, (method, path, response.headers)
            assert "no-store" in response.headers["Cache-Control"]
            if path.startswith("/api/v1/subscribers/gameday/games?") and expected == 200:
                assert payload["limit"] == 1
                assert payload["items"][0]["game_id"] == "fixture-game"
            if path.endswith("/askmike") and expected == 200:
                assert payload["game_id"] == "fixture-game"
                assert payload["citations"][0]["supporting_excerpt"] == "Fixture Player is questionable"
            if path.endswith("/preview") and expected == 200 and token == "subscriber":
                assert payload["created_by"] == "subscriber:smoke-subscriber"
        print(f"PASS {method} {path}: {expected} via {service}")
    print(f"{len(checks)} split-service HTTP smoke checks passed (fixture DB/auth/cloud).")


if __name__ == "__main__":
    main()
