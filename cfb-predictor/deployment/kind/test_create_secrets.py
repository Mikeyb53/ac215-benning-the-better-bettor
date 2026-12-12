import json
import unittest
from pathlib import Path
from unittest.mock import patch

import create_secrets


class CreateSecretsTest(unittest.TestCase):
    def test_uses_resolved_values_and_applies_to_local_context(self):
        config = {
            "services": {
                "etl-worker": {"environment": {"CFBD_API_KEY": "etl-value"}},
                "orchestrator": {"environment": {"ANTHROPIC_API_KEY": "model-value"}},
            }
        }
        observed_values = []
        secret_paths = []

        def check_output(command, **kwargs):
            if command[:2] == ["docker", "compose"]:
                return json.dumps(config)
            self.assertIn("kind-bettor-local", command)
            argument = next(part for part in command if part.startswith("--from-file="))
            key, path = argument.removeprefix("--from-file=").split("=", 1)
            secret_paths.append(Path(path))
            observed_values.append((key, Path(path).read_text()))
            return b'{"kind":"Secret"}'

        with patch.object(create_secrets.subprocess, "check_output", side_effect=check_output), \
             patch.object(create_secrets.subprocess, "run") as run:
            create_secrets.main()

        self.assertEqual(observed_values, [
            ("CFBD_API_KEY", "etl-value"),
            ("ANTHROPIC_API_KEY", "model-value"),
        ])
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertIn("kind-bettor-local", call.args[0])
            self.assertEqual(call.kwargs["input"], b'{"kind":"Secret"}')
            self.assertTrue(call.kwargs["check"])
        self.assertTrue(all(not path.exists() for path in secret_paths))

    def test_missing_secret_fails_before_applying_anything(self):
        config = {
            "services": {
                "etl-worker": {"environment": {"CFBD_API_KEY": "etl-value"}},
                "orchestrator": {"environment": {"ANTHROPIC_API_KEY": ""}},
            }
        }
        with patch.object(create_secrets.subprocess, "check_output", return_value=json.dumps(config)) as output, \
             patch.object(create_secrets.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "ANTHROPIC_API_KEY"):
                create_secrets.main()
        self.assertEqual(output.call_count, 1)
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
