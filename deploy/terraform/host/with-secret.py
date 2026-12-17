"""Read one deployment secret into the environment of a child command."""

import json
import os
import re
import subprocess
import sys

REQUIRED_KEYS = (
    "LOREGRAPH_NEO4J_PASSWORD",
    "LOREGRAPH_OIDC_CLIENT_SECRET",
    "LOREGRAPH_SESSION_KEY",
)
WORKER_KEY = "LOREGRAPH_OPENAI_API_KEY"


def secret_settings(arn: str) -> dict[str, str]:
    match = re.fullmatch(
        r"arn:aws(?:-[a-z]+)*:secretsmanager:([a-z0-9-]+):\d{12}:secret:[\w/+=.@-]+",
        arn,
    )
    if match is None:
        raise SystemExit(
            "Set LOREGRAPH_AWS_SECRET_ARN to the full Secrets Manager ARN in host.env."
        )

    try:
        result = subprocess.run(
            [
                "aws",
                "secretsmanager",
                "get-secret-value",
                "--region",
                match[1],
                "--secret-id",
                arn,
                "--query",
                "SecretString",
                "--output",
                "text",
                "--no-cli-pager",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        raise SystemExit("Install the AWS CLI to read the deployment secret.") from None
    if result.returncode != 0:
        raise SystemExit(
            "Could not read the deployment secret. Check the AWS profile and secret permissions."
        )

    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise SystemExit("The deployment secret must contain a JSON object.") from None
    if not isinstance(payload, dict):
        raise SystemExit("The deployment secret must contain a JSON object.")

    settings = {}
    for key in (*REQUIRED_KEYS, WORKER_KEY):
        value = payload.get(key, "")
        if (
            not isinstance(value, str)
            or "\0" in value
            or (key in REQUIRED_KEYS and not value.strip())
        ):
            raise SystemExit(f"Set {key} to a valid string in the deployment secret.")
        settings[key] = value if value.strip() else ""
    return settings


if __name__ == "__main__":
    secret_arn, *command = sys.argv[1:]
    os.execvpe(command[0], command, os.environ | secret_settings(secret_arn))
