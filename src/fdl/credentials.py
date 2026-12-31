"""AWS credentials for S3 stores and DuckDB S3 secret generation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from dataclasses import dataclass
import os

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from fdl.errors import FdlError
from fdl.sql import sql_string


if TYPE_CHECKING:
    import boto3


@dataclass(frozen=True)
class AwsCredential:
    access_key_id: str
    secret_access_key: str
    session_token: str | None = None


def environment(name: str) -> str:
    """Return a non-empty environment variable or raise FdlError."""
    value = os.environ.get(name, "")
    if not value:
        raise FdlError(f"set {name} for an S3 store")
    return value


def create_s3_session() -> boto3.Session:
    """Create a boto3 Session with IMDS disabled and 120s refresh buffer matching reqsign."""
    import boto3

    key = os.environ.get("AWS_ACCESS_KEY_ID", "")
    if key:
        secret = environment("AWS_SECRET_ACCESS_KEY")
        token = os.environ.get("AWS_SESSION_TOKEN", "") or None
        return boto3.Session(
            aws_access_key_id=key,
            aws_secret_access_key=secret,
            aws_session_token=token,
        )
    prev_imds = os.environ.get("AWS_EC2_METADATA_DISABLED")
    os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
    try:
        session = boto3.Session()
        creds = session.get_credentials()
        if creds is None:
            raise FdlError(
                "no credentials for the S3 store: set AWS_ACCESS_KEY_ID and "
                "AWS_SECRET_ACCESS_KEY, or a profile in the AWS configuration"
            )
        # Match reqsign's 2-minute proactive refresh window.
        if hasattr(creds, "_advisory_refresh_timeout"):
            creds._advisory_refresh_timeout = 120
        if hasattr(creds, "_mandatory_refresh_timeout"):
            creds._mandatory_refresh_timeout = 120
        frozen = creds.get_frozen_credentials()
        if not frozen.access_key or not frozen.secret_key:
            raise FdlError(
                "no credentials for the S3 store: set AWS_ACCESS_KEY_ID and "
                "AWS_SECRET_ACCESS_KEY, or a profile in the AWS configuration"
            )
        return session
    except (BotoCoreError, ClientError, NoCredentialsError) as exc:
        raise FdlError(f"cannot get credentials from the AWS configuration: {exc}") from exc
    finally:
        if prev_imds is None:
            os.environ.pop("AWS_EC2_METADATA_DISABLED", None)
        else:
            os.environ["AWS_EC2_METADATA_DISABLED"] = prev_imds


def current_credentials() -> AwsCredential:
    """Resolve AWS credentials from environment variables or AWS configuration."""
    session = create_s3_session()
    creds = session.get_credentials()
    assert creds is not None
    frozen = creds.get_frozen_credentials()
    return AwsCredential(
        access_key_id=frozen.access_key,
        secret_access_key=frozen.secret_key,
        session_token=frozen.token,
    )


def duckdb_secret(credential: AwsCredential) -> str:
    """Build DuckDB CREATE SECRET SQL matching the current S3 environment."""
    options = ["TYPE s3", "URL_STYLE 'path'"]
    options.append(f"KEY_ID {sql_string(credential.access_key_id)}")
    options.append(f"SECRET {sql_string(credential.secret_access_key)}")
    options.append(f"REGION {sql_string(environment('AWS_REGION'))}")
    if credential.session_token:
        options.append(f"SESSION_TOKEN {sql_string(credential.session_token)}")
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "")
    if endpoint:
        plain = endpoint.startswith("http://")
        host = endpoint.removeprefix("http://").removeprefix("https://").rstrip("/")
        options.append(f"ENDPOINT {sql_string(host)}")
        options.append(f"USE_SSL {'false' if plain else 'true'}")
    return f"CREATE SECRET ({', '.join(options)})"
