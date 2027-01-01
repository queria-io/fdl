"""FDL CLI: distribute datasets from static file hosts as Apache Iceberg tables."""


def __getattr__(name: str) -> str:
    if name == "__version__":
        from importlib.metadata import version

        return version("fdl-cli")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
