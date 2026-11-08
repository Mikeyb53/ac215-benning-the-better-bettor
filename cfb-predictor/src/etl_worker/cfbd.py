"""The one way this service calls the CFBD API: a longer timeout and a few retries, so a slow
or briefly failing CFBD (game days are busy) doesn't fail a whole scrape or slate."""
import logging
import time

import requests

import cloud_logging

log = logging.getLogger("etl_worker")

CFBD_TIMEOUT = 60      # seconds; a whole season of game stats can take CFBD a while to send
CFBD_ATTEMPTS = 3


def cfbd_get(url, headers, params):
    """requests.get that retries timeouts, connection errors and 5xx responses. Other
    responses, such as a 401 from a bad key, come straight back for the caller to check."""
    for attempt in range(1, CFBD_ATTEMPTS + 1):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=CFBD_TIMEOUT)
            if response.status_code < 500 or attempt == CFBD_ATTEMPTS:
                return response
            problem = f'status code {response.status_code}'
        except requests.exceptions.RequestException as e:
            if attempt == CFBD_ATTEMPTS:
                raise
            problem = str(e)
        cloud_logging.event(log, 'cfbd_retry', f'CFBD request to {url} failed ({problem}); retrying in {5 * attempt}s '
                            f'(attempt {attempt} of {CFBD_ATTEMPTS})', logging.WARNING,
                            url=url, attempt=attempt, problem=problem)
        time.sleep(5 * attempt)
