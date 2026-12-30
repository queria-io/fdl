"""The S3 store against moto: conditions, missing objects and listing."""

from __future__ import annotations

import boto3
import pytest
from moto import mock_aws

from fdl import refs, repo
from fdl.stores import HttpStore, LocalStore, S3Store, StoreError, open_store


@pytest.fixture
def s3():
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket="lake")
        yield S3Store("lake", "datasets/towns/", client=client)


def test_conditions_are_kept(s3: S3Store) -> None:
    etag = s3.put("a", b"1", if_none_match="*")
    with pytest.raises(StoreError) as refused:
        s3.put("a", b"2", if_none_match="*")
    assert refused.value.status == 412
    s3.put("a", b"2", if_match=etag)
    assert s3.get("a") == b"2"


def test_missing_and_listing(s3: S3Store) -> None:
    assert s3.head("nothing") is None
    with pytest.raises(StoreError) as missing:
        s3.get("nothing")
    assert missing.value.status == 404
    s3.put("x/1", b"")
    s3.put("x/2", b"")
    assert sorted(s3.list("x/")) == ["x/1", "x/2"]
    s3.delete(["x/1"])
    assert s3.list("x/") == ["x/2"]


def test_many_objects_are_deleted_and_a_failure_is_raised(s3: S3Store) -> None:
    keys = [f"x/{n}" for n in range(40)]
    for key in keys:
        s3.put(key, b"")
    s3.delete([*keys, "x/already-gone"])
    assert s3.list("x/") == []
    s3.bucket = "nowhere"
    with pytest.raises(StoreError):
        s3.delete(["x/1"])


def test_a_dataset_on_s3(s3: S3Store) -> None:
    repo.init(s3)
    assert refs.resolve(s3) == ("refs/heads/main", None)
    assert s3.url == "s3://lake/datasets/towns/"
    assert repo.data_url(s3) == "s3://lake/datasets/towns/tables/"


def test_open_store(tmp_path) -> None:
    assert isinstance(open_store(str(tmp_path)), LocalStore)
    assert isinstance(open_store("https://example.org/lake/"), HttpStore)
    with pytest.raises(StoreError):
        open_store("ftp://example.org/lake/")


@pytest.fixture
def helper(tmp_path, monkeypatch):
    """fdl's config with a helper for data.example.org/towns/ only."""
    script = tmp_path / "helper.sh"
    script.write_text(
        "#!/bin/sh\n"
        '[ "$1" = get ] || exit 0\n'
        "input=$(cat)\n"
        'case "$input" in *host=data.example.org*) printf "username=x\\npassword=tok-1\\n";; esac\n'
    )
    script.chmod(0o755)
    config = tmp_path / "config.toml"
    config.write_text(f'[credential."https://data.example.org/towns"]\nhelper = "{script}"\n')
    monkeypatch.setenv("FDL_CONFIG", str(config))
    monkeypatch.delenv("FDL_TOKEN", raising=False)


def test_a_token_comes_from_the_helper_in_fdls_config(helper) -> None:
    assert HttpStore("https://data.example.org/towns/").token == "tok-1"
    # Another host or another path has no helper, and nobody is asked.
    assert HttpStore("https://other.example.org/towns/").token is None
    assert HttpStore("https://data.example.org/townsfolk/").token is None


def test_fdl_token_wins_over_the_helper(helper, monkeypatch) -> None:
    monkeypatch.setenv("FDL_TOKEN", "from-env")
    assert HttpStore("https://data.example.org/towns/").token == "from-env"


def test_fdl_token_does_not_go_to_a_dataset_that_another_one_names(helper, monkeypatch) -> None:
    monkeypatch.setenv("FDL_TOKEN", "from-env")
    assert open_store("https://elsewhere.example.org/x/", named=False).token is None
    # The helper set for the URL in the person's own config still answers.
    assert open_store("https://data.example.org/towns/", named=False).token == "tok-1"


def test_fdl_token_url_limits_where_fdl_token_goes(helper, monkeypatch) -> None:
    monkeypatch.setenv("FDL_TOKEN", "from-env")
    monkeypatch.setenv("FDL_TOKEN_URL", "https://own.example.org/data")
    assert HttpStore("https://own.example.org/data/towns/").token == "from-env"
    assert HttpStore("https://own.example.org/data/").token == "from-env"
    assert HttpStore("https://own.example.org/database/").token is None
    assert HttpStore("https://other.example.org/data/towns/").token is None
    # Under the prefix, a dataset that another one names gets it too.
    assert open_store("https://own.example.org/data/census/", named=False).token == "from-env"
    # Outside it, the helper still answers.
    assert HttpStore("https://data.example.org/towns/").token == "tok-1"


def test_no_config_means_no_token(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FDL_CONFIG", str(tmp_path / "missing.toml"))
    monkeypatch.delenv("FDL_TOKEN", raising=False)
    assert HttpStore("https://data.example.org/towns/").token is None


def test_s3_puts_a_body_of_known_length_at_once(monkeypatch) -> None:
    from botocore.awsrequest import AWSResponse

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "secret")
    monkeypatch.setenv("AWS_REGION", "auto")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://storage.example.org")
    store = S3Store("lake")
    sent = []

    def answer(request, **_):
        sent.append(request)
        return AWSResponse(request.url, 200, {"ETag": '"etag"'}, None)

    monkeypatch.setattr(AWSResponse, "content", b"")
    store.client.meta.events.register("before-send.s3.PutObject", answer)
    store.put("expired.json", b"x" * 100_000, if_none_match="*")
    headers = {name.lower(): value for name, value in sent[0].headers.items()}
    assert headers["content-length"] == "100000"
    assert not {"expect", "transfer-encoding", "content-encoding", "x-amz-trailer"} & headers.keys()


def test_s3_without_credentials_says_what_to_set() -> None:
    from botocore.exceptions import NoCredentialsError

    class Client:
        def get_object(self, **_):
            raise NoCredentialsError()

    with pytest.raises(StoreError, match="AWS_ACCESS_KEY_ID"):
        S3Store("lake", client=Client()).get("HEAD")
