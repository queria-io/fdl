"""Cold CLI startup and compatibility with supplied S3 sessions."""

import os
import subprocess
import sys
from urllib.parse import parse_qs, urlsplit

import boto3

from fdl.store import S3Store


def test_cli_store_skips_transfer_sdk(tmp_path):
    env = {key: value for key, value in os.environ.items() if not key.startswith("AWS_")}
    env.update(
        AWS_CONFIG_FILE=os.devnull,
        AWS_SHARED_CREDENTIALS_FILE=os.devnull,
        AWS_ACCESS_KEY_ID="dummy",
        AWS_SECRET_ACCESS_KEY="dummy",
        AWS_SESSION_TOKEN="temporary",
        AWS_REGION="us-east-1",
        AWS_ENDPOINT_URL="http://127.0.0.1:43210",
    )
    code = """
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit
from fdl.store import Store
store = Store.open(Path.cwd(), 's3://test-bucket/path/')
assert 'boto3' not in sys.modules and 's3transfer' not in sys.modules
assert store.client.meta.config.request_checksum_calculation == 'when_required'
url = urlsplit(store.client.generate_presigned_url(
    'get_object', Params={'Bucket': store.bucket, 'Key': store.full_key('name')}
))
assert url.netloc == '127.0.0.1:43210'
assert url.path == '/test-bucket/path/name'
assert parse_qs(url.query)['X-Amz-Security-Token'] == ['temporary']
"""
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, check=True, env=env)


def test_supplied_boto3_session_remains_supported(monkeypatch):
    monkeypatch.setenv("AWS_CONFIG_FILE", os.devnull)
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", os.devnull)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_PROFILE", raising=False)
    session = boto3.Session(
        aws_access_key_id="dummy", aws_secret_access_key="dummy", aws_session_token="explicit"
    )
    store = S3Store("test-bucket", "", "us-east-1", "http://127.0.0.1:43210", session=session)
    url = store.client.generate_presigned_url(
        "get_object", Params={"Bucket": store.bucket, "Key": "name"}
    )
    assert parse_qs(urlsplit(url).query)["X-Amz-Security-Token"] == ["explicit"]
